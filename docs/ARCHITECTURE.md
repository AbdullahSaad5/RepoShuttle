# Architecture

RepoShuttle keeps a small command interface while separating external adapters,
migration policy, configuration, and presentation.

## Project layout

```text
reposhuttle/
├── __main__.py          python -m reposhuttle entry point
├── cli.py               CLI argument and process lifecycle
├── config.py            portable token and repository-list persistence
├── errors.py            user-facing error types
├── folders.py           native cross-platform working-folder picker
├── git.py               credential-safe Git adapter and dependency checks
├── github.py            GitHub REST adapter
├── migration.py         selection, preflight, copy, progress, verification
├── web.py               localhost HTTP interface
└── assets/index.html    dependency-free local UI
tests/
├── test_core.py         behavior at public module interfaces
├── test_git_integration.py
├── test_launcher.sh     macOS Bash 3.2/no-argument regression
└── test_macos_installer.sh missing-formula/no-ask regression
scripts/check.py          one portable contributor/CI check
```

Platform launchers install missing dependencies and invoke
`python -m reposhuttle`. The Python package has no third-party runtime
dependencies.

## Deep modules and seams

`MigrationService.execute(CopyRequest)` is the main interface. It hides account
validation, repository selection, all-repository preflight, selectable
temporary-mirror storage, optional source-code ZIP archival and working-copy
checkouts, LFS transfer, destination
creation, metadata updates, and ref verification.

Two true external seams sit behind it:

- `GitHubClient` adapts GitHub's REST interface, using bearer authentication
  for fine-grained PATs and token authentication for classic PATs.
- `GitRunner` adapts local Git while keeping credentials in a subprocess
  environment rather than arguments or remotes.

Tests replace these adapters with mocks and verify observable migration state.
The web and CLI modules call the same migration interface.

## Migration sequence

```text
Validate tokens and detect both accounts
    ↓
Parse or list repositories
    ↓
Preflight every source and destination; skip matching refs and reject drift
    ↓
Matching refs → finish as a no-op
    ↓ only repositories selected for copy
Bare clone → fetch all LFS objects
    ↓
Optionally check out the source default branch for the run ZIP and/or a
persistent working-copy folder
    ↓
Create empty destination
    ↓
Mirror push → push all LFS objects
    ↓
Set metadata/default branch
    ↓
Compare every branch/tag object ID
    ↓
Atomically publish the ZIP and remove the temporary workspace
```

## Security model

The HTTP server binds only to `127.0.0.1`. A random per-process request key is
embedded in the initial HTML and required for every JSON request. The UI has a
restrictive Content Security Policy and loads no remote resources.

Saved tokens are never serialized to the browser. `GitRunner` exposes tokens to
Git only through `REPOSHUTTLE_GITHUB_TOKEN`, read by a temporary credential
helper whose command text contains no credential.

## Failure model

Preflight detects known source-access and destination-name problems before the
first destination is created. A network failure after creation can leave a
partial destination. RepoShuttle deliberately does not auto-delete it:
automatic deletion would need broader permissions and could hide useful failure
evidence.
