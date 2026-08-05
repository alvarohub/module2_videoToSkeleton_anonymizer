# Skeleton Tracker — distributed video → skeleton system

Multi-camera skeleton tracking over a LAN. The system has exactly **two kinds of
participant**, and everything else is a detail of one of them.

### 1. Trackers — one process per camera

A tracker owns a camera, runs pose detection on it, and streams keypoints (plus
an optional throttled JPEG preview) to the central computer. *How* it detects
poses is an implementation detail; the flavours below are interchangeable and
can be mixed in one installation.

| Flavour                                | Runs on                    | Pose model                          | Docs                                                              |
| -------------------------------------- | -------------------------- | ----------------------------------- | ----------------------------------------------------------------- |
| **browser** `skeleton-tracker/browser-based/` | any laptop with a webcam   | MoveNet · MediaPipe · YOLO (in-page) | [BROWSER_TRACKER.md](skeleton-tracker/browser-based/BROWSER_TRACKER.md) |
| **jetson** `skeleton-tracker/jetson/`  | Jetson Orin, headless      | YOLO pose on the GPU (TensorRT)     | [JETSON_TRACKER.md](skeleton-tracker/jetson/JETSON_TRACKER.md)     |

### 2. The central computer — one per installation

Runs the **hub** (a WebSocket router) and serves the **collector GUI**: one tile
per tracker with video + skeleton overlay, plus per-tracker controls.

Docs: [COLLECTOR_HUB.md](central-collector-machine/COLLECTOR_HUB.md)

```
  TRACKER NODES (one process per camera)          CENTRAL COMPUTER
 ┌─────────────────────────────┐                ┌────────────────────────┐
 │ browser page  ?id=cam-left  │                │                        │
 │ browser page  ?id=cam-right ├── skeletons ──▶│  hub.py  :9000         │
 │                             │    + video     │  (router)              │
 │ jetson_tracker.py --id cam-0│                │        │               │
 │ jetson_tracker.py --id cam-1│◀── commands ───┤        ▼               │
 └─────────────────────────────┘                │  collector GUI  :8090  │
                                                └────────────────────────┘
```

The only contract between the two sides is **WebSocket + JSON**. Trackers never
talk to each other. The transport is identical whether everything runs on one
laptop or across a building — only the `collector` URL in each tracker's config
changes.

## Table of Contents

