#!/usr/bin/env python3
"""Read-only local Git migration evidence. Never approves a platform cutover."""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import selectors
import signal
import stat
import subprocess
import sys
import tempfile
import time

# Schema 2 covers all evidence, including LFS and scope, in its checksum.
SCHEMA = 2
MAX_OUTPUT = 32 * 1024 * 1024
MAX_MANIFEST_BYTES = 32 * 1024 * 1024
MAX_OBJECTS = 200_000
MAX_SMALL_BLOB_BYTES = 64 * 1024 * 1024
CAT_FILE_BATCH_SIZE = 2048
GIT_COMMAND_SECONDS = 45
SNAPSHOT_SECONDS = 120
MAX_LFS_OBJECT_BYTES = 64 * 1024 * 1024
MAX_LFS_TOTAL_BYTES = 256 * 1024 * 1024
LFS_HASH_SECONDS = 30
OID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
LABEL = re.compile(r"[A-Za-z0-9._-]{1,80}\Z")
LFS_VERSIONS = {b"version https://git-lfs.github.com/spec/v1", b"version https://hawser.github.com/spec/v1"}
LFS_SCOPE = "default local Git LFS object store only; symlinks and custom/server stores are not inferred"
EXCLUDED = ["issues", "pull_requests", "reviews", "users_and_permissions", "branch_protection", "webhooks", "secrets", "releases_and_assets", "packages", "wiki_repositories", "submodule_repositories", "ci_and_deployment_integrations"]
SNAPSHOT_KEYS = {"schemaVersion", "kind", "label", "observedAt", "objectFormat", "head", "refs", "reachableObjectCount", "reachableObjectIdsSha256", "inventorySha256", "integrity", "lfs", "excludedRefs", "excludedData", "migrationApproved"}
LFS_KEYS = {"smallBlobsInspected", "objects", "verifiedLocalObjects", "missingLocalObjects", "corruptLocalObjects", "invalidPointerCandidates", "complete", "storageScope"}


class EvidenceError(Exception):
    pass


def _remaining(deadline: float) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise EvidenceError("Inspection exceeded its time limit; no complete result")
    return remaining


def _run_bounded(argv: list[str], *, env: dict | None = None, stdin: bytes | None = None, deadline: float, pass_fds: tuple = ()) -> tuple[int, bytes]:
    """Drain both pipes concurrently, with a hard bound on retained output.

    Input uses an anonymous temporary file so a full stdin pipe cannot deadlock
    output draining. This pilot requires POSIX pipe polling and descriptors.
    """
    if os.name != "posix":
        raise EvidenceError("Bounded inspection currently requires a POSIX host")
    if stdin is not None and len(stdin) > MAX_OUTPUT:
        raise EvidenceError("Inspection input exceeded the supported byte limit")
    process = None
    completed = False
    selector = selectors.DefaultSelector()
    buffers = {"stdout": bytearray(), "stderr": bytearray()}
    try:
        with tempfile.TemporaryFile() as input_file:
            if stdin:
                input_file.write(stdin)
            input_file.seek(0)
            _remaining(deadline)
            process = subprocess.Popen(argv, stdin=input_file, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, start_new_session=True, pass_fds=pass_fds)
            for name, stream in (("stdout", process.stdout), ("stderr", process.stderr)):
                os.set_blocking(stream.fileno(), False)
                selector.register(stream, selectors.EVENT_READ, name)
            while selector.get_map():
                for key, _ in selector.select(min(0.2, _remaining(deadline))):
                    buffer = buffers[key.data]
                    chunk = os.read(key.fd, min(65536, MAX_OUTPUT - len(buffer) + 1))
                    if not chunk:
                        selector.unregister(key.fileobj)
                        key.fileobj.close()
                        continue
                    if len(buffer) + len(chunk) > MAX_OUTPUT:
                        raise EvidenceError("Inspection exceeded the supported output byte limit; no complete result")
                    buffer.extend(chunk)
            status = process.wait(timeout=_remaining(deadline))
            completed = True
            return status, bytes(buffers["stdout"])
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise EvidenceError("Inspection unavailable or exceeded its time limit; raw output is withheld") from exc
    finally:
        selector.close()
        if process is not None:
            # Every inspection has its own process group. Kill descendants too
            # if one kept a pipe open after the immediate child exited.
            if not completed:
                # Signal only before reaping our child. After a successful
                # wait its numeric process/group ID is available for reuse.
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.wait()
            for stream in (process.stdout, process.stderr):
                if stream is not None:
                    stream.close()


