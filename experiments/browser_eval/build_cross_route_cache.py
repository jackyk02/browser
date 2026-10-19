"""Build a candidate cache containing values shared by multiple training tasks."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path


def cross_route_candidates(paths: list[Path], min_tasks: int) -> list[object]:
    if min_tasks < 2:
        raise ValueError("min_tasks must be at least two")
    values: dict[str, object] = {}
    tasks: dict[str, set[str]] = defaultdict(set)
    for source in paths:
        files = sorted(source.rglob("*.jsonl")) if source.is_dir() else [source]
        for path in files:
            for line in path.read_text().splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                task_id = str(row.get("task_id", "")).strip()
                if not task_id:
                    raise ValueError(f"{path} contains a row without task_id")
                questions = row.get("questions", {})
                if isinstance(questions, str):
                    questions = json.loads(questions)
                for question in questions.values():
                    if not isinstance(question, dict):
                        continue
                    for candidate in question.get("criteria", {}).values():
                        key = json.dumps(
                            candidate,
                            ensure_ascii=False,
                            sort_keys=True,
                            separators=(",", ":"),
                        )
                        values.setdefault(key, candidate)
                        tasks[key].add(task_id)
    # Preserve first-seen order so rebuilding a catalog reproduces the exact
    # batches used by the cache-scaling benchmark.
    return [values[key] for key in values if len(tasks[key]) >= min_tasks]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, action="append", required=True)
    parser.add_argument("--min-tasks", type=int, default=2)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    candidates = cross_route_candidates(args.source, args.min_tasks)
    serialized = json.dumps(candidates, ensure_ascii=False, indent=2) + "\n"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(serialized)
    print(json.dumps({
        "candidates": len(candidates),
        "min_tasks": args.min_tasks,
        "sources": [str(path.resolve()) for path in args.source],
        "sha256": hashlib.sha256(serialized.encode()).hexdigest(),
        "output": str(args.output.resolve()),
    }, indent=2))


if __name__ == "__main__":
    main()
