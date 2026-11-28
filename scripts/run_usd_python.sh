#!/usr/bin/env bash
set -eo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
USD_LIBS="/home/mok/Documents/isaac/isaacsim4.5/isaac-sim-standalone-4.5.0-linux-x86_64/extscache/omni.usd.libs-1.0.1+d02c707b.lx64.r.cp310"
export PYTHONPATH="$USD_LIBS:${PYTHONPATH:-}"
export LD_LIBRARY_PATH="$USD_LIBS/bin:$USD_LIBS/bin/deps:${LD_LIBRARY_PATH:-}"
export PXR_PLUGINPATH_NAME="$USD_LIBS/bin/usd:${PXR_PLUGINPATH_NAME:-}"
exec bash "$ROOT/scripts/run_python.sh" "$@"
