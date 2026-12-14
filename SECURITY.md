# Security reporting and release boundaries

Report an ordinary non-sensitive defect with a minimal synthetic reproduction.
Do not post credentials, private logs or an exploitable issue affecting a running
private instance in a public issue. This foundation is not accepting customer data
or advertising a production security response SLA.

For an upstream Forgejo vulnerability, follow the [upstream reporting process](https://forgejo.org/faq/#where-can-i-report-a-security-vulnerability).
For this project's bootstrap or migration code, contact the repository owner using
an already established private channel when the report requires confidential details.

Public workflows have read-only source permissions and no deploy credentials.
Local acceptance uses generated synthetic accounts in an isolated loopback instance.
Private runtime state and backups are not source artifacts. The first managed
release needs a verified private reporting route, account recovery, operational
ownership and its own threat review before customer invitations.