def git(repo: Path, *args: str, stdin: bytes | None = None, allow_failure: bool = False, deadline: float | None = None) -> bytes:
    # No hooks, filters, credential helpers, replacement refs or lazy fetching.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0", GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0", LC_ALL="C")
    command_deadline = time.monotonic() + GIT_COMMAND_SECONDS
    if deadline is not None:
        command_deadline = min(command_deadline, deadline)
    command = ["git", "-c", "core.fsmonitor=false", "-c", f"core.hooksPath={os.devnull}", "-c", "protocol.allow=never", "-C", str(repo), *args]
    code, output = _run_bounded(command, env=env, stdin=stdin, deadline=command_deadline)
    if code:
        if allow_failure:
            return b""
        raise EvidenceError("Git inspection failed; inspect the repository locally. Raw output is withheld.")
    return output


def oid_lines(data: bytes) -> list[str]:
    values = data.decode("ascii").splitlines()
    if len(values) > MAX_OBJECTS or any(not OID.fullmatch(v) for v in values):
        raise EvidenceError("Unsupported object inventory; no complete result")
    return sorted(set(values))


def digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode()).hexdigest()


def evidence_digest(value: dict) -> str:
    return digest({key: item for key, item in value.items() if key != "inventorySha256"})


def valid_ref(name: object) -> bool:
    if not isinstance(name, str) or not name.startswith("refs/") or len(name) > 4096:
        return False
    if any(ord(c) <= 32 or ord(c) == 127 or c in "~^:?*[\\" for c in name) or any(part in name for part in ("..", "@{", "//")):
        return False
    return not name.endswith(("/", ".")) and all(part and not part.startswith(".") and not part.endswith(".lock") for part in name.split("/"))


def _valid_oid(value: object, fmt: str) -> bool:
    return isinstance(value, str) and len(value) == (40 if fmt == "sha1" else 64) and bool(OID.fullmatch(value))


def _ref_state(repo: Path, fmt: str, deadline: float) -> tuple[dict, dict]:
    refs = {}
    rows = git(repo, "for-each-ref", "--format=%(refname)%00%(objectname)", deadline=deadline).decode().splitlines()
    if len(rows) > MAX_OBJECTS:
        raise EvidenceError("Ref inventory exceeds the supported limit")
    for row in rows:
        parts = row.split("\0")
        if len(parts) != 2 or not valid_ref(parts[0]) or not _valid_oid(parts[1], fmt) or parts[0] in refs:
            raise EvidenceError("Invalid ref inventory")
        refs[parts[0]] = parts[1]
    symbolic = git(repo, "symbolic-ref", "-q", "HEAD", allow_failure=True, deadline=deadline).decode().strip() or None
    obj = git(repo, "rev-parse", "--verify", "HEAD", allow_failure=True, deadline=deadline).decode().strip() or None
    symbolic_again = git(repo, "symbolic-ref", "-q", "HEAD", allow_failure=True, deadline=deadline).decode().strip() or None
    if symbolic != symbolic_again or (obj is not None and not _valid_oid(obj, fmt)):
        raise EvidenceError("Repository refs changed during inspection; retry a frozen copy")
    if symbolic is not None:
        if not valid_ref(symbolic) or not symbolic.startswith("refs/heads/"):
            raise EvidenceError("Unsupported symbolic HEAD; no complete result")
        if refs.get(symbolic) != obj:
            raise EvidenceError("Repository refs changed during inspection; retry a frozen copy")
    elif obj is None:
        raise EvidenceError("Repository HEAD is invalid")
    return refs, {"symbolic": symbolic, "object": obj}


