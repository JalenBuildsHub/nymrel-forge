#!/usr/bin/env python3
"""Fetch a pinned official Forgejo binary and verify its release signature.

Only Linux amd64 is pinned by this initial bootstrap. No installer, root access,
service registration or public listener is created here.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import lzma
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import urllib.request

SOURCE_ROOT = Path(__file__).resolve().parents[1]


def sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def fetch(url: str, target: Path, limit: int) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": "NymrelForgeBootstrap/0.1"})
    with urllib.request.urlopen(request, timeout=45) as response, target.open("xb") as output:
        total = 0
        while chunk := response.read(1024 * 1024):
            total += len(chunk)
            if total > limit:
                raise ValueError("Official artifact exceeded the download bound")
            output.write(chunk)


def publish_exclusive(binary: Path, target: Path) -> None:
    """Publish through an owned temporary inode without replacing any target."""
    fd, temporary = tempfile.mkstemp(prefix=".forge-verified-", dir=target.parent)
    staged = Path(temporary)
    try:
        with os.fdopen(fd, "wb") as dst, binary.open("rb") as src:
            shutil.copyfileobj(src, dst)
            dst.flush()
            os.fsync(dst.fileno())
        staged.chmod(0o755)
        # Same-filesystem hard-link publication is atomic and refuses an existing
        # filename. Unlike replace(), it cannot overwrite another publisher.
        os.link(staged, target)
    finally:
        staged.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--destination", required=True, type=Path)
    args = parser.parse_args()
    destination = args.destination.expanduser().resolve()
    if destination.is_relative_to(SOURCE_ROOT):
        parser.error("Keep downloaded binaries outside the source repository")
    if platform.system() != "Linux" or platform.machine() not in {"x86_64", "amd64"}:
        parser.error("This lock file pins only Linux amd64; add a separately verified architecture pin")
    if not shutil.which("gpg"):
        parser.error("gpg is required; no unverified binary will be installed")
    lock = json.loads((SOURCE_ROOT / "upstream.lock.json").read_text())
    destination.mkdir(parents=True, exist_ok=True, mode=0o700)
    target = destination / lock["binaryName"]
    if target.exists():
        if sha256(target) != lock["sha256"]:
            parser.error("Existing binary differs from the locked checksum; refusing to replace it")
        print(json.dumps({"status": "already-pinned", "binary": str(target), "sha256": lock["sha256"]}))
        return
    # A short-lived, private keyring prevents use of the operator's trust store.
    with tempfile.TemporaryDirectory(prefix="forge-verify-") as temp:
        tmp = Path(temp)
        os.chmod(tmp, 0o700)
        archive, signature, key = tmp / "binary.xz", tmp / "binary.asc", tmp / "release-key.asc"
        fetch(lock["compressedUrl"], archive, 160 * 1024 * 1024)
        fetch(lock["signatureUrl"], signature, 64 * 1024)
        fetch(lock["releaseKeyUrl"], key, 1024 * 1024)
        binary = tmp / lock["binaryName"]
        total = 0
        with lzma.open(archive, "rb") as source, binary.open("xb") as output:
            while chunk := source.read(1024 * 1024):
                total += len(chunk)
                if total > 200 * 1024 * 1024:
                    raise ValueError("Decompressed binary exceeded the bound")
                output.write(chunk)
        if sha256(binary) != lock["sha256"]:
            raise ValueError("Binary does not match the reviewed checksum")
        keyring = tmp / "keyring"
        keyring.mkdir(mode=0o700)
        # The official WKD endpoint supplies a binary OpenPGP public keyring.
        # Read it directly: public verification needs no import, private keys or
        # gpg-agent. This also works where daemon startup is intentionally denied.
        gpg = ["gpg", "--homedir", str(keyring), "--batch", "--no-tty", "--no-autostart", "--no-default-keyring", "--keyring", str(key)]
        listing = subprocess.run(gpg + ["--with-colons", "--fingerprint"], check=True, capture_output=True, text=True)
        fingerprints = [line.split(":")[9] for line in listing.stdout.splitlines() if line.startswith("fpr:")]
        if not fingerprints or fingerprints[0] != lock["releaseKeyFingerprint"]:
            raise ValueError("Unexpected primary release signing key")
        result = subprocess.run(gpg + ["--status-fd", "1", "--verify", str(signature), str(binary)], capture_output=True, text=True)
        valid = [line for line in result.stdout.splitlines() if line.startswith("[GNUPG:] VALIDSIG ")]
        if result.returncode or len(valid) != 1 or lock["releaseKeyFingerprint"] not in valid[0].split():
            raise ValueError("Official release signature verification failed")
        publish_exclusive(binary, target)
        receipt = {"status": "signature-and-checksum-verified", "version": lock["version"], "sha256": lock["sha256"], "primaryFingerprint": lock["releaseKeyFingerprint"], "binary": str(target)}
        (destination / "verification.json").write_text(json.dumps(receipt, indent=2) + "\n")
        print(json.dumps(receipt))


if __name__ == "__main__":
    main()
