#!/bin/bash
set -eu
cd "$(dirname "$0")"
state=${XIAOMO_STATE:-"$HOME/Library/Application Support/XiaoMo"}
export HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1
exec "${XIAOMO_PYTHON:-$state/runtime/bin/python}" -B -u train.py
