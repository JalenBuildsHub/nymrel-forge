#!/usr/bin/env python3
"""Manage a single loopback-only Forgejo pilot with private state and backups.

This deliberately does not provision a public host, create DNS, install a
runner, accept untrusted workflow execution or change another forge.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
from functools import wraps
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import pwd
import re
import secrets
import signal
import socket
import sqlite3
import stat
import subprocess
import tarfile
import tempfile
import time
import urllib.error
import urllib.request

SOURCE_ROOT = Path(__file__).resolve().parents[1]
LOCK = json.loads((SOURCE_ROOT / "upstream.lock.json").read_text())
MANIFEST = "nymrel-backup-manifest.json"
STATE_MARKER = "nymrel-forge-loopback-v1"


class ForgeError(RuntimeError):
    pass


def digest(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def private_write(path: Path, content: str) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as handle:
        os.chmod(path, 0o600)
        handle.write(content)


def state_path(value: Path) -> Path:
    path = value.expanduser().resolve()
    if path.is_relative_to(SOURCE_ROOT):
        raise ForgeError("State, credentials and backups must stay outside the source repository")
    if any(c in str(path) for c in "\r\n;#"):
        raise ForgeError("State path contains unsupported INI characters")
    return path


def metadata(state: Path) -> dict:
    data = json.loads((state / "instance.json").read_text())
    if data.get("marker") != STATE_MARKER or data.get("version") != LOCK["version"]:
        raise ForgeError("Unrecognized instance or unsupported version")
    return data


@contextmanager
def operation_lock(state: Path):
    """Serialize our lifecycle operations; out-of-band servers are unsupported."""
    metadata(state)
    path = state / "run/operator.lock"
    with path.open("a") as handle:
        path.chmod(0o600)
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ForgeError("Another lifecycle operation owns this instance") from error
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def locked_instance(function):
    @wraps(function)
    def wrapper(state: Path, *args, **kwargs):
        state = state_path(state)
        with operation_lock(state):
            return function(state, *args, **kwargs)
    return wrapper


def verify_binary(binary: Path) -> Path:
    binary = binary.expanduser().resolve(strict=True)
    if not binary.is_file() or digest(binary) != LOCK["sha256"]:
        raise ForgeError("Forgejo binary must match the reviewed upstream lock")
    return binary


def check_port(port: int) -> None:
    if not 1024 <= port <= 65535:
        raise ForgeError("Ports must be unprivileged TCP ports between 1024 and 65535")


def configuration(state: Path, http_port: int, ssh_port: int) -> str:
    check_port(http_port)
    check_port(ssh_port)
    if http_port == ssh_port:
        raise ForgeError("HTTP and SSH ports must differ")
    user = pwd.getpwuid(os.getuid()).pw_name
    work = state / "work"
    return f"""APP_NAME = Nymrel Forge — local pilot
RUN_USER = {user}
RUN_MODE = prod
WORK_PATH = {work}

[server]
PROTOCOL = http
DOMAIN = 127.0.0.1
HTTP_ADDR = 127.0.0.1
HTTP_PORT = {http_port}
ROOT_URL = http://127.0.0.1:{http_port}/
LOCAL_ROOT_URL = http://127.0.0.1:{http_port}/
APP_DATA_PATH = {work}/data
DISABLE_SSH = false
START_SSH_SERVER = true
BUILTIN_SSH_SERVER_USER = git
SSH_DOMAIN = 127.0.0.1
SSH_LISTEN_HOST = 127.0.0.1
SSH_LISTEN_PORT = {ssh_port}
SSH_PORT = {ssh_port}
SSH_ROOT_PATH = {work}/data/ssh
SSH_CREATE_AUTHORIZED_KEYS_FILE = false
LFS_START_SERVER = false
OFFLINE_MODE = true

[database]
DB_TYPE = sqlite3
PATH = {work}/data/forgejo.db
LOG_SQL = false

[repository]
ROOT = {work}/repositories
DEFAULT_PRIVATE = private
FORCE_PRIVATE = true
DISABLE_HTTP_GIT = false
DISABLED_REPO_UNITS = repo.actions,repo.packages

