"""Build a lodging-specific action-mode dataset from verified trajectories."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

QUESTION_ID = "lodging_action"


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _rename(row: dict, suffix: str) -> dict | None:
    questions = json.loads(row["questions"])
    gold = json.loads(row["gold"])
    if set(questions) != {"action"} or set(gold) != {"action"}:
        return None
    questions[QUESTION_ID] = questions.pop("action")
    gold[QUESTION_ID] = gold.pop("action")
    return {
        **row,
        "id": f"{row['id']}:{suffix}",
        "questions": json.dumps(questions, ensure_ascii=False),
        "gold": json.dumps(gold, ensure_ascii=False),
    }


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def build(source: Path, output: Path, copies: int) -> dict:
    train_base = [renamed for row in _read(source / "train.jsonl") if (renamed := _rename(row, "mode"))]
    dev = [renamed for row in _read(source / "test.jsonl") if (renamed := _rename(row, "mode"))]
    train = [{**row, "id": f"{row['id']}:repeat-{repeat}"} for repeat in range(copies) for row in train_base]
    if {row["task_id"] for row in train} & {row["task_id"] for row in dev}:
        raise ValueError("Lodging action-mode task leakage")
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "policy": "verified successful lodging trajectories only; train/dev locations disjoint",
        "question_id": QUESTION_ID,
        "train_tasks": len({row["task_id"] for row in train}),
        "dev_tasks": len({row["task_id"] for row in dev}),
        "train_rows": len(train),
        "dev_rows": len(dev),
        "train_copies": copies,
        "train_sha256": _write(output / "train.jsonl", train),
        "dev_sha256": _write(output / "test.jsonl", dev),
        "eval_split_opened": False,
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--copies", type=int, default=16)
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.output, args.copies), indent=2))


if __name__ == "__main__":
    main()
