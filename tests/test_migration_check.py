import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

MODULE = Path(__file__).resolve().parents[1] / "tools" / "migration_check.py"
spec = importlib.util.spec_from_file_location("migration_check", MODULE)
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)


def git(path, *args):
    result = subprocess.run(["git", "-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false", "-C", str(path), *args], capture_output=True, check=True)
    return result.stdout.decode().strip()


class MigrationChecks(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.source = self.root / "source"
        self.source.mkdir()
        git(self.source, "init", "-b", "main")
        git(self.source, "config", "user.name", "Synthetic Developer")
        git(self.source, "config", "user.email", "synthetic@example.invalid")
        (self.source / "README.md").write_text("synthetic repository\n")
        git(self.source, "add", "README.md")
        git(self.source, "commit", "-m", "initial")
        self.target = self.root / "target.git"

    def tearDown(self):
        self.temp.cleanup()

    def mirror(self):
        git(self.root, "clone", "--mirror", "--no-hardlinks", str(self.source), str(self.target))

    def snapshots(self):
        return migration.snapshot(self.source, "source"), migration.snapshot(self.target, "target")

    def result(self):
        return migration.compare(*self.snapshots())

    def add_pointer(self, data=b"synthetic large data", malformed=False, legacy=False):
        oid = hashlib.sha256(data).hexdigest()
        version = "https://hawser.github.com/spec/v1" if legacy else "https://git-lfs.github.com/spec/v1"
        pointer = f"version {version}\noid sha256:{oid}\nsize {len(data)}\n"
        if malformed:
            pointer = pointer.replace("oid sha256:", "oid sha512:")
        (self.source / "asset.bin").write_text(pointer)
        git(self.source, "add", "asset.bin")
        git(self.source, "commit", "-m", "add pointer")
        storage = self.source / ".git" / "lfs" / "objects" / oid[:2] / oid[2:4]
        storage.mkdir(parents=True)
        (storage / oid).write_bytes(data)
        return oid

    def test_identical_native_mirror_and_annotated_tag(self):
        git(self.source, "tag", "-a", "v0.1.0", "-m", "test release")
        git(self.source, "branch", "feature")
        self.mirror()
        result = self.result()
        self.assertEqual(result["result"], "equivalent_git_data")
        self.assertFalse(result["migrationApproved"])
        self.assertIn("reviews", result["excludedData"])

    def test_missing_branch_is_detected(self):
        git(self.source, "branch", "feature")
        self.mirror()
        git(self.target, "update-ref", "-d", "refs/heads/feature")
        self.assertEqual(self.result()["missingRefs"], ["refs/heads/feature"])

    def test_extra_branch_is_detected(self):
        self.mirror()
        git(self.target, "branch", "unexpected", "main")
        self.assertEqual(self.result()["extraRefs"], ["refs/heads/unexpected"])

    def test_changed_history_is_detected(self):
        self.mirror()
        (self.source / "README.md").write_text("later change\n")
        git(self.source, "commit", "-am", "advance")
        result = self.result()
        self.assertEqual(result["changedRefs"], ["refs/heads/main"])
        self.assertFalse(result["reachableObjectsMatch"])

    def test_default_branch_difference_is_detected(self):
        git(self.source, "branch", "feature")
        self.mirror()
        git(self.target, "symbolic-ref", "HEAD", "refs/heads/feature")
        self.assertFalse(self.result()["defaultBranchMatches"])

    def test_changed_annotated_tag_is_detected(self):
        git(self.source, "tag", "-a", "v1", "-m", "first")
        self.mirror()
        git(self.source, "tag", "-f", "-a", "v1", "-m", "replaced")
        self.assertEqual(self.result()["changedRefs"], ["refs/tags/v1"])

    def test_corrupt_git_object_is_refused(self):
        self.mirror()
        oid = git(self.target, "rev-parse", "HEAD")
        (self.target / "objects" / oid[:2] / oid[2:]).write_bytes(b"corruption")
        with self.assertRaises(migration.EvidenceError):
            migration.snapshot(self.target, "broken")

    def test_shallow_history_is_refused(self):
        git(self.root, "clone", "--bare", "--depth=1", self.source.as_uri(), str(self.target))
        with self.assertRaisesRegex(migration.EvidenceError, "Shallow"):
            migration.snapshot(self.target, "shallow")

    def test_alternates_are_refused(self):
        git(self.root, "clone", "--bare", "--shared", str(self.source), str(self.target))
        with self.assertRaisesRegex(migration.EvidenceError, "alternates"):
            migration.snapshot(self.target, "shared")

    def test_partial_clone_extension_is_refused_with_canonical_config_case(self):
        git(self.source, "config", "extensions.partialClone", "origin")
        with self.assertRaisesRegex(migration.EvidenceError, "Partial clones"):
            migration.snapshot(self.source, "partial")

    def test_remote_credentials_and_paths_are_not_reported(self):
        self.mirror()
        git(self.target, "remote", "set-url", "origin", "https://private-user:private-secret@example.invalid/private.git")
        data = json.dumps(migration.snapshot(self.target, "target"))
        for forbidden in ("private-user", "private-secret", "example.invalid", str(self.root)):
            self.assertNotIn(forbidden, data)

    def test_git_copy_does_not_imply_lfs_copy(self):
        oid = self.add_pointer()
        self.mirror()
        source, target = self.snapshots()
        self.assertIn(oid, source["lfs"]["verifiedLocalObjects"])
        self.assertIn(oid, target["lfs"]["missingLocalObjects"])
        self.assertFalse(migration.compare(source, target)["lfsCompleteAndMatches"])

    def test_verified_lfs_copy_passes_data_parity(self):
        self.add_pointer()
        self.mirror()
        shutil.copytree(self.source / ".git" / "lfs", self.target / "lfs")
        self.assertEqual(self.result()["result"], "equivalent_git_data")

    def test_corrupt_lfs_object_is_detected(self):
        oid = self.add_pointer()
        self.mirror()
        shutil.copytree(self.source / ".git" / "lfs", self.target / "lfs")
        (self.target / "lfs" / "objects" / oid[:2] / oid[2:4] / oid).write_bytes(b"bad bytes")
        target = migration.snapshot(self.target, "target")
        self.assertEqual(target["lfs"]["corruptLocalObjects"], [oid])
        self.assertFalse(target["lfs"]["complete"])

    def test_invalid_pointer_candidate_is_not_silently_ignored(self):
        self.add_pointer(malformed=True)
        self.mirror()
        target = migration.snapshot(self.target, "target")
        self.assertEqual(target["lfs"]["invalidPointerCandidates"], 1)
        self.assertFalse(target["lfs"]["complete"])

    def test_legacy_lfs_pointer_is_included(self):
        oid = self.add_pointer(legacy=True)
        self.mirror()
        target = migration.snapshot(self.target, "target")
        self.assertEqual(target["lfs"]["missingLocalObjects"], [oid])

    def test_ref_checksum_tampering_is_rejected(self):
        self.mirror()
        source, target = self.snapshots()
        target["refs"]["refs/heads/main"] = "a" * 40
        with self.assertRaisesRegex(migration.EvidenceError, "checksum"):
            migration.compare(source, target)

    def test_incomplete_or_wrong_schema_is_rejected(self):
        self.mirror()
        source, target = self.snapshots()
        for modification in ({"schemaVersion": migration.SCHEMA + 1}, {"integrity": {}}, {"lfs": {}}, {"refs": []}):
            with self.subTest(modification=modification), self.assertRaises(migration.EvidenceError):
                migration.compare(source, {**target, **modification})

    def test_cli_refuses_to_overwrite_and_hides_raw_errors(self):
        output = self.root / "evidence.json"
        output.write_text("original evidence")
        result = subprocess.run([sys.executable, str(MODULE), "snapshot", str(self.source), "--label", "sample", "--output", str(output)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 3)
        self.assertEqual(output.read_text(), "original evidence")
        self.assertNotIn(str(self.root), result.stderr)

    def test_cli_unknown_repository_reports_unverified(self):
        result = subprocess.run([sys.executable, str(MODULE), "snapshot", str(self.root / "missing"), "--label", "sample", "--output", str(self.root / "out.json")], capture_output=True, text=True)
        self.assertEqual(result.returncode, 3)
        self.assertEqual(json.loads(result.stderr)["result"], "unverified")

    def test_empty_repositories_are_explicitly_empty(self):
        empty = self.root / "empty.git"
        git(self.root, "init", "--bare", "-b", "main", str(empty))
        result = migration.snapshot(empty, "empty")
        self.assertEqual(result["reachableObjectCount"], 0)
        self.assertEqual(result["refs"], {})
        self.assertIsNone(result["head"]["object"])

    def test_lfs_evidence_is_covered_by_checksum(self):
        self.add_pointer()
        self.mirror()
        source, target = self.snapshots()
        self.assertFalse(target["lfs"]["complete"])
        original_checksum = target["inventorySha256"]
        target["lfs"]["complete"] = True
        self.assertEqual(target["inventorySha256"], original_checksum)
        with self.assertRaisesRegex(migration.EvidenceError, "checksum"):
            migration.compare(source, target)
        target["inventorySha256"] = migration.evidence_digest(target)
        with self.assertRaisesRegex(migration.EvidenceError, "completeness"):
            migration.compare(source, target)

    def test_external_lfs_store_symlink_is_refused(self):
        self.add_pointer()
        store = self.source / ".git" / "lfs" / "objects"
        outside = self.root / "external-lfs"
        store.rename(outside)
        store.symlink_to(outside, target_is_directory=True)
        with self.assertRaisesRegex(migration.EvidenceError, "link"):
            migration.snapshot(self.source, "linked")

    def test_lfs_object_symlink_is_refused(self):
        oid = self.add_pointer()
        obj = self.source / ".git" / "lfs" / "objects" / oid[:2] / oid[2:4] / oid
        outside = self.root / "external-object"
        obj.rename(outside)
        obj.symlink_to(outside)
        with self.assertRaisesRegex(migration.EvidenceError, "link"):
            migration.snapshot(self.source, "linked")

    def test_lfs_fifo_is_refused_without_blocking(self):
        oid = self.add_pointer()
        obj = self.source / ".git" / "lfs" / "objects" / oid[:2] / oid[2:4] / oid
        obj.unlink()
        os.mkfifo(obj)
        started = time.monotonic()
        with self.assertRaisesRegex(migration.EvidenceError, "special file"):
            migration.snapshot(self.source, "fifo")
        self.assertLess(time.monotonic() - started, 3)

    def test_ref_move_between_ref_and_head_reads_is_refused(self):
        original = migration.git
        moved = False

        def inject(repo, *args, **kwargs):
            nonlocal moved
            if args[:2] == ("symbolic-ref", "-q") and not moved:
                moved = True
                (self.source / "later.txt").write_text("concurrent synthetic commit\n")
                git(self.source, "add", "later.txt")
                git(self.source, "commit", "-m", "concurrent update")
            return original(repo, *args, **kwargs)

        with mock.patch.object(migration, "git", side_effect=inject):
            with self.assertRaisesRegex(migration.EvidenceError, "refs changed"):
                migration.snapshot(self.source, "moving")
        self.assertTrue(moved)

    def test_ref_move_after_inventory_is_refused(self):
        original = migration.pointers

        def inject(*args, **kwargs):
            result = original(*args, **kwargs)
            git(self.source, "branch", "concurrent-branch")
            return result

        with mock.patch.object(migration, "pointers", side_effect=inject):
            with self.assertRaisesRegex(migration.EvidenceError, "refs changed"):
                migration.snapshot(self.source, "moving")

    def test_malformed_manifests_fail_even_with_recomputed_checksum(self):
        good = migration.snapshot(self.source, "good")
        variants = [
            {"objectFormat": "not-git"},
            {"objectFormat": "sha256"},
            {"reachableObjectCount": -1},
            {"reachableObjectCount": True},
            {"reachableObjectCount": 0},
            {"reachableObjectIdsSha256": "not-a-digest"},
            {"head": {"symbolic": 42, "object": "bad"}},
            {"head": {"symbolic": "refs/heads/main", "object": "a" * 40}},
            {"refs": {"refs/heads/../bad": "a" * 40}},
            {"excludedRefs": ["https://private-token@example.invalid"]},
            {"integrity": {"gitFsck": "passed", "completeHistory": 1}},
            {"migrationApproved": True},
            {"observedAt": "2026-12-14T12:00:00"},
        ]
        for change in variants:
            candidate = copy.deepcopy(good)
            candidate.update(change)
            candidate["inventorySha256"] = migration.evidence_digest(candidate)
            with self.subTest(change=change), self.assertRaises(migration.EvidenceError):
                migration.compare(good, candidate)

    def test_malformed_lfs_fields_fail_with_recomputed_checksum(self):
        oid = self.add_pointer()
        good = migration.snapshot(self.source, "good")
        variants = [
            {"objects": [42]},
            {"objects": [{"oid": "bad", "size": 1}]},
            {"objects": [{"oid": oid, "size": -1}]},
            {"objects": [{"oid": oid, "size": True}]},
            {"verifiedLocalObjects": []},
            {"missingLocalObjects": [oid]},
            {"verifiedLocalObjects": [oid, oid]},
            {"complete": 1},
            {"invalidPointerCandidates": 1},
            {"smallBlobsInspected": -1},
        ]
        for change in variants:
            candidate = copy.deepcopy(good)
            candidate["lfs"].update(change)
            candidate["inventorySha256"] = migration.evidence_digest(candidate)
            with self.subTest(change=change), self.assertRaises(migration.EvidenceError):
                migration.compare(good, candidate)

    def test_unicode_pointer_separator_is_not_a_field_boundary(self):
        self.add_pointer()
        pointer = self.source / "asset.bin"
        pointer.write_text(pointer.read_text().replace("\nsize ", "\u2028size "))
        git(self.source, "commit", "-am", "noncanonical pointer")
        result = migration.snapshot(self.source, "unicode")
        self.assertEqual(result["lfs"]["invalidPointerCandidates"], 1)
        self.assertFalse(result["lfs"]["complete"])

    def test_lfs_byte_budget_fails_explicitly(self):
        self.add_pointer(data=b"a" * 32)
        with mock.patch.object(migration, "MAX_LFS_OBJECT_BYTES", 16):
            with self.assertRaisesRegex(migration.EvidenceError, "byte limit"):
                migration.snapshot(self.source, "oversize")
        with mock.patch.object(migration, "MAX_LFS_TOTAL_BYTES", 16):
            with self.assertRaisesRegex(migration.EvidenceError, "byte limit"):
                migration.snapshot(self.source, "over-budget")

    def test_lfs_deadline_fails_explicitly(self):
        self.add_pointer()
        with mock.patch.object(migration, "LFS_HASH_SECONDS", 0):
            with self.assertRaisesRegex(migration.EvidenceError, "time limit"):
                migration.snapshot(self.source, "expired")

    def test_object_inventory_limit_fails_explicitly(self):
        with mock.patch.object(migration, "MAX_OBJECTS", 2):
            with self.assertRaisesRegex(migration.EvidenceError, "object inventory"):
                migration.snapshot(self.source, "too-many")

    def test_local_fsck_overrides_are_not_trusted(self):
        git(self.source, "config", "fsck.missingEmail", "ignore")
        with self.assertRaisesRegex(migration.EvidenceError, "fsck overrides"):
            migration.snapshot(self.source, "override")

    def test_detached_head_is_supported(self):
        git(self.source, "checkout", "--detach", "HEAD")
        result = migration.snapshot(self.source, "detached")
        self.assertIsNone(result["head"]["symbolic"])
        self.assertEqual(result["head"]["object"], git(self.source, "rev-parse", "HEAD"))

    def test_manifest_reader_rejects_duplicate_keys_and_nonstandard_values(self):
        path = self.root / "bad.json"
        for text in ('{"schemaVersion":2,"schemaVersion":1}', '{"value":NaN}'):
            path.write_text(text)
            with self.subTest(text=text), self.assertRaises(migration.EvidenceError):
                migration.read_manifest(path)

    def test_manifest_reader_enforces_size_limit(self):
        path = self.root / "large.json"
        path.write_text(" " * 65)
        with mock.patch.object(migration, "MAX_MANIFEST_BYTES", 64):
            with self.assertRaisesRegex(migration.EvidenceError, "byte limit"):
                migration.read_manifest(path)

    def test_manifest_fifo_is_refused_without_blocking(self):
        path = self.root / "manifest.fifo"
        os.mkfifo(path)
        started = time.monotonic()
        with self.assertRaisesRegex(migration.EvidenceError, "regular local file"):
            migration.read_manifest(path)
        self.assertLess(time.monotonic() - started, 1)

    def test_manifest_symlink_is_refused(self):
        source, link = self.root / "source.json", self.root / "link.json"
        source.write_text("{}")
        link.symlink_to(source)
        with self.assertRaises(OSError):
            migration.read_manifest(link)

    def test_malformed_cli_input_never_leaks_raw_content_or_paths(self):
        path = self.root / "private-manifest.json"
        path.write_text('{"private-token":' + '[' * 2000)
        result = subprocess.run([sys.executable, str(MODULE), "compare", str(path), str(path)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 3)
        self.assertEqual(json.loads(result.stderr)["result"], "unverified")
        for forbidden in ("private-token", str(self.root), "Traceback"):
            self.assertNotIn(forbidden, result.stdout + result.stderr)


class BoundedInspectionChecks(unittest.TestCase):
    def test_successful_child_is_never_signaled_after_reaping(self):
        kill = os.killpg
        with mock.patch.object(migration.os, "killpg", wraps=kill) as terminate:
            result = migration._run_bounded([sys.executable, "-I", "-c", "print('done')"], deadline=time.monotonic() + 5)
        self.assertEqual(result, (0, b"done\n"))
        terminate.assert_not_called()

    def test_stdout_and_stderr_are_bounded_while_process_runs(self):
        for descriptor in (1, 2):
            code = f"import os,time; os.write({descriptor}, b'private-secret-' * 10000); time.sleep(30)"
            kill = os.killpg
            with self.subTest(descriptor=descriptor), mock.patch.object(migration, "MAX_OUTPUT", 1024), mock.patch.object(migration.os, "killpg", wraps=kill) as terminate:
                started = time.monotonic()
                with self.assertRaisesRegex(migration.EvidenceError, "output byte limit") as caught:
                    migration._run_bounded([sys.executable, "-I", "-c", code], deadline=time.monotonic() + 5)
                self.assertLess(time.monotonic() - started, 3)
                self.assertNotIn("private-secret", str(caught.exception))
                terminate.assert_called_once()
                self.assertEqual(terminate.call_args.args[1], migration.signal.SIGKILL)

    def test_subprocess_deadline_terminates_waiting_child(self):
        started = time.monotonic()
        kill = os.killpg
        with mock.patch.object(migration.os, "killpg", wraps=kill) as terminate:
            with self.assertRaisesRegex(migration.EvidenceError, "time limit"):
                migration._run_bounded([sys.executable, "-I", "-c", "import time;time.sleep(30)"], deadline=time.monotonic() + 0.15)
        self.assertLess(time.monotonic() - started, 3)
        terminate.assert_called_once()
        self.assertEqual(terminate.call_args.args[1], migration.signal.SIGKILL)

    def test_timeout_cleans_descendant_holding_parent_output_pipe(self):
        code = "import subprocess,sys; subprocess.Popen([sys.executable,'-I','-c','import time;time.sleep(30)'])"
        kill = os.killpg
        started = time.monotonic()
        with mock.patch.object(migration.os, "killpg", wraps=kill) as terminate:
            with self.assertRaisesRegex(migration.EvidenceError, "time limit"):
                migration._run_bounded([sys.executable, "-I", "-c", code], deadline=time.monotonic() + 0.2)
        self.assertLess(time.monotonic() - started, 3)
        terminate.assert_called_once()

    def test_large_input_and_both_output_streams_do_not_deadlock(self):
        code = "import os,sys;os.write(2,b'e'*200000);os.write(1,b'o'*200000);data=sys.stdin.buffer.read();print(len(data))"
        status, output = migration._run_bounded([sys.executable, "-I", "-c", code], stdin=b"i" * 400000, deadline=time.monotonic() + 5)
        self.assertEqual(status, 0)
        self.assertEqual(output, b"o" * 200000 + b"400000\n")


if __name__ == "__main__":
    unittest.main()
