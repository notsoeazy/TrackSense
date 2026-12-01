#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ -x ../datagathering/.venv/bin/python ]; then
  exec ../datagathering/.venv/bin/python viewer.py "$@"
fi
exec python3 viewer.py "$@"
