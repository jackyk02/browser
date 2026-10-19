"""Build a click-target dataset whose candidates are jointly encoded with the goal."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

QUESTION = "click_target"
REPRESENTATION = "goal_conditioned_candidate_v1"


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def condition_row(row: dict, question: str = QUESTION) -> dict | None:
    """Keep one target question and embed its goal beside every observed candidate."""
    questions = json.loads(row["questions"])
    gold = json.loads(row["gold"])
    if question not in questions or question not in gold:
        return None
    selected = questions[question]
    instructions = selected.get("instructions", {})
    goal = instructions.get("goal") if isinstance(instructions, dict) else None
    if not isinstance(goal, str) or not goal.strip():
        raise ValueError(f"Missing goal in {question} question for row {row['id']}")
    criteria = selected.get("criteria", {})
    conditioned = {
        str(label): {
            "goal": goal,
            "candidate": candidate,
        }
        for label, candidate in criteria.items()
    }
    return {
        **row,
        "questions": json.dumps({
            question: {**selected, "criteria": conditioned},
        }, ensure_ascii=False),
        "gold": json.dumps({question: gold[question]}, ensure_ascii=False),
        "representation": REPRESENTATION,
    }


def build(base: Path, supplements: list[Path], output: Path, copies: int = 1) -> dict:
    if copies < 1:
        raise ValueError("copies must be positive")
    base_train = [row for item in _read(base / "train.jsonl") if (row := condition_row(item))]
    test = [row for item in _read(base / "test.jsonl") if (row := condition_row(item))]
    supplement_source = [
        row
        for source in supplements
        for item in _read(source / "train.jsonl")
        if (row := condition_row(item))
    ]
    supplement = [
        {
            **row,
            # Keep the original ID so replicas remain together in the trainer's ID split.
            "goal_conditioned_replica": replica,
            "goal_conditioned_source_id": row["id"],
        }
        for replica in range(copies)
        for row in supplement_source
    ]
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "representation": REPRESENTATION,
        "question": QUESTION,
        "base": str(base.resolve()),
        "supplements": [str(path.resolve()) for path in supplements],
        "supplement_copies": copies,
        "base_train_rows": len(base_train),
        "supplement_source_rows": len(supplement_source),
        "added_train_rows": len(supplement),
        "train_rows": len(base_train) + len(supplement),
        "test_rows": len(test),
        "train_sha256": _write(output / "train.jsonl", base_train + supplement),
        "test_sha256": _write(output / "test.jsonl", test),
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--supplement", type=Path, action="append", default=[])
    parser.add_argument("--copies", type=int, default=1)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.base, args.supplement, args.output, args.copies), indent=2))


if __name__ == "__main__":
    main()