def _parse_pointer(content: bytes) -> tuple[str, int] | None:
    lines = content.splitlines()
    if not lines or lines[0] not in LFS_VERSIONS:
        return None
    decoded = content.decode("utf-8")
    # Literal LF is required. str.splitlines() would incorrectly accept Unicode
    # separators as field boundaries.
    if not decoded.endswith("\n") or any(c in decoded for c in ("\r", "\v", "\f", "\x85", "\u2028", "\u2029")):
        raise ValueError("Noncanonical pointer")
    pairs = [line.split(" ", 1) for line in decoded[:-1].split("\n")]
    if any(len(pair) != 2 or pair[1].startswith(" ") for pair in pairs):
        raise ValueError("Noncanonical pointer")
    keys = [pair[0] for pair in pairs]
    if len(set(keys)) != len(keys) or keys[1:] != sorted(keys[1:]) or any(not re.fullmatch(r"[a-z0-9.-]+", k) for k in keys):
        raise ValueError("Noncanonical pointer")
    fields = dict(pairs)
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", fields.get("oid", "")) or not re.fullmatch(r"0|[1-9][0-9]*", fields.get("size", "")):
        raise ValueError("Invalid pointer identity")
    return fields["oid"][7:], int(fields["size"])


def _open_lfs_fd(common: Path, key: str) -> int | None:
    """Open beneath the Git common directory without traversing symlinks."""
    if not hasattr(os, "O_NOFOLLOW") or os.open not in os.supports_dir_fd:
        raise EvidenceError("Safe LFS inspection requires no-follow directory descriptors")
    directories = []
    fd = None
    try:
        current = os.open(common, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        directories.append(current)
        for part in ("lfs", "objects", key[:2], key[2:4]):
            current = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=current)
            directories.append(current)
        fd = os.open(key, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=current)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise EvidenceError("LFS objects must be regular local files")
        return fd
    except FileNotFoundError:
        return None
    except (OSError, EvidenceError) as exc:
        if fd is not None:
            os.close(fd)
        raise EvidenceError("LFS storage contains a link, special file or inaccessible path; no complete result") from exc
    finally:
        for directory in reversed(directories):
            os.close(directory)


# An already-open descriptor is hashed in a bounded child so the parent can
# terminate even a blocked filesystem read. No pathname or file bytes are output.
_HASH_SCRIPT = """import hashlib,json,os,sys
fd,expected=int(sys.argv[1]),int(sys.argv[2])
with os.fdopen(fd,'rb') as source:
 before=os.fstat(source.fileno())
 if before.st_size!=expected:
  print(json.dumps({'status':'corrupt'}))
 else:
  h=hashlib.sha256(); total=0
  while True:
   chunk=source.read(min(1048576,expected-total+1))
   if not chunk: break
   total+=len(chunk)
   if total>expected: break
   h.update(chunk)
  after=os.fstat(source.fileno())
  fields=lambda st:(st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns)
  print(json.dumps({'status':'hashed' if fields(before)==fields(after) else 'changed','size':total,'sha256':h.hexdigest()}))
"""


def _hash_lfs(common: Path, key: str, size: int, deadline: float) -> str:
    _remaining(deadline)
    fd = _open_lfs_fd(common, key)
    if fd is None:
        return "missing"
    try:
        code, output = _run_bounded([sys.executable, "-I", "-c", _HASH_SCRIPT, str(fd), str(size)], deadline=deadline, pass_fds=(fd,))
    finally:
        os.close(fd)
    if code:
        raise EvidenceError("LFS inspection failed; raw output is withheld")
    result = json.loads(output)
    if result.get("status") == "changed":
        raise EvidenceError("An LFS object changed during inspection; retry a frozen copy")
    return "verified" if result.get("status") == "hashed" and result.get("size") == size and result.get("sha256") == key else "corrupt"


