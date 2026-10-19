"""Build one learned calendar-action dataset from stage and exact-date rows.

The resulting CLM head chooses directly among calendar navigation controls,
WAIT, confirmation, and visible dates.  It replaces the former two-call
stage-then-date calendar stack.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

ACTION_TEXT = {
    "next_month": "move the calendar to later dates",
    "previous_month": "move the calendar to earlier dates",
    "confirm": "confirm the selected requested date",
    "wait": "wait for the calendar animation to settle",
}


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    data = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(data)
    return hashlib.sha256(data.encode()).hexdigest()


def _month_bucket(value: str) -> str:
    return f"{value[:7]}-01"


def _date_range(start: str, end: str) -> list[str]:
    current = date.fromisoformat(start)
    maximum = date.fromisoformat(end)
    values = []
    while current <= maximum:
        values.append(current.isoformat())
        current += timedelta(days=1)
    return values


def _make_row(
    source: dict,
    *,
    state: dict,
    dates: list[str],
    available_actions: set[str],
    gold: str,
    suffix: str,
) -> dict:
    criteria = {f"date:{value}": f"select date {value}" for value in dates}
    criteria.update({key: ACTION_TEXT[key] for key in ACTION_TEXT if key in available_actions})
    if gold not in criteria:
        raise ValueError(f"Gold {gold!r} is missing from {source.get('id')} ({suffix})")
    compact_state = {
        "requested_date": state["requested_date"],
        "visible_month_min": _month_bucket(state["visible_date_min"]),
        "visible_month_max": _month_bucket(state["visible_date_max"]),
        "selected_date": state.get("selected_date"),
        "last_calendar_action": state.get("last_calendar_action", "none"),
    }
    return {
        **source,
        "id": f"{source['id']}:calendar-action-v1:{suffix}",
        "state": json.dumps(compact_state, separators=(",", ":")),
        "questions": json.dumps({
            "calendar_action": {
                "type": "choice",
                "criteria": criteria,
                "instructions": (
                    "Choose the single next calendar action needed to reach requested_date. "
                    "After navigation or confirmation, wait once if the calendar is still settling."
                ),
            }
        }, separators=(",", ":")),
        "gold": json.dumps({"calendar_action": {"label": gold}}, separators=(",", ":")),
        "augmentation": "unified_calendar_action_v1",
    }


def _from_stage(row: dict) -> dict:
    state = json.loads(row["state"])
    question = json.loads(row["questions"])["calendar_stage"]
    stage = json.loads(row["gold"])["calendar_stage"]["label"]
    dates = _date_range(state["visible_date_min"], state["visible_date_max"])
    available = set(question["criteria"]) - {"select_date"}
    gold = f"date:{state['requested_date']}" if stage == "select_date" else stage
    return _make_row(
        row,
        state=state,
        dates=dates,
        available_actions=available,
        gold=gold,
        suffix="stage",
    )


def _from_exact(row: dict) -> dict:
    state = json.loads(row["state"])
    question = json.loads(row["questions"])["click_target"]
    gold_label = json.loads(row["gold"])["click_target"]["label"]
    dates = sorted(
        str(value).removeprefix("date: ") for value in question["criteria"].values()
    )
    unified_state = {
        "requested_date": state["requested_date"],
        "visible_date_min": dates[0],
        "visible_date_max": dates[-1],
        "selected_date": None,
        "last_calendar_action": "none",
    }
    requested = str(question["criteria"][gold_label]).removeprefix("date: ")
    return _make_row(
        row,
        state=unified_state,
        dates=dates,
        available_actions=set(ACTION_TEXT),
        gold=f"date:{requested}",
        suffix="exact",
    )


def build(stage_source: Path, exact_source: Path, output: Path) -> dict:
    stage_train = [_from_stage(row) for row in _read(stage_source / "train.jsonl")]
    stage_test = [_from_stage(row) for row in _read(stage_source / "test.jsonl")]
    exact_train = [_from_exact(row) for row in _read(exact_source / "train.jsonl")]
    exact_test = [_from_exact(row) for row in _read(exact_source / "test.jsonl")]
    train = stage_train + exact_train
    test = stage_test + exact_test
    output.mkdir(parents=True, exist_ok=True)

    def counts(rows: list[dict]) -> dict[str, int]:
        return dict(Counter(
            json.loads(row["gold"])["calendar_action"]["label"].split(":", 1)[0]
            for row in rows
        ))

    manifest = {
        "representation": "one compact learned choice over calendar controls and visible dates",
        "policy": (
            "Stage rows retain task-disjoint successful browser snapshots; exact-date rows use "
            "requested-date-disjoint finite dates. The runtime uses one calendar CLM call."
        ),
        "sources": [str(stage_source.resolve()), str(exact_source.resolve())],
        "train_rows": len(train),
        "test_rows": len(test),
        "stage_train_rows": len(stage_train),
        "stage_test_rows": len(stage_test),
        "exact_train_rows": len(exact_train),
        "exact_test_rows": len(exact_test),
        "train_action_counts": counts(train),
        "test_action_counts": counts(test),
        "train_sha256": _write(output / "train.jsonl", train),
        "test_sha256": _write(output / "test.jsonl", test),
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage-source", type=Path, required=True)
    parser.add_argument("--exact-source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.stage_source, args.exact_source, args.output), indent=2))


if __name__ == "__main__":
    main()
