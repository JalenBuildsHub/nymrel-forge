# Verify a repository copy before considering a migration

`tools/migration_check.py` inspects two **local** repositories. It does not fetch,
push, update a remote, import a database, approve a cutover, or execute repository
hooks. Use authorized copies and keep private evidence in the owning workspace.

```sh
python3 tools/migration_check.py snapshot /private/source.git \
  --label source --output /private/source-evidence.json
python3 tools/migration_check.py snapshot /private/target.git \
  --label target --output /private/target-evidence.json
python3 tools/migration_check.py compare \
  /private/source-evidence.json /private/target-evidence.json
```

Snapshots require complete local history and an actual `git fsck --full --strict`
pass. The comparison covers branch/tag object IDs, default branch, reachable object
inventory and standard local LFS object bytes. A matching Git pointer without its
LFS object is incomplete. Partial clones, object alternates, incomplete inspection
and invalid evidence are refused. Existing evidence files are never overwritten.

Exit codes: `0` = snapshot written or equivalent covered Git data; `2` = different
or incomplete data; `3` = no complete verification result. Read the JSON's scope.
Every result keeps `migrationApproved: false`.

## What this cannot establish

The JSON is local evidence, not an authenticated attestation. Do not accept a
community-supplied file as proof of a trusted execution without independently
reproducing or authenticating it. Branch names and hashes can still be private.

Issues, comments, pull requests, reviews, users, permissions, branch protection,
webhooks, secrets, release assets, packages, wiki repositories, submodules, CI and
deployment bindings are outside this check. Non-branch/tag refs are reported for
review. A local default LFS store is not proof of remote authorization, custom
storage configuration or server availability.

The tool is bounded for small pilot repositories. It fails rather than claiming
complete evidence when its limits are exceeded:

| Limit | Current value |
| --- | --- |
| Runtime | POSIX, Python 3.12+, standard local files |
| Reachable objects or refs | 200,000 |
| Each captured Git output stream or evidence JSON | 32 MiB |
| Small Git blobs inspected for LFS pointers | 64 MiB total |
| Local LFS object / total referenced LFS bytes | 64 MiB / 256 MiB |
| Each Git command / complete snapshot | 45 seconds / 120 seconds |
| LFS hash phase | 30 seconds |

Schema 2 checksums the full evidence, including LFS observations and exclusions.
Schema 1 is rejected. Ref and HEAD rechecks detect observed changes, but do not
provide an atomic lock over a repository. Use a frozen copy for cutover evidence.
Production scale testing and a paginated metadata reconciler are subsequent work.

## Cutover checklist

1. Keep the existing forge canonical and make an explicitly selected read-only copy.
2. Record source revision, inventory totals, visibility and required checks.
3. Reconcile Git/LFS and all collaboration/permission/integration data separately.
4. Prove the selected checks on the same commits, including a failing change.
5. Restore the target into an independent environment and retest denied identities.
6. Freeze writes, reconcile the final delta, select one canonical writer, and retain
   a rollback route. Recheck current source at the actual cutover.
7. Verify normal developer and deployment flows before declaring the migration done.

## Sources

- [Git fsck](https://git-scm.com/docs/git-fsck)
- [Git for-each-ref](https://git-scm.com/docs/git-for-each-ref)
- [Git LFS specification](https://github.com/git-lfs/git-lfs/blob/main/docs/spec.md)
- [Forgejo mirror behavior](https://forgejo.org/docs/v15.0/user/repo-mirror/)