def pointers(repo: Path, object_ids: list[str], common: Path, deadline: float | None = None) -> dict:
    """Inspect every reachable small blob; LFS pointers are <1024 bytes by spec."""
    deadline = deadline if deadline is not None else time.monotonic() + SNAPSHOT_SECONDS
    objects_input = ("\n".join(object_ids) + "\n").encode() if object_ids else b""
    metadata = git(repo, "cat-file", "--batch-check", stdin=objects_input, deadline=deadline).decode().splitlines() if object_ids else []
    if len(metadata) != len(object_ids):
        raise EvidenceError("Incomplete object metadata")
    small, small_bytes = [], 0
    for expected, row in zip(object_ids, metadata):
        parts = row.split()
        if len(parts) != 3 or parts[0] != expected or parts[1] not in ("blob", "tree", "commit", "tag") or not parts[2].isdigit():
            raise EvidenceError("Incomplete object metadata")
        if parts[1] == "blob" and int(parts[2]) < 1024:
            small.append(parts[0])
            small_bytes += int(parts[2])
    if small_bytes > MAX_SMALL_BLOB_BYTES:
        raise EvidenceError("Small-blob inspection exceeds the supported byte limit; no complete result")
    found: dict[str, int] = {}
    invalid = 0
    for start in range(0, len(small), CAT_FILE_BATCH_SIZE):
        batch = small[start:start + CAT_FILE_BATCH_SIZE]
        raw = git(repo, "cat-file", "--batch", stdin=("\n".join(batch) + "\n").encode(), deadline=deadline)
        cursor = 0
        for expected in batch:
            end = raw.find(b"\n", cursor)
            parts = raw[cursor:end].decode().split()
            if end < 0 or len(parts) != 3 or parts[0] != expected or parts[1] != "blob" or not parts[2].isdigit():
                raise EvidenceError("Incomplete blob inspection")
            size = int(parts[2])
            if size >= 1024:
                raise EvidenceError("Object metadata changed during inspection")
            content = raw[end + 1:end + 1 + size]
            cursor = end + size + 2
            if len(content) != size or raw[cursor - 1:cursor] != b"\n":
                raise EvidenceError("Truncated blob inspection")
            try:
                pointer = _parse_pointer(content)
                if pointer is None:
                    continue
                lfs_oid, length = pointer
                if lfs_oid in found and found[lfs_oid] != length:
                    raise ValueError("Conflicting pointer sizes")
                found[lfs_oid] = length
            except (UnicodeError, ValueError):
                invalid += 1
        if cursor != len(raw):
            raise EvidenceError("Unexpected trailing blob data")
    if any(size > MAX_LFS_OBJECT_BYTES for size in found.values()) or sum(found.values()) > MAX_LFS_TOTAL_BYTES:
        raise EvidenceError("LFS inventory exceeds the supported 64 MiB per-object or 256 MiB total byte limit; no complete result")
    buckets = {"verified": [], "missing": [], "corrupt": []}
    hash_deadline = min(deadline, time.monotonic() + LFS_HASH_SECONDS)
    for key, size in sorted(found.items()):
        buckets[_hash_lfs(common, key, size, hash_deadline)].append(key)
    return {"smallBlobsInspected": len(small), "objects": [{"oid": k, "size": v} for k, v in sorted(found.items())], "verifiedLocalObjects": buckets["verified"], "missingLocalObjects": buckets["missing"], "corruptLocalObjects": buckets["corrupt"], "invalidPointerCandidates": invalid, "complete": not buckets["missing"] and not buckets["corrupt"] and invalid == 0, "storageScope": LFS_SCOPE}


