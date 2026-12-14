# Supported scope

This matrix describes this project's observed acceptance, not the entire upstream
Forgejo feature list. Consult [ACCEPTANCE.md](ACCEPTANCE.md) for the exact evidence.

| Surface | Current Nymrel foundation | Wider release gate |
| --- | --- | --- |
| Native Git | HTTP and SSH clone/push exercised against a real local service | Hosted HTTPS/SSH, resource limits and interruption recovery |
| Private repositories | Same-name repositories under two owners; cross-owner and anonymous denial tested | Organization/team/role-change and large-data cases |
| Issues and pull requests | Created and retained across restore | Full comment/reaction/attachment migration and UX acceptance |
| Code review and merge | Independent approval, protected merge, stale-head rejection exercised | Required CI status and merge-conflict behavior |
| Backup and recovery | Cold full-state backup; different-directory restore; Git/database checks and a new push | Off-host storage, hosted restore, measured recovery objectives |
| Migration evidence | Read-only local Git/standard LFS parity tool with negative controls | Hosted LFS authorization, all metadata, integrations and owner cutover |
| Managed public hosting | Not available in this release | Admitted persistent capacity, HTTPS, recovery, quotas and operational ownership |
| Independent CI | Direction and existing studio preparation identified | Isolated worker and authenticated exact-source check parity |
| Packages, Actions and federation | Disabled in initial configuration | Feature-specific access, resource and compatibility acceptance |
| Agent collaboration | Existing contracts selected for reuse | Implemented scoped adapter and real multi-worker acceptance |
| Fix Commons | Public repair library exists separately | Live failure-to-fix and independent retest integration |
| Mobile clients | Roadmap | Native implementation, compiled builds, device acceptance and release |

The engine can be operated without GitHub at runtime. This foundation does not
claim feature-for-feature GitHub parity or readiness to receive customer repositories.
