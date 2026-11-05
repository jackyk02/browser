"""Build a hard-negative curriculum for flight constraint selection."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from pathlib import Path

from .state import INSTRUCTIONS, QUESTION_ID, _price_relation, _stop_relation

TRAIN_PRICES = (300, 500, 700, 900, 1100)
TEST_PRICES = (400, 600, 800, 1000)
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
STAGE_TEXT = {
    "select_stop": "select requested stop constraint",
    "close_stop": "close stop dialog after requested nonstop option was selected",
    "select_price": "select requested maximum price",
    "close_price": "close price dialog after requested maximum was selected",
}


def _goal(nonstop: bool, price: int | None) -> str:
    clauses = []
    if nonstop:
        clauses.append("show only nonstop flights")
    if price is not None:
        clauses.append(f"set the maximum price to ${price:,}")
    return "Find one-way flights and " + " and ".join(clauses) + "."


def _candidate(
    goal: str,
    stage: str,
    status: dict,
    text: str,
    *,
    price_relation: str | None = None,
    stop_relation: str | None = None,
) -> dict:
    result = {
        "goal": goal,
        "stage": STAGE_TEXT.get(stage, stage),
        "status": status,
        "candidate": text,
    }
    if price_relation is not None:
        result["price_relation"] = price_relation
    if stop_relation is not None:
        result["stop_relation"] = stop_relation
    return result


def _row(split: str, stage: str, nonstop: bool, price: int | None, variant: int) -> dict:
    rng = random.Random(f"{split}:{stage}:{nonstop}:{price}:{variant}")
    goal = _goal(nonstop, price)
    price_step = (25, 30, 50, 100)[variant % 4]
    price_minimum = price_step
    price_values = list(range(price_minimum, max(1800, (price or 0) + 500) + 1, price_step))
    target_price = (
        max((value for value in price_values if value <= price), default=price_values[0])
        if price is not None
        else None
    )
    status = {
        "requested_nonstop": nonstop,
        "nonstop_active": stage in {"open_price", "select_price", "close_price", "done"} and nonstop,
        "requested_max_price_usd": price,
        "current_max_price_usd": target_price if stage == "done" else None,
        "target_max_price_usd": target_price if stage in {"select_price", "close_price", "done"} else None,
        "stop_dialog_open": stage in {"select_stop", "close_stop"},
        "price_dialog_open": stage in {"select_price", "close_price"},
        "results_visible": stage != "wait_results",
        "results_error": stage == "recover_results",
    }
    if stage == "recover_results":
        choices = [
            ("click button Reload", True),
            ("wait", False),
            ("blocked", False),
        ]
    elif stage == "wait_results":
        choices = [
            ("wait", True),
            ("done", False),
            ("blocked", False),
        ]
    elif stage in {"open_stop", "open_price"}:
        choices = [(f"click button {label}", False) for label in FILTER_BUTTONS]
        wanted = "Stops" if stage == "open_stop" else "Price"
        choices = [(text, text.startswith(f"click button {wanted},")) for text, _ in choices]
        choices.extend((("done", False), ("wait", False)))
    elif stage == "select_stop":
        choices = [
            ("click radio Any number of stops", False),
            ("click radio Nonstop only", True),
            ("click radio 1 stop or fewer", False),
            ("click radio 2 stops or fewer", False),
            ("click button Close dialog", False),
        ]
    elif stage == "close_stop":
        status["nonstop_active"] = True
        choices = [
            ("click radio Nonstop only", False),
            ("click radio 1 stop or fewer", False),
            ("click button Close dialog", True),
            ("wait", False),
        ]
    elif stage == "select_price":
        assert price is not None
        target_index = price_values.index(target_price)
        indexes = {
            0,
            len(price_values) - 1,
            *range(max(0, target_index - 5), min(len(price_values), target_index + 7)),
        }
        values = [price_values[index] for index in sorted(indexes)]
        choices = [
            (f"select Maximum price → ${value:,}", value == target_price)
            for value in values
        ]
        choices.append(("click button Close dialog", False))
    elif stage == "close_price":
        assert price is not None
        status["current_max_price_usd"] = target_price
        choices = [
            (f"select Maximum price → ${target_price:,}", False),
            (f"select Maximum price → ${target_price + price_step:,}", False),
            ("click button Close dialog", True),
            ("wait", False),
        ]
    elif stage == "done":
        choices = [
            ("done", True),
            ("click button Stops, Nonstop only" if nonstop else "click button Stops, Not selected", False),
            (
                f"click button Price, Up to ${price:,}"
                if price is not None
                else "click button Price, Not selected",
                False,
            ),
            ("wait", False),
        ]
    else:
        raise ValueError(stage)
    rng.shuffle(choices)
    criteria = {
        f"candidate_{index}": _candidate(
            goal,
            stage,
            status,
            text,
            price_relation=(
                _price_relation(value, target_price)
                if target_price is not None
                and "select Maximum price" in text
                and (value := int(text.rsplit("$", 1)[1].replace(",", "")))
                else None
            ),
            stop_relation=_stop_relation(text),
        )
        for index, (text, _) in enumerate(choices, start=1)
    }
    gold = next(
        f"candidate_{index}"
        for index, (_, selected) in enumerate(choices, start=1)
        if selected
    )
    row_id = f"{split}:{stage}:nonstop-{int(nonstop)}:price-{price}:v{variant}"
    return {
        "id": row_id,
        "workflow": "all",
        "state": json.dumps(
            {"constraint_status": status, "recent_actions": []},
            separators=(",", ":"),
        ),
        "questions": json.dumps(
            {
                QUESTION_ID: {
                    "type": "choice",
                    "criteria": criteria,
                    "instructions": {**INSTRUCTIONS, "goal": goal},
                }
            },
            separators=(",", ":"),
        ),
        "gold": json.dumps({QUESTION_ID: {"label": gold}}, separators=(",", ":")),
        "task_id": row_id,
        "source": "synthetic_flight_constraint_hard_negatives",
    }


def _rows(split: str, prices: tuple[int, ...], variants: int) -> list[dict]:
    rows = []
    for variant in range(variants):
        rows.extend(
            [
                _row(split, "wait_results", True, None, variant),
                _row(split, "recover_results", True, None, variant),
                _row(split, "open_stop", True, None, variant),
                _row(split, "select_stop", True, None, variant),
                _row(split, "close_stop", True, None, variant),
                _row(split, "done", True, None, variant),
            ]
        )
        for price in prices:
            rows.extend(
                [
                    _row(split, "wait_results", False, price, variant),
                    _row(split, "recover_results", False, price, variant),
                    _row(split, "open_price", False, price, variant),
                    _row(split, "select_price", False, price, variant),
                    _row(split, "close_price", False, price, variant),
                    _row(split, "done", False, price, variant),
                    _row(split, "wait_results", True, price, variant),
                    _row(split, "recover_results", True, price, variant),
                    _row(split, "open_stop", True, price, variant),
                    _row(split, "select_stop", True, price, variant),
                    _row(split, "close_stop", True, price, variant),
                    _row(split, "open_price", True, price, variant),
                    _row(split, "select_price", True, price, variant),
                    _row(split, "close_price", True, price, variant),
                    _row(split, "done", True, price, variant),
                ]
            )
    return rows


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row) + "\n" for row in rows)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def build(output: Path, copies: int = 4) -> dict:
    train_unique = _rows("train", TRAIN_PRICES, 6)
    train = [
        {**row, "id": f"{row['id']}:repeat-{repeat}"}
        for repeat in range(copies)
        for row in train_unique
    ]
    test = _rows("test", TEST_PRICES, 8)
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "policy": (
            "Goal-conditioned flight filter choices with same-control hard negatives; "
            "test price thresholds are absent from training and live eval remains sealed."
        ),
        "question_id": QUESTION_ID,
        "train_price_thresholds": TRAIN_PRICES,
        "test_price_thresholds": TEST_PRICES,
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
    parser.add_argument("--copies", type=int, default=4)
    args = parser.parse_args()
    print(json.dumps(build(args.output, args.copies), indent=2))


if __name__ == "__main__":
    main()