def snapshot(path: str | Path, label: str) -> dict:
    if not isinstance(label, str) or not LABEL.fullmatch(label):
        raise EvidenceError("Label must contain 1–80 letters, digits, dots, underscores or hyphens")
    deadline = time.monotonic() + SNAPSHOT_SECONDS
    repo = Path(path).resolve(strict=True)
    if not repo.is_dir():
        raise EvidenceError("Repository must be a local directory")
    fmt = git(repo, "rev-parse", "--show-object-format", deadline=deadline).decode().strip()
    if fmt not in ("sha1", "sha256"):
        raise EvidenceError("Unsupported object format")
    if git(repo, "rev-parse", "--is-shallow-repository", deadline=deadline).strip() != b"false":
        raise EvidenceError("Shallow repositories cannot establish history completeness")
    common_value = git(repo, "rev-parse", "--git-common-dir", deadline=deadline).decode().strip()
    common = (repo / common_value).resolve() if not Path(common_value).is_absolute() else Path(common_value).resolve()
    if (common / "objects" / "info" / "alternates").exists() or git(repo, "config", "--get-regexp", r"^(extensions\.partialclone|remote\..*\.promisor)$", allow_failure=True, deadline=deadline):
        raise EvidenceError("Partial clones and object alternates are outside this verification scope")
    if git(repo, "config", "--get-regexp", r"^fsck\.", allow_failure=True, deadline=deadline):
        raise EvidenceError("Repository-local fsck overrides are outside strict verification scope")
    initial_refs, head = _ref_state(repo, fmt, deadline)
    git(repo, "fsck", "--full", "--strict", "--no-reflogs", "--no-dangling", deadline=deadline)
    refs = {name: value for name, value in initial_refs.items() if name.startswith(("refs/heads/", "refs/tags/"))}
    other = sorted(set(initial_refs) - set(refs))
    tips = sorted(set(refs.values()) | ({head["object"]} if head["object"] else set()))
    reachable = oid_lines(git(repo, "rev-list", "--objects", "--no-object-names", "--stdin", stdin=("\n".join(tips) + "\n").encode(), deadline=deadline)) if tips else []
    lfs = pointers(repo, reachable, common, deadline)
    if _ref_state(repo, fmt, deadline) != (initial_refs, head):
        raise EvidenceError("Repository refs changed during inspection; retry a frozen copy")
    result = {"schemaVersion": SCHEMA, "kind": "local-git-migration-snapshot", "label": label, "observedAt": dt.datetime.now(dt.timezone.utc).isoformat(), "objectFormat": fmt, "head": head, "refs": refs, "reachableObjectCount": len(reachable), "reachableObjectIdsSha256": hashlib.sha256(("\n".join(reachable) + ("\n" if reachable else "")).encode()).hexdigest(), "integrity": {"gitFsck": "passed", "completeHistory": True}, "lfs": lfs, "excludedRefs": other, "excludedData": EXCLUDED, "migrationApproved": False}
    result["inventorySha256"] = evidence_digest(result)
    validate(result)
    return result


def _count(value: object, maximum: int = MAX_OBJECTS) -> bool:
    return type(value) is int and 0 <= value <= maximum


def _ordered_oids(value: object) -> bool:
    return isinstance(value, list) and len(value) <= MAX_OBJECTS and all(isinstance(x, str) and SHA256.fullmatch(x) for x in value) and value == sorted(set(value))


