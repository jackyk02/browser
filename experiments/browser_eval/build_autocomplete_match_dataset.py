"""Add query/option relation features to verified Google autocomplete rows."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from .stable_flight_state import annotate_autocomplete_match_body


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def transform_row(row: dict, *, mode_question: bool = False) -> tuple[dict, bool]:
    body = {
        "state": json.loads(row["state"]),
        "questions": json.loads(row["questions"]),
    }
    transformed = annotate_autocomplete_match_body(
        body,
        mode_question=mode_question,
        compact_candidates=mode_question,
    )
    changed = transformed["questions"] != body["questions"]
    if not changed:
        return row, False
    gold = json.loads(row["gold"])
    if mode_question:
        gold["autocomplete_action"] = gold.pop("action")
    return {
        **row,
        "questions": json.dumps(transformed["questions"], ensure_ascii=False),
        "gold": json.dumps(gold, ensure_ascii=False),
        "representation": "stable-flight-state-v2-autocomplete-match-v1",
    }, True


def build(
    source: Path,
    output: Path,
    *,
    only_autocomplete: bool = False,
    mode_question: bool = False,
) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    result: dict[str, object] = {
        "source": str(source.resolve()),
        "policy": (
            "Add first-exact/later-exact/longer-prefix/different query relations to visible autocomplete "
            "options. Candidate IDs, gold actions, states, tasks, and split membership are unchanged."
        ),
    }
    for split in ("train", "test"):
        rows = _read(source / f"{split}.jsonl")
        transformed = []
        changed = 0
        for row in rows:
            item, was_changed = transform_row(row, mode_question=mode_question)
            if was_changed or not only_autocomplete:
                transformed.append(item)
            changed += int(was_changed)
        result[f"{split}_rows"] = len(rows)
        result[f"{split}_output_rows"] = len(transformed)
        result[f"{split}_autocomplete_rows"] = changed
        result[f"{split}_sha256"] = _write(output / f"{split}.jsonl", transformed)

    train_tasks = {row["task_id"] for row in _read(output / "train.jsonl")}
    test_tasks = {row["task_id"] for row in _read(output / "test.jsonl")}
    overlap = sorted(train_tasks & test_tasks)
    if overlap:
        raise ValueError(f"Task leakage between train and test: {overlap}")
    result["task_overlap"] = overlap
    (output / "manifest.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--only-autocomplete", action="store_true")
    parser.add_argument("--mode-question", action="store_true")
    args = parser.parse_args()
    print(json.dumps(build(
        args.source,
        args.output,
        only_autocomplete=args.only_autocomplete,
        mode_question=args.mode_question,
    ), indent=2))


if __name__ == "__main__":
    main()
