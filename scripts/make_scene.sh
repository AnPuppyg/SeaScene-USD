#!/usr/bin/env bash
# One-shot text -> 7-layer underwater USD scene -> open in Isaac Sim GUI.
# Usage:
#   bash scripts/make_scene.sh "你的任意水下场景描述" [extra args, e.g. --seed 99 --planner llm]
set -eo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [ $# -lt 1 ]; then
  echo "Usage: bash scripts/make_scene.sh \"你的水下场景描述\" [--seed 42] [--planner auto|llm|rule]" >&2
  exit 2
fi
PROMPT="$1"
shift
exec bash "$ROOT/scripts/run_usd_python.sh" "$ROOT/scripts/generate_from_text.py" \
  --prompt "$PROMPT" --no-robot --preview --open "$@"
