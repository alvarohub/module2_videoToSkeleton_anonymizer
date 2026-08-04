#!/usr/bin/env python3
"""
jetson_tracker.py — one process, one camera, one skeleton stream.

Native tracker for the Jetson Orin (reComputer Super J3011). No browser, no
virtualenv: it uses the JetPack Python that already has torch/ultralytics/cv2,
runs a YOLO pose model on the GPU, and streams the project's WebSocket JSON
protocol to the central collector hub.

    python3 jetson_tracker.py --id cam-0

Settings come from cameras/<id>.json; any of them can be overridden on the
command line. The collector UI can also change them live over the socket.

Capture follows the settings validated on hardware in
https://github.com/yck011522/jetson_camera_experiments : V4L2 backend, MJPG
pixel format (raw YUYV collapses to a few FPS at 720p+ over USB), and
Ultralytics `track()` with ByteTrack so person ids persist across frames.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:
    import cv2
    import websockets
    from websockets.exceptions import ConnectionClosed
    from ultralytics import YOLO
except ImportError as exc:  # pragma: no cover - startup guidance
    raise SystemExit(
        f"Missing dependency: {exc.name}.\n"
        "This script expects the JetPack Python that already runs Ultralytics.\n"
        "Only 'websockets' is normally missing:  python3 -m pip install --user websockets"
    ) from exc


HERE = Path(__file__).resolve().parent
CAMERAS_DIR = HERE / "cameras"
MODELS_DIR = HERE / "models"
LOGS_DIR = HERE / "logs"

STATUS_INTERVAL = 1.0

# COCO-17, the layout every YOLO*-pose model emits.
KEYPOINT_NAMES = [
    "nose", "left_eye", "right_eye", "left_ear", "right_ear",
    "left_shoulder", "right_shoulder", "left_elbow", "right_elbow",
    "left_wrist", "right_wrist", "left_hip", "right_hip",
    "left_knee", "right_knee", "left_ankle", "right_ankle",
]

CONNECTIONS = [
    [0, 1], [0, 2], [1, 3], [2, 4],
    [5, 6], [5, 7], [7, 9], [6, 8], [8, 10],
    [5, 11], [6, 12], [11, 12],
    [11, 13], [13, 15], [12, 14], [14, 16],
]

# TensorRT engine first: ~+60% FPS at 1080p on the Orin, .pt is the fallback.
WEIGHTS = {
    "yolo11": ["yolo11n-pose.engine", "yolo11n-pose.pt"],
    "yolov8": ["yolov8n-pose.engine", "yolov8n-pose.pt"],
}


# ── Model / camera helpers ────────────────────────────────────────────────────
def resolve_weights(model: str) -> str:
    """Accept a family name ('yolo11') or an explicit path to a .engine/.pt."""
    if model not in WEIGHTS:
        return model
    for name in WEIGHTS[model]:
        local = MODELS_DIR / name
        if local.exists():
            return str(local)
        sibling = HERE / name
        if sibling.exists():
            return str(sibling)
    return WEIGHTS[model][-1]  # let Ultralytics fetch the .pt on first run


def family_of(weights: str) -> str:
    stem = Path(weights).name.lower()
    return "yolov8" if stem.startswith("yolov8") else "yolo11"


def camera_source(spec: Any) -> Any:
    if spec is None or spec == "":
        return 0
    if isinstance(spec, int):
        return spec
    text = str(spec)
    return int(text) if text.isdigit() else text


def fourcc_to_str(code: float) -> str:
    packed = int(code)
    return "".join(chr((packed >> (8 * i)) & 0xFF) for i in range(4))


class Grabber(threading.Thread):
    """Camera reader that keeps only the newest frame.

    V4L2 queues frames, so a slower inference loop would drift further and
    further behind live. Draining in a thread keeps latency flat instead.
    """

    daemon = True

    def __init__(self, source: Any, width: int, height: int, fps: float, fourcc: str):
        super().__init__(name="grabber")
        self.source, self.width, self.height = source, width, height
        self.fps, self.fourcc = fps, fourcc
        self._frame = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.cap = self._open()
        self.actual_width = int(self.cap.get(cv2.CAP_PROP_FRAME_WIDTH) or width)
        self.actual_height = int(self.cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or height)
        self.actual_fps = float(self.cap.get(cv2.CAP_PROP_FPS) or 0.0)
        self.actual_fourcc = fourcc_to_str(self.cap.get(cv2.CAP_PROP_FOURCC))
        self.read_failures = 0

    def _open(self):
        cap = cv2.VideoCapture(self.source, cv2.CAP_V4L2)
        if not cap.isOpened():
            cap = cv2.VideoCapture(self.source)
        if not cap.isOpened():
            raise RuntimeError(f"could not open camera {self.source!r}")
        if len(self.fourcc) == 4:
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*self.fourcc))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
        cap.set(cv2.CAP_PROP_FPS, self.fps)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return cap

    def run(self) -> None:
        while not self._stop.is_set():
            ok, frame = self.cap.read()
            if not ok or frame is None:
                self.read_failures += 1
                time.sleep(0.02)
                continue
            with self._lock:
                self._frame = frame

    def latest(self):
        with self._lock:
            frame, self._frame = self._frame, None
        return frame

    def close(self) -> None:
        self._stop.set()
        self.join(timeout=1.0)
        self.cap.release()


# ── Tracker state ─────────────────────────────────────────────────────────────
@dataclass
class TrackerState:
    tracker_id: str
    config_path: Path
    config: dict[str, Any]
    weights: str
    model: Any
    width: int
    height: int
    capture_fps: float
    fourcc: str
    imgsz: int
    confidence: float
    iou: float
    tracker_yaml: str
    device: Any
    half: bool
    mirror: bool
    collector: str
    stream_skeleton: bool
    stream_raw: bool
    preview_width: int
    preview_fps: float

    fps: int = 0
    people_count: int = 0
    inference_ms: float = 0.0
    logging: bool = False
    log_path: str = ""
    _log_file: Any = field(default=None, repr=False)

    @property
    def model_name(self) -> str:
        return family_of(self.weights)

    @classmethod
    def create(cls, tracker_id: str, overrides: dict[str, Any]) -> "TrackerState":
        config_path = CAMERAS_DIR / f"{tracker_id}.json"
        if not config_path.exists():
            raise SystemExit(f"missing config: {config_path}")
        config = json.loads(config_path.read_text(encoding="utf-8"))
        config.update({k: v for k, v in overrides.items() if v is not None})
        res = config.get("resolution") or {}
        weights = resolve_weights(str(config.get("model") or "yolo11"))
        print(f"▸ [{tracker_id}] loading {weights}")
        return cls(
            tracker_id=tracker_id,
            config_path=config_path,
            config=config,
            weights=weights,
            model=YOLO(weights),
            width=int(res.get("width") or 1280),
            height=int(res.get("height") or 720),
            capture_fps=float(config.get("captureFps") or 30),
            fourcc=str(config.get("fourcc") or "MJPG"),
            imgsz=int(config.get("imgsz") or 640),
            confidence=float(config.get("confidence") or 0.3),
            iou=float(config.get("iou") or 0.7),
            tracker_yaml=str(config.get("tracker") or "bytetrack.yaml"),
            device=config.get("device", 0),
            half=bool(config.get("half", True)),
            mirror=bool(config.get("mirror", False)),
            collector=str(config.get("collector") or "ws://localhost:9000"),
            stream_skeleton=bool(config.get("streamSkeleton", True)),
            stream_raw=bool(config.get("streamRaw", True)),
            preview_width=int(config.get("previewWidth") or 640),
            preview_fps=float(config.get("previewFps") or 10),
        )

    def infer(self, frame):
        """Ultralytics tracking call. `half` only applies to .pt (baked into engines)."""
        kwargs = dict(
            persist=True,
            tracker=self.tracker_yaml,
            conf=self.confidence,
            iou=self.iou,
            imgsz=self.imgsz,
            device=self.device,
            verbose=False,
        )
        if self.weights.endswith(".pt") and self.half:
            kwargs["half"] = True
        return self.model.track(frame, **kwargs)[0]

    def set_model(self, model: str) -> None:
        weights = resolve_weights(model)
        if weights == self.weights:
            return
        print(f"▸ [{self.tracker_id}] switching model to {weights}")
        self.weights = weights
        self.model = YOLO(weights)

    def current_config(self) -> dict[str, Any]:
        return {
            "tracker_id": self.tracker_id,
            "camera": self.config.get("camera"),
            "resolution": {"width": self.width, "height": self.height},
            "fourcc": self.fourcc,
            "captureFps": self.capture_fps,
            "model": self.model_name,
            "weights": Path(self.weights).name,
            "imgsz": self.imgsz,
            "confidence": self.confidence,
            "iou": self.iou,
            "mirror": self.mirror,
            "collector": self.collector,
            "streamSkeleton": self.stream_skeleton,
            "streamRaw": self.stream_raw,
        }

    def save_defaults(self) -> str:
        self.config.update(self.current_config())
        self.config.pop("weights", None)
        self.config_path.write_text(json.dumps(self.config, indent=2) + "\n", encoding="utf-8")
        return f"cameras/{self.tracker_id}.json"

    def reset_to_defaults(self) -> None:
        """Re-read the file. Only runtime-tunable fields; capture settings need a restart."""
        self.config = json.loads(self.config_path.read_text(encoding="utf-8"))
        self.confidence = float(self.config.get("confidence") or 0.3)
        self.iou = float(self.config.get("iou") or 0.7)
        self.mirror = bool(self.config.get("mirror", False))
        self.stream_skeleton = bool(self.config.get("streamSkeleton", True))
        self.stream_raw = bool(self.config.get("streamRaw", True))
        self.set_model(str(self.config.get("model") or "yolo11"))

    # ── skeleton logging (JSONL, one frame per line) ─────────────────────────
    def start_logging(self, label: str) -> str:
        self.stop_logging()
        LOGS_DIR.mkdir(exist_ok=True)
        safe = "".join(c for c in label if c.isalnum() or c in "-_") or "session"
        self.log_path = str(LOGS_DIR / f"{safe}_{self.tracker_id}.jsonl")
        self._log_file = open(self.log_path, "w", encoding="utf-8")
        self.logging = True
        return self.log_path

    def write_log(self, payload: dict[str, Any]) -> None:
        if self._log_file:
            self._log_file.write(json.dumps(payload, separators=(",", ":")) + "\n")

    def stop_logging(self) -> None:
        if self._log_file:
            self._log_file.close()
            self._log_file = None
        self.logging = False

    def discard_log(self) -> None:
        path = self.log_path
        self.stop_logging()
        if path:
            Path(path).unlink(missing_ok=True)
        self.log_path = ""


def poses_from_result(result: Any) -> list[dict[str, Any]]:
    if result.keypoints is None or result.keypoints.xy is None:
        return []
    xy = result.keypoints.xy.cpu().numpy()
    conf = result.keypoints.conf.cpu().numpy() if result.keypoints.conf is not None else None
    ids = None
    if result.boxes is not None and result.boxes.id is not None:
        ids = result.boxes.id.int().cpu().tolist()

    poses = []
    for person_idx, points in enumerate(xy):
        keypoints = [
            {
                "x": round(float(p[0]), 1),
                "y": round(float(p[1]), 1),
                "z": 0,
                "score": round(float(conf[person_idx][k]) if conf is not None else 1.0, 3),
            }
            for k, p in enumerate(points)
        ]
        track_id = ids[person_idx] if ids and person_idx < len(ids) else person_idx
        poses.append({"id": track_id, "keypoints": keypoints})
    return poses


def jpeg_data_uri(frame, target_width: int) -> str:
    h, w = frame.shape[:2]
    if target_width and w > target_width:
        frame = cv2.resize(frame, (target_width, max(1, round(h * target_width / w))))
    ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 50])
    return "data:image/jpeg;base64," + base64.b64encode(buf).decode("ascii") if ok else ""


# ── WebSocket protocol ────────────────────────────────────────────────────────
async def send_json(ws, payload: dict[str, Any]) -> None:
    await ws.send(json.dumps(payload, separators=(",", ":")))


async def ack(ws, state: TrackerState, request_id: Any, ok: bool, details: str = "") -> None:
    await send_json(ws, {"type": "ack", "tracker_id": state.tracker_id,
                         "request_id": request_id, "ok": ok, "details": details})


async def send_config(ws, state: TrackerState, request_id: Any = None) -> None:
    await send_json(ws, {"type": "config", "tracker_id": state.tracker_id,
                         "request_id": request_id, "config": state.current_config()})


async def send_status(ws, state: TrackerState) -> None:
    await send_json(ws, {
        "type": "status",
        "tracker_id": state.tracker_id,
        "model": state.model_name,
        "fps": state.fps,
        "people_count": state.people_count,
        "inference_ms": round(state.inference_ms, 1),
        "streaming": state.stream_raw,
        "streaming_skeleton": state.stream_skeleton,
        "logging": state.logging,
        "log_path": state.log_path,
    })


async def handle_command(ws, state: TrackerState, msg: dict[str, Any]) -> None:
    command = msg.get("command")
    args = msg.get("args") or {}
    request_id = msg.get("request_id")
    try:
        if command == "ping":
            await ack(ws, state, request_id, True, "pong")
        elif command == "get_status":
            await send_status(ws, state)
            await ack(ws, state, request_id, True)
        elif command == "get_config":
            await send_config(ws, state, request_id)
            await ack(ws, state, request_id, True)
        elif command == "set_confidence":
            state.confidence = float(args.get("confidence", state.confidence))
            await ack(ws, state, request_id, True, f"conf={state.confidence:.2f}")
        elif command == "set_model":
            state.set_model(str(args.get("model") or state.model_name))
            await send_config(ws, state, request_id)
            await ack(ws, state, request_id, True, f"model={state.model_name}")
        elif command == "set_config":
            partial = args.get("config") or args
            if "confidence" in partial:
                state.confidence = float(partial["confidence"])
            if "mirror" in partial:
                state.mirror = bool(partial["mirror"])
            if "streamSkeleton" in partial:
                state.stream_skeleton = bool(partial["streamSkeleton"])
            if "streamRaw" in partial:
                state.stream_raw = bool(partial["streamRaw"])
            if "model" in partial:
                state.set_model(str(partial["model"]))
            await send_config(ws, state, request_id)
            await ack(ws, state, request_id, True, "applied (runtime)")
        elif command in ("start_skeleton", "stop_skeleton"):
            state.stream_skeleton = command == "start_skeleton"
            await ack(ws, state, request_id, True)
        elif command in ("start_video", "stop_video"):
            state.stream_raw = command == "start_video"
            await ack(ws, state, request_id, True)
        elif command == "start_logging":
            path = state.start_logging(str(args.get("session_label") or "session"))
            await send_status(ws, state)
            await ack(ws, state, request_id, True, f"logging started → {path}")
        elif command == "stop_logging":
            state.stop_logging()
            await send_status(ws, state)
            await ack(ws, state, request_id, True, "logging paused")
        elif command == "save_logging":
            path = state.log_path
            state.stop_logging()
            await send_status(ws, state)
            await ack(ws, state, request_id, True, f"logging saved → {path}")
        elif command == "discard_logging":
            state.discard_log()
            await send_status(ws, state)
            await ack(ws, state, request_id, True, "logging discarded")
        elif command == "save_defaults":
            path = state.save_defaults()
            await send_config(ws, state, request_id)
            await ack(ws, state, request_id, True, f"saved → {path}")
        elif command == "reset_to_defaults":
            state.reset_to_defaults()
            await send_config(ws, state, request_id)
            await ack(ws, state, request_id, True, "reset to saved defaults")
        else:
            await ack(ws, state, request_id, False, f"unknown command: {command}")
    except Exception as exc:  # surface command errors in the collector UI
        await ack(ws, state, request_id, False, str(exc))


async def command_reader(ws, state: TrackerState) -> None:
    async for raw in ws:
        try:
            msg = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if msg.get("type") == "command":
            await handle_command(ws, state, msg)


# ── Main loop ─────────────────────────────────────────────────────────────────
async def session(ws, state: TrackerState, grabber: Grabber) -> None:
    await send_json(ws, {
        "type": "hello", "role": "tracker", "tracker_id": state.tracker_id,
        "model": state.model_name,
        "resolution": {"width": grabber.actual_width, "height": grabber.actual_height},
    })
    await send_config(ws, state)
    reader = asyncio.create_task(command_reader(ws, state))
    print(f"▸ [{state.tracker_id}] connected to {state.collector}")

    frame_id = 0
    start = time.time()
    last_video = last_status = last_report = 0.0
    fps_frames, fps_start = 0, time.time()

    try:
        while not reader.done():
            frame = grabber.latest()
            if frame is None:
                await asyncio.sleep(0.002)
                continue
            if state.mirror:
                frame = cv2.flip(frame, 1)

            result = await asyncio.to_thread(state.infer, frame)
            poses = poses_from_result(result)
            state.people_count = len(poses)
            state.inference_ms = float(result.speed.get("inference", 0.0))
            now = time.time()

            payload = {
                "type": "skeleton_frame",
                "tracker_id": state.tracker_id,
                "frame_id": frame_id,
                "ts_unix_ms": int(now * 1000),
                "t": round(now - start, 3),
                "model": state.model_name,
                "connections": CONNECTIONS,
                "keypoint_names": KEYPOINT_NAMES,
                "min_confidence": state.confidence,
                "resolution": {"width": grabber.actual_width, "height": grabber.actual_height},
                "people": poses,
            }
            if state.stream_skeleton:
                await send_json(ws, payload)
            if state.logging:
                state.write_log(payload)

            if state.stream_raw and now - last_video >= 1.0 / max(state.preview_fps, 1):
                last_video = now
                await send_json(ws, {
                    "type": "video_frame",
                    "tracker_id": state.tracker_id,
                    "frame_id": frame_id,
                    "ts_unix_ms": int(now * 1000),
                    "jpeg": jpeg_data_uri(frame, state.preview_width),
                })

            fps_frames += 1
            if now - fps_start >= 1.0:
                state.fps, fps_frames, fps_start = fps_frames, 0, now
            if now - last_status >= STATUS_INTERVAL:
                last_status = now
                await send_status(ws, state)
            if now - last_report >= 10.0:
                last_report = now
                print(f"  [{state.tracker_id}] {state.fps} fps · "
                      f"{state.inference_ms:.1f} ms infer · {state.people_count} people")
            frame_id += 1
        await reader
    finally:
        reader.cancel()


async def run(state: TrackerState) -> None:
    grabber = Grabber(camera_source(state.config.get("camera")),
                      state.width, state.height, state.capture_fps, state.fourcc)
    grabber.start()
    print(f"▸ [{state.tracker_id}] camera {state.config.get('camera')!r} → "
          f"{grabber.actual_width}x{grabber.actual_height} {grabber.actual_fourcc} "
          f"@ {grabber.actual_fps:.0f} fps")
    try:
        while True:
            try:
                async with websockets.connect(state.collector, max_size=None) as ws:
                    await session(ws, state, grabber)
            except (ConnectionClosed, OSError) as exc:
                print(f"⚠ [{state.tracker_id}] collector unreachable ({exc}); retrying in 2s")
                await asyncio.sleep(2)
    finally:
        state.stop_logging()
        grabber.close()


def main() -> None:
    p = argparse.ArgumentParser(description="Jetson native skeleton tracker (one camera)")
    p.add_argument("--id", required=True, help="tracker id, matching cameras/<id>.json")
    p.add_argument("--camera", help="override camera index or /dev/video path")
    p.add_argument("--collector", help="override hub URL, e.g. ws://192.168.1.50:9000")
    p.add_argument("--model", help="'yolo11', 'yolov8', or a path to a .engine/.pt")
    p.add_argument("--imgsz", type=int, help="inference size (must match the TensorRT engine)")
    p.add_argument("--conf", type=float, dest="confidence")
    p.add_argument("--no-video", action="store_true", help="skeletons only, no JPEG preview")
    args = p.parse_args()

    overrides: dict[str, Any] = {
        "camera": args.camera, "collector": args.collector, "model": args.model,
        "imgsz": args.imgsz, "confidence": args.confidence,
    }
    if args.no_video:
        overrides["streamRaw"] = False

    state = TrackerState.create(args.id, overrides)
    try:
        asyncio.run(run(state))
    except KeyboardInterrupt:
        print(f"\n▸ [{state.tracker_id}] stopped")


if __name__ == "__main__":
    main()