[security]
INSTALL_LOCK = true
SECRET_KEY_URI = file:{state}/secrets/secret_key
INTERNAL_TOKEN_URI = file:{state}/secrets/internal_token
DISABLE_GIT_HOOKS = true
IMPORT_LOCAL_PATHS = false
DISABLE_QUERY_AUTH_TOKEN = true
REVERSE_PROXY_LIMIT = 0
REVERSE_PROXY_TRUSTED_PROXIES = 127.0.0.0/8,::1/128
PASSWORD_HASH_ALGO = pbkdf2
MIN_PASSWORD_LENGTH = 16

[service]
DISABLE_REGISTRATION = true
REQUIRE_SIGNIN_VIEW = true
DEFAULT_KEEP_EMAIL_PRIVATE = true
ENABLE_REVERSE_PROXY_AUTHENTICATION = false
ENABLE_REVERSE_PROXY_AUTHENTICATION_API = false
ENABLE_REVERSE_PROXY_AUTO_REGISTRATION = false
ENABLE_NOTIFY_MAIL = false
REGISTER_EMAIL_CONFIRM = false

[openid]
ENABLE_OPENID_SIGNIN = false
ENABLE_OPENID_SIGNUP = false

[oauth2_client]
ENABLE_AUTO_REGISTRATION = false

[oauth2]
ENABLED = false
JWT_SECRET_URI = file:{state}/secrets/oauth2_jwt_secret

[mailer]
ENABLED = false

[actions]
ENABLED = false

[packages]
ENABLED = false

[federation]
ENABLED = false

[session]
PROVIDER = file
PROVIDER_CONFIG = {work}/data/sessions
COOKIE_SECURE = false

[picture]
DISABLE_GRAVATAR = true
ENABLE_FEDERATED_AVATAR = false

[log]
MODE = console
LEVEL = Warn
ROOT_PATH = {work}/log

