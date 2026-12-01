#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  echo "Run the Linux setup steps in README.md first." >&2
  exit 1
fi
exec .venv/bin/python laptop/gui.py "$@"
