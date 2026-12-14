# Nymrel Forge

An independent developer platform for hosting code, collaborating on changes,
running verifiable builds, and improving shared solutions.

**Status: developer foundation.** The isolated acceptance run exercises real Git
hosting, private repository access, issues, pull requests, review, protected merge,
and recovery. Public managed hosting and production migration are not yet accepted.
See [the current evidence](docs/ACCEPTANCE.md) and [the execution plan](ROADMAP.md).

## What this project contains

- A reproducible Forgejo bootstrap with a pinned, signature-verified upstream binary.
- A real HTTP and SSH Git, API, review, and cold-restore acceptance harness.
- Read-only migration evidence for local Git refs, reachable objects, and LFS data.
- A full platform roadmap covering accounts, organizations, code collaboration, CI,
  releases, packages, security, integrations, migration, and agent teamwork.
- A community contribution path for improvements, independent retests and regressions.

Forgejo supplies the Git and collaboration engine. Nymrel supplies the independent
deployment, verification, migration, reliability and user-experience work around it.
The upstream engine is **GPLv3-or-later**; original files in this repository use
the [MIT license](LICENSE). See [third-party notices](THIRD_PARTY_NOTICES.md).

## Run the isolated acceptance

Use Linux, Python 3.12+, Git, OpenSSH and GnuPG. No Docker daemon is required for
the local acceptance harness. Runtime state, credentials and backups must be outside
this source checkout. The bootstrap documentation supplies the exact commands:

- [Bootstrap and operation](docs/BOOTSTRAP.md)
- [Architecture and boundaries](docs/ARCHITECTURE.md)
- [Migration verification](docs/MIGRATION.md)
- [Contribution guide](CONTRIBUTING.md)

Run the portable source tests:

```sh
python3 -m unittest discover -s tests -p 'test_*.py' -v
```

No test or script automatically migrates an existing hosted repository, removes a
required check, adds a runner, purchases hosting, or approves a production cutover.
The synthetic integration drill creates its own disposable accounts and repositories
on loopback and stops its instances afterward.

## Shared repair knowledge

[Fix Commons](https://fixes.nymrel.com/) is the existing public repair library.
Its documented fixes, reproduction cases and retest evidence will become a linked
part of the forge's issue and build workflows. That integration is tracked in the
roadmap; a live automatic failure-to-fix integration is not yet implemented.

## Project independence

Normal Git and Forgejo APIs work without GitHub at runtime. This public GitHub
repository is initially a distribution and contribution location for the original
bootstrap source. It is not a dependency of the running forge. A change of the
canonical source location requires the same documented migration and recovery checks
as other projects.

There is no production service-level promise, open customer registration, public
CI pool, or claim of full GitHub feature parity in this release.
