# Contributing

Thank you for helping improve RepoShuttle.

## Before opening a change

- Search existing issues and pull requests.
- For a substantial feature, open an issue describing the user problem and
  proposed behavior before implementation.
- Never include real access tokens, repository contents, or private GitHub API
  responses in an issue, test fixture, screenshot, or commit.

## Local development

RepoShuttle supports Python 3.10+ and uses only the standard
library.

```bash
python3 -m unittest discover -s tests
python3 -m compileall -q reposhuttle.py tests
```

To preview the UI without launching a browser:

```bash
python3 reposhuttle.py --ui --no-browser
```

Git and Git LFS must be installed to launch the application. Tests must not
contact GitHub or mutate real repositories.

## Pull requests

- Keep changes focused and explain the user-facing behavior.
- Add behavioral tests at public seams.
- Update README, architecture, security, and troubleshooting documentation when
  relevant.
- Confirm tests pass on your platform.
- Use clear commit messages.

## Style

- Prefer standard-library solutions.
- Keep tokens out of arguments, URLs, logs, exceptions, and returned JSON.
- Keep the HTTP server local-only.
- Reject ambiguous or destructive behavior rather than guessing.
- Preserve the no-overwrite guarantee.
