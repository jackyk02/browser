"""Build a target-only dataset for choosing an exact visible calendar day."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path

from .augment_calendar_counterfactuals import DATE_LABEL_RE, INDEX_RE


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    data = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(data)
    return hashlib.sha256(data.encode()).hexdigest()


def _target_is_date(row: dict) -> bool:
    questions = json.loads(row["questions"])
    gold = json.loads(row["gold"])
    if "click_target" not in questions or "click_target" not in gold:
        return False
    label = str(gold["click_target"]["label"])
    description = questions["click_target"].get("criteria", {}).get(label, {})
    element = description.get("element", "") if isinstance(description, dict) else str(description)
    return DATE_LABEL_RE.match(INDEX_RE.sub("", element)) is not None


def _target_only(row: dict) -> dict:
    questions = json.loads(row["questions"])
    gold = json.loads(row["gold"])
    return {
        **row,
        "questions": json.dumps({"click_target": questions["click_target"]}, ensure_ascii=False),
        "gold": json.dumps({"click_target": gold["click_target"]}, ensure_ascii=False),
    }


def _limit_source_states(rows: list[dict], limit: int | None) -> list[dict]:
    if limit is None:
        return rows
    if limit < 1:
        raise ValueError("max_source_states_per_task must be positive")
    grouped: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for row in rows:
        grouped[row["task_id"]][row.get("source_row_id", row["id"])].append(row)
    kept = []
    for task in sorted(grouped):
        states = sorted(grouped[task].values(), key=lambda group: (-len(group), group[0]["id"]))
        kept.extend(row for group in states[:limit] for row in group)
    return kept


def build(source: Path, output: Path, max_source_states_per_task: int | None = None) -> dict:
    source_train = _read(source / "train.jsonl")
    source_test = _read(source / "test.jsonl")
    train = _limit_source_states([
        _target_only(row)
        for row in source_train
        if row.get("augmentation") == "calendar_date_counterfactual"
    ], max_source_states_per_task)
    test = [_target_only(row) for row in source_test if _target_is_date(row)]
    if not train or not test:
        raise ValueError("Calendar specialist needs non-empty train and development rows")

    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "source": str(source.resolve()),
        "purpose": "calendar-day click-target specialist",
        "train_rows": len(train),
        "test_rows": len(test),
        "train_tasks": len({row["task_id"] for row in train}),
        "test_tasks": len({row["task_id"] for row in test}),
        "max_source_states_per_task": max_source_states_per_task,
        "train_sha256": _write(output / "train.jsonl", train),
        "test_sha256": _write(output / "test.jsonl", test),
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-source-states-per-task", type=int)
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.output, args.max_source_states_per_task), indent=2))


if __name__ == "__main__":
    main()
