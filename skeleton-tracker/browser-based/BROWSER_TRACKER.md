# Browser-based tracker

A **tracker node** flavour: one browser tab per webcam. Each tab grabs a camera,
runs pose detection locally (MoveNet 17-pt 2D, MediaPipe BlazePose 33-pt 3D, or
YOLO pose), draws the result on its own canvas, and streams skeleton frames (and
optionally raw JPEG frames) to the collector hub over WebSocket.

Runs on any laptop or desktop with a webcam. For the GPU/headless flavour see
[../jetson/JETSON_TRACKER.md](../jetson/JETSON_TRACKER.md); for the system
overview see the [root README](../../README.md).

## Contents

| File                                 | Purpose                                                                        |
| ------------------------------------ | ------------------------------------------------------------------------------ |
| `index.html`, `app.js`, `style.css`  | The browser tracker UI + pose inference + streaming                            |
| `tracker_server.py`                  | Static file server (+ `POST /api/save-config` to persist `trackers/<id>.json`) |
| `setup.sh`                           | One-time download of TF.js, MoveNet, and MediaPipe assets (offline-capable)    |
| `start_trackers.sh`                  | Serve the page and open tracker tabs                                           |
| `headless_yolo_tracker.py`           | No-browser variant of this node: same `trackers/<id>.json`, YOLO via Python    |
| `start_trackers_YOLO_headless.sh`    | Launcher for the headless variant                                              |
| `requirements-headless-yolo.txt`     | Extra Python deps for the headless variant only                                |
| `trackers/`                          | Per-tracker config files; `example.json` is a documented template              |
| `lib/`, `model/`, `model-mediapipe/` | Downloaded runtime + model assets                                              |

> The headless variant runs YOLO pose on this machine's CPU/GPU without a
> browser tab, reusing the same config files. On a Jetson use
> [../jetson/](../jetson/) instead — it is tuned for that hardware and does not
> depend on this repo's virtualenv.

## Install

Use this once on each tracker machine.

### 1) Prerequisites

- Python 3.9+ available as `python3`
- A modern browser with camera permissions (Chrome/Chromium recommended)
- Network access to the collector machine (`ws://<collector-ip>:9000`)
- Either `curl` or `wget` installed (used by `setup.sh`)

Quick checks:

```bash
python3 --version
command -v curl || command -v wget
```

### 2) Get the project

```bash
git clone https://github.com/alvarohub/Distributed_Camera_Pose_Tracking.git
cd Distributed_Camera_Pose_Tracking/skeleton-tracker/browser-based
```

### 3) Download tracker runtime assets

```bash
./setup.sh
```

This fetches and stores local copies of TensorFlow.js, MoveNet, MediaPipe, and
ONNX Runtime assets used by the browser tracker.

### 4) Verify install

```bash
test -f lib/tf.min.js && echo "tf.js ok"
test -f model/model.json && echo "movenet ok"
test -f lib/onnxruntime-web/ort.min.js && echo "onnxruntime ok"
```

## Run

```bash
./setup.sh            # once: download libraries + models
./start_trackers.sh   # serve on :8080 and open tracker tabs (cam-left, cam-right)
```

Point trackers at a remote hub:

```bash
COLLECTOR=ws://192.168.1.50:9000 ./start_trackers.sh
```

…or set `"collector"` in each `trackers/<id>.json` (the file stays authoritative).

Open a specific tracker directly: `http://localhost:8080/?id=cam-left`.

## Per-tracker config

Selected by the `?id=` URL parameter → `trackers/<id>.json`. Grouped into
**camera** / **processing** / **communication**; see `trackers/example.json` for
the full field documentation.

`camera` accepts a **label substring** (preferred — stable across replugs), an
exact `deviceId`, or a numeric index. If it doesn't match, the tracker falls
back to the first camera and warns in the console.

### OS Camera mapping (where to put bounds and `/dev/video*`)

Put camera selection in each tracker config file:

- `trackers/cam-left.json` → set its `"camera"` value
- `trackers/cam-right.json` → set its `"camera"` value

Discover cameras first depending on your OS:

**On Linux/Jetson:**

```bash
ls -l /dev/video*
v4l2-ctl --list-devices
```

**On macOS:**

```bash
system_profiler SPCameraDataType | grep "^    [^ ]" | sed "s/://g"
```

If your Linux cameras appear as `/dev/video0` and `/dev/video2`, set:

```json
"camera": 0
```

in `trackers/cam-left.json`, and:

```json
"camera": 2
```

in `trackers/cam-right.json`.

Important:

- Use the numeric part of `/dev/videoN` as the index (`N`).
- Browser camera ordering can change after reconnect/reboot; if that happens,
  switch to a label substring (for example `"camera": "Logitech"`) to make the
  selection more stable.

Quick test run:

```bash
COLLECTOR=ws://<collector-ip>:9000 ./start_trackers.sh cam-left cam-right
```

Precedence: defaults < config file < URL params < live collector commands. The
collector can apply runtime changes, **save** them back to the file (via
`tracker_server.py`), or **reset** to the saved file.

## Streaming flags

- `streamSkeleton` — send computed keypoints to the collector
- `streamRaw` — send throttled raw JPEG frames (so the collector can show video
  behind the skeleton)

Both are toggleable live from the collector (per-tile **Skel** / **Raw**), and
persisted with **Save defaults**.

## Notes

- Keep the tracker tab **visible** for full frame rate; browsers throttle hidden
  tabs to ~1 fps. The detect loop still runs while hidden, just slowly.
- Logging to disk (NDJSON) is stubbed (`start_logging` / `stop_logging` ack but
  don't yet write files). The recommended format is NDJSON as the raw log, with
  CSV as a derived export.

Machine-to-machine design notes: [../../docs/ARCHITECTURE.md](../../docs/ARCHITECTURE.md).
