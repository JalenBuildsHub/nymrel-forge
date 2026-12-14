# Architecture decision: independent forge with separate verification

Decision date: December 14, 2026. Initial engine: **Forgejo LTS 15.0.13**.

## Components

| Component | Responsibility | Initial state |
| --- | --- | --- |
| Forgejo | Git transport/storage, accounts, issues, pull requests, reviews and permissions | Real isolated acceptance; hosted pilot pending |
| SQLite plus persistent forge data | Small pilot metadata and repository state | Cold backup/restore tested; not a high-availability design |
| Woodpecker | Independent CI scheduling and isolated execution | Existing preparation to adapt; no runner admitted |
| Nymrel migration verification | Git/ref/object/LFS evidence and cutover checklist | Original read-only tooling |
| Existing task-contract adapter | Human/agent scope, claims and checkpoints | Planned integration; no duplicate scheduler |
| Fix Commons | Shared repair guidance and retest evidence | Public library available; automatic integration pending |

The forge's API and normal Git transport must not depend on GitHub or an agent
service at runtime. GitHub initially distributes this bootstrap source. Public
source publication is distinct from a public managed hosting service.

## Why this foundation

Forgejo already provides the core collaboration surface, allowing our effort to go
into migration, operational reliability, a coherent experience, and agent teamwork.
The LTS release has a longer supported lifecycle than the current short-lived
release. Preserve upstream identity and license notices rather than claiming the
engine is newly authored Nymrel code.

Gitea is a viable alternative. GitLab provides a broader integrated product but has
a larger documented self-managed footprint. The initial constrained pilot favors
a small independently operable forge and separately qualified workers.

## Deployment boundaries

The local harness binds HTTP and SSH only to loopback, uses a non-root runtime user,
keeps generated credentials outside source, closes registration and disables
Actions, packages and federation. The hosted pilot needs an authenticated owner,
HTTPS, persistent storage, resource limits and demonstrated restore on that host.
Public customer registration is a later release gate.

Build jobs must not run beside the forge database with access to host directories,
the Docker socket, production secrets or persistent operator credentials. Reuse a
dedicated isolated execution environment and restrict worker admission. A provider's
available balance or an offline historical runner record proves neither readiness
nor safe execution.

One canonical writer owns a repository during migration. Forgejo push mirrors can
force-push and overwrite destinations; SSH mirrors do not copy LFS. Metadata,
permissions, secrets and live deployment bindings require separate reconciliation.

## Compatibility boundaries

Forgejo explicitly aims for familiarity with GitHub Actions rather than full
compatibility. Workflow fields and token semantics can differ. Copying YAML does
not establish permission equivalence, trigger parity or required-check behavior.
Woodpecker is the selected independent CI direction; its actual installation and
per-workflow acceptance remain necessary.

Packages follow owner visibility, not automatically the linked repository's
visibility. Federation is experimental upstream. Both remain disabled in the first
pilot. Add each surface only after its own access and operational tests.

## Sources

- [Forgejo release lifecycle](https://forgejo.org/releases/)
- [Forgejo feature documentation](https://forgejo.org/docs/v15.0/user/)
- [Forgejo Actions differences](https://forgejo.org/docs/v15.0/user/actions/github-actions/)
- [Forgejo Actions security](https://forgejo.org/docs/v15.0/admin/actions/security/)
- [Forgejo repository mirrors](https://forgejo.org/docs/v15.0/user/repo-mirror/)
- [Forgejo package visibility](https://forgejo.org/docs/v15.0/user/packages/)
- [Forgejo license and federation status](https://forgejo.org/faq/)
- [Woodpecker Forgejo integration](https://woodpecker-ci.org/docs/administration/configuration/forges/forgejo)
- [Gitea documentation](https://docs.gitea.com/)
- [GitLab self-managed requirements](https://docs.gitlab.com/install/requirements/)
