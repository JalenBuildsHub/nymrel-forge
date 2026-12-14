# Nymrel Forge: executable core bootstrap

This is the independently operable Git and collaboration substrate for Nymrel's broader GitHub-alternative platform. It uses an unmodified, verified Forgejo LTS binary and original Nymrel operator scripts. Git hosting, issues, pull requests, review rules and durable recovery execute locally without a GitHub account or GitHub API.

The supplied native pilot binds **only to 127.0.0.1**. It is not an internet-hosting deployment. Public hosting, production migration, external identity, an isolated CI fleet, package visibility and broader organization permissions require their own acceptance gates.

## Current scope

- Pinned Forgejo **15.0.13 LTS**, released December 10, 2026 and supported until July 15, 2027, according to the [upstream release schedule](https://forgejo.org/releases/15.x/).
- Official Linux amd64 binary verified against both a pinned SHA-256 and the detached signature from the [official release key](https://forgejo.org/download/).
- SQLite, native HTTP Git and built-in SSH, admin-created accounts, private repositories, issue tracking, pull requests, independent approvals and protected merges.
- State, credentials, signing/encryption secrets and backups outside the source repository.
- A cold backup and fresh-directory restore path that preserves database records and Git objects together, verifies file checksums and SQLite integrity, then regenerates repository hooks for their new paths.
- Process identity checks, Linux pidfd signalling, serialized lifecycle commands, and a persistent gate that prevents starting an incomplete restore.
- Real synthetic acceptance plus targeted boundary tests.

Actions, packages, federation, mail delivery, LFS serving, public registration and automatic external-account registration are disabled in this first bootstrap. This is an explicit pilot configuration, not a claim that those upstream features do not exist. The studio's existing Forgejo/Woodpecker exit work and agent coordination system should supply the later CI and agent work; this package creates no new scheduler.

## Prerequisites

A Linux amd64 machine, a dedicated non-root operator, Python 3.12 or later, Git, OpenSSH client tools, GnuPG and access to the official Forgejo release hosts. The native lifecycle helper uses Linux `/proc`, `flock` and pidfds. No Python packages are needed. Docker is optional and has a separate, explicitly untested deployment configuration.

Use persistent storage for any data that matters. The local acceptance drill is synthetic and reproducible; a scratch workspace is not a hosted service or a durable production disk.

## Verify the upstream binary

From the repository root:

```bash
FORGE_PRIVATE_DIR="$HOME/.local/share/nymrel-forge"
python scripts/fetch_verified.py --destination "$FORGE_PRIVATE_DIR/bin"
```

The fetcher downloads only the pinned official release. It uses a temporary keyring, verifies the official primary fingerprint and the detached binary signature, compares the reviewed checksum, then publishes the executable without overwriting another publisher's file. It does not install a system service or open a network port.

The initial pin is Linux amd64 only. Add and independently verify another architecture in a separate change; do not substitute an unverified binary.

## Run the actual acceptance drill

```bash
python -m unittest discover -s tests -v
python scripts/acceptance.py \
  --binary "$FORGE_PRIVATE_DIR/bin/forgejo-15.0.13-linux-amd64" \
  --work-dir "$FORGE_PRIVATE_DIR/acceptance-001"
```

Choose a new work directory for each drill. The script refuses to overwrite earlier evidence. It starts two local instances sequentially and stops both before returning, including on failure. It rejects optimized Python because optimized mode would disable its evidence assertions.

The drill creates only synthetic users and repositories. It verifies authenticated HTTP pushes/clones; SSH cloning and branch pushing against the generated host key; the same repository name in two owner namespaces; API and Git denial across those private namespaces; anonymous denial; an issue; a pull request; rejection before independent approval; rejection of a stale expected commit; the reviewed merge; and a cold restore into a different directory. The restored instance must retain refs, objects, issue/review/merge records and account isolation, and accept a fresh Git push through regenerated hooks.

The emitted `acceptance.json` is evidence of local execution. It does not demonstrate internet uptime, production throughput, every permissions combination or Actions compatibility.

## Create a local owner-controlled pilot

```bash
python scripts/forge_admin.py init \
  --binary "$FORGE_PRIVATE_DIR/bin/forgejo-15.0.13-linux-amd64" \
  --state-dir "$FORGE_PRIVATE_DIR/pilot"
python scripts/forge_admin.py start --state-dir "$FORGE_PRIVATE_DIR/pilot"
python scripts/forge_admin.py create-owner \
  --state-dir "$FORGE_PRIVATE_DIR/pilot" \
  --username pilot-owner --email owner@example.invalid
```

Use the intended owner's email for a real private pilot. The example uses a reserved invalid domain and sends no email. The command writes the generated password to a mode-0600 file in the private state directory and reports only its path. Read it locally and change it at first sign-in. Registration remains closed; the owner can create additional accounts through the administration interface.

The default web address is `http://127.0.0.1:3300/`; SSH uses port 2222. The server listens only on loopback. It does not provide HTTPS or public DNS. The helper rejects a changed configuration that expands its scope, including a public HTTP listener. Use a separately reviewed hosting deployment for internet access.

```bash
python scripts/forge_admin.py status --state-dir "$FORGE_PRIVATE_DIR/pilot"
python scripts/forge_admin.py stop --state-dir "$FORGE_PRIVATE_DIR/pilot"
```

Some managed execution workspaces terminate descendants after the command session exits. The acceptance script keeps its orchestration process alive until the drill finishes and is the supported verification path there. A normal Linux host or service manager is needed for an enduring service.

## Back up and restore

```bash
python scripts/forge_admin.py stop --state-dir "$FORGE_PRIVATE_DIR/pilot"
python scripts/forge_admin.py backup \
  --state-dir "$FORGE_PRIVATE_DIR/pilot" \
  --output "$FORGE_PRIVATE_DIR/backups/pilot-001.tar.gz"
python scripts/forge_admin.py restore \
  --archive "$FORGE_PRIVATE_DIR/backups/pilot-001.tar.gz" \
  --binary "$FORGE_PRIVATE_DIR/bin/forgejo-15.0.13-linux-amd64" \
  --state-dir "$FORGE_PRIVATE_DIR/restored-001"
python scripts/forge_admin.py start --state-dir "$FORGE_PRIVATE_DIR/restored-001"
```

The archive contains repository data, database records, configuration and secrets. Keep it private, encrypt it at rest when transferring it, and never commit it or publish it as community evidence. A Git clone alone is not a full forge backup. This package follows upstream's [backup guidance](https://forgejo.org/docs/latest/admin/setup/backup/) by stopping the service before capturing related data.

All lifecycle operations must go through this helper. The shared advisory lock prevents a normal `start` from racing a backup. It cannot prevent a separate process started manually outside the helper from writing to the same database; that operation is unsupported.

Restore requires an unused destination and the exact pinned binary. It rejects traversal paths, links, duplicate members, unexpected members and content that fails its manifest checksum. A manifest detects accidental corruption; it is not an authenticity signature. Restore only backups you trust. The helper validates SQLite and regenerates hooks before marking the instance ready. A failed hook regeneration leaves start and backup blocked; preserve the failed directory for investigation and restore the trusted archive into a new directory.

## Container deployment option

`deploy/compose.yaml` pins the official **standard** image's immutable multi-platform index digest. It mounts one persistent `/data` tree plus separately stored secrets, publishes HTTP/SSH only to loopback, and keeps registration, Actions, packages and federation disabled.

```bash
python scripts/prepare_container.py --state-dir "$FORGE_PRIVATE_DIR/container-pilot"
docker compose \
  --env-file "$FORGE_PRIVATE_DIR/container-pilot/compose.env" \
  --file deploy/compose.yaml config
docker compose \
  --env-file "$FORGE_PRIVATE_DIR/container-pilot/compose.env" \
  --file deploy/compose.yaml up -d
```

Run preparation as a dedicated non-root operator. Container creation is an operator action on an already authorized host; the package provisions no cloud service and buys no capacity. The native backup helper expects its own native instance metadata and does not manage Compose data. Container start/owner bootstrap, backup/restore and transport must be accepted separately before using it for real data.

**Validation limit:** the Compose YAML parsed successfully, and its official registry manifest was resolved and hashed. Docker/Podman were unavailable in the implementation workspace, so no container runtime success is claimed. The upstream binary acceptance is separate evidence and cannot substitute for a container deployment check.

## Provenance and licensing

`upstream.lock.json` records the exact binary, checksum, release-key fingerprint and upstream sources. The binary is not checked into this source repository. The Compose image's registry provenance is recorded in `deploy/image-provenance.json`.

Forgejo is a separate upstream project with its own [license and source](https://codeberg.org/forgejo/forgejo). This package does not relabel Forgejo as proprietary Nymrel code or claim ownership of its implementation. Preserve upstream attribution and applicable license/source obligations when distributing or modifying that software. Nymrel's original wrapper code is governed by the surrounding repository's license.

## Release gate for the wider platform

Before admitting production data, verify a persistent host and funding boundary; HTTPS and owner recovery; backup restoration from storage outside the serving host; organization/team permissions; repository size and storage limits; audit and retention policy; and an isolated, explicitly authorized CI path. Keep migration additive and reversible until repository refs and collaboration records pass their own parity checks.

Use the source and tested local core now. Claim the broader platform's capabilities only as each gate produces real evidence.
