"""Condition ticket-type action candidates on the requested flight goal."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from .stable_flight_state import goal_condition_trip_type_body


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(
        json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
        for row in rows
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def condition_row(
    row: dict,
    *,
    all_form_states: bool = False,
    compact: bool = False,
) -> tuple[dict, bool]:
    body = {
        "state": json.loads(row["state"]),
        "questions": json.loads(row["questions"]),
    }
    result = goal_condition_trip_type_body(
        body,
        all_form_states=all_form_states,
        compact=compact,
    )
    changed = result["questions"] != body["questions"]
    if not changed:
        return row, False
    return {
        **row,
        "questions": json.dumps(result["questions"], ensure_ascii=False),
        "representation": "goal_conditioned_trip_type_candidate_v1",
    }, True


def build(
    base: Path,
    output: Path,
    *,
    all_form_states: bool = False,
    compact: bool = False,
) -> dict:
    source_train = _read(base / "train.jsonl")
    source_test = _read(base / "test.jsonl")
    train_pairs = [
        condition_row(row, all_form_states=all_form_states, compact=compact)
        for row in source_train
    ]
    test_pairs = [
        condition_row(row, all_form_states=all_form_states, compact=compact)
        for row in source_test
    ]
    train = [row for row, _ in train_pairs]
    test = [row for row, _ in test_pairs]
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "description": (
            "Bind ticket-type context to candidates on the configured form "
            "states; preserve result-page rows verbatim."
        ),
        "scope": "all_pre_search_form" if all_form_states else "initial_and_menu",
        "context": "compact_status" if compact else "full_goal",
        "base": str(base.resolve()),
        "train_rows": len(train),
        "test_rows": len(test),
        "conditioned_train_rows": sum(changed for _, changed in train_pairs),
        "conditioned_test_rows": sum(changed for _, changed in test_pairs),
        "train_sha256": _write(output / "train.jsonl", train),
        "test_sha256": _write(output / "test.jsonl", test),
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--all-form-states", action="store_true")
    parser.add_argument("--compact", action="store_true")
    args = parser.parse_args()
    print(
        json.dumps(
            build(
                args.base,
                args.output,
                all_form_states=args.all_form_states,
                compact=args.compact,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
