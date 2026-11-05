"""Render a verified Google lodging observation recording at 1x timing."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path


def _quote(path: Path) -> str:
    return str(path.resolve()).replace("'", "'\\''")


parser = argparse.ArgumentParser()
parser.add_argument("--result", type=Path, required=True)
parser.add_argument("--frames", type=Path)
parser.add_argument("--output", type=Path, required=True)
args = parser.parse_args()

result = json.loads(args.result.read_text())
if not result.get("success") or not result.get("verification", {}).get("passed"):
    raise SystemExit("refusing to render an unverified lodging run")

frames_dir = args.frames or args.result.parent / f"{args.result.stem}-frames"
frames = sorted((int(path.stem), path) for path in frames_dir.glob("*.jpg"))
if not frames:
    raise SystemExit(f"no JPEG frames found under {frames_dir}")

end_ms = max(result["metrics"]["agent_elapsed_ms"], frames[-1][0])
timeline = [(timestamp, path) for timestamp, path in frames if timestamp <= end_ms]

concat = args.output.with_suffix(".ffconcat")
lines = ["ffconcat version 1.0"]
for (timestamp, path), (next_timestamp, _) in zip(timeline, timeline[1:]):
    lines.append(f"file '{_quote(path)}'")
    lines.append(f"duration {max(0.001, (next_timestamp - timestamp) / 1000):.6f}")
lines.append(f"file '{_quote(timeline[-1][1])}'")
lines.append("duration 0.500000")
lines.append(f"file '{_quote(timeline[-1][1])}'")
concat.write_text("\n".join(lines) + "\n")

args.output.parent.mkdir(parents=True, exist_ok=True)
subprocess.run(
    [
        "ffmpeg",
        "-y",
        "-loglevel",
        "error",
        "-safe",
        "0",
        "-f",
        "concat",
        "-i",
        str(concat),
        "-vf",
        "scale='min(1280,iw)':-2",
        "-fps_mode",
        "vfr",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-crf",
        "20",
        "-movflags",
        "+faststart",
        str(args.output),
    ],
    check=True,
)
concat.unlink()
print(f"Rendered verified 1x lodging run: {args.output} ({end_ms / 1000:.2f}s agent time, {len(frames)} observations)")
