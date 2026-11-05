"""Build a leakage-checked latest-departure curriculum on top of r204 data."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from pathlib import Path

from .build_extended_dataset import (
    EXTENDED_QUESTION_ID,
    FILTER_BUTTONS,
    INSTRUCTIONS,
    TEST_AIRLINES,
    TRAIN_AIRLINES,
    _airline_row,
    _retained_rows,
)
from .build_extended_dataset import (
    STAGES as AIRLINE_STAGES,
)

TRAIN_HOURS = (6, 8, 10, 14, 16, 20, 22)
TEST_HOURS = (7, 9, 11, 13, 15, 17, 19, 21)
LIVE_PROBE_HOURS = (12, 18)
TIME_STAGES = ("wait_results", "open_times", "select_time", "close_times", "done")


def _clock(hour: int) -> str:
    normalized = hour % 24
    suffix = "AM" if normalized < 12 else "PM"
    display = normalized % 12 or 12
    return f"{display}:00 {suffix}"


def _goal(hour: int) -> str:
    return f"Find one-way flights and depart no later than hour {hour}:00."


def _candidate(text: str, goal: str, stage: str, status: dict, **extra) -> dict:
    return {
        "goal": goal,
        "stage": stage.replace("_", " "),
        "status": status,
        "candidate": text,
        **extra,
    }


def _relation(value: int, target: int) -> str:
    if value == target:
        return "requested exact latest departure boundary"
    if value < target:
        return "earlier than requested latest departure boundary"
    return "later than requested latest departure boundary"


def _time_row(split: str, hour: int, stage: str, variant: int) -> dict:
    rng = random.Random(f"{split}:time:{hour}:{stage}:{variant}")
    pool = [
        value
        for value in (*TRAIN_HOURS, *TEST_HOURS, *LIVE_PROBE_HOURS, 1, 23, 24)
        if value != hour
    ]
    rng.shuffle(pool)
    goal = _goal(hour)
    active = stage in {"close_times", "done"}
    status = {
        "requested_nonstop": False,
        "nonstop_active": False,
        "requested_max_price_usd": None,
        "current_max_price_usd": None,
        "target_max_price_usd": None,
        "requested_airline": None,
        "airline_active": False,
        "requested_carry_on_bags": None,
        "current_carry_on_bags": None,
        "requested_departure_before_hour": hour,
        "current_departure_before_hour": hour if active else (24 if stage == "select_time" else None),
        "stop_dialog_open": False,
        "price_dialog_open": False,
        "airline_dialog_open": False,
        "bag_dialog_open": False,
        "times_dialog_open": stage in {"select_time", "close_times"},
        "results_visible": stage != "wait_results",
        "results_error": False,
    }
    options: list[tuple[dict, bool]]
    if stage == "wait_results":
        options = [
            (_candidate("wait", goal, stage, status), True),
            (_candidate("done", goal, stage, status), False),
            (_candidate("blocked", goal, stage, status), False),
        ]
    elif stage == "open_times":
        options = [
            (
                _candidate(
                    f"click button {label}",
                    goal,
                    stage,
                    status,
                    filter_relation=(
                        "requested filter category"
                        if label.startswith("Times,")
                        else "different filter category"
                    ),
                ),
                label.startswith("Times,"),
            )
            for label in FILTER_BUTTONS
        ]
    elif stage == "select_time":
        values = [hour, *pool[:6]]
        options = [
            (
                _candidate(
                    f"select Latest departure → {_clock(value)} [hour {value}]",
                    goal,
                    stage,
                    status,
                    departure_time_relation=_relation(value, hour),
                ),
                value == hour,
            )
            for value in values
        ]
    elif stage == "close_times":
        options = [
            (_candidate("click button Close dialog", goal, stage, status), True),
            (
                _candidate(
                    f"select Latest departure → {_clock(hour)} [hour {hour}]",
                    goal,
                    stage,
                    status,
                    departure_time_relation="requested boundary already selected",
                ),
                False,
            ),
            (_candidate("wait", goal, stage, status), False),
        ]
    else:
        options = [
            (_candidate("done", goal, stage, status), True),
            (_candidate("wait", goal, stage, status), False),
            (_candidate("click button Times, selected", goal, stage, status), False),
            (_candidate("blocked", goal, stage, status), False),
        ]
    rng.shuffle(options)
    criteria = {
        f"candidate_{index}": candidate
        for index, (candidate, _) in enumerate(options, start=1)
    }
    gold = next(
        f"candidate_{index}"
        for index, (_, selected) in enumerate(options, start=1)
        if selected
    )
    row_id = f"{split}:time:{hour}:{stage}:v{variant}"
    return {
        "id": row_id,
        "workflow": "all",
        "state": json.dumps(
            {"constraint_status": status, "recent_actions": []},
            separators=(",", ":"),
        ),
        "questions": json.dumps(
            {
                EXTENDED_QUESTION_ID: {
                    "type": "choice",
                    "criteria": criteria,
                    "instructions": {**INSTRUCTIONS, "goal": goal},
                }
            },
            separators=(",", ":"),
        ),
        "gold": json.dumps(
            {EXTENDED_QUESTION_ID: {"label": gold}},
            separators=(",", ":"),
        ),
        "task_id": row_id,
        "source": "synthetic_flight_time_boundary_hard_negatives",
    }


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row) + "\n" for row in rows)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def build(output: Path, copies: int = 3) -> dict:
    train_airline = [
        _airline_row("train", airline, stage, variant)
        for airline in TRAIN_AIRLINES
        for stage in AIRLINE_STAGES
        for variant in range(8)
    ]
    train_time = [
        _time_row("train", hour, stage, variant)
        for hour in TRAIN_HOURS
        for stage in TIME_STAGES
        for variant in range(10)
    ]
    train_unique = [*_retained_rows("train"), *train_airline, *train_time]
    train = [
        {**row, "id": f"{row['id']}:repeat-{repeat}"}
        for repeat in range(copies)
        for row in train_unique
    ]
    test = [
        *_retained_rows("test"),
        *(
            _airline_row("test", airline, stage, variant)
            for airline in TEST_AIRLINES
            for stage in AIRLINE_STAGES
            for variant in range(8)
        ),
        *(
            _time_row("test", hour, stage, variant)
            for hour in TEST_HOURS
            for stage in TIME_STAGES
            for variant in range(10)
        ),
    ]
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "policy": (
            "Retain stop, price, and airline stages; add latest-departure boundary choices with "
            "adjacent-hour hard negatives. Hours 12 and 18 are excluded from all serialized "
            "training and offline-test rows for the fixed live probe."
        ),
        "question_id": EXTENDED_QUESTION_ID,
        "train_hours": TRAIN_HOURS,
        "test_hours": TEST_HOURS,
        "live_probe_hours_excluded": LIVE_PROBE_HOURS,
        "train_unique_rows": len(train_unique),
        "train_rows": len(train),
        "test_rows": len(test),
        "train_sha256": _write(output / "train.jsonl", train),
        "test_sha256": _write(output / "test.jsonl", test),
        "eval_split_opened": False,
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--copies", type=int, default=3)
    args = parser.parse_args()
    print(json.dumps(build(args.output, args.copies), indent=2))


if __name__ == "__main__":
    main()
