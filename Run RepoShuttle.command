#!/usr/bin/env bash

SCRIPT_DIR=$(
  CDPATH= cd -- "$(dirname -- "$0")" &&
    pwd
)

cd "$SCRIPT_DIR" || exit 1
./copy-github-repos.sh
status=$?

printf '\n'
if (( status == 0 )); then
  printf 'RepoShuttle closed successfully.\n'
else
  printf 'The tool stopped with an error. Review the message above.\n'
fi
read -r -p "Press Return to close this window..."
exit "$status"
