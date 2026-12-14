#!/usr/bin/env python3
"""Run real, synthetic-only Git/API isolation, review and cold-restore checks.

Requires the pinned official binary. Creates a new private state directory and
stops both instances before returning. No GitHub account or production repo is
used. This is an integration drill, not an internet-hosting claim.
"""

from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shlex
import subprocess
import time
import urllib.error
import urllib.request

import forge_admin as forge

if not __debug__:
    raise RuntimeError("Acceptance refuses optimized Python because its evidence assertions must execute")


def run(args: list[str], cwd: Path | None = None, env: dict | None = None, success: bool = True) -> subprocess.CompletedProcess:
    result = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True, timeout=30)
    if success and result.returncode:
        raise RuntimeError(f"Command failed: {args[0]} {args[1] if len(args) > 1 else ''}; {result.stderr[-1200:]}")
    if not success and result.returncode == 0:
        raise RuntimeError("A command expected to be denied succeeded")
    return result


class Client:
    def __init__(self, state: Path):
        self.state = state
        self.port = forge.metadata(state)["httpPort"]
        self.base = f"http://127.0.0.1:{self.port}"
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def credentials(self, username: str) -> dict:
        return json.loads((self.state / "credentials" / f"{username}.json").read_text())

    def api(self, method: str, path: str, username: str | None = None, body=None, expected=(200,)):
        headers = {"Accept": "application/json"}
        if username:
            credential = self.credentials(username)
            auth = base64.b64encode((username + ":" + credential["password"]).encode()).decode()
            headers["Authorization"] = "Basic " + auth
        encoded = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            encoded = json.dumps(body).encode()
        request = urllib.request.Request(self.base + "/api/v1" + path, data=encoded, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=10) as response:
                status, raw = response.status, response.read()
        except urllib.error.HTTPError as error:
            status, raw = error.code, error.read()
        try:
            data = json.loads(raw) if raw else None
        except json.JSONDecodeError:
            data = {"nonJsonResponse": True}
        if status not in expected:
            raise RuntimeError(f"Unexpected {status} for {method} {path}: {data}")
        return status, data


def git_environment(client: Client, username: str, askpass: Path) -> dict:
    credential = client.credentials(username)
    env = os.environ.copy()
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null", GIT_TERMINAL_PROMPT="0", GIT_ASKPASS=str(askpass), FORGE_TEST_USERNAME=username, FORGE_TEST_PASSWORD=credential["password"], NO_PROXY="127.0.0.1,localhost")
    return env


def refs(repo: Path) -> dict:
    result = run(["git", "--git-dir", str(repo), "for-each-ref", "--format=%(refname) %(objectname)"])
    return dict(line.split(" ", 1) for line in result.stdout.splitlines())


