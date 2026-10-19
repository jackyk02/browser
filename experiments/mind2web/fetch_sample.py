"""Fetch a reproducible, compact sample from the official Mind2Web train split."""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path

import httpx

from .adapter import compact_task

ROWS_URL = "https://datasets-server.huggingface.co/rows"


def offsets(total: int, windows: int, window_size: int) -> list[int]:
    if windows < 1 or window_size < 1:
        raise ValueError("windows and window_size must be positive")
    if window_size > total:
        return [0]
    if windows == 1:
        return [0]
    maximum = total - window_size
    return sorted({round(index * maximum / (windows - 1)) for index in range(windows)})


def fetch(output: Path, *, windows: int, window_size: int, max_negatives: int) -> dict:
    output.parent.mkdir(parents=True, exist_ok=True)
    tasks: dict[str, dict] = {}
    sampled_offsets: list[int] = []
    with httpx.Client(timeout=180) as client:
        metadata = client.get(ROWS_URL, params={
            "dataset": "osunlp/Mind2Web", "config": "default", "split": "train",
            "offset": 0, "length": 1,
        })
        metadata.raise_for_status()
        total = int(metadata.json()["num_rows_total"])
        for offset in offsets(total, windows, window_size):
            response = client.get(ROWS_URL, params={
                "dataset": "osunlp/Mind2Web", "config": "default", "split": "train",
                "offset": offset, "length": window_size,
            })
            response.raise_for_status()
            sampled_offsets.append(offset)
            for item in response.json()["rows"]:
                compact = compact_task(item["row"], max_negatives=max_negatives)
                if compact["actions"]:
                    tasks[compact["annotation_id"]] = compact
            time.sleep(0.1)
    text = "".join(
        json.dumps(task, ensure_ascii=False) + "\n"
        for task in sorted(tasks.values(), key=lambda item: item["annotation_id"])
    )
    output.write_text(text)
    manifest = {
        "source": "osunlp/Mind2Web",
        "source_split": "train",
        "source_rows_total": total,
        "sample_offsets": sampled_offsets,
        "window_size": window_size,
        "tasks": len(tasks),
        "actions": sum(len(task["actions"]) for task in tasks.values()),
        "max_negatives": max_negatives,
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
        "raw_html_retained": False,
        "license": "CC BY 4.0",
    }
    output.with_suffix(".manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--windows", type=int, default=10)
    parser.add_argument("--window-size", type=int, default=20)
    parser.add_argument("--max-negatives", type=int, default=15)
    args = parser.parse_args()
    print(json.dumps(fetch(
        args.output,
        windows=args.windows,
        window_size=args.window_size,
        max_negatives=args.max_negatives,
    ), indent=2))


if __name__ == "__main__":
    main()
