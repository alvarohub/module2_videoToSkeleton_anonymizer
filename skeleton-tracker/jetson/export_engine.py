#!/usr/bin/env python3
"""
export_engine.py — build a TensorRT engine on the Jetson (one-time, per device).

Engines are device- and JetPack-specific, so they must be built here, not
copied from another machine. `imgsz` is baked in and must match the tracker's.

    python3 export_engine.py                 # yolo11n-pose.pt -> models/yolo11n-pose.engine
    python3 export_engine.py --imgsz 960
"""
import argparse
import shutil
from pathlib import Path

from ultralytics import YOLO

HERE = Path(__file__).resolve().parent
MODELS_DIR = HERE / "models"


def main() -> None:
    p = argparse.ArgumentParser(description="Export a YOLO pose model to TensorRT")
    p.add_argument("--model", default="yolo11n-pose.pt")
    p.add_argument("--imgsz", type=int, default=640)
    p.add_argument("--half", action="store_true", default=True)
    args = p.parse_args()

    MODELS_DIR.mkdir(exist_ok=True)
    print(f"▸ exporting {args.model} at imgsz={args.imgsz} (this takes several minutes)")
    engine = Path(YOLO(args.model).export(format="engine", imgsz=args.imgsz,
                                          half=args.half, device=0))
    target = MODELS_DIR / engine.name
    if engine.resolve() != target.resolve():
        shutil.move(str(engine), target)
    print(f"✓ {target}")
    print("  The tracker picks this up automatically; keep imgsz in cameras/*.json in sync.")


if __name__ == "__main__":
    main()
