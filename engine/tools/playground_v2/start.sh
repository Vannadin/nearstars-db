#!/usr/bin/env bash
# 놀이터 v2 를 8766 포트에 띄우고 브라우저를 연다 (gate 3.12 파이썬을 읽기 전용으로 씀)
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
PY="${PG2_PYTHON:-/Users/vana/Desktop/NearStars-wt/engine-prototype/engine/.venv-gate-3.12/bin/python3}"
exec "$PY" "$HERE/server.py" --open "$@"
