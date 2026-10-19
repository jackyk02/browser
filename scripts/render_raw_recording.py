"""Render recorded CDP frames at their original timing with no overlays."""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("source", type=Path)
parser.add_argument("output", type=Path)
parser.add_argument(
    "--accept-query-submitted",
    action="store_true",
    help="Render a run whose route/date query was verified even if result cards were withheld",
)
parser.add_argument("--width", type=int, default=1120)
parser.add_argument("--height", type=int, default=780)
args = parser.parse_args()
source = args.source.resolve()
result = json.loads((source / "result.json").read_text())
if args.accept_query_submitted:
    assert result["verification"]["query_submitted"]
else:
    assert result["success"] and result["verification"]["passed"]
assert not result["recording"]["errors"]

initial = source / "capture/initial.jpg"
frames = sorted((int(path.stem), path) for path in (source / "capture/frames").glob("*.jpg"))
end = result["snapshot"]["elapsed_ms"]
timeline = [(0, initial), *frames]
concat = source / "frames.ffconcat"
lines = ["ffconcat version 1.0"]
for index, (timestamp, path) in enumerate(timeline):
    next_timestamp = timeline[index + 1][0] if index + 1 < len(timeline) else end + 500
    duration = max(1, next_timestamp - timestamp) / 1000
    lines.extend([f"file '{path.resolve()}'", f"duration {duration:.3f}"])
lines.append(f"file '{timeline[-1][1].resolve()}'")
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
        (
            f"fps=30,scale={args.width}:{args.height}:force_original_aspect_ratio=decrease,"
            f"pad={args.width}:{args.height}:(ow-iw)/2:(oh-ih)/2:black"
        ),
        "-t",
        f"{end / 1000 + 0.5:.3f}",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-crf",
        "22",
        "-movflags",
        "+faststart",
        str(args.output),
    ],
    check=True,
)
subprocess.run(
    [
        "ffmpeg",
        "-y",
        "-loglevel",
        "error",
        "-ss",
        str(max(0, end / 1000 - 0.1)),
        "-i",
        str(args.output),
        "-frames:v",
        "1",
        str(args.output.with_suffix(".jpg")),
    ],
    check=True,
)
print(f"Rendered raw verified run: {args.output} ({end} ms, {len(frames)} screencast frames)")
