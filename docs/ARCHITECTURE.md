# Architecture

## Goals

The tool must copy Git data exactly, avoid GitHub fork/transfer semantics, keep
tokens local, refuse destination overwrites, and behave consistently on
Windows, macOS, and Linux.

## Components

### Platform launchers

- `copy-github-repos.sh` detects macOS/Linux package managers, installs missing
  dependencies, and launches Python.
- `Run RepoShuttle.ps1` performs the same role on Windows with WinGet or
  Chocolatey.
- `.command` and `.cmd` files provide double-click entry points.

### Application core

`reposhuttle.py` is intentionally a single standard-library module. It
contains:

- configuration and repository-list parsing;
- a minimal GitHub REST client;
- a safe Git command runner;
- migration orchestration;
- thread-safe progress state;
- a localhost HTTP server; and
- embedded HTML/CSS/JavaScript UI.

Keeping the UI embedded makes release archives self-contained and removes
frontend build tooling and supply-chain dependencies.

### Migration sequence

```text
Validate tokens
    ↓
Detect source and destination accounts
    ↓
Parse/list repositories
    ↓
Preflight every source and destination
    ↓
Bare clone → fetch all LFS objects
    ↓
Create empty destination
    ↓
Mirror push → push all LFS objects
    ↓
Set metadata/default branch
    ↓
Compare every branch/tag object ID
```

## Security boundaries

The HTTP server accepts connections only from `127.0.0.1`. A random request key
is embedded into the initially served HTML and required in a custom header for
every JSON request. Cross-origin pages cannot read that key, and the custom
header triggers browser preflight protections.

Saved tokens are never serialized into configuration responses. Git receives a
token through `GITHUB_COPIER_TOKEN`, read by a credential-helper shell function
whose command text contains no credential.

## Failure model

Preflight detects all known source-access and destination-name problems before
the first repository is created. A network failure after creation can leave a
partial destination repository. The tool deliberately does not auto-delete it:
automatic deletion would require broader token permissions and could hide
important failure evidence.
