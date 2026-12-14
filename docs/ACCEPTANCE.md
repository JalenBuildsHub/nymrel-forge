# Accepted foundation and remaining gates

The December 14, 2026 developer foundation passed **13 real integration checks**
and **67 portable source tests**. This accepts the isolated native bootstrap and
read-only migration tooling at their documented scope. It does not establish a
publicly available managed forge or complete GitHub feature parity.

## Real native integration

The final drill completed at **2026-12-14 23:09:02 UTC** using the official,
signature-verified Forgejo **15.0.13** Linux amd64 binary. All accounts, repositories
and issue content were synthetic. Both local instances were stopped after the drill.

| Observed behavior | Result |
| --- | --- |
| Database and cache health | Passed |
| Three non-admin accounts and same-name repositories under two owners | Passed |
| Authenticated Git HTTP push and clone for both owners | Passed |
| Private API and Git access denied in each cross-owner direction | Passed |
| Anonymous private repository access denied | Passed |
| Git SSH clone and branch push with a pinned local host key | Passed |
| Protected merge denied before independent approval | HTTP 405, as expected |
| Merge rejected for an incorrect expected head | HTTP 409, as expected |
| Issue, pull request, independent review, protected merge and fetched result | Passed |
| Online backup refused | Passed |
| Cold restore into a fresh directory | 107 files verified; SQLite integrity passed |
| Restored Git refs/objects, collaboration records and account isolation | Passed |
| New push through regenerated repository hooks after restore | Passed |

The table groups related observations; the machine-readable receipt records the
13 original checks. Read [the sanitized integration receipt](../evidence/bootstrap-acceptance-2026-12-14.json)
for the exact binary and tested script hashes, result details and limitations.
Private backup contents, credentials and executable binaries are not published.

## Portable regression tests

The integrated repository passed this command on Linux with Python 3.12 or later:

```sh
python3 -m unittest discover -s tests -p 'test_*.py' -v
```

- **22 lifecycle, download and recovery boundary tests:** private state, archive
  validation, corrupt members, incomplete restore, lifecycle locking, PID identity,
  exclusive binary publication and rejection of optimized acceptance execution.
- **45 migration tests:** real Git mirrors, branch/tag/history differences,
  shallow/partial clones, corrupt or missing Git/LFS objects, evidence tampering,
  ref changes during inspection, resource limits, process cleanup, symlink/FIFO
  rejection and redaction of local paths or credential-bearing diagnostics.

See [the portable test receipt](../evidence/portable-tests-2026-12-14.json).
The public workflow repeats these source tests on the checked commit. Its observed
run status is available in the repository's Actions view; the existence of the
workflow file alone is not evidence of a successful hosted run.

The migration checker inspects local Git and LFS data. It neither copies data nor
approves migration, and it does not reconcile issues, reviews, account permissions,
CI configuration or production integrations. Its checksum is an integrity check,
not an authenticated attestation. [Migration scope and limits](MIGRATION.md) apply.

## Prepared but not executed

The Compose configuration parsed, and the official image's registry manifest
identity was checked against its immutable digest. Docker and Podman were unavailable,
so container launch, persistent volumes and container recovery are **unverified**.
The native acceptance cannot substitute for those checks.

## Not yet accepted

| Surface | Remaining evidence |
| --- | --- |
| Managed public hosting | Admitted persistent host, spending boundary, HTTPS, login, restart and restore on the actual host |
| Organization, team and fork permissions | Allowed/denied identity matrix, role changes and same-name organization isolation |
| CI execution | Isolated worker, exact-commit status, intentional failure, hostile contribution denial and bounded artifacts |
| LFS service, packages and releases | Separate authorization, integrity, quotas, retention and recovery checks |
| Account recovery and notifications | Configured identity/sender paths, recovery behavior and observed delivery |
| Community beta | Invites, moderation, quotas, private reporting, operational ownership and independent retests |
| Production migration | Complete data inventory, collaboration reconciliation, required-check parity and rollback |

Actions, packages, federation, LFS serving, mail and open registration remain disabled
in the accepted native bootstrap. No customer data was used and no production
repository was migrated. Follow [the execution plan](../ROADMAP.md) for the next gates.
