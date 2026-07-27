# Contributing to RepoShuttle

Thank you for helping make RepoShuttle safer and easier to use. Contributions
of code, tests, documentation, bug reports, design feedback, and platform
testing are welcome.

By participating, you agree to follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## Choose the right channel

- **Bug:** open a bug report with reproducible steps and sanitized output.
- **Feature:** open a feature request describing the user problem first.
- **Question or setup help:** use [GitHub Discussions][discussions].
- **Security vulnerability:** follow [SECURITY.md](SECURITY.md); never report it
  in a public issue.

Search open and closed issues before creating a new one. Small typo and
documentation fixes can go directly to a pull request. Discuss substantial
features, new dependencies, security-sensitive changes, and behavior changes
in an issue before implementation.

## Contribution workflow

1. Open or choose an issue and agree on the intended behavior.
2. Fork the repository and create a focused branch from the latest `main`.
3. Make the smallest complete change that solves the agreed problem.
4. Add or update tests and documentation.
5. Run the required checks locally.
6. Open a pull request using the repository template.
7. Address review comments and keep the branch current.

Suggested branch names:

```text
fix/short-description
feature/short-description
docs/short-description
```

Reference the issue in the pull request with `Closes #123` when appropriate.
Opening a draft pull request is encouraged for early feedback.

## Local setup

RepoShuttle supports Python 3.10 and newer and uses only the Python standard
library.

```bash
git clone https://github.com/YOUR-USERNAME/RepoShuttle.git
cd RepoShuttle
python3 -m unittest discover -s tests -v
python3 -m compileall -q reposhuttle.py tests
```

Git and Git LFS are needed to launch the application. Preview the local UI
without automatically opening a browser:

```bash
python3 reposhuttle.py --ui --no-browser
```

Tests must not contact GitHub, use live credentials, or mutate real
repositories. Use temporary local Git repositories and fake API clients.

## Engineering requirements

- Preserve support for Windows, macOS, Linux, Python 3.10, and Python 3.13.
- Prefer standard-library solutions. Propose any new runtime dependency in an
  issue before adding it.
- Add behavioral tests at public seams.
- Keep tokens out of arguments, URLs, remotes, logs, exceptions, fixtures,
  screenshots, and returned JSON.
- Keep the HTTP server bound to `127.0.0.1` and preserve request-key checks.
- Preserve full-ref/LFS verification and the destination no-overwrite
  guarantee.
- Update the README, architecture, security, troubleshooting, and changelog
  when the change affects them.
- For UI changes, include sanitized desktop and narrow-screen screenshots in
  the pull request.

## Required checks

Run these before requesting review:

```bash
python3 -m compileall -q reposhuttle.py tests
python3 -m unittest discover -s tests -v
python3 reposhuttle.py --help
./copy-github-repos.sh --help
```

On Windows, also run:

```powershell
.\Run RepoShuttle.ps1 -Help
```

GitHub Actions must pass on the full operating-system and Python matrix. If a
check is unavailable locally, explain that in the pull request.

## Commits

Write concise, imperative commit subjects such as:

```text
Add destination visibility validation
Fix LFS verification on Windows
Document fine-grained token permissions
```

Keep unrelated changes in separate commits. Do not commit generated caches,
temporary mirrors, `.env`, tokens, private repository information, or
machine-specific files.

## Pull request review

A pull request is ready to merge when:

- its scope matches the linked issue or stated problem;
- tests cover the behavior and the full CI matrix passes;
- user-facing and technical documentation is current;
- no credentials or private data are present;
- review conversations are resolved; and
- a maintainer approves it.

Maintainers may ask for a pull request to be split when independent concerns
are mixed. RepoShuttle normally uses squash merging so `main` retains a clear,
revertible history. The pull request author is credited by GitHub.

## Reporting test results safely

Remove usernames, private repository names, local paths, remote URLs, and token
values before posting logs. Replace sensitive values with obvious markers such
as `<SOURCE_ACCOUNT>` and `<REPOSITORY>`. Revoke a token immediately if it may
have been exposed.

## Releases and governance

Maintainers follow [the release process](docs/RELEASING.md). Project roles,
decision-making, and maintainer responsibilities are described in
[GOVERNANCE.md](GOVERNANCE.md).

[discussions]: https://github.com/AbdullahSaad5/RepoShuttle/discussions