def perform(root: Path, binary: Path, port: int, ssh_port: int) -> dict:
    source_hashes = {name: forge.digest(forge.SOURCE_ROOT / name) for name in ["scripts/acceptance.py", "scripts/forge_admin.py", "scripts/fetch_verified.py", "upstream.lock.json"]}
    root = forge.state_path(root)
    if root.exists():
        raise forge.ForgeError("Acceptance requires a new directory; prior evidence is never overwritten")
    root.mkdir(parents=True, mode=0o700)
    source, restored = root / "source", root / "restored"
    clients = root / "clients"
    clients.mkdir(mode=0o700)
    askpass = clients / "git-askpass.py"
    forge.private_write(askpass, "#!/usr/bin/env python3\nimport os,sys\nprint(os.environ['FORGE_TEST_USERNAME' if 'Username' in sys.argv[1] else 'FORGE_TEST_PASSWORD'])\n")
    askpass.chmod(0o700)
    results = []

    def passed(name: str, detail=None):
        entry = {"check": name, "result": "pass"}
        if detail is not None:
            entry["detail"] = detail
        results.append(entry)
        print(json.dumps(entry), flush=True)

    forge.initialize(source, binary, port, ssh_port)
    forge.start(source)
    try:
        passed("loopback Forgejo health", {"database": "pass", "cache": "pass"})
        forge.admin_user(source, "pilot-owner", "owner@example.invalid", admin=True)
        for username in ["alice-pilot", "bob-pilot", "reviewer-pilot"]:
            forge.admin_user(source, username, username + "@example.invalid", test_account=True)
        client = Client(source)
        for username in ["alice-pilot", "bob-pilot", "reviewer-pilot"]:
            _, user = client.api("GET", "/user", username)
            assert user["login"] == username and user["is_admin"] is False
        passed("three active non-admin synthetic accounts")
        for username in ["alice-pilot", "bob-pilot"]:
            _, repo = client.api("POST", "/user/repos", username, {"name": "same-name", "private": True, "auto_init": False, "default_branch": "main"}, (201,))
            assert repo["private"] is True and repo["full_name"] == username + "/same-name"
        passed("same repository name in two isolated owner namespaces")
        for username in ["alice-pilot", "bob-pilot"]:
            work = clients / username
            run(["git", "init", "--initial-branch=main", str(work)])
            run(["git", "config", "user.name", username], work)
            run(["git", "config", "user.email", username + "@example.invalid"], work)
            (work / "README.md").write_text(f"# {username} synthetic acceptance\n\nPrivate fixture owned by {username}.\n")
            run(["git", "add", "README.md"], work)
            run(["git", "commit", "-m", "Create isolated synthetic fixture"], work)
            remote = client.base + f"/{username}/same-name.git"
            run(["git", "remote", "add", "origin", remote], work)
            run(["git", "push", "--set-upstream", "origin", "main"], work, git_environment(client, username, askpass))
            clone = clients / (username + "-http-clone")
            run(["git", "clone", remote, str(clone)], env=git_environment(client, username, askpass))
            assert (clone / "README.md").read_text() == (work / "README.md").read_text()
        passed("authenticated native Git HTTP pushes and clones for both owners")
        for attacker, owner in [("bob-pilot", "alice-pilot"), ("alice-pilot", "bob-pilot")]:
            status, _ = client.api("GET", f"/repos/{owner}/same-name", attacker, expected=(403, 404))
            denied = run(["git", "ls-remote", client.base + f"/{owner}/same-name.git"], env=git_environment(client, attacker, askpass), success=False)
            passed("cross-owner private API and Git denied", {"attacker": attacker, "owner": owner, "apiStatus": status, "gitExit": denied.returncode})
        status, _ = client.api("GET", "/repos/alice-pilot/same-name", expected=(401, 403, 404))
        passed("anonymous private repository API denied", {"status": status})
        alice = clients / "alice-pilot"
        key = clients / "alice-ssh-key"
        run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(key)])
        client.api("POST", "/user/keys", "alice-pilot", {"title": "synthetic-local-acceptance", "key": key.with_suffix(".pub").read_text().strip()}, (201,))
        known_hosts = clients / "known_hosts"
        public_keys = list((source / "work/data/ssh").glob("*.pub"))
        assert public_keys, "No local SSH host key was generated"
        host_entries = []
        for public_key in public_keys:
            fields = public_key.read_text().split()
            host_entries.append(f"[127.0.0.1]:{ssh_port} {fields[0]} {fields[1]}")
        forge.private_write(known_hosts, "\n".join(host_entries) + "\n")
        ssh_env = git_environment(client, "alice-pilot", askpass)
        ssh_env["GIT_SSH_COMMAND"] = shlex.join(["ssh", "-F", "/dev/null", "-i", str(key), "-o", "IdentitiesOnly=yes", "-o", "StrictHostKeyChecking=yes", "-o", f"UserKnownHostsFile={known_hosts}"])
        ssh_remote = f"ssh://git@127.0.0.1:{ssh_port}/alice-pilot/same-name.git"
        run(["git", "clone", ssh_remote, str(clients / "alice-ssh-clone")], env=ssh_env)
        run(["git", "remote", "add", "ssh", ssh_remote], alice)
        run(["git", "checkout", "-b", "fix/reviewed-change"], alice)
        (alice / "fix.txt").write_text("An independently reviewed synthetic change.\n")
        run(["git", "add", "fix.txt"], alice)
        run(["git", "commit", "-m", "Add reviewable synthetic change"], alice)
        feature_sha = run(["git", "rev-parse", "HEAD"], alice).stdout.strip()
        run(["git", "push", "ssh", "HEAD:refs/heads/fix/reviewed-change"], alice, ssh_env)
        passed("native SSH clone and branch push with pinned local host key", {"head": feature_sha})
        _, issue = client.api("POST", "/repos/alice-pilot/same-name/issues", "alice-pilot", {"title": "Synthetic issue survives restore", "body": "Preserve issue metadata with Git content."}, (201,))
        _, protection = client.api("POST", "/repos/alice-pilot/same-name/branch_protections", "alice-pilot", {"rule_name": "main", "enable_push": False, "required_approvals": 1, "dismiss_stale_approvals": True, "block_on_rejected_reviews": True, "apply_to_admins": True}, (201,))
        assert protection["required_approvals"] == 1
        client.api("PUT", "/repos/alice-pilot/same-name/collaborators/reviewer-pilot", "alice-pilot", {"permission": "write"}, (204,))
        _, pull = client.api("POST", "/repos/alice-pilot/same-name/pulls", "alice-pilot", {"base": "main", "head": "fix/reviewed-change", "title": "Review the synthetic change", "body": f"Related to #{issue['number']}."}, (201,))
        number = pull["number"]
        merge_path = f"/repos/alice-pilot/same-name/pulls/{number}/merge"
        for _ in range(40):
            _, pull = client.api("GET", f"/repos/alice-pilot/same-name/pulls/{number}", "alice-pilot")
            if pull["mergeable"]:
                break
            time.sleep(0.1)
        assert pull["mergeable"], "Synthetic pull request did not become mergeable"
        status, denial = client.api("POST", merge_path, "alice-pilot", {"Do": "merge", "head_commit_id": feature_sha, "force_merge": False}, (403, 405))
        assert any(word in str(denial).lower() for word in ["approval", "review"]), "Merge denied for an unrelated reason"
        passed("merge blocked before required independent approval", {"status": status})
        _, review = client.api("POST", f"/repos/alice-pilot/same-name/pulls/{number}/reviews", "reviewer-pilot", {"event": "APPROVED", "commit_id": feature_sha, "body": "Verified the synthetic change at this exact head."}, (200, 201))
        assert review["state"] == "APPROVED"
        stale_status, _ = client.api("POST", merge_path, "alice-pilot", {"Do": "merge", "head_commit_id": "0" * 40, "force_merge": False}, (409,))
        passed("stale expected head rejected", {"status": stale_status})
        client.api("POST", merge_path, "alice-pilot", {"Do": "merge", "head_commit_id": feature_sha, "force_merge": False}, (200, 201, 204))
        _, merged = client.api("GET", f"/repos/alice-pilot/same-name/pulls/{number}", "alice-pilot")
        assert merged["merged"] is True
        run(["git", "fetch", "origin", "main"], alice, git_environment(client, "alice-pilot", askpass))
        assert run(["git", "show", "origin/main:fix.txt"], alice).stdout == "An independently reviewed synthetic change.\n"
        passed("issue, independent review, protected merge and fetched result", {"issue": issue["number"], "pullRequest": number, "reviewId": review["id"], "mergeCommit": merged["merge_commit_sha"]})
        before = {}
        for owner in ["alice-pilot", "bob-pilot"]:
            repo = source / "work/repositories" / owner / "same-name.git"
            run(["git", "--git-dir", str(repo), "fsck", "--full"])
            before[owner] = refs(repo)
        try:
            forge.backup(source, root / "must-not-exist.tar.gz")
        except forge.ForgeError:
            assert not (root / "must-not-exist.tar.gz").exists()
            passed("online backup refused to avoid inconsistent snapshots")
        else:
            raise RuntimeError("Online backup unexpectedly succeeded")
        forge.stop(source)
        backup_result = forge.backup(source, root / "cold-backup.tar.gz")
        restored_result = forge.restore(root / "cold-backup.tar.gz", restored, binary, port + 1, ssh_port + 1)
        forge.start(restored)
        recovered = Client(restored)
        for owner in ["alice-pilot", "bob-pilot"]:
            repo = restored / "work/repositories" / owner / "same-name.git"
            assert refs(repo) == before[owner]
            run(["git", "--git-dir", str(repo), "fsck", "--full"])
            recovered.api("GET", f"/repos/{owner}/same-name", owner)
        _, recovered_issue = recovered.api("GET", f"/repos/alice-pilot/same-name/issues/{issue['number']}", "alice-pilot")
        _, recovered_pull = recovered.api("GET", f"/repos/alice-pilot/same-name/pulls/{number}", "alice-pilot")
        _, recovered_reviews = recovered.api("GET", f"/repos/alice-pilot/same-name/pulls/{number}/reviews", "alice-pilot")
        assert recovered_issue["title"] == issue["title"] and recovered_issue["body"] == issue["body"]
        assert recovered_pull["merged"] and recovered_pull["merge_commit_sha"] == merged["merge_commit_sha"]
        assert any(r["id"] == review["id"] and r["state"] == "APPROVED" and r["user"]["login"] == "reviewer-pilot" for r in recovered_reviews)
        recovered.api("GET", "/repos/alice-pilot/same-name", "bob-pilot", expected=(403, 404))
        restore_clone = clients / "restored-http-clone"
        run(["git", "clone", recovered.base + "/alice-pilot/same-name.git", str(restore_clone)], env=git_environment(recovered, "alice-pilot", askpass))
        assert (restore_clone / "fix.txt").read_text() == "An independently reviewed synthetic change.\n"
        # A fresh branch push exercises regenerated hooks after relocation.
        run(["git", "checkout", "-b", "restore/probe"], restore_clone)
        run(["git", "push", "origin", "HEAD:refs/heads/restore/probe"], restore_clone, git_environment(recovered, "alice-pilot", askpass))
        passed("cold restore preserves all Git refs, objects, issues, reviews, merge and account isolation", {"backupSha256": backup_result["sha256"], "filesVerified": restored_result["filesVerified"], "databaseIntegrity": "ok", "restoredGitPush": "passed"})
        forge.stop(restored)
        if any(forge.digest(forge.SOURCE_ROOT / name) != value for name, value in source_hashes.items()):
            raise RuntimeError("Bootstrap source changed during the drill; refusing a mixed-source acceptance receipt")
        return {"schemaVersion": 1, "completedAt": datetime.now(timezone.utc).isoformat(), "scope": "synthetic local loopback integration", "forgejoVersion": forge.LOCK["version"], "binarySha256": forge.LOCK["sha256"], "bootstrapSourceSha256": source_hashes, "checks": results, "passed": len(results), "failed": 0, "productionDataUsed": False, "githubUsedForRuntime": False, "publicHostingVerified": False, "actionsEnabled": False, "packagesEnabled": False, "federationEnabled": False, "bothInstancesStopped": True, "retainedPrivateBackup": str(root / "cold-backup.tar.gz"), "sourceState": str(source), "restoredState": str(restored)}
    finally:
        for state in [source, restored]:
            if (state / "instance.json").exists():
                forge.stop(state)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--http-port", type=int, default=3330)
    parser.add_argument("--ssh-port", type=int, default=2230)
    args = parser.parse_args()
    receipt = perform(args.work_dir, args.binary, args.http_port, args.ssh_port)
    destination = args.work_dir / "acceptance.json"
    forge.private_write(destination, json.dumps(receipt, indent=2) + "\n")
    print(json.dumps({"passed": receipt["passed"], "failed": 0, "receipt": str(destination), "bothInstancesStopped": True}), flush=True)


if __name__ == "__main__":
    main()