def validate(value: dict) -> None:
    if not isinstance(value, dict) or type(value.get("schemaVersion")) is not int or value.get("schemaVersion") != SCHEMA or value.get("kind") != "local-git-migration-snapshot" or set(value) != SNAPSHOT_KEYS:
        raise EvidenceError("Unsupported or incomplete snapshot schema")
    if not isinstance(value["inventorySha256"], str) or not SHA256.fullmatch(value["inventorySha256"]) or evidence_digest(value) != value["inventorySha256"]:
        raise EvidenceError("Snapshot inventory checksum differs")
    if not isinstance(value["label"], str) or not LABEL.fullmatch(value["label"]) or not isinstance(value["observedAt"], str):
        raise EvidenceError("Invalid snapshot provenance")
    try:
        observed = dt.datetime.fromisoformat(value["observedAt"])
        if observed.tzinfo is None or observed.utcoffset() != dt.timedelta(0):
            raise ValueError
    except ValueError as exc:
        raise EvidenceError("Invalid snapshot observation time") from exc
    if not isinstance(value["integrity"], dict) or set(value["integrity"]) != {"gitFsck", "completeHistory"} or value["integrity"]["gitFsck"] != "passed" or value["integrity"]["completeHistory"] is not True or value["migrationApproved"] is not False:
        raise EvidenceError("Snapshot lacks complete local Git integrity evidence")
    fmt, refs, head = value["objectFormat"], value["refs"], value["head"]
    if fmt not in ("sha1", "sha256") or not isinstance(refs, dict) or len(refs) > MAX_OBJECTS or not isinstance(head, dict) or set(head) != {"symbolic", "object"}:
        raise EvidenceError("Incomplete or invalid Git inventory")
    for ref, oid in refs.items():
        if not valid_ref(ref) or not ref.startswith(("refs/heads/", "refs/tags/")) or not _valid_oid(oid, fmt):
            raise EvidenceError("Invalid snapshot ref")
    symbolic, obj = head["symbolic"], head["object"]
    if obj is not None and not _valid_oid(obj, fmt):
        raise EvidenceError("Invalid snapshot HEAD")
    if symbolic is not None:
        if not valid_ref(symbolic) or not symbolic.startswith("refs/heads/") or refs.get(symbolic) != obj:
            raise EvidenceError("Inconsistent snapshot HEAD")
    elif obj is None:
        raise EvidenceError("Invalid snapshot HEAD")
    count, object_digest = value["reachableObjectCount"], value["reachableObjectIdsSha256"]
    tips = set(refs.values()) | ({obj} if obj else set())
    if not _count(count) or count < len(tips) or (count > 0 and not tips) or not isinstance(object_digest, str) or not SHA256.fullmatch(object_digest) or (count == 0 and object_digest != hashlib.sha256(b"").hexdigest()):
        raise EvidenceError("Invalid reachable-object inventory")
    excluded = value["excludedRefs"]
    if not isinstance(excluded, list) or len(excluded) > MAX_OBJECTS or not all(valid_ref(x) and not x.startswith(("refs/heads/", "refs/tags/")) for x in excluded) or excluded != sorted(set(excluded)) or value["excludedData"] != EXCLUDED:
        raise EvidenceError("Invalid snapshot scope")
    lfs = value["lfs"]
    if not isinstance(lfs, dict) or set(lfs) != LFS_KEYS or type(lfs["complete"]) is not bool or lfs["storageScope"] != LFS_SCOPE or not _count(lfs["smallBlobsInspected"]) or not _count(lfs["invalidPointerCandidates"]) or not isinstance(lfs["objects"], list) or len(lfs["objects"]) > MAX_OBJECTS:
        raise EvidenceError("Incomplete LFS evidence")
    objects = []
    for item in lfs["objects"]:
        if not isinstance(item, dict) or set(item) != {"oid", "size"} or not isinstance(item["oid"], str) or not SHA256.fullmatch(item["oid"]) or not _count(item["size"], MAX_LFS_OBJECT_BYTES):
            raise EvidenceError("Invalid LFS object inventory")
        objects.append(item["oid"])
    if objects != sorted(set(objects)) or len(objects) + lfs["invalidPointerCandidates"] > lfs["smallBlobsInspected"] or lfs["smallBlobsInspected"] > count or sum(item["size"] for item in lfs["objects"]) > MAX_LFS_TOTAL_BYTES:
        raise EvidenceError("Inconsistent LFS object inventory")
    statuses = [lfs[key] for key in ("verifiedLocalObjects", "missingLocalObjects", "corruptLocalObjects")]
    if not all(_ordered_oids(items) for items in statuses):
        raise EvidenceError("Invalid LFS status inventory")
    combined = [oid for items in statuses for oid in items]
    if sorted(combined) != objects or len(combined) != len(set(combined)) or lfs["complete"] != (not statuses[1] and not statuses[2] and lfs["invalidPointerCandidates"] == 0):
        raise EvidenceError("Inconsistent LFS completeness evidence")