- [Skeleton Tracker — distributed video → skeleton system](#skeleton-tracker--distributed-video--skeleton-system)
    - [1. Trackers — one process per camera](#1-trackers--one-process-per-camera)
    - [2. The central computer — one per installation](#2-the-central-computer--one-per-installation)
  - [Table of Contents](#table-of-contents)
  - [Repository layout](#repository-layout)
  - [Quick start](#quick-start)
    - [One machine (demo)](#one-machine-demo)
    - [Jetson node](#jetson-node)
    - [Across machines](#across-machines)
  - [What each script does](#what-each-script-does)
  - [Per-tracker configuration](#per-tracker-configuration)
    - [Camera discovery](#camera-discovery)
  - [Install](#install)
    - [Prerequisites](#prerequisites)
    - [Clone](#clone)
    - [One machine](#one-machine)
    - [Multiple machines](#multiple-machines)
  - [Reference documents](#reference-documents)

## Repository layout

```
.
├── README.md                        # you are here
├── start_local_demo.sh              # one-machine demo (hub + tracker server + tabs)
├── stop_local_demo.sh
├── venv.sh                          # shared helper: creates .venv, exports $PY
├── requirements.txt                 # Python deps for the hub (websockets)
│
├── central-collector-machine/       # ── THE CENTRAL COMPUTER ──
│   ├── hub.py                       # WS router :9000 + serves the GUI :8090
│   ├── collector.html/.js/.css      # the GUI (grid of tracker tiles)
│   ├── start_collector.sh
│   ├── start_collector.bat          # Windows launcher for the collector hub
│   └── COLLECTOR_HUB.md             # ▸ implementation details
│
├── skeleton-tracker/                # ── THE TRACKER NODES ──
│   ├── browser-based/               #    flavour 1: browser, any laptop
│   │   ├── index.html / app.js      #    the tracker page (pose + stream)
│   │   ├── tracker_server.py        #    serves the page, persists configs
│   │   ├── start_trackers.sh
│   │   ├── setup.sh                 #    one-time asset download
│   │   ├── headless_yolo_tracker.py #    no-browser variant, same configs
│   │   ├── trackers/                #    per-camera configs
│   │   └── BROWSER_TRACKER.md       # ▸ implementation details
│   │
│   └── jetson/                      #    flavour 2: Jetson Orin, headless
│       ├── jetson_tracker.py        #    one process = one camera
│       ├── start_trackers.sh        #    turnkey: cam-0 + cam-1
│       ├── export_engine.py         #    optional TensorRT build
│       ├── cameras/                 #    per-camera configs
│       ├── notes/                   #    Jetson bring-up + evaluation notes
│       └── JETSON_TRACKER.md        # ▸ implementation details
│
├── docs/
│   ├── ARCHITECTURE.md              # design rationale + message formats
│   └── PoseEstimationModels.md      # model comparison notes
│
└── scripts/
    ├── list_cameras.sh              # enumerate attached cameras
    └── port_guard.sh                # shared port-cleanup helper
```

## Quick start

### One machine (demo)

```bash
./start_local_demo.sh            # collector + cam-left + cam-right, tiled
./start_local_demo.sh cam-left   # one webcam? open a single tracker
```

Creates the virtualenv on first run, downloads tracker assets if missing, starts
the hub and tracker file server, and opens the browser windows. Re-running it
cleans up stale processes from the previous run. Stop with `Ctrl-C` or the
**⏻ Stop servers** button in the GUI.

> Browser trackers must stay **visible** to run at full frame rate — browsers
> throttle hidden tabs to ~1 fps. Keep the tracker and collector windows side by
> side. Headless trackers are immune to this.

### Jetson node

Self-contained and headless: no virtualenv, no browser, no asset downloads. On
the Jetson:

```bash
cd skeleton-tracker/jetson
COLLECTOR=ws://<central-ip>:9000 ./start_trackers.sh    # two cameras: cam-0, cam-1
```

Then open `http://<central-ip>:8090` from any machine to watch and control them.
Details: [JETSON_TRACKER.md](skeleton-tracker/jetson/JETSON_TRACKER.md).

### Across machines

On the **central computer**:

```bash
cd central-collector-machine && ./start_collector.sh
```

On Windows (Command Prompt):

```bat
cd central-collector-machine
start_collector.bat
```

The Windows launcher uses a pre-existing Python environment and does not create
or install one. Configure `PYTHON_EXE` in the script (or set
`COLLECTOR_PYTHON` before running).

On each **browser tracker machine**:

```bash
cd skeleton-tracker/browser-based
./setup.sh                                       # once, downloads models/libs
COLLECTOR=ws://<central-ip>:9000 ./start_trackers.sh
```

Or set `"collector": "ws://<central-ip>:9000"` inside each config file so it
stays authoritative without an env override.

## What each script does

| Script                | Where             | Purpose                                                                              |
| --------------------- | ----------------- | ------------------------------------------------------------------------------------ |
| `start_local_demo.sh` | root              | All-in-one demo on one machine: hub + tracker server + browser windows.              |
| `stop_local_demo.sh`  | root              | Stops demo listeners on ports 9000/8090/8080 for a clean restart.                    |
| `venv.sh`             | root              | Sourced by the others. Ensures `.venv` exists with deps, exports `$PY`.              |
| `scripts/list_cameras.sh` | root          | Enumerates attached cameras so you can fill in config files.                         |
| `start_collector.sh`  | central computer  | Runs `hub.py` and opens the collector GUI.                                           |
| `setup.sh`            | tracker (browser) | One-time download of TF.js, MoveNet, and MediaPipe assets for offline use.           |
| `start_trackers.sh`   | tracker (browser) | Runs `tracker_server.py` and opens tracker tabs. `COLLECTOR=ws://…` overrides the hub.|
| `start_trackers.sh`   | tracker (jetson)  | Launches one headless `jetson_tracker.py` per camera. `COLLECTOR=ws://…` likewise.   |

## Per-tracker configuration

One config file per camera. Each flavour keeps its own, because they describe
different capture stacks:

| Flavour | Config files                                | Selected by                     |
| ------- | ------------------------------------------- | ------------------------------- |
| browser | `skeleton-tracker/browser-based/trackers/<id>.json` | the `?id=` URL parameter |
| jetson  | `skeleton-tracker/jetson/cameras/<id>.json`         | `--id` on the command line |

Common fields: `camera`, `resolution`, `model`, `confidence`, `mirror`,
`collector`, `streamSkeleton`, `streamRaw`. The Jetson flavour adds capture and
inference fields (`fourcc`, `imgsz`, `iou`, `device`, …) — see its own doc.

Precedence: built-in defaults < config file < command-line/URL overrides < live
commands from the collector. The GUI can push runtime changes, **💾 Save
defaults** (writes the file), or **↺ Reset** (reloads it).

Documented templates: `skeleton-tracker/browser-based/trackers/example.json`.

### Camera discovery

```bash
./scripts/list_cameras.sh
```

Or manually — on Linux/Jetson:

```bash
ls -l /dev/video*
v4l2-ctl --list-devices
```

On macOS:

```bash
system_profiler SPCameraDataType | grep "^    [^ ]" | sed "s/://g"
```

Then set the indices in your config files. If cameras appear as `/dev/video0`
and `/dev/video2`, use `"camera": 0` and `"camera": 2` — each USB camera
typically claims two `/dev/video*` nodes, so they are rarely 0 and 1.

## Install

### Prerequisites

- Python 3.9+ available as `python3`
- A modern browser (Chrome/Chromium/Safari)
- Either `curl` or `wget` (used by the browser tracker's `setup.sh`)
- On Ubuntu/Jetson: `python3-venv` and `python3-pip`

```bash
python3 --version
command -v curl || command -v wget
dpkg -l | grep python3-venv || echo "install with: sudo apt install -y python3-venv"
```

### Clone

```bash
git clone https://github.com/alvarohub/Distributed_Camera_Pose_Tracking.git
cd Distributed_Camera_Pose_Tracking
```

### One machine

Nothing extra — the first run creates `.venv` and installs dependencies:

```bash
./start_local_demo.sh
```

### Multiple machines

Run tracker setup once on each browser tracker machine, then start the collector
on the central computer, then the trackers — see
[Across machines](#across-machines) above.

The Jetson node needs **no install step** in this repo: it uses the JetPack
Python that already provides torch, Ultralytics and OpenCV. Only `websockets`
may be missing (`python3 -m pip install --user websockets`).

## Reference documents

| Document                                                                        | Contents                                                        |
| ------------------------------------------------------------------------------- | --------------------------------------------------------------- |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)                                     | Design rationale and the canonical message envelopes.           |
| [docs/PoseEstimationModels.md](docs/PoseEstimationModels.md)                      | Comparison of the pose models available to trackers.            |
| [COLLECTOR_HUB.md](central-collector-machine/COLLECTOR_HUB.md)                    | Hub routing rules, GUI controls, logging.                       |
| [BROWSER_TRACKER.md](skeleton-tracker/browser-based/BROWSER_TRACKER.md)           | Browser tracker internals, assets, per-tracker config.          |
| [JETSON_TRACKER.md](skeleton-tracker/jetson/JETSON_TRACKER.md)                    | Jetson capture/inference pipeline, TensorRT, tuning.            |
| [notes/](skeleton-tracker/jetson/notes/)                                          | Jetson first-boot checklist and upstream evaluation notes.      |
