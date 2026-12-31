# Reporting a vulnerability

[Report a vulnerability privately](https://github.com/harshitthek/edgerunners/security/advisories/new)
to the edgerunners maintainers. Sign in to GitHub, confirm you are on the
official project page and check that the form is private before including
any details. You can also use **Security → Advisories → Report a vulnerability**.

If private reporting is unavailable, open a normal Issue titled
`Please enable private security reporting` with no technical details.
Wait for a private channel. Keep examples, affected paths, screenshots,
logs and credentials out of public Issues, PRs and discussions.

In a private report, include the affected revision, expected and observed
behavior, impact and the smallest safe reproduction. Use fake identities
and an offline copy. Do not test on live players, publish a turn or send a
real notification. Never include a working token. Revoke exposed credentials
at the provider immediately.

## Maintainers

Review reports against the current source and any deployed revision.
If gameplay may be affected, [pause writers](./SETUP.md#moderation),
limit access and preserve receipts. Rotate compromised credentials before
resuming. Verify the fix offline, agree on disclosure timing and keep public
changelog entries general until disclosure is safe.

Enable and verify [GitHub private reporting](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/configure-vulnerability-reporting/configure-for-a-repository)
before inviting players. Test the button from a non-maintainer account.
