# Full developer-platform execution plan

Scope approved December 14, 2026: build a complete independent alternative to GitHub.
Fix Commons remains a useful component within this wider goal. A repair library
alone does not satisfy the platform goal.

## Product direction

People should be able to create an account, host public or private Git repositories,
work with a team, review changes, run builds, distribute releases, diagnose failures,
and improve the platform through contributions. Teams should be able to move their
code and collaboration history out again with verifiable exports.

Our initial differentiators are visible build/capacity reasons, portable verification,
safe migration, and coordinated human/agent work. These are product goals. A listed
capability becomes available only after its implementation and acceptance evidence
are recorded.

## Delivery batches

| Batch | Result | Acceptance gate |
| --- | --- | --- |
| 1. Independent core | Reproducible Git/collaboration service, migration checker, source publication | Real clone/push, access denial, review gates, expected-head merge, cold restore; reviewed source tests |
| 2. Hosted developer pilot | One persistent, bounded, clearly labeled cloud instance | Available host, known cost boundary, HTTPS, independent login, restart persistence, restore on that host, closed registration |
| 3. Independent verification | Isolated Woodpecker runner and first portable pipeline | Exact commit binding, success and intentional failure, hostile PR denial, bounded time/CPU/storage, retained artifacts, no production secrets |
| 4. Team and agent workflow | Coherent web interface, team permissions, provider-neutral task adapters | Two organizations with same repo names remain isolated; task claim/release/expiry and recovery proven; manual override audited |
| 5. Migration beta | One selected low-risk project uses the forge as canonical writer | Git/LFS plus collaboration metadata reconciled, checks mapped, integrations retested, rollback rehearsed, owner cutover recorded |
| 6. Community beta | External contributors can use and improve the platform | Invites/account recovery, abuse controls, rate/storage quotas, support and incident workflow, contributor retests, measured reliability |
| 7. Broader platform parity | Registries, releases/pages, security tooling, richer development surfaces | Separate feature-level privacy, durability, compatibility and operational evidence before each feature is advertised |

Dates are not substituted for these gates. Complete a batch's evidence before
expanding exposure. Keep unavailable steps explicitly blocked while parallel,
independent work continues.

## Workstreams and deliverables

### F01 — Accounts, organizations and access

Deliver independent authentication, owner-created organizations, scoped team roles,
repository visibility, invitations, account recovery, audit history and session
controls. Verify allowed and denied identities, role changes, removal of access,
same-name resources in different organizations and account-recovery abuse controls.
Owner authentication and a production recovery route are prerequisites for real data.

### F02 — Git, storage and repository operations

Deliver native HTTPS and SSH transport, refs/tags, fork and transfer semantics,
large-file handling, object integrity, quotas and exports. Validate cloning and
pushing with standard Git, interrupted push recovery, large-repository resource
limits, private LFS authorization, and repository deletion/recovery semantics.
Do not equate a Git mirror with a complete account or collaboration backup.

### F03 — Code collaboration

Deliver source browsing, diffs/blame/history, issues, pull requests, code review,
branch/tag protection, merge conflict handling, projects, wiki, notifications and
search. Preserve the exact reviewed head and applicable required checks at merge.
Include keyboard, phone, narrow-width and interrupted-work recovery acceptance.
Notifications need an explicitly configured sender, user preferences and delivery
evidence before they are described as operational.

### F04 — Builds and release verification

Reuse Woodpecker's scheduler and the existing portable-check contracts. Establish
runner identity, ephemeral job execution, restricted networks, bounded concurrency,
secret scope, artifact retention and budget visibility. Distinguish queued, blocked,
canceled, infrastructure-failed and code-failed results. Test wrong-head, stale
evidence, worker loss and an intentional failing command.

Portability is evaluated workflow by workflow: triggers, conditions, toolchains,
commands, credentials, environments, artifacts and status publication. Existing
GitHub checks remain in place until an authorized migration proves equivalent
blocking behavior. A successful local script is not an authenticated hosted status.

### F05 — Releases, packages and developer environments

