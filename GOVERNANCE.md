# Governance

RepoShuttle is maintained in public with an emphasis on user safety,
cross-platform reliability, and reviewable changes.

## Roles

### Contributors

Anyone who reports an issue, improves documentation, reviews a change, tests a
platform, or submits code is a contributor.

### Maintainers

Maintainers triage reports, define release scope, review and merge pull
requests, manage repository settings, respond to security reports, and publish
releases. The current code owner is listed in `.github/CODEOWNERS`.

## Decisions

Routine decisions happen in issues and pull requests. Maintainers seek
consensus by explaining user impact, security implications, compatibility, and
maintenance cost. When consensus is not possible, the maintainer responsible
for the affected area makes the final decision and records the reasoning
publicly unless it contains security-sensitive information.

Major changes—including new runtime dependencies, removal of platform support,
token-handling changes, destructive behavior, or changes to the no-overwrite
guarantee—require an issue and maintainer agreement before implementation.

## Reviews and merging

Authors do not approve their own pull requests. At least one maintainer approval
and a successful required CI matrix are expected before merging. Maintainers
may merge low-risk documentation or administrative changes directly when
urgent, but should preserve a clear audit trail.

Squash merge is the default. Maintainers may use another merge strategy when
preserving a structured series of commits materially helps future maintenance.

## Becoming a maintainer

Existing maintainers may invite a contributor who has demonstrated sustained,
constructive participation, sound security judgment, dependable reviews, and
familiarity with the supported platforms. Maintainer access should begin with
the least privilege necessary.

Maintainers who expect to be inactive for an extended period should say so.
Access may be removed after prolonged inactivity or immediately when needed to
protect users or the project.

## Conflicts of interest

Reviewers should disclose personal or commercial conflicts that could affect a
decision and, when practical, let another maintainer review the change.

## Conduct and security

Community behavior is governed by [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
Security reports follow [SECURITY.md](SECURITY.md) and are handled privately
until disclosure is safe.
