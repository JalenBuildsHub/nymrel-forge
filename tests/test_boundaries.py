from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import forge_admin as forge
import fetch_verified


class Boundaries(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="forge-boundary-")
        self.root = Path(self.temporary.name)
        self.binary = self.root / "binary"
        self.binary.write_bytes(b"not executable upstream data")

    def tearDown(self):
        self.temporary.cleanup()

    def initialized(self):
        state = self.root / "state"
        with patch.object(forge, "verify_binary", return_value=self.binary):
            forge.initialize(state, self.binary, 3300, 2222)
        return state

    def write_archive(self, entries):
        archive = self.root / "invalid.tar.gz"
        with tarfile.open(archive, "w:gz") as output:
            for name, contents, kind in entries:
                member = tarfile.TarInfo(name)
                member.type = kind
                member.size = len(contents)
                if kind == tarfile.SYMTYPE:
                    member.linkname = "../../escaped"
                output.addfile(member, io.BytesIO(contents) if kind == tarfile.REGTYPE else None)
        return archive

    def rejected_restore(self, archive):
        target = self.root / "target"
        with patch.object(forge, "verify_binary", return_value=self.binary):
            with self.assertRaises(forge.ForgeError):
                forge.restore(archive, target, self.binary, 3301, 2223)
        self.assertFalse(target.exists())
        self.assertFalse((self.root.parent / "escaped").exists())

    def test_runtime_state_cannot_enter_source_repository(self):
        with self.assertRaises(forge.ForgeError):
            forge.state_path(forge.SOURCE_ROOT / "state")

    def test_configuration_rejects_ini_injection_and_privileged_ports(self):
        for path in [self.root / "bad\n[security]", self.root / "bad;value"]:
            with self.assertRaises(forge.ForgeError):
                forge.state_path(path)
        for ports in [(80, 2222), (3300, 3300), (3300, 70000)]:
            with self.assertRaises(forge.ForgeError):
                forge.configuration(self.root, *ports)

    def test_secret_files_are_private_distinct_and_no_secret_is_in_config(self):
        state = self.initialized()
        values = []
        for path in (state / "secrets").iterdir():
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            values.append(path.read_text())
        self.assertEqual(len(values), len(set(values)))
        for value in values:
            self.assertNotIn(value, (state / "app.ini").read_text())
        self.assertEqual(state.stat().st_mode & 0o777, 0o700)

    def test_initialize_never_overwrites_existing_state(self):
        state = self.initialized()
        marker = (state / "instance.json").read_bytes()
        with patch.object(forge, "verify_binary", return_value=self.binary):
            with self.assertRaises(forge.ForgeError):
                forge.initialize(state, self.binary, 3300, 2222)
        self.assertEqual((state / "instance.json").read_bytes(), marker)

    def test_unverified_binary_is_not_executed(self):
        with patch.object(forge.subprocess, "Popen") as execute:
            with self.assertRaises(forge.ForgeError):
                forge.verify_binary(self.binary)
            execute.assert_not_called()

    def test_recycled_pid_is_not_signalled(self):
        state = self.initialized()
        (state / "run/process.json").write_text(json.dumps({"pid": 123456, "started": "old"}))
        with patch.object(forge, "process_record", return_value=("new", ["unrelated"])), patch.object(forge.os, "kill") as kill:
            result = forge.stop(state)
            self.assertTrue(result["alreadyStopped"])
            kill.assert_not_called()

    def test_same_pid_changed_command_is_not_signalled(self):
        state = self.initialized()
        (state / "run/process.json").write_text(json.dumps({"pid": 123456, "started": "same"}))
        with patch.object(forge, "process_record", return_value=("same", ["unrelated"])), patch.object(forge.os, "kill") as kill:
            with self.assertRaises(forge.ForgeError):
                forge.stop(state)
            kill.assert_not_called()

    def test_public_listener_change_blocks_start(self):
        state = self.initialized()
        config = state / "app.ini"
        config.write_text(config.read_text().replace("HTTP_ADDR = 127.0.0.1", "HTTP_ADDR = 0.0.0.0"))
        with patch.object(forge, "verify_binary", return_value=self.binary), patch.object(forge.subprocess, "Popen") as execute:
            with self.assertRaises(forge.ForgeError):
                forge.start(state)
            execute.assert_not_called()

    def test_inherited_configuration_cannot_enable_actions(self):
        state = self.initialized()
        with patch.dict(os.environ, {"FORGEJO__actions__ENABLED": "true", "GITEA__server__HTTP_ADDR": "0.0.0.0"}):
            env = forge.child_environment(state)
        self.assertNotIn("FORGEJO__actions__ENABLED", env)
        self.assertNotIn("GITEA__server__HTTP_ADDR", env)

    def test_live_backup_is_refused_without_writing_archive(self):
        state = self.initialized()
        output = self.root / "snapshot.tar.gz"
        with patch.object(forge, "running_pid", return_value=123):
            with self.assertRaises(forge.ForgeError):
                forge.backup(state, output)
        self.assertFalse(output.exists())

    def test_backup_refuses_link_to_external_secret(self):
        state = self.initialized()
        external = self.root / "external-secret"
        external.write_text("must not leave its location")
        (state / "work/leak").symlink_to(external)
        with self.assertRaises(forge.ForgeError):
            forge.backup(state, self.root / "snapshot.tar.gz")
        self.assertFalse((self.root / "snapshot.tar.gz").exists())

    def test_restore_rejects_traversal_before_extraction(self):
        self.rejected_restore(self.write_archive([("../escaped", b"escape", tarfile.REGTYPE)]))

    def test_restore_rejects_symlink_before_extraction(self):
        self.rejected_restore(self.write_archive([("link", b"", tarfile.SYMTYPE)]))

    def test_restore_rejects_duplicate_names(self):
        self.rejected_restore(self.write_archive([("same", b"a", tarfile.REGTYPE), ("same", b"b", tarfile.REGTYPE)]))

    def test_restore_rejects_modified_file_checksum(self):
        entry = {"path": "file", "size": 1, "mode": 0o600, "sha256": hashlib.sha256(b"a").hexdigest()}
        manifest = {"marker": forge.STATE_MARKER, "forgejoVersion": forge.LOCK["version"], "binarySha256": forge.LOCK["sha256"], "quiesced": True, "files": [entry]}
        self.rejected_restore(self.write_archive([(forge.MANIFEST, json.dumps(manifest).encode(), tarfile.REGTYPE), ("file", b"b", tarfile.REGTYPE)]))

    def test_restore_does_not_overwrite_existing_target(self):
        target = self.root / "target"
        target.mkdir()
        original = target / "keep"
        original.write_text("preserve")
        with patch.object(forge, "verify_binary", return_value=self.binary):
            with self.assertRaises(forge.ForgeError):
                forge.restore(self.root / "absent.tar.gz", target, self.binary, 3301, 2223)
        self.assertEqual(original.read_text(), "preserve")

    def test_failed_hook_regeneration_leaves_start_and_backup_blocked(self):
        state = self.initialized()
        with sqlite3.connect(state / "work/data/forgejo.db") as database:
            database.execute("CREATE TABLE fixture (id INTEGER PRIMARY KEY)")
        archive = self.root / "snapshot.tar.gz"
        forge.backup(state, archive)
        target = self.root / "restored"
        with patch.object(forge, "verify_binary", return_value=self.binary), patch.object(forge.subprocess, "run", return_value=Mock(returncode=1)):
            with self.assertRaises(forge.ForgeError):
                forge.restore(archive, target, self.binary, 3301, 2223)
        self.assertFalse(forge.metadata(target)["restoreReady"])
        with patch.object(forge.subprocess, "Popen") as execute:
            with self.assertRaises(forge.ForgeError):
                forge.start(target)
            with self.assertRaises(forge.ForgeError):
                forge.backup(target, self.root / "incomplete.tar.gz")
            execute.assert_not_called()
        with patch.object(forge.subprocess, "run") as execute:
            with self.assertRaises(forge.ForgeError):
                forge.admin_user(target, "new-owner", "new-owner@example.invalid", admin=True)
            execute.assert_not_called()

    def test_lifecycle_lock_prevents_start_during_backup_operation(self):
        state = self.initialized()
        with forge.operation_lock(state), patch.object(forge.subprocess, "Popen") as execute:
            for action in [lambda: forge.start(state), lambda: forge.backup(state, self.root / "race.tar.gz"), lambda: forge.stop(state)]:
                with self.assertRaisesRegex(forge.ForgeError, "Another lifecycle operation"):
                    action()
            execute.assert_not_called()
        self.assertFalse((self.root / "race.tar.gz").exists())

    def test_pid_recycle_after_pidfd_open_sends_no_signal(self):
        state = self.initialized()
        with patch.object(forge, "running_pid", side_effect=[1234, None]), patch.object(forge.os, "pidfd_open", return_value=77), patch.object(forge.signal, "pidfd_send_signal") as send, patch.object(forge.os, "close") as close:
            forge.stop(state)
            send.assert_not_called()
            close.assert_called_once_with(77)

    def test_atomic_binary_publication_preserves_another_target_and_stage(self):
        target = self.root / "forgejo"
        target.write_text("another publisher owns this")
        other_stage = self.root / "forgejo.verified-part"
        other_stage.write_text("another publisher is still writing")
        with self.assertRaises(FileExistsError):
            fetch_verified.publish_exclusive(self.binary, target)
        self.assertEqual(target.read_text(), "another publisher owns this")
        self.assertEqual(other_stage.read_text(), "another publisher is still writing")
        self.assertEqual(list(self.root.glob(".forge-verified-*")), [])

    def test_atomic_binary_publication_copies_exact_bytes(self):
        target = self.root / "forgejo"
        fetch_verified.publish_exclusive(self.binary, target)
        self.assertEqual(target.read_bytes(), self.binary.read_bytes())
        self.assertEqual(target.stat().st_mode & 0o777, 0o755)

    def test_acceptance_refuses_disabled_assertions(self):
        script = forge.SOURCE_ROOT / "scripts/acceptance.py"
        result = subprocess.run([sys.executable, "-O", str(script), "--help"], capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("refuses optimized Python", result.stderr)


if __name__ == "__main__":
    unittest.main()
