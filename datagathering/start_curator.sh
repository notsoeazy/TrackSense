#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ -x .venv/bin/python ] && .venv/bin/python -c "import numpy, matplotlib" 2>/dev/null; then
  exec .venv/bin/python curator/gui.py "$@"
fi
exec python3 curator/gui.py "$@"
