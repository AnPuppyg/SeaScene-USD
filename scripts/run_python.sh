#!/usr/bin/env bash
# Portable launcher for Isaac Sim 4.5 GPU rendering / OceanSim / MarineGym scripts.
# Usage:
#   export ISAACSIM_PATH=/path/to/isaac-sim-standalone-4.5.0-linux-x86_64
#   export MARINEGYM_PATH=/path/to/MarineGym   # optional (only for physics nav verification)
#   bash scripts/run_python.sh scripts/render_standard_scene_isaac.py ...
set -eo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export MPLBACKEND=Agg
export MPLCONFIGDIR=/tmp/usd_matplotlib
export PYTHONDONTWRITEBYTECODE=1

if [[ -z "${ISAACSIM_PATH:-}" || ! -d "$ISAACSIM_PATH" ]]; then
    echo "❌ 请先设置 ISAACSIM_PATH 环境变量指向你的 Isaac Sim 4.5 安装目录，例如：" >&2
    echo "   export ISAACSIM_PATH=\$HOME/isaacsim/isaac-sim-standalone-4.5.0-linux-x86_64" >&2
    exit 1
fi

EXTRA_PY="$ROOT/src"
if [[ -n "${MARINEGYM_PATH:-}" && -d "$MARINEGYM_PATH" ]]; then
    EXTRA_PY="$EXTRA_PY:$MARINEGYM_PATH"
fi
export PYTHONPATH="$EXTRA_PY:${PYTHONPATH:-}"
cd "$ROOT"

# Option A: Use custom Conda Python with Isaac Sim's setup_conda_env.sh
if [[ -n "${ISAAC_PYTHON:-}" && -x "$ISAAC_PYTHON" && -f "$ISAACSIM_PATH/setup_conda_env.sh" ]]; then
    # shellcheck disable=SC1091
    source "$ISAACSIM_PATH/setup_conda_env.sh"
    exec "$ISAAC_PYTHON" "$@"
fi

# Option B: Use Isaac Sim's built-in python.sh (zero conda setup required!)
if [[ -x "$ISAACSIM_PATH/python.sh" ]]; then
    exec "$ISAACSIM_PATH/python.sh" "$@"
fi

# Option C: Fallback to active conda/system python after sourcing setup_conda_env.sh
if [[ -f "$ISAACSIM_PATH/setup_conda_env.sh" ]]; then
    # shellcheck disable=SC1091
    source "$ISAACSIM_PATH/setup_conda_env.sh"
    exec python "$@"
fi

echo "❌ 在 ISAACSIM_PATH=$ISAACSIM_PATH 中未找到 python.sh 或 setup_conda_env.sh。" >&2
exit 1
