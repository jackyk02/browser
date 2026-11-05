"""Add task-disjoint long-horizon calendar-navigation examples.

The existing calendar multitask data contains strong exact-date supervision,
but its synthetic navigation requests are concentrated near the visible date
range.  This builder keeps every original row and adds relative-date examples
120--730 days outside each observed calendar window.  It uses only calendar
states already present in the corresponding split, so train/test task
separation is preserved.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

OFFSETS = (120, 180, 270, 365, 540, 730)


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    data = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(data)
    return hashlib.sha256(data.encode()).hexdigest()


def _calendar_question(row: dict) -> dict | None:
    questions = json.loads(row["questions"])
    return questions.get("calendar_stage")


def _navigation_template_key(row: dict) -> tuple | None:
    question = _calendar_question(row)
    if not question:
        return None
    state = json.loads(row["state"])
    if state.get("selected_date") is not None:
        return None
    criteria = question.get("criteria", {})
    directions = tuple(
        label for label in ("next_month", "previous_month") if label in criteria
    )
    if not directions or "wait" not in criteria:
        return None
    return (
        row.get("task_id"),
        row.get("trajectory_id"),
        row.get("step_idx"),
        state.get("visible_date_min"),
        state.get("visible_date_max"),
        tuple(criteria),
    )


def _mutate(
    row: dict,
    *,
    requested: str,
    last_action: str,
    label: str,
    suffix: str,
) -> dict:
    state = json.loads(row["state"])
    state["requested_date"] = requested
    state["requested_date_visible"] = False
    state["last_calendar_action"] = last_action
    return {
        **row,
        "id": f"{row['id']}:long-horizon-v1:{suffix}",
        "state": json.dumps(state, separators=(",", ":")),
        "gold": json.dumps(
            {"calendar_stage": {"label": label}}, separators=(",", ":")
        ),
        "augmentation": "calendar_long_horizon_v1",
    }


def _add_visibility_feature(row: dict) -> dict:
    question = _calendar_question(row)
    if question is None:
        return row
    state = json.loads(row["state"])
    criteria = question.get("criteria", {})
    requested = state.get("requested_date")
    state["requested_date_visible"] = bool(
        "select_date" in criteria
        or (requested and state.get("selected_date") == requested)
    )
    return {
        **row,
        "state": json.dumps(state, separators=(",", ":")),
    }


def _abstract_stage_state(row: dict) -> dict:
    if _calendar_question(row) is None:
        return row
    state = json.loads(row["state"])
    requested = str(state["requested_date"])
    if state.get("requested_date_visible"):
        position = "visible"
    elif requested < str(state["visible_date_min"]):
        position = "before_visible_range"
    else:
        position = "after_visible_range"
    compact = {
        "requested_date_position": position,
        "requested_date_selected": state.get("selected_date") == requested,
        "last_calendar_action": state.get("last_calendar_action", "none"),
    }
    return {
        **row,
        "state": json.dumps(compact, separators=(",", ":")),
    }


def augment(rows: list[dict]) -> tuple[list[dict], Counter]:
    rows = [_add_visibility_feature(row) for row in rows]
    templates: dict[tuple, dict] = {}
    for row in rows:
        key = _navigation_template_key(row)
        if key is not None:
            templates.setdefault(key, row)

    generated: list[dict] = []
    counts = Counter()
    for row in templates.values():
        state = json.loads(row["state"])
        criteria = _calendar_question(row)["criteria"]
        minimum = date.fromisoformat(state["visible_date_min"])
        maximum = date.fromisoformat(state["visible_date_max"])
        for direction, anchor, sign in (
            ("next_month", maximum, 1),
            ("previous_month", minimum, -1),
        ):
            if direction not in criteria:
                continue
            for days in OFFSETS:
                requested = (anchor + timedelta(days=sign * days)).isoformat()
                generated.extend(
                    [
                        _mutate(
                            row,
                            requested=requested,
                            last_action="none",
                            label=direction,
                            suffix=f"{direction}-{days}",
                        ),
                        _mutate(
                            row,
                            requested=requested,
                            last_action=direction,
                            label="wait",
                            suffix=f"wait-after-{direction}-{days}",
                        ),
                        _mutate(
                            row,
                            requested=requested,
                            last_action="wait",
                            label=direction,
                            suffix=f"{direction}-after-wait-{days}",
                        ),
                    ]
                )
                counts[direction] += 2
                counts["wait"] += 1
    return [_abstract_stage_state(row) for row in [*rows, *generated]], counts


def build(source: Path, output: Path) -> dict:
    train_source = _read(source / "train.jsonl")
    test_source = _read(source / "test.jsonl")
    train, train_counts = augment(train_source)
    test, test_counts = augment(test_source)
    train_tasks = {row.get("task_id") for row in train if row.get("task_id")}
    test_tasks = {row.get("task_id") for row in test if row.get("task_id")}
    overlap = train_tasks & test_tasks
    if overlap:
        raise ValueError(f"Task leakage between train and test: {sorted(overlap)}")

    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "source": str(source.resolve()),
        "policy": (
            "All source rows are retained. Long-horizon navigation rows are generated "
            "independently within each task-disjoint split from observed successful "
            "calendar states; no live or sealed-evaluation state is included."
        ),
        "stage_representation": (
            "requested date position (before/visible/after), selected flag, and last action; "
            "exact-date choice rows remain unchanged"
        ),
        "offset_days": list(OFFSETS),
        "source_train_rows": len(train_source),
        "source_test_rows": len(test_source),
        "train_rows": len(train),
        "test_rows": len(test),
        "generated_train_rows": len(train) - len(train_source),
        "generated_test_rows": len(test) - len(test_source),
        "generated_train_labels": dict(train_counts),
        "generated_test_labels": dict(test_counts),
        "train_tasks": len(train_tasks),
        "test_tasks": len(test_tasks),
        "task_overlap": [],
        "train_sha256": _write(output / "train.jsonl", train),
        "test_sha256": _write(output / "test.jsonl", test),
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.output), indent=2))


if __name__ == "__main__":
    main()
