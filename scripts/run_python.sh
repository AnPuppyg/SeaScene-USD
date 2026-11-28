#!/usr/bin/env bash
set -eo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export ISAACSIM_PATH="/home/mok/Documents/isaac/isaacsim4.5/isaac-sim-standalone-4.5.0-linux-x86_64"
source "$ISAACSIM_PATH/setup_conda_env.sh"
export PYTHONPATH="$ROOT/src:/home/mok/Documents/isaac/MarineGym:${PYTHONPATH:-}"
export MPLBACKEND=Agg
export MPLCONFIGDIR=/tmp/usd_matplotlib
export PYTHONDONTWRITEBYTECODE=1
cd "$ROOT"
exec /home/mok/miniconda3/envs/marinegym45/bin/python "$@"