def compare(source: dict, target: dict) -> dict:
    validate(source)
    validate(target)
    missing = sorted(set(source["refs"]) - set(target["refs"]))
    extra = sorted(set(target["refs"]) - set(source["refs"]))
    changed = sorted(k for k in source["refs"].keys() & target["refs"].keys() if source["refs"][k] != target["refs"][k])
    same_objects = all(source[k] == target[k] for k in ["objectFormat", "reachableObjectCount", "reachableObjectIdsSha256"])
    same_head = source["head"] == target["head"]
    same_lfs = source["lfs"]["objects"] == target["lfs"]["objects"] and source["lfs"]["complete"] and target["lfs"]["complete"]
    equivalent = not missing and not extra and not changed and same_objects and same_head and same_lfs
    return {"schemaVersion": SCHEMA, "kind": "local-git-migration-comparison", "result": "equivalent_git_data" if equivalent else "incomplete_or_different", "sourceInventory": source["inventorySha256"], "targetInventory": target["inventorySha256"], "missingRefs": missing, "extraRefs": extra, "changedRefs": changed, "defaultBranchMatches": same_head, "reachableObjectsMatch": same_objects, "lfsCompleteAndMatches": same_lfs, "excludedRefsRequireReview": {"source": source["excludedRefs"], "target": target["excludedRefs"]}, "excludedData": EXCLUDED, "migrationApproved": False, "note": "Local integrity and parity evidence for HEAD, branches and tags only. A ref recheck is not an atomic repository lock. Recheck a frozen source and independently verify metadata, access, integrations and restore before cutover. JSON checksums are not authenticated attestations."}


def _json_pairs(pairs: list[tuple]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise EvidenceError("Duplicate keys in evidence JSON")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise EvidenceError("Nonstandard value in evidence JSON")


def read_manifest(path: str | Path) -> dict:
    if not hasattr(os, "O_NOFOLLOW") or not hasattr(os, "O_NONBLOCK"):
        raise EvidenceError("Safe evidence reads require no-follow file descriptors")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode):
            raise EvidenceError("Evidence input must be a regular local file")
        if before.st_size > MAX_MANIFEST_BYTES:
            raise EvidenceError("Evidence file exceeds the supported byte limit")
        with os.fdopen(fd, "rb", closefd=False) as source:
            raw = source.read(MAX_MANIFEST_BYTES + 1)
        after = os.fstat(fd)
        if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            raise EvidenceError("Evidence file changed during inspection")
    finally:
        os.close(fd)
    if len(raw) > MAX_MANIFEST_BYTES:
        raise EvidenceError("Evidence file exceeds the supported byte limit")
    return json.loads(raw, object_pairs_hook=_json_pairs, parse_constant=_reject_constant)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    scan = sub.add_parser("snapshot")
    scan.add_argument("repository")
    scan.add_argument("--label", required=True)
    scan.add_argument("--output", required=True)
    diff = sub.add_parser("compare")
    diff.add_argument("source")
    diff.add_argument("target")
    args = parser.parse_args()
    try:
        if args.command == "snapshot":
            result = snapshot(args.repository, args.label)
            encoded = json.dumps(result, indent=2, allow_nan=False) + "\n"
            if len(encoded.encode()) > MAX_MANIFEST_BYTES:
                raise EvidenceError("Evidence file exceeds the supported byte limit; no complete result")
            # Never overwrite a previous evidence artifact.
            with open(args.output, "x", encoding="utf-8") as output:
                output.write(encoded)
            print(json.dumps({"result": "snapshot_written", "inventorySha256": result["inventorySha256"], "lfsComplete": result["lfs"]["complete"], "migrationApproved": False}))
            return 0
        result = compare(read_manifest(args.source), read_manifest(args.target))
        print(json.dumps(result, indent=2))
        return 0 if result["result"] == "equivalent_git_data" else 2
    except (EvidenceError, OSError, ValueError, UnicodeError, TypeError, RecursionError) as exc:
        print(json.dumps({"result": "unverified", "reason": str(exc) if isinstance(exc, EvidenceError) else "Unable to read/write local evidence; no complete result", "migrationApproved": False}), file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())

