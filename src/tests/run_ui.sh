#!/bin/bash
# Isolated UI screenshots: own D-Bus session, memory capped at 2 GB, no swap, at least 4 GB free.
# Usage: [SHOT_LANG=en] tests/run_ui.sh OUT_DIR light|dark signin|wrong|code|main|offline
cd "$(dirname "$0")/.."
[ "$(awk '/MemAvailable/{print int($2/1048576)}' /proc/meminfo)" -ge 4 ] || { echo "less than 4 GB free" >&2; exit 1; }
PYTHON="${PYTHON:-/opt/linux-icloud-drive/venv/bin/python}"
exec systemd-run --user --scope -q -p MemoryMax=2G -p MemorySwapMax=0 dbus-run-session -- \
  env PYTHONDONTWRITEBYTECODE=1 GTK_A11Y=none LANGUAGE="${SHOT_LANG:-pl}" timeout 25 "$PYTHON" tests/shots.py "$@"
