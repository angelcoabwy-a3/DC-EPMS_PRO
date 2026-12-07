"""Encode the cinematic frames for the web and publish them (polish P4-C).

Takes the PNG frames rendered by build_campus_scene.py and writes:

  frontend/assets/video/campus_loop.mp4          H.264, yuv420p, faststart, no audio
  frontend/assets/video/campus_loop_poster.webp  first frame (same as the last: seamless loop)
  frontend/assets/video/manifest.json            what the landing reads before showing the film

Size budget: the repo refuses files over 1024 KB (pre-commit
check-added-large-files), so the MP4 must stay under BUDGET_KB. The
script lowers quality step by step (CRF) until it fits and fails if it
cannot. H.264 is used because every browser and the iPhone play it.

ffmpeg comes from the imageio-ffmpeg package when installed
(``pip install imageio-ffmpeg``), else from PATH.

Usage:
    python scripts/cinematic/encode_web.py --frames build/cinematic/frames --fps 30 \\
        [--engine eevee] [--blender "5.0.1"] [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "frontend" / "assets" / "video"
MP4 = "campus_loop.mp4"
POSTER = "campus_loop_poster.webp"
MANIFEST = "manifest.json"
BUDGET_KB = 1000  # under the 1024 KB pre-commit limit, with margin
# Quality ladder: full resolution first; if it cannot fit at an acceptable
# CRF, step down to 960 px wide rather than ship a blocky picture.
LADDER = (
    (None, (26, 28, 30, 32, 34)),
    (960, (28, 30, 32, 34, 36, 38)),
)


def ffmpeg_exe() -> str:
    try:
        import imageio_ffmpeg  # type: ignore[import-not-found]

        return str(imageio_ffmpeg.get_ffmpeg_exe())
    except ImportError:
        exe = shutil.which("ffmpeg")
        if not exe:
            raise SystemExit(
                "[FAIL] no ffmpeg: run 'pip install imageio-ffmpeg' or install ffmpeg"
            ) from None
        return exe


def _run(cmd: list[str]) -> None:
    r = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if r.returncode != 0:
        tail = "\n".join(r.stderr.strip().splitlines()[-8:])
        raise SystemExit(f"[FAIL] ffmpeg exit {r.returncode}\n{tail}")


def frame_list(frames: Path) -> list[Path]:
    files = sorted(frames.glob("frame_*.png"))
    if len(files) < 2:
        raise SystemExit(f"[FAIL] fewer than 2 frames in {frames}")
    return files


def encode(frames: Path, fps: int, dest: Path, crf: int, width: int | None = None) -> int:
    """One encode at a given CRF (and width); returns the file size in bytes."""
    scale = ["-vf", f"scale={width}:-2:flags=lanczos"] if width else []
    _run(
        [
            ffmpeg_exe(),
            "-y",
            "-loglevel",
            "error",
            "-framerate",
            str(fps),
            "-i",
            str(frames / "frame_%04d.png"),
            *scale,
            "-c:v",
            "libx264",
            "-preset",
            "slow",
            "-crf",
            str(crf),
            "-pix_fmt",
            "yuv420p",
            "-profile:v",
            "high",
            "-level",
            "4.0",
            "-movflags",
            "+faststart",
            "-an",
            str(dest),
        ]
    )
    return dest.stat().st_size


def poster(first: Path, dest: Path) -> None:
    _run([ffmpeg_exe(), "-y", "-loglevel", "error", "-i", str(first), "-quality", "82", str(dest)])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--frames", type=Path, required=True)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--engine", default="eevee")
    ap.add_argument("--blender", default="")
    ap.add_argument("--out-dir", type=Path, default=OUT_DIR)
    ap.add_argument("--dry-run", action="store_true", help="encode to a temp name, do not publish")
    args = ap.parse_args()

    files = frame_list(args.frames)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    tmp = args.out_dir / "_encode_tmp.mp4"
    size, crf, width = 0, 0, None
    fitted = False
    for width, crfs in LADDER:
        for crf in crfs:
            size = encode(args.frames, args.fps, tmp, crf, width)
            print(f"  try width {width or 'full'} CRF {crf}: {size // 1024} KB")
            if size <= BUDGET_KB * 1024:
                fitted = True
                break
        if fitted:
            break
    if not fitted:
        tmp.unlink(missing_ok=True)
        print(f"[FAIL] {size // 1024} KB at CRF {crf} is still over {BUDGET_KB} KB")
        return 1
    print(
        f"[OK] {len(files)} frames at {args.fps} fps: {size // 1024} KB at CRF {crf}, width {width or 'full'}"
    )
    if args.dry_run:
        tmp.unlink(missing_ok=True)
        return 0

    tmp.replace(args.out_dir / MP4)
    poster(files[0], args.out_dir / POSTER)
    manifest = {
        "available": True,
        "file": f"/assets/video/{MP4}",
        "poster": f"/assets/video/{POSTER}",
        "bytes": size,
        "seconds": round(len(files) / args.fps, 2),
        "fps": args.fps,
        "crf": crf,
        "width": width or "full",
        "engine": args.engine,
        "blender": args.blender,
        "rendered_utc": datetime.now(UTC).strftime("%Y-%m-%dT%H:%MZ"),
        "label": "DESIGN CONCEPT: simulated facility, rendered in Blender from the site plan",
    }
    # DC-EPMS-089: LF on every platform (pre-commit mixed-line-ending,
    # core.autocrlf=true on the operator's Windows checkout).
    (args.out_dir / MANIFEST).write_text(
        json.dumps(manifest, indent=1) + "\n", encoding="utf-8", newline="\n"
    )
    print(
        f"[OK] published to {args.out_dir.relative_to(ROOT) if args.out_dir.is_relative_to(ROOT) else args.out_dir}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
