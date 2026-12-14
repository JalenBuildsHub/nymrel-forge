# Contributing

Contribute an implementation, reproduction, independent retest, regression report,
documentation improvement or usability finding. Use the repository's issue forms
or open a pull request with the problem, changed behavior and relevant evidence.

Use synthetic reproductions. Remove credentials, private repository contents,
customer details and internal infrastructure identifiers. Keep unreviewed diagnostic
logs private. Never execute an unfamiliar contribution with privileged credentials.

For code changes, include a focused regression case when behavior or a safety
boundary changes. Run the portable tests and identify any integration checks you
could not run. Record the exact source revision, environment and command outcomes;
do not label a configuration-only review as a running service.

Reviews should check correctness, recovery, cross-tenant access where applicable,
resource bounds, user experience and license provenance. The current maintainers
control releases. Proposals do not automatically deploy infrastructure or change
any customer's required checks.

Original contributions use this repository's MIT license unless a file says
otherwise. Forgejo's upstream source and binaries retain their own GPLv3-or-later
terms; do not copy upstream files into this repository without preserving their
license and attribution.

See [Fix Commons](https://fixes.nymrel.com/contribute/) for reusable repair recipes.
Its evidence levels distinguish documented guidance from reproduced and observed
results. Apply the same precision to platform contributions.
