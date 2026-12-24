#!/bin/bash
# Core tests. PYTHON must have pyicloud, PYTHONPATH pyfuse3 and trio (or install python3-pyfuse3).
cd "$(dirname "$0")/.."
PYTHON="${PYTHON:-/opt/linux-icloud-drive/venv/bin/python}"
exec systemd-run --user --scope -q -p MemoryMax=2G -p MemorySwapMax=0 timeout 100 \
  env PYTHONDONTWRITEBYTECODE=1 "$PYTHON" -m unittest -v ${@:-tests.test_core}
