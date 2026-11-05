"""Build a leakage-checked curriculum for airline plus retained flight constraints."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from pathlib import Path

from .build_dataset import TEST_PRICES, TRAIN_PRICES, _rows
from .state import EXTENDED_QUESTION_ID, INSTRUCTIONS

TRAIN_AIRLINES = (
    "KLM",
    "Lufthansa",
    "Air France",
    "British Airways",
    "SWISS",
    "easyJet",
    "United",
    "Delta",
    "American",
    "Qatar Airways",
)
TEST_AIRLINES = (
    "Tap Air Portugal",
    "Austrian",
    "Iberia",
    "Finnair",
    "Turkish Airlines",
    "Scandinavian Airlines",
)
FILTER_BUTTONS = (
    "Stops, Not selected",
    "Price, Not selected",
    "Airlines, Not selected",
    "Bags, Not selected",
    "Times, Not selected",
    "Emissions, Not selected",
    "Connecting airports, Not selected",
    "Duration, Not selected",
)
STAGES = ("wait_results", "open_airline", "select_airline", "close_airline", "done")


def _goal(airline: str) -> str:
    return f"Find one-way flights and show only flights from {airline}."


def _candidate(text: str, goal: str, stage: str, status: dict, **extra) -> dict:
    return {
        "goal": goal,
        "stage": stage.replace("_", " "),
        "status": status,
        "candidate": text,
        **extra,
    }


def _airline_row(split: str, airline: str, stage: str, variant: int) -> dict:
    rng = random.Random(f"{split}:{airline}:{stage}:{variant}")
    pool = [item for item in (*TRAIN_AIRLINES, *TEST_AIRLINES) if item != airline]
    rng.shuffle(pool)
    goal = _goal(airline)
    active = stage in {"close_airline", "done"}
    status = {
        "requested_nonstop": False,
        "nonstop_active": False,
        "requested_max_price_usd": None,
        "current_max_price_usd": None,
        "target_max_price_usd": None,
        "requested_airline": airline,
        "airline_active": active,
        "stop_dialog_open": False,
        "price_dialog_open": False,
        "airline_dialog_open": stage in {"select_airline", "close_airline"},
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
    elif stage == "open_airline":
        options = [
            (
                _candidate(
                    f"click button {label}",
                    goal,
                    stage,
                    status,
                    filter_relation=(
                        "requested filter category"
                        if label.startswith("Airlines,")
                        else "different filter category"
                    ),
                ),
                label.startswith("Airlines,"),
            )
            for label in FILTER_BUTTONS
        ]
    elif stage == "select_airline":
        names = [airline, *pool[:6], "Oneworld", "Star Alliance"]
        options = [
            (
                _candidate(
                    f"click button {name} only",
                    goal,
                    stage,
                    status,
                    airline_relation=(
                        "requested exact airline"
                        if name == airline
                        else "different airline or alliance"
                    ),
                ),
                name == airline,
            )
            for name in names
        ]
    elif stage == "close_airline":
        options = [
            (_candidate("click button Close dialog", goal, stage, status), True),
            (
                _candidate(
                    f"click button {airline} only",
                    goal,
                    stage,
                    status,
                    airline_relation="requested airline already selected",
                ),
                False,
            ),
            (
                _candidate(
                    f"click button {pool[0]} only",
                    goal,
                    stage,
                    status,
                    airline_relation="different airline or alliance",
                ),
                False,
            ),
        ]
    else:
        options = [
            (_candidate("done", goal, stage, status), True),
            (_candidate("wait", goal, stage, status), False),
            (_candidate("click button Airlines, selected", goal, stage, status), False),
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
    row_id = f"{split}:airline:{airline}:{stage}:v{variant}"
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
        "source": "synthetic_flight_airline_hard_negatives",
    }


def _retained_rows(split: str) -> list[dict]:
    prices = TRAIN_PRICES if split == "train" else TEST_PRICES
    variants = 6 if split == "train" else 8
    rows = _rows(split, prices, variants)
    result = []
    for row in rows:
        questions = json.loads(row["questions"])
        gold = json.loads(row["gold"])
        questions[EXTENDED_QUESTION_ID] = questions.pop("flight_constraint")
        questions[EXTENDED_QUESTION_ID]["instructions"] = {
            **INSTRUCTIONS,
            "goal": questions[EXTENDED_QUESTION_ID]["instructions"]["goal"],
        }
        gold[EXTENDED_QUESTION_ID] = gold.pop("flight_constraint")
        result.append(
            {
                **row,
                "id": f"extended:{row['id']}",
                "questions": json.dumps(questions, separators=(",", ":")),
                "gold": json.dumps(gold, separators=(",", ":")),
                "task_id": f"extended:{row['task_id']}",
            }
        )
    return result


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row) + "\n" for row in rows)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def build(output: Path, copies: int = 3) -> dict:
    train_airline = [
        _airline_row("train", airline, stage, variant)
        for airline in TRAIN_AIRLINES
        for stage in STAGES
        for variant in range(8)
    ]
    train_unique = [*_retained_rows("train"), *train_airline]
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
            for stage in STAGES
            for variant in range(8)
        ),
    ]
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "policy": (
            "Retain all prior stop/price stages and add goal-conditioned airline selection with "
            "same-airline and wrong-filter hard negatives. Test airline names are absent from "
            "training targets; live final evaluation remains sealed."
        ),
        "question_id": EXTENDED_QUESTION_ID,
        "train_airlines": TRAIN_AIRLINES,
        "test_airlines": TEST_AIRLINES,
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
