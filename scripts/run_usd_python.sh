#!/usr/bin/env bash
# Portable launcher for CPU OpenUSD (pxr) scripts.
# Priority:
#   1) Current Python (or $USD_PYTHON) if `pxr` is already installed (e.g. `pip install -r requirements.txt`)
#   2) Isaac Sim 4.5 bundled `omni.usd.libs` when $ISAACSIM_PATH is set
set -eo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PYTHONPATH="$ROOT/src:${PYTHONPATH:-}"
export MPLBACKEND=Agg
export MPLCONFIGDIR=/tmp/usd_matplotlib
export PYTHONDONTWRITEBYTECODE=1

PY_BIN="${USD_PYTHON:-python3}"

# Case 1: Current Python already has `pxr` (pure CPU pip install usd-core — works anywhere!)
if "$PY_BIN" -c "import pxr" >/dev/null 2>&1; then
    cd "$ROOT"
    exec "$PY_BIN" "$@"
fi

# Case 2: Try Isaac Sim's bundled omni.usd.libs if ISAACSIM_PATH is provided
if [[ -n "${ISAACSIM_PATH:-}" && -d "$ISAACSIM_PATH" ]]; then
    USD_LIBS="$(find "$ISAACSIM_PATH/extscache" -maxdepth 1 -type d -name 'omni.usd.libs-*' 2>/dev/null | head -n 1 || true)"
    if [[ -n "$USD_LIBS" ]]; then
        export PYTHONPATH="$USD_LIBS:$ROOT/src:${PYTHONPATH:-}"
        export LD_LIBRARY_PATH="$USD_LIBS/bin:$USD_LIBS/bin/deps:${LD_LIBRARY_PATH:-}"
        export PXR_PLUGINPATH_NAME="$USD_LIBS/bin/usd:${PXR_PLUGINPATH_NAME:-}"
        exec bash "$ROOT/scripts/run_python.sh" "$@"
    fi
fi

echo "❌ 未检测到 OpenUSD (pxr) Python 环境！" >&2
echo "请选择以下任一方式配置（推荐方式 1，无需 Isaac Sim，30 秒搞定）：" >&2
echo "  方式 1（纯 CPU 生成场景）: pip install -r requirements.txt" >&2
echo "  方式 2（复用本机 Isaac Sim）: export ISAACSIM_PATH=/你的/isaac-sim-4.5.0 路径" >&2
exit 1
