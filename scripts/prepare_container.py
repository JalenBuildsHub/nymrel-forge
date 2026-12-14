#!/usr/bin/env python3
"""Prepare private Compose state; does not launch a container or publish ports."""

import argparse
import json
import os
from pathlib import Path
import re
import secrets

import forge_admin as forge


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", required=True, type=Path)
    args = parser.parse_args()
    if os.getuid() == 0:
        parser.error("Prepare container state as a dedicated non-root operator")
    state = forge.state_path(args.state_dir)
    if state.exists():
        parser.error("Use a new path; existing container data and keys are never replaced")
    if not re.fullmatch(r"/[A-Za-z0-9_/.-]+", str(state)):
        parser.error("Use an absolute path with only letters, digits, slashes, hyphens, dots or underscores")
    state.mkdir(parents=True, mode=0o700)
    (state / "data").mkdir(mode=0o700)
    (state / "secrets").mkdir(mode=0o700)
    for name in ["secret_key", "internal_token"]:
        forge.private_write(state / "secrets" / name, secrets.token_hex(32))
    forge.private_write(state / "secrets/oauth2_jwt_secret", secrets.token_urlsafe(32))
    forge.private_write(state / "compose.env", f"FORGE_STATE_DIR={state}\nFORGE_UID={os.getuid()}\nFORGE_GID={os.getgid()}\nFORGE_HTTP_PORT=3300\nFORGE_SSH_PORT=2222\nFORGE_DOMAIN=127.0.0.1\nFORGE_ROOT_URL=http://127.0.0.1:3300/\nFORGE_COOKIE_SECURE=false\n")
    print(json.dumps({"prepared": True, "envFile": str(state / "compose.env"), "containerStarted": False, "publicHosting": False}))


if __name__ == "__main__":
    main()
