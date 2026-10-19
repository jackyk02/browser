"""Add a small, auditable recovery booster to a retained CLM choice dataset."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    data = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(data)
    return hashlib.sha256(data.encode()).hexdigest()


def _selected_target_text(row: dict, operation: str) -> str:
    questions = json.loads(row["questions"])
    gold = json.loads(row["gold"])
    question_id = operation.lower() + "_target"
    label = str(gold.get(question_id, {}).get("label", ""))
    description = questions.get(question_id, {}).get("criteria", {}).get(label, {})
    return description.get("element", "") if isinstance(description, dict) else str(description)


def build(
    base: Path,
    recoveries: list[Path],
    output: Path,
    destination_copies: int = 16,
    terminal_copies: int = 4,
    search_copies: int = 16,
    test_source: Path | None = None,
) -> dict:
    if destination_copies < 1 or terminal_copies < 1 or search_copies < 1:
        raise ValueError("copy counts must be positive")
    train = _read(base / "train.jsonl")
    test = _read((test_source or base) / "test.jsonl")
    recovery_rows = [row for source in recoveries for row in _read(source / "train.jsonl")]
    selected: list[tuple[dict, int, str]] = []
    for row in recovery_rows:
        operation = json.loads(row["gold"])["operation"]["label"]
        target = _selected_target_text(row, operation)
        if operation == "TYPE_TEXT" and "Where to?" in target:
            selected.append((row, destination_copies, "destination_after_origin"))
        elif operation == "CLICK" and target.split("] ", 1)[-1] == "Search":
            selected.append((row, search_copies, "submit_completed_form"))
        elif operation in {"WAIT", "DONE"}:
            selected.append((row, terminal_copies, "post_submit_terminal"))

    added = []
    for row, copies, reason in selected:
        for copy in range(copies):
            added.append({
                **row,
                # Keep a shared group id so every replica lands on the same side
                # of the official trainer's id-based train/validation split.
                "id": row["id"],
                "recovery_replica": copy,
                "augmentation": "verified_recovery_rehearsal",
                "recovery_reason": reason,
                "recovery_source_id": row["id"],
            })
    augmented = train + added
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "base": str(base.resolve()),
        "test_source": str((test_source or base).resolve()),
        "recovery_sources": [str(path.resolve()) for path in recoveries],
        "policy": (
            "repeat only verified expert destination-after-origin, completed-form Search, "
            "and post-submit WAIT/DONE decisions; retain the full base dataset"
        ),
        "destination_copies": destination_copies,
        "terminal_copies": terminal_copies,
        "search_copies": search_copies,
        "base_train_rows": len(train),
        "recovery_rows_considered": len(recovery_rows),
        "recovery_rows_selected": len(selected),
        "added_train_rows": len(added),
        "train_rows": len(augmented),
        "test_rows": len(test),
        "selected_source_rows": [
            {"id": row["id"], "task_id": row["task_id"], "reason": reason, "copies": copies}
            for row, copies, reason in selected
        ],
        "train_sha256": _write(output / "train.jsonl", augmented),
        "test_sha256": _write(output / "test.jsonl", test),
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--recovery", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--test-source", type=Path)
    parser.add_argument("--destination-copies", type=int, default=16)
    parser.add_argument("--terminal-copies", type=int, default=4)
    parser.add_argument("--search-copies", type=int, default=16)
    args = parser.parse_args()
    print(json.dumps(build(
        args.base,
        args.recovery,
        args.output,
        args.destination_copies,
        args.terminal_copies,
        args.search_copies,
        args.test_source,
    ), indent=2))


if __name__ == "__main__":
    main()
