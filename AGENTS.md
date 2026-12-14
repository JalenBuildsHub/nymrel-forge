# Nymrel Forge contributor instructions

The goal is an independent developer platform. Preserve ordinary Git and the forge
API as usable surfaces even if a Nymrel agent or reliability service is unavailable.

Read README.md, ROADMAP.md, docs/ACCEPTANCE.md and execution/tasks.json at pickup.
Check the current source head and existing work before editing. Use one writer per
overlapping path. Keep review and evidence tied to the exact source being shipped.

This source repository contains original bootstrap, migration and integration work.
Forgejo is a separately licensed upstream engine. Preserve license boundaries and
verify official artifact identity before running downloaded software.

Do not commit runtime state, account credentials, backup archives, private logs,
customer code or private studio instructions. Runtime directories stay outside this
checkout. Use synthetic tenants for acceptance.

Keep prepared, tested locally, hosted, and released states distinct. Preserve active
required checks and canonical-writer ownership. No generated admission record,
manifest, roadmap status or local checksum is a production authorization or proof
that a service ran. Account/provider policy changes and new charges require their
actual authority; this file grants none.

Run the relevant regression tests. Repeat full integration only when an actual
changed boundary or a release gate requires it. Record unavailable checks instead
of silently replacing them. Use expected-head publication guards. After release,
verify the destination version and relevant user-facing behavior.

The ledger is a durable project plan, not a new coordination bus or job scheduler.
Continue using the owning studio's current task/claim system where available and
record unavailable native claims as unobserved. Keep private receipts private.
