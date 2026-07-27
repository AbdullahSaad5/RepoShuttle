#!/usr/bin/env bash

set -euo pipefail

PROJECT_ROOT=$(
  CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." &&
    pwd
)
TEST_ROOT=$(mktemp -d)
trap 'rm -rf "$TEST_ROOT"' EXIT
mkdir -p "$TEST_ROOT/bin"

cat >"$TEST_ROOT/bin/python3" <<'EOF'
#!/usr/bin/env bash
[[ "${1:-}" == "-c" ]] && exit 0
[[ "${1:-}" == "--version" ]] && printf 'Python 3.14.0\n'
EOF

cat >"$TEST_ROOT/bin/git" <<EOF
#!/usr/bin/env bash
if [[ "\${1:-}" == "--version" ]]; then
  printf 'git version test\n'
elif [[ "\${1:-}" == "lfs" && "\${2:-}" == "version" ]]; then
  [[ -f "$TEST_ROOT/lfs-installed" ]] || exit 1
  printf 'git-lfs/test\n'
fi
EOF

cat >"$TEST_ROOT/bin/brew" <<EOF
#!/usr/bin/env bash
printf '%s|%s\n' "\${HOMEBREW_NO_ASK:-}" "\$*" >"$TEST_ROOT/brew-call"
touch "$TEST_ROOT/lfs-installed"
EOF

chmod +x "$TEST_ROOT/bin/"*
PATH="$TEST_ROOT/bin:/usr/bin:/bin" OSTYPE=darwin-test \
  /bin/bash "$PROJECT_ROOT/copy-github-repos.sh" \
  --yes --install-only >/dev/null

grep -Fx "1|install git-lfs" "$TEST_ROOT/brew-call" >/dev/null
