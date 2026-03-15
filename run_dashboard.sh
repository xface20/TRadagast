#!/usr/bin/env bash
# Launch TRadagast interactive dashboard
# Usage: ./run_dashboard.sh [--interval 300] [--port 8050]
set -e
cd "$(dirname "$0")"
exec venv/bin/python3 dashboard.py "$@"
