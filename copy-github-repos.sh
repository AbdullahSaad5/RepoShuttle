#!/usr/bin/env bash

# Cross-platform launcher for macOS, Linux, WSL, and Git Bash.
# Installs Python, Git, and Git LFS when they are missing, then starts the UI.

set -Eeuo pipefail

SCRIPT_DIR=$(
  CDPATH= cd -- "$(dirname -- "${BASH_SOURCE[0]}")" &&
    pwd
)
cd "$SCRIPT_DIR"

ASSUME_YES=false
INSTALL_ONLY=false
SHOW_HELP=false
FORWARD_ARGS=()

for argument in "$@"; do
  case "$argument" in
    --yes)
      ASSUME_YES=true
      ;;
    --install-only)
      INSTALL_ONLY=true
      ;;
    --help | -h)
      SHOW_HELP=true
      ;;
    *)
      FORWARD_ARGS+=("$argument")
      ;;
  esac
done

if [[ "$SHOW_HELP" == true ]]; then
  cat <<'EOF'
RepoShuttle launcher

Usage:
  ./copy-github-repos.sh [--yes] [--install-only] [application options]

Options:
  --yes           Approve missing dependency installation non-interactively
  --install-only  Install/check dependencies without starting the UI
  --help, -h      Show this help

All other options are forwarded to RepoShuttle.
EOF
  exit 0
fi

say() {
  printf '\n==> %s\n' "$*"
}

fail() {
  printf 'Error: %s\n' "$*" >&2
  exit 1
}

confirm_install() {
  [[ "$ASSUME_YES" == true ]] && return 0
  [[ -t 0 ]] || fail "dependencies are missing; rerun interactively or add --yes"
  printf 'Missing dependencies must be installed. Continue? [Y/n] '
  read -r answer
  [[ -z "$answer" || "$answer" =~ ^[Yy]$ ]] ||
    fail "installation cancelled"
}

run_elevated() {
  if [[ "$(id -u)" == 0 ]]; then
    "$@"
  elif command -v sudo >/dev/null 2>&1; then
    sudo "$@"
  else
    fail "administrator access is required, but sudo is unavailable"
  fi
}

refresh_homebrew_path() {
  if [[ -x /opt/homebrew/bin/brew ]]; then
    eval "$(/opt/homebrew/bin/brew shellenv)"
  elif [[ -x /usr/local/bin/brew ]]; then
    eval "$(/usr/local/bin/brew shellenv)"
  fi
}

install_macos_dependencies() {
  if ! command -v brew >/dev/null 2>&1; then
    command -v curl >/dev/null 2>&1 ||
      fail "curl is required to install Homebrew"
    say "Installing Homebrew from its official installer"
    if [[ "$ASSUME_YES" == true ]]; then
      NONINTERACTIVE=1 /bin/bash -c \
        "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
    else
      /bin/bash -c \
        "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
    fi
    refresh_homebrew_path
  fi
  local formulas=()
  python_ready || formulas+=(python)
  command -v git >/dev/null 2>&1 || formulas+=(git)
  git lfs version >/dev/null 2>&1 || formulas+=(git-lfs)
  if ((${#formulas[@]})); then
    say "Installing missing dependencies with Homebrew: ${formulas[*]}"
    HOMEBREW_NO_ASK=1 brew install "${formulas[@]}"
  fi
}

install_linux_dependencies() {
  if command -v apt-get >/dev/null 2>&1; then
    say "Installing dependencies with apt"
    run_elevated apt-get update
    run_elevated apt-get install -y python3 git git-lfs
  elif command -v dnf >/dev/null 2>&1; then
    say "Installing dependencies with dnf"
    run_elevated dnf install -y python3 git
    if ! run_elevated dnf install -y git-lfs; then
      say "Adding the official Git LFS PackageCloud repository"
      curl -fsSL https://packagecloud.io/install/repositories/github/git-lfs/script.rpm.sh |
        run_elevated bash
      run_elevated dnf install -y git-lfs
    fi
  elif command -v yum >/dev/null 2>&1; then
    say "Installing dependencies with yum"
    run_elevated yum install -y python3 git
    if ! run_elevated yum install -y git-lfs; then
      say "Adding the official Git LFS PackageCloud repository"
      curl -fsSL https://packagecloud.io/install/repositories/github/git-lfs/script.rpm.sh |
        run_elevated bash
      run_elevated yum install -y git-lfs
    fi
  elif command -v pacman >/dev/null 2>&1; then
    say "Installing dependencies with pacman"
    run_elevated pacman -Sy --needed --noconfirm python git git-lfs
  elif command -v zypper >/dev/null 2>&1; then
    say "Installing dependencies with zypper"
    run_elevated zypper --non-interactive install python3 git git-lfs
  elif command -v apk >/dev/null 2>&1; then
    say "Installing dependencies with apk"
    run_elevated apk add python3 git git-lfs
  else
    fail "no supported Linux package manager was found (apt, dnf, yum, pacman, zypper, or apk)"
  fi
}

python_command() {
  if command -v python3 >/dev/null 2>&1; then
    printf '%s\n' python3
  elif command -v python >/dev/null 2>&1; then
    printf '%s\n' python
  else
    return 1
  fi
}

python_ready() {
  local interpreter
  interpreter=$(python_command) || return 1
  "$interpreter" -c \
    'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)'
}

dependencies_ready() {
  python_ready >/dev/null 2>&1 &&
    command -v git >/dev/null 2>&1 &&
    git lfs version >/dev/null 2>&1
}

if ! dependencies_ready; then
  case "${OSTYPE:-}" in
    darwin*)
      command -v brew >/dev/null 2>&1 && confirm_install
      install_macos_dependencies
      ;;
    msys* | cygwin*)
      confirm_install
      powershell.exe -NoProfile -ExecutionPolicy Bypass \
        -File "$SCRIPT_DIR/Run RepoShuttle.ps1" -InstallOnly -Yes
      ;;
    linux* | freebsd* | *)
      confirm_install
      install_linux_dependencies
      ;;
  esac
fi

dependencies_ready ||
  fail "installation completed, but Python 3.10+, Git, or Git LFS is still unavailable"

git lfs install >/dev/null

say "Dependencies are ready"
git --version
git lfs version
"$(python_command)" --version

if [[ "$INSTALL_ONLY" == true ]]; then
  printf '\nInstallation complete.\n'
  exit 0
fi

if ((${#FORWARD_ARGS[@]})); then
  exec "$(python_command)" \
    -m reposhuttle --ui \
    "${FORWARD_ARGS[@]}"
else
  exec "$(python_command)" -m reposhuttle --ui
fi
