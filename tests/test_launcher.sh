#!/usr/bin/env bash

set -euo pipefail

PROJECT_ROOT=$(
  CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." &&
    pwd
)
TEST_ROOT=$(mktemp -d)
trap 'rm -rf "$TEST_ROOT"' EXIT
mkdir -p "$TEST_ROOT/bin"

cat >"$TEST_ROOT/bin/git" <<'EOF'
#!/usr/bin/env bash
if [[ "${1:-}" == "--version" ]]; then
  printf 'git version test\n'
elif [[ "${1:-}" == "lfs" && "${2:-}" == "version" ]]; then
  printf 'git-lfs/test\n'
fi
exit 0
EOF

cat >"$TEST_ROOT/bin/python3" <<'EOF'
#!/usr/bin/env bash
if [[ "${1:-}" == "-c" ]]; then
  exit 0
fi
if [[ "${1:-}" == "--version" ]]; then
  printf 'Python 3.14.0\n'
  exit 0
fi
printf 'python-invocation:'
printf ' <%s>' "$@"
printf '\n'
EOF

chmod +x "$TEST_ROOT/bin/git" "$TEST_ROOT/bin/python3"
if ! PATH="$TEST_ROOT/bin:/usr/bin:/bin" \
  /bin/bash "$PROJECT_ROOT/copy-github-repos.sh" >"$TEST_ROOT/output" 2>&1; then
  cat "$TEST_ROOT/output"
  exit 1
fi

grep -F "python-invocation:" "$TEST_ROOT/output" >/dev/null
grep -F " <--ui>" "$TEST_ROOT/output" >/dev/null

if grep -F "read -r -p" "$PROJECT_ROOT/Run RepoShuttle.command" >/dev/null; then
  printf 'macOS wrapper must not pause for Return after the process exits\n' >&2
  exit 1
fi
