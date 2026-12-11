#!/usr/bin/env bash
# hardsub —— Linux / macOS 包装脚本
# 用法: ./hardsub.sh <command> [options]
set -euo pipefail

WORKDIR="${HARDSUB_WORKDIR:-$HOME/.hardsub}"
EXPECT_WORKDIR=0
for ARG in "$@"; do
  if [ "$EXPECT_WORKDIR" = 1 ]; then
    WORKDIR="$ARG"
    EXPECT_WORKDIR=0
  elif [ "$ARG" = --workdir ]; then
    EXPECT_WORKDIR=1
  elif [[ "$ARG" == --workdir=* ]]; then
    WORKDIR="${ARG#--workdir=}"
  fi
done
PY="$WORKDIR/venv/bin/python"
if [ ! -x "$PY" ]; then
  PY="$(command -v python3 || command -v python)"
fi

HERE="$(cd "$(dirname "$0")" && pwd)"
exec "$PY" "$HERE/hardsub.py" "$@"
