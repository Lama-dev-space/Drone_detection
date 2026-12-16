#!/bin/bash
# Start the app: bash run.sh [--port 8080]
cd "$(dirname "$0")" || exit 1
echo "Clock of this machine: $(date '+%Y-%m-%d %H:%M:%S')   (wrong? fix it before recording)"
PY=python3
command -v python3 >/dev/null 2>&1 || PY=python
exec "$PY" app.py "$@"