[cron.update_checker]
ENABLED = false
"""


def initialize(state: Path, binary: Path, http_port: int, ssh_port: int) -> dict:
    state = state_path(state)
    binary = verify_binary(binary)
    cfg = configuration(state, http_port, ssh_port)
    if state.exists():
        raise ForgeError("Refusing to initialize an existing directory")
    state.mkdir(parents=True, mode=0o700)
    for rel in ["work/data", "work/repositories", "work/custom", "secrets", "credentials", "run"]:
        (state / rel).mkdir(parents=True, mode=0o700)
    private_write(state / "secrets/secret_key", secrets.token_hex(32))
    private_write(state / "secrets/internal_token", secrets.token_hex(32))
    private_write(state / "secrets/oauth2_jwt_secret", secrets.token_urlsafe(32))
    private_write(state / "app.ini", cfg)
    data = {"marker": STATE_MARKER, "version": LOCK["version"], "binary": str(binary), "httpPort": http_port, "sshPort": ssh_port, "instanceId": secrets.token_hex(16), "createdAt": datetime.now(timezone.utc).isoformat(), "restoreReady": True}
    private_write(state / "instance.json", json.dumps(data, indent=2) + "\n")
    return {"initialized": True, "url": f"http://127.0.0.1:{http_port}/", "state": str(state)}


def command(state: Path, *args: str) -> list[str]:
    data = metadata(state)
    return [data["binary"], "--work-path", str(state / "work"), "--custom-path", str(state / "work/custom"), "--config", str(state / "app.ini"), *args]


def child_environment(state: Path) -> dict:
    env = os.environ.copy()
    # Never allow inherited configuration to widen this pilot's boundaries.
    env = {k: v for k, v in env.items() if not k.startswith(("FORGEJO__", "GITEA__"))}
    env["GITEA_WORK_DIR"] = str(state / "work")
    env["FORGEJO_WORK_DIR"] = str(state / "work")
    return env


def process_record(pid: int) -> tuple[str, list[str]] | None:
    try:
        contents = Path(f"/proc/{pid}/stat").read_text()
        fields = contents[contents.rfind(")") + 2 :].split()
        if fields[0] == "Z":
            return None
        started = fields[19]
        argv = Path(f"/proc/{pid}/cmdline").read_bytes().decode().split("\0")
        return started, [x for x in argv if x]
    except (FileNotFoundError, ProcessLookupError):
        return None


def running_pid(state: Path) -> int | None:
    path = state / "run/process.json"
    if not path.exists():
        return None
    data = json.loads(path.read_text())
    actual = process_record(data["pid"])
    if actual is None:
        return None
    started, argv = actual
    if started != data["started"]:
        # A recycled PID is not this instance. It must never be signalled.
        return None
    if argv != command(state, "web"):
        raise ForgeError("Process identity changed; refusing to signal an unrelated process")
    return data["pid"]


def health(state: Path) -> dict:
    data = metadata(state)
    url = f"http://127.0.0.1:{data['httpPort']}/api/healthz"
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    # Never inherit proxy routing for the local pilot.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(request, timeout=2) as response:
        body = json.load(response)
        if response.status != 200 or body.get("status") != "pass":
            raise ForgeError("Forgejo health check did not pass")
        return body


@locked_instance
def start(state: Path) -> dict:
    state = state_path(state)
    data = metadata(state)
    if data.get("restoreReady") is not True:
        raise ForgeError("Instance restoration is incomplete; start is blocked")
    verify_binary(Path(data["binary"]))
    if running_pid(state):
        return {"alreadyRunning": True, "health": health(state)}
    expected = configuration(state, data["httpPort"], data["sshPort"])
    if (state / "app.ini").read_text() != expected:
        raise ForgeError("Pilot configuration changed; review it separately rather than silently widening access")
    for port in [data["httpPort"], data["sshPort"]]:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", port))
    log = state / "run/server.log"
    with log.open("ab") as output:
        log.chmod(0o600)
        child = subprocess.Popen(command(state, "web"), cwd=state / "work", env=child_environment(state), stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
    record = process_record(child.pid)
    if record is None:
        raise ForgeError("Forgejo exited before its process identity was recorded")
    (state / "run/process.json").write_text(json.dumps({"pid": child.pid, "started": record[0]}))
    for _ in range(100):
        if child.poll() is not None:
            raise ForgeError("Forgejo exited; inspect the private run/server.log")
        try:
            return {"started": True, "url": f"http://127.0.0.1:{data['httpPort']}/", "health": health(state)}
        except (OSError, ValueError, ForgeError):
            time.sleep(0.2)
    _stop(state)
    raise ForgeError("Forgejo did not become healthy within 20 seconds")


def _stop(state: Path) -> dict:
    pid = running_pid(state)
    if pid is None:
        return {"stopped": True, "alreadyStopped": True}
    if not hasattr(os, "pidfd_open") or not hasattr(signal, "pidfd_send_signal"):
        raise ForgeError("Safe stop requires Linux pidfd support; no PID-only signal was sent")
    try:
        descriptor = os.pidfd_open(pid, 0)
    except ProcessLookupError:
        return {"stopped": True, "alreadyStopped": True}
    try:
        # Opening a pidfd first and checking again prevents PID recycling between
        # identity verification and signalling from hitting an unrelated process.
        if running_pid(state) != pid:
            return {"stopped": True, "alreadyStopped": True}
        try:
            signal.pidfd_send_signal(descriptor, signal.SIGTERM, None, 0)
        except ProcessLookupError:
            return {"stopped": True, "alreadyStopped": True}
    finally:
        os.close(descriptor)
    for _ in range(100):
        if running_pid(state) is None:
            (state / "run/process.json").unlink(missing_ok=True)
            return {"stopped": True}
        time.sleep(0.1)
    raise ForgeError("Graceful stop did not finish; no forced kill or backup was attempted")


@locked_instance
def stop(state: Path) -> dict:
    return _stop(state)


@locked_instance
def admin_user(state: Path, username: str, email: str, admin: bool = False, test_account: bool = False) -> dict:
    if metadata(state).get("restoreReady") is not True:
        raise ForgeError("Cannot create an account in an incomplete restoration")
    if not re.fullmatch(r"[a-z][a-z0-9-]{2,38}", username):
        raise ForgeError("Use a lowercase username of 3–39 letters, digits or hyphens")
    output_file = state / "credentials" / f"{username}.json"
    if output_file.exists():
        raise ForgeError("Refusing to replace credentials for an existing bootstrap user")
    args = ["admin", "user", "create", "--username", username, "--email", email, "--random-password", "--random-password-length", "40", f"--must-change-password={'false' if test_account else 'true'}"]
    if admin:
        args.append("--admin")
    result = subprocess.run(command(state, *args), env=child_environment(state), cwd=state / "work", capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise ForgeError("Local user creation failed; command output withheld because it can contain credentials")
    match = re.search(r"password(?:\s+is)?\s*:?\s*['\"]?([^\s'\"]+)", result.stdout, flags=re.I)
    if not match or len(match.group(1)) != 40:
        private_write(output_file.with_suffix(".output"), result.stdout + result.stderr)
        raise ForgeError("Unexpected CLI output; retained privately, no password printed")
    private_write(output_file, json.dumps({"username": username, "password": match.group(1), "syntheticAcceptanceAccount": test_account}, indent=2) + "\n")
    return {"created": username, "admin": admin, "credentialsFile": str(output_file), "mustChangePassword": not test_account}


def safe_member(name: str) -> str:
    path = PurePosixPath(name)
    if not name or path.is_absolute() or ".." in path.parts or "\\" in name or any(c in name for c in "\r\n"):
        raise ForgeError("Unsafe backup path")
    if name != path.as_posix() or path.as_posix() == ".":
        raise ForgeError("Noncanonical backup path")
    return name


@locked_instance
def backup(state: Path, output: Path) -> dict:
    state = state_path(state)
    if metadata(state).get("restoreReady") is not True:
        raise ForgeError("Cannot back up an incomplete restoration")
    if running_pid(state) is not None:
        raise ForgeError("Stop Forgejo before taking a consistent database/files backup")
    output = output.expanduser().resolve()
    if output.exists() or output.is_relative_to(state) or output.is_relative_to(SOURCE_ROOT):
        raise ForgeError("Backup must be a new file outside both state and source")
    files = []
    for path in sorted(state.rglob("*")):
        rel = path.relative_to(state).as_posix()
        if rel.startswith("run/") or rel == "run":
            continue
        if path.is_symlink():
            raise ForgeError("This pilot backup refuses links; investigate before archiving")
        if path.is_dir():
            continue
        if not path.is_file():
            raise ForgeError("Unexpected special file in state")
        files.append({"path": safe_member(rel), "size": path.stat().st_size, "mode": stat.S_IMODE(path.stat().st_mode), "sha256": digest(path)})
    manifest = {"schemaVersion": 1, "marker": STATE_MARKER, "forgejoVersion": LOCK["version"], "binarySha256": LOCK["sha256"], "createdAt": datetime.now(timezone.utc).isoformat(), "quiesced": True, "files": files}
    output.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with output.open("xb") as archive_file:
        output.chmod(0o600)
        with tarfile.open(fileobj=archive_file, mode="w:gz") as archive:
            raw = json.dumps(manifest, sort_keys=True).encode()
            entry = tarfile.TarInfo(MANIFEST)
            entry.size, entry.mode = len(raw), 0o600
            archive.addfile(entry, io.BytesIO(raw))
            for item in files:
                archive.add(state / item["path"], arcname=item["path"], recursive=False)
    return {"backup": str(output), "sha256": digest(output), "files": len(files), "quiesced": True, "containsSecrets": True}


def restore(archive_path: Path, target: Path, binary: Path, http_port: int, ssh_port: int) -> dict:
    target = state_path(target)
    binary = verify_binary(binary)
    configuration(target, http_port, ssh_port)
    if target.exists():
        raise ForgeError("Restore requires a new directory; an existing instance is never overwritten")
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(prefix="forge-restore-", dir=target.parent) as temporary:
        stage = Path(temporary)
        with tarfile.open(archive_path, "r:gz") as archive:
            entries = archive.getmembers()
            names = [safe_member(item.name) for item in entries]
            if len(set(names)) != len(names) or any(not item.isfile() for item in entries):
                raise ForgeError("Backup contains duplicate paths or non-regular files")
            if MANIFEST not in names:
                raise ForgeError("Backup has no manifest")
            manifest_entry = archive.getmember(MANIFEST)
            if manifest_entry.size > 10 * 1024 * 1024:
                raise ForgeError("Backup manifest exceeds size bound")
            manifest = json.load(archive.extractfile(manifest_entry))
            if manifest.get("marker") != STATE_MARKER or manifest.get("forgejoVersion") != LOCK["version"] or manifest.get("binarySha256") != LOCK["sha256"] or manifest.get("quiesced") is not True:
                raise ForgeError("Backup is not a compatible quiesced pilot snapshot")
            expected = {safe_member(item["path"]): item for item in manifest["files"]}
            if len(expected) != len(manifest["files"]) or set(names) != set(expected) | {MANIFEST}:
                raise ForgeError("Backup members do not match the manifest")
            for name, item in expected.items():
                entry = archive.getmember(name)
                if entry.size != item["size"] or not 0 <= item["mode"] <= 0o777:
                    raise ForgeError("Backup member metadata differs from the manifest")
                destination = stage / name
                destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                with archive.extractfile(entry) as src, destination.open("xb") as out:
                    while chunk := src.read(1024 * 1024):
                        out.write(chunk)
                if digest(destination) != item["sha256"]:
                    raise ForgeError("Backup member failed its checksum")
                destination.chmod(item["mode"])
        data = metadata(stage)
        data.update(binary=str(binary), httpPort=http_port, sshPort=ssh_port, restoredAt=datetime.now(timezone.utc).isoformat(), restoreReady=False)
        (stage / "instance.json").write_text(json.dumps(data, indent=2) + "\n")
        (stage / "app.ini").write_text(configuration(target, http_port, ssh_port))
        for rel in ["run", "work/custom", "work/data", "work/repositories", "credentials", "secrets"]:
            (stage / rel).mkdir(mode=0o700, parents=True, exist_ok=True)
        for name in ["secret_key", "internal_token", "oauth2_jwt_secret"]:
            if not (stage / "secrets" / name).is_file():
                raise ForgeError("Backup is missing a required encryption/authentication key")
        db = stage / "work/data/forgejo.db"
        if not db.is_file():
            raise ForgeError("Backup is missing the database")
        with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as connection:
            if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ForgeError("Restored database failed integrity_check")
        # Claim an unused destination atomically. It remains fail-closed until
        # hook regeneration succeeds; never replace a concurrently created dir.
        target.mkdir(mode=0o700)
        os.rename(stage / "instance.json", target / "instance.json")
        for item in stage.iterdir():
            os.rename(item, target / item.name)
    # Rewrites generated hooks to the new config/work paths without modifying Git refs.
    with operation_lock(target):
        result = subprocess.run(command(target, "admin", "regenerate", "hooks"), env=child_environment(target), cwd=target / "work", capture_output=True, timeout=30)
        if result.returncode:
            raise ForgeError("Files restored, but hook regeneration failed; start remains blocked")
        data["restoreReady"] = True
        completed = target / (".restored-" + secrets.token_hex(8))
        private_write(completed, json.dumps(data, indent=2) + "\n")
        os.replace(completed, target / "instance.json")
    return {"restored": True, "state": str(target), "filesVerified": len(expected), "databaseIntegrity": "ok", "hooksRegenerated": True, "serviceStarted": False}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="operation", required=True)
    init = sub.add_parser("init")
    init.add_argument("--state-dir", required=True, type=Path)
    init.add_argument("--binary", required=True, type=Path)
    init.add_argument("--http-port", type=int, default=3300)
    init.add_argument("--ssh-port", type=int, default=2222)
    for verb in ["start", "stop", "status"]:
        item = sub.add_parser(verb)
        item.add_argument("--state-dir", required=True, type=Path)
    owner = sub.add_parser("create-owner")
    owner.add_argument("--state-dir", required=True, type=Path)
    owner.add_argument("--username", required=True)
    owner.add_argument("--email", required=True)
    snap = sub.add_parser("backup")
    snap.add_argument("--state-dir", required=True, type=Path)
    snap.add_argument("--output", required=True, type=Path)
    recover = sub.add_parser("restore")
    recover.add_argument("--archive", required=True, type=Path)
    recover.add_argument("--state-dir", required=True, type=Path)
    recover.add_argument("--binary", required=True, type=Path)
    recover.add_argument("--http-port", type=int, default=3300)
    recover.add_argument("--ssh-port", type=int, default=2222)
    args = parser.parse_args()
    try:
        state = state_path(args.state_dir)
        if args.operation == "init":
            result = initialize(state, args.binary, args.http_port, args.ssh_port)
        elif args.operation == "start":
            result = start(state)
        elif args.operation == "stop":
            result = stop(state)
        elif args.operation == "status":
            pid = running_pid(state)
            result = {"running": pid is not None, "health": health(state) if pid else None}
        elif args.operation == "create-owner":
            result = admin_user(state, args.username, args.email, admin=True)
        elif args.operation == "backup":
            result = backup(state, args.output)
        else:
            result = restore(args.archive, state, args.binary, args.http_port, args.ssh_port)
        print(json.dumps(result, indent=2))
    except (ForgeError, OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