Deliver release assets and retention first. Then add package registries, pages,
webhooks, API tokens and optional development workspaces with explicit capacity.
Forgejo packages follow their owner's visibility rules, so a linked private
repository alone is not a package privacy boundary. Test cross-user read denial
for each registry and artifact service independently. Keep these services disabled
until their own acceptance gates pass.

### F06 — Reliability, recovery and security

Record service health and the actual reason an operation is blocked. Preserve
versioned configuration and a repeatable update/rollback path. Test backups by
restoring both repository bytes and database state into a different directory/host.
Define recovery time and recovery point targets from measured drills before
promising them. Add supported dependency/secret scanning, vulnerability handling,
audit retention, rate limiting and abuse controls appropriate to the exposure.
Do not replace a security product with an unevaluated name-equivalent check.

### F07 — Migration and portability

Start with synthetic repositories, then an explicitly selected low-risk project.
Inventory branches/tags, Git objects, LFS objects, issues/comments, PRs/reviews,
releases/assets, wiki, users/teams, visibility, protections, webhooks, CI and deployed
service bindings. Record expected totals, pagination completion, exceptions and
semantic differences. Compare imported data to a frozen source checkpoint.

Choose one canonical writer. Start read-only; do not enable competing bidirectional
push mirrors. Reconcile deltas and rehearse rollback before switching developer
remotes or webhook destinations. Keep a portable, independently restorable export.

### F08 — Human and agent teamwork

Adapt the existing studio task and claim contracts through a permissioned boundary.
Tasks need owner/scope, dependencies, leases, checkpoints, exact source revisions,
provider/model attribution and reviewed evidence. Expired leases do not clear
uncertain external effects. A second worker must not repeat a possibly completed
publication blindly. Humans can override decisions with a durable audit record.

The forge must remain usable when agent services are unavailable. Separate private
organization data and provider credentials. This project does not introduce a
second studio coordination bus or assert that a local task file is a live claim.

### F09 — Fix Commons and community improvement

Link failures to documented candidate fixes, then to reproduction and retest
evidence. Preserve limitations and version/environment coverage. Keep community
proposals distinct from reviewed repairs. Give contributors a path to report a
regression, submit a reproduction, improve code, and see the outcome of review.
Catalog popularity is not proof of correctness. Add imported/private incidents
only after deliberately preparing a generic, publishable reproduction.

### F10 — Web, mobile, CLI and editor experience

Build a consistent repository, review, build and task experience on the web, then
native phone clients for the workflows people actually need away from a computer:
reviewing changes, responding to issues, approving a permitted release and checking
a build. Preserve standard Git and documented APIs for editors and command-line
clients. Keep web implementation, compiled iOS/Android builds, device acceptance and
store release as separate milestones. A link-only wrapper is not a completed app.

## Immediate queue

1. Finish and publish the reviewed foundation with exact acceptance evidence.
2. Resolve a persistent host inside the existing spending boundary. A credit balance
   is not admission or durability evidence; expired trials cannot host the pilot.
3. Repeat the core acceptance on the actual host, verify HTTPS/login/restart/restore,
   and keep synthetic data until those checks pass.
4. Prepare the separate Woodpecker worker using official immutable images; establish
   forge authentication without giving build jobs the forge's storage or secrets.
5. Run one synthetic portable workflow with both success and intentional failure.
6. Add the first exact-source Fix Commons integration and the task-contract adapter.
7. Select the first migration candidate only after data and validation gates are met.

The machine-readable [work ledger](execution/tasks.json) records this sequence,
dependencies and current evidence. It is a project plan, not a background scheduler.

## Resume protocol

Read this repository's current head and the ledger before starting another batch.
Reconcile current hosting and open work. Choose one owner per path, preserve other
writers, and record the exact source and checks for a completed result. Check off a
task only when its stated acceptance is observed. A prepared configuration, queued
deployment, running test and accepted result remain distinct states.

No unattended schedules, paid plans, broad repository migrations or community
announcements are created merely by adding a roadmap entry.
