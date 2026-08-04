#!/bin/bash
# ─────────────────────────────────────────────────────────────────────────────
# start_trackers.sh — turnkey launcher for the Jetson tracker node.
#
# Starts one headless process per camera. Each reads cameras/<id>.json and
# streams skeletons to the central collector hub over WebSocket. No browser and
# no virtualenv: this uses the JetPack Python that already runs Ultralytics.
#
# Usage:
#   ./start_trackers.sh                                   # cam-0 + cam-1
#   ./start_trackers.sh cam-0                              # just one
#   COLLECTOR=ws://192.168.1.50:9000 ./start_trackers.sh   # point at the hub
#
# Ctrl-C stops every tracker.
# ─────────────────────────────────────────────────────────────────────────────
set -u

cd "$(cd "$(dirname "$0")" && pwd)"

PYTHON="${PYTHON:-python3}"

require_module() {
  "$PYTHON" -c "import $1" 2>/dev/null && return 0
  echo ""
  echo "✗ '$PYTHON' cannot import $1."
  echo "  $2"
  exit 1
}

require_module cv2 "Use the JetPack Python that has OpenCV, or set PYTHON=/path/to/python3."
require_module ultralytics "Install it the way you did for jetson_camera_experiments (do NOT pull torch from PyPI on a Jetson)."
require_module websockets "python3 -m pip install --user websockets"

TRACKER_IDS=("$@")
if [ ${#TRACKER_IDS[@]} -eq 0 ]; then
  TRACKER_IDS=(cam-0 cam-1)
fi

EXTRA=()
if [ -n "${COLLECTOR:-}" ]; then
  EXTRA+=(--collector "$COLLECTOR")
fi

for id in "${TRACKER_IDS[@]}"; do
  if [ ! -f "cameras/${id}.json" ]; then
    echo "✗ Missing config: cameras/${id}.json"
    exit 1
  fi
done

if ! "$PYTHON" -c "import torch,sys; sys.exit(0 if torch.cuda.is_available() else 1)" 2>/dev/null; then
  echo "⚠ CUDA not visible to torch — inference will fall back to CPU and be slow."
fi

echo "▸ Jetson trackers: ${TRACKER_IDS[*]}"
echo "  Collector: ${COLLECTOR:-from each cameras/<id>.json}"
echo "  Tip: sudo nvpmodel -m 0 && sudo jetson_clocks   (max clocks before a session)"
echo "  Press Ctrl-C to stop."
echo ""

PIDS=()
cleanup() {
  echo ""
  echo "Stopping Jetson trackers..."
  for pid in "${PIDS[@]}"; do kill "$pid" 2>/dev/null || true; done
  wait 2>/dev/null || true
  exit 0
}
trap cleanup INT TERM

for id in "${TRACKER_IDS[@]}"; do
  "$PYTHON" jetson_tracker.py --id "$id" "${EXTRA[@]+"${EXTRA[@]}"}" &
  PIDS+=($!)
done

wait
