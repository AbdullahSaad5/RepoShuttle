# Security Policy

## Reporting a vulnerability

Do not open a public issue for a vulnerability that could expose access tokens,
private repository data, or enable unauthorized repository creation.

Use GitHub's private vulnerability reporting feature for this repository. If it
is unavailable, contact the maintainer privately and include only the minimum
information necessary to reproduce the problem.

Never include a real token. Revoke any token that may have been exposed.

## Trust model

RepoShuttle is a local administration tool:

- The UI server binds to `127.0.0.1`, not the LAN.
- Every UI API request needs a random per-process key.
- The UI loads no remote scripts, fonts, analytics, or assets.
- Saved tokens live in `.env` and are never returned to the UI.
- Git credentials are passed via an environment-backed helper.
- Tokens are not placed in subprocess arguments or Git remotes.
- Temporary Git mirrors are deleted after the job. If the user explicitly
  enables local ZIP retention, the selected working folder keeps an archive
  containing those mirrors and their LFS objects.

Users still trust:

- their local operating system account;
- Python, Git, Git LFS, and the selected package manager;
- GitHub and the HTTPS certificate trust store; and
- anyone with permission to read their local `.env`; and
- anyone with permission to read a selected working folder or retained ZIP
  archive, which can contain the complete contents of private repositories.

Fine-grained personal access tokens are preferred because their repository
access and permissions can be narrowly limited. A classic token with the
`repo` scope grants broad read and write access to repositories the account can
access. Give either token type a short expiration and revoke it after the
migration.

## Supported versions

Security fixes are provided for the latest released version. Token handling and
the local-server boundary are considered security-critical.
