"""Add Booking/Expedia calendar stages to the shared learned calendar head."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from experiments.browser_eval.calendar_stage_composite import STAGE_TEXT

ISO_DATE = re.compile(r"\bdate\s+(\d{4}-\d{2}-\d{2})\b", re.IGNORECASE)


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def _task_date(row: dict) -> str:
    match = re.search(r"(\d{4}-\d{2}-\d{2})$", str(row["task_id"]))
    if match is None:
        raise ValueError(f"Task has no date suffix: {row['task_id']}")
    return match.group(1)


def _calendar_snapshot(row: dict) -> tuple[list[str], set[str], str | None]:
    question = json.loads(row["questions"])["action"]
    values = [str(value) for value in question["criteria"].values()]
    dates = sorted({match.group(1) for value in values if (match := ISO_DATE.search(value))})
    controls = set()
    for value in values:
        folded = value.casefold()
        if "next month" in folded:
            controls.add("next_month")
        if "previous month" in folded:
            controls.add("previous_month")
        if re.search(r"\b(done|apply)\b", folded):
            controls.add("confirm")
    if len(dates) < 14:
        return [], controls, None

    state = json.loads(row["state"])
    selected = None
    for element in state.get("elements", []):
        if str(element.get("selected", "false")).casefold() != "true" and str(
            element.get("checked", "false")
        ).casefold() != "true":
            continue
        match = ISO_DATE.search(str(element.get("label", "")))
        if match:
            selected = match.group(1)
    if selected is None:
        recent = state.get("recent_actions", [])
        if recent:
            match = ISO_DATE.search(str(recent[-1].get("action", "")))
            if match:
                selected = match.group(1)
    return dates, controls, selected


def _criteria(
    dates: list[str], controls: set[str], requested: str, selected: str | None,
) -> dict[str, str]:
    result = {}
    if requested in dates and requested != selected:
        result["select_date"] = STAGE_TEXT["select_date"]
    for stage in ("next_month", "previous_month", "confirm"):
        if stage in controls:
            result[stage] = STAGE_TEXT[stage]
    result["wait"] = STAGE_TEXT["wait"]
    return result


def _row(
    source: dict,
    requested: str,
    stage: str,
    suffix: str,
    *,
    selected: str | None,
    last: str,
) -> dict:
    dates, controls, _ = _calendar_snapshot(source)
    criteria = _criteria(dates, controls, requested, selected)
    if stage not in criteria:
        raise ValueError(f"{stage} unavailable for {source['id']} ({suffix})")
    state = {
        "requested_date": requested,
        "visible_date_min": f"{dates[0][:7]}-01",
        "visible_date_max": f"{dates[-1][:7]}-01",
        "selected_date": selected,
        "last_calendar_action": last,
    }
    return {
        **source,
        "id": f"{source['id']}:multisite-calendar:{suffix}",
        "state": json.dumps(state, separators=(",", ":")),
        "questions": json.dumps({
            "calendar_stage": {
                "type": "choice",
                "criteria": criteria,
                "instructions": (
                    "Choose the next calendar stage needed to reach requested_date. "
                    "After a navigation click, wait once for the calendar to settle."
                ),
            }
        }, separators=(",", ":")),
        "gold": json.dumps(
            {"calendar_stage": {"label": stage}}, separators=(",", ":"),
        ),
        "augmentation": "multisite_calendar_stage_v1",
    }


def _source_stage(row: dict) -> str | None:
    question = json.loads(row["questions"])["action"]
    label = str(json.loads(row["gold"])["action"]["label"])
    value = str(question["criteria"].get(label, "")).casefold()
    if "next month" in value:
        return "next_month"
    if "previous month" in value:
        return "previous_month"
    if ISO_DATE.search(value):
        return "select_date"
    if re.search(r"\b(done|apply)\b", value):
        return "confirm"
    return None


def _training_rows(source: list[dict]) -> list[dict]:
    output = []
    for row in source:
        dates, controls, observed_selected = _calendar_snapshot(row)
        if not dates:
            continue
        minimum, maximum = date.fromisoformat(dates[0]), date.fromisoformat(dates[-1])
        visible = [dates[0], dates[len(dates) // 2], dates[-1]]
        for requested in dict.fromkeys(visible):
            output.append(_row(
                row, requested, "select_date", f"select-{requested}",
                selected=None, last="none",
            ))
            output.append(_row(
                row, requested, "select_date", f"select-after-wait-{requested}",
                selected=None, last="wait",
            ))
        if "next_month" in controls:
            requested = (maximum + timedelta(days=45)).isoformat()
            output.extend([
                _row(row, requested, "next_month", "next", selected=observed_selected, last="none"),
                _row(row, requested, "wait", "wait-after-next", selected=observed_selected, last="next_month"),
                _row(row, requested, "next_month", "next-after-wait", selected=observed_selected, last="wait"),
            ])
        if "previous_month" in controls:
            requested = (minimum - timedelta(days=45)).isoformat()
            output.extend([
                _row(row, requested, "previous_month", "previous", selected=observed_selected, last="none"),
                _row(row, requested, "wait", "wait-after-previous", selected=observed_selected, last="previous_month"),
                _row(row, requested, "previous_month", "previous-after-wait", selected=observed_selected, last="wait"),
            ])
        if "confirm" in controls:
            requested = _task_date(row)
            if requested in dates:
                output.append(_row(
                    row, requested, "confirm", f"confirm-{requested}",
                    selected=requested, last="select_date",
                ))
        stage = _source_stage(row)
        requested = _task_date(row)
        if stage is not None:
            selected = requested if stage == "confirm" else observed_selected
            output.append(_row(
                row, requested, stage, "observed", selected=selected, last="none",
            ))
    return output


def _dev_rows(source: list[dict]) -> list[dict]:
    output = []
    for row in source:
        dates, _, observed_selected = _calendar_snapshot(row)
        stage = _source_stage(row)
        if not dates or stage is None:
            continue
        requested = _task_date(row)
        selected = requested if stage == "confirm" else observed_selected
        output.append(_row(
            row, requested, stage, "heldout-real", selected=selected, last="none",
        ))
    return output


def _stage_counts(rows: list[dict]) -> dict[str, int]:
    return dict(sorted(Counter(
        json.loads(row["gold"]).get("calendar_stage", {}).get("label")
        for row in rows
        if "calendar_stage" in json.loads(row["gold"])
    ).items()))


def build(
    base: Path,
    multisite_train: Path,
    multisite_dev: Path,
    output: Path,
    copies: int,
) -> dict:
    base_train = _read(base / "train.jsonl")
    base_test = _read(base / "test.jsonl")
    new_train_once = _training_rows(_read(multisite_train / "train.jsonl"))
    new_test = _dev_rows(_read(multisite_dev / "test.jsonl"))
    if not new_train_once or not new_test:
        raise ValueError("Multisite calendar co-training rows are empty")
    train_tasks = {row["task_id"] for row in new_train_once}
    test_tasks = {row["task_id"] for row in new_test}
    if overlap := train_tasks & test_tasks:
        raise ValueError(f"Multisite calendar train/dev leakage: {sorted(overlap)}")
    train = list(base_train)
    for copy in range(copies):
        train.extend({**row, "id": f"{row['id']}:copy-{copy}"} for row in new_train_once)
    test = [*base_test, *new_test]
    folder = output / "all"
    train_sha = _write(folder / "train.jsonl", train)
    test_sha = _write(folder / "test.jsonl", test)
    manifest = {
        "format": "official-clm-typed-choice",
        "policy": (
            "Initialize from calendar-multitask-v1; retain its full Google rehearsal set; "
            "add factorized calendar stages from verified Booking/Expedia submission prefixes."
        ),
        "copies": copies,
        "base_train_rows": len(base_train),
        "multisite_train_rows_once": len(new_train_once),
        "train_rows": len(train),
        "base_test_rows": len(base_test),
        "multisite_test_rows": len(new_test),
        "test_rows": len(test),
        "multisite_train_tasks": sorted(train_tasks),
        "multisite_dev_tasks": sorted(test_tasks),
        "multisite_train_stage_counts": _stage_counts(new_train_once),
        "multisite_test_stage_counts": _stage_counts(new_test),
        "train_sha256": train_sha,
        "test_sha256": test_sha,
        "sealed_eval": "experiments/multisite_flights/tasks.json split=eval remains unopened",
    }
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--multisite-train", type=Path, required=True)
    parser.add_argument("--multisite-dev", type=Path, required=True)
    parser.add_argument("--copies", type=int, default=4)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(
        args.base,
        args.multisite_train,
        args.multisite_dev,
        args.output,
        args.copies,
    ), indent=2))


if __name__ == "__main__":
    main()
