#!/usr/bin/env bash
# hardsub —— Linux / macOS 包装脚本
# 用法: ./hardsub.sh <command> [options]
set -euo pipefail

WORKDIR="${HARDSUB_WORKDIR:-$HOME/.hardsub}"
PY="$WORKDIR/venv/bin/python"
if [ ! -x "$PY" ]; then
  PY="$(command -v python3 || command -v python)"
fi

HERE="$(cd "$(dirname "$0")" && pwd)"
exec "$PY" "$HERE/hardsub.py" "$@"
