#!/usr/bin/env bash
# One-click Isaac Sim GUI viewer for any generated underwater USD scene.
# Usage:
#   bash scripts/open_in_isaac.sh [scene_dir_or_usda] [--view overview|rov] [--show-colliders]
set -eo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
exec bash "$ROOT/scripts/run_python.sh" "$ROOT/scripts/open_scene_gui.py" "$@"
