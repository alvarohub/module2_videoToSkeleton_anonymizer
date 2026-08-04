# Jetson tracker node (headless, turnkey)

A **tracker node**: native processes, one per camera, running YOLO pose on the
Jetson GPU and streaming skeletons to the central computer over WebSocket.

No browser, no virtualenv, no asset downloads. This folder is self-contained and
assumes the machine already runs Ultralytics — the state validated in
[jetson_camera_experiments](https://github.com/yck011522/jetson_camera_experiments).

For the browser flavour see
[../browser-based/BROWSER_TRACKER.md](../browser-based/BROWSER_TRACKER.md); for
the system overview see the [root README](../../README.md). Hardware bring-up
and evaluation notes live in [notes/](notes/).

```
 Jetson Orin (this folder)                     central computer
 ┌───────────────────────────┐                 ┌────────────────────────┐
 │ jetson_tracker.py --id cam-0 ──┐            │ hub.py :9000           │
 │ jetson_tracker.py --id cam-1 ──┼── WS/JSON ─▶  (router)              │
 │                            ◀───┼── commands ─┤ collector UI :8090    │
 └───────────────────────────┘                 └────────────────────────┘
```

## Run

```bash
COLLECTOR=ws://<central-ip>:9000 ./start_trackers.sh
```

That is the turnkey command: two headless trackers, `cam-0` and `cam-1`. Then
open `http://<central-ip>:8090` from any machine to watch and control them.

```bash
./start_trackers.sh cam-0              # one camera only
PYTHON=/path/to/python3 ./start_trackers.sh   # if python3 is not the JetPack one
```

Set `"collector"` inside each `cameras/<id>.json` to skip the env var.

## Cameras

`cameras/cam-0.json` and `cameras/cam-1.json`. Ship as-is except for `camera`
and `collector`.

| Field                                | Meaning                                                                            |
| ------------------------------------ | ---------------------------------------------------------------------------------- |
| `camera`                             | V4L2 index (`0`) or path (`/dev/video0`). See `../../scripts/list_cameras.sh`.     |
| `resolution`, `fourcc`, `captureFps` | Requested capture. Keep `MJPG`: raw YUYV collapses to a few FPS at 720p+ over USB. |
| `model`                              | `yolo11` / `yolov8`, or an explicit `.engine` / `.pt` path.                        |
| `imgsz`                              | Inference size. Must match the TensorRT engine if one is used.                     |
| `confidence`, `iou`                  | Detection thresholds.                                                              |
| `tracker`                            | ByteTrack config — this is what gives persistent person ids.                       |
| `device`, `half`                     | GPU index; `half` is FP16 for `.pt` (engines bake it in).                          |
| `mirror`                             | Flip horizontally.                                                                 |
| `streamSkeleton`, `streamRaw`        | What goes on the wire. Turn `streamRaw` off to save bandwidth.                     |
| `previewWidth`, `previewFps`         | Throttling for the JPEG preview only; skeletons are unaffected.                    |

Two USB cameras usually enumerate as `/dev/video0` and `/dev/video2` (each
device claims two nodes), which is why `cam-1` defaults to index `2`.

## TensorRT (optional, ~+60% FPS at 1080p)

```bash
python3 export_engine.py --imgsz 640
```

Writes `models/yolo11n-pose.engine`, which the tracker then prefers over the
`.pt` automatically. Engines are device-specific — build them on this machine.

## Recording

The collector UI's logging buttons write JSONL here under `logs/`, one skeleton
frame per line, on the Jetson itself (no round trip through the network).

## Notes

- Keypoint coordinates are in **actual capture pixels**, reported alongside each
  frame in `resolution`, so the collector scales correctly even when the camera
  negotiates something other than what was requested.
- A grabber thread keeps only the newest frame. Without it the V4L2 queue makes
  latency grow whenever inference is slower than the camera.
- Before a session: `sudo nvpmodel -m 0 && sudo jetson_clocks`.
