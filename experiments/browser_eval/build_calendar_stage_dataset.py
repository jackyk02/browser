"""Build a compact learned calendar-stage dataset from successful trajectories.

The older calendar controller ranked every visible date alongside navigation
controls.  This dataset asks a smaller question first: select a visible date,
move earlier/later, confirm, or wait.  Exact date targeting remains a separate
learned CLM question.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from .augment_calendar_counterfactuals import TASK_DATE_RE
from .build_calendar_controller_dataset import (
    _compact_candidates,
    _selected_date,
    _stage,
)

STAGE_TEXT = {
    "select_date": "select the requested date that is visible",
    "next_month": "move the calendar to later dates",
    "previous_month": "move the calendar to earlier dates",
    "confirm": "confirm the selected requested date",
    "wait": "wait for the calendar animation to settle",
}
SOURCE_STAGE = {
    "date": "select_date",
    "next": "next_month",
    "previous": "previous_month",
    "confirm": "confirm",
}


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    data = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(data)
    return hashlib.sha256(data.encode()).hexdigest()


def _task_date(row: dict) -> str:
    match = TASK_DATE_RE.search(str(row.get("task_id", "")))
    if not match:
        raise ValueError(f"No requested date in task {row.get('task_id')}")
    return match.group("date")


def _snapshot(row: dict) -> tuple[list[str], set[str]]:
    criteria, kinds = _compact_candidates(row)
    dates = sorted(
        value.removeprefix("date: ")
        for value in criteria.values()
        if value.startswith("date: ")
    )
    return dates, set(kinds.values())


def _evenly_spaced(values: list[str], count: int) -> list[str]:
    if len(values) <= count:
        return values
    indices = sorted({round(index * (len(values) - 1) / (count - 1)) for index in range(count)})
    return [values[index] for index in indices]


def _criteria(
    dates: list[str],
    kinds: set[str],
    requested: str,
    selected: str | None,
) -> dict[str, str]:
    result = {}
    if requested in dates and requested != selected:
        result["select_date"] = STAGE_TEXT["select_date"]
    if "next" in kinds:
        result["next_month"] = STAGE_TEXT["next_month"]
    if "previous" in kinds:
        result["previous_month"] = STAGE_TEXT["previous_month"]
    if "confirm" in kinds:
        result["confirm"] = STAGE_TEXT["confirm"]
    result["wait"] = STAGE_TEXT["wait"]
    return result


def structure(
    row: dict,
    requested: str,
    stage: str,
    suffix: str,
    *,
    selected: str | None = None,
    last_calendar_action: str = "none",
) -> dict:
    dates, kinds = _snapshot(row)
    criteria = _criteria(dates, kinds, requested, selected)
    if stage not in criteria:
        raise ValueError(f"Stage {stage} unavailable for {row['id']} ({suffix})")
    state = {
        "requested_date": requested,
        "visible_date_min": dates[0],
        "visible_date_max": dates[-1],
        "selected_date": selected,
        "last_calendar_action": last_calendar_action,
    }
    return {
        **row,
        "id": f"{row['id']}:calendar-stage-v2:{suffix}",
        "state": json.dumps(state, separators=(",", ":")),
        "questions": json.dumps({
            "calendar_stage": {
                "type": "choice",
                "criteria": criteria,
                "instructions": (
                    "Choose the next calendar stage needed to reach requested_date. "
                    "After a navigation click, wait once for the calendar to settle."
                ),
            },
        }, separators=(",", ":")),
        "gold": json.dumps({"calendar_stage": {"label": stage}}, separators=(",", ":")),
        "augmentation": "structured_calendar_stage_v2",
    }


def _training_rows(rows: list[dict]) -> list[dict]:
    output = []
    for row in rows:
        dates, kinds = _snapshot(row)
        if len(dates) < 14:
            continue
        for requested in _evenly_spaced(dates, 4):
            output.append(structure(row, requested, "select_date", f"select-{requested}"))
            output.append(structure(
                row,
                requested,
                "wait",
                f"wait-after-select-{requested}",
                last_calendar_action="select_date",
            ))
            output.append(structure(
                row,
                requested,
                "select_date",
                f"select-after-wait-{requested}",
                last_calendar_action="wait",
            ))
        maximum = date.fromisoformat(dates[-1])
        minimum = date.fromisoformat(dates[0])
        if "next" in kinds:
            for days in (7, 30, 90):
                requested = (maximum + timedelta(days=days)).isoformat()
                output.append(structure(row, requested, "next_month", f"next-{days}"))
            wait_date = (maximum + timedelta(days=45)).isoformat()
            output.append(structure(
                row,
                wait_date,
                "wait",
                "wait-after-next",
                last_calendar_action="next_month",
            ))
            output.append(structure(
                row,
                wait_date,
                "next_month",
                "next-after-wait",
                last_calendar_action="wait",
            ))
        if "previous" in kinds:
            for days in (7, 30, 90):
                requested = (minimum - timedelta(days=days)).isoformat()
                output.append(structure(row, requested, "previous_month", f"previous-{days}"))
            wait_date = (minimum - timedelta(days=45)).isoformat()
            output.append(structure(
                row,
                wait_date,
                "wait",
                "wait-after-previous",
                last_calendar_action="previous_month",
            ))
            output.append(structure(
                row,
                wait_date,
                "previous_month",
                "previous-after-wait",
                last_calendar_action="wait",
            ))
        if "confirm" in kinds:
            confirm_dates = _evenly_spaced(dates, 2)
            for requested in confirm_dates:
                output.append(structure(
                    row,
                    requested,
                    "confirm",
                    f"confirm-{requested}",
                    selected=requested,
                ))
            requested = confirm_dates[0]
            output.append(structure(
                row,
                requested,
                "wait",
                "wait-after-confirm",
                selected=requested,
                last_calendar_action="confirm",
            ))
            output.append(structure(
                row,
                requested,
                "confirm",
                "confirm-after-wait",
                selected=requested,
                last_calendar_action="wait",
            ))
    return output


def _test_rows(rows: list[dict]) -> list[dict]:
    output = []
    for row in rows:
        dates, kinds = _snapshot(row)
        if len(dates) < 14:
            continue
        gold = str(json.loads(row["gold"]).get("click_target", {}).get("label", ""))
        _, candidate_kinds = _compact_candidates(row)
        source_stage = _stage(candidate_kinds, gold)
        stage = SOURCE_STAGE.get(source_stage)
        if stage is None:
            continue
        requested = _task_date(row)
        selected = _selected_date(row)
        output.append(structure(
            row,
            requested,
            stage,
            "heldout-real",
            selected=selected,
        ))
    return output


def build(source: Path, output: Path) -> dict:
    train = _training_rows(_read(source / "train.jsonl"))
    test = _test_rows(_read(source / "test.jsonl"))
    if not train or not test:
        raise ValueError("Calendar-stage dataset needs non-empty train and held-out rows")
    output.mkdir(parents=True, exist_ok=True)
    train_tasks = {row["task_id"] for row in train}
    test_tasks = {row["task_id"] for row in test}
    overlap = train_tasks & test_tasks
    if overlap:
        raise ValueError(f"Task leakage between train and test: {sorted(overlap)}")
    manifest = {
        "source": str(source.resolve()),
        "representation": (
            "compact requested/visible/selected dates; fixed semantic calendar-stage candidates"
        ),
        "policy": (
            "Page snapshots come only from successful training trajectories; requested dates "
            "and last-action markers are counterfactual stage augmentations. Held-out rows "
            "retain the observed expert stage and task-disjoint split."
        ),
        "train_rows": len(train),
        "test_rows": len(test),
        "train_tasks": len(train_tasks),
        "test_tasks": len(test_tasks),
        "train_stage_counts": dict(Counter(
            json.loads(row["gold"])["calendar_stage"]["label"] for row in train
        )),
        "test_stage_counts": dict(Counter(
            json.loads(row["gold"])["calendar_stage"]["label"] for row in test
        )),
        "train_sha256": _write(output / "train.jsonl", train),
        "test_sha256": _write(output / "test.jsonl", test),
        "task_overlap": [],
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
