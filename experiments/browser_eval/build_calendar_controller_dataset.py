"""Build compact calendar navigation, date selection, and confirmation choices."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

from .augment_calendar_counterfactuals import TASK_DATE_RE
from .structure_calendar_specialist_dataset import _candidate_date


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    data = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(data)
    return hashlib.sha256(data.encode()).hexdigest()


def _requested_date(row: dict) -> str:
    match = TASK_DATE_RE.search(row["task_id"])
    if not match:
        raise ValueError(f"No requested date in task {row['task_id']}")
    return match.group("date")


def _compact_candidates(row: dict) -> tuple[dict[str, str], dict[str, str]]:
    question = json.loads(row["questions"]).get("click_target", {})
    compact = {}
    kinds = {}
    for label, description in question.get("criteria", {}).items():
        candidate = _candidate_date(description)
        element = description.get("element", "") if isinstance(description, dict) else str(description)
        folded = element.casefold()
        if candidate:
            compact[str(label)] = f"date: {candidate}"
            kinds[str(label)] = "date"
        elif "] next" in folded or folded.strip() == "next":
            compact[str(label)] = "next_month"
            kinds[str(label)] = "next"
        elif "] previous" in folded or folded.strip() == "previous":
            compact[str(label)] = "previous_month"
            kinds[str(label)] = "previous"
        elif "] done" in folded or folded.strip().startswith("done"):
            compact[str(label)] = "confirm_calendar"
            kinds[str(label)] = "confirm"
    return compact, kinds


def _selected_date(row: dict) -> str | None:
    question = json.loads(row["questions"]).get("click_target", {})
    for description in question.get("criteria", {}).values():
        element = description.get("element", "") if isinstance(description, dict) else str(description)
        candidate = _candidate_date(description)
        if candidate and "departure date" in element.casefold():
            return candidate
    return None


def structure(row: dict, requested: str, gold_label: str, suffix: str) -> dict:
    criteria, _ = _compact_candidates(row)
    dates = sorted(value.removeprefix("date: ") for value in criteria.values() if value.startswith("date: "))
    state = {
        "requested_date": requested,
        "visible_date_min": dates[0] if dates else None,
        "visible_date_max": dates[-1] if dates else None,
        "selected_date": _selected_date(row),
    }
    return {
        **row,
        "id": f"{row['id']}:calendar-controller:{suffix}",
        "state": json.dumps(state),
        "questions": json.dumps({
            "click_target": {
                "type": "choice",
                "criteria": criteria,
                "instructions": (
                    "Navigate until requested_date is visible, choose the exact date, then confirm."
                ),
            },
        }),
        "gold": json.dumps({"click_target": {"label": str(gold_label)}}),
        "augmentation": "structured_calendar_controller",
    }


def _stage(kinds: dict[str, str], gold: str) -> str | None:
    return kinds.get(str(gold))


def _training_rows(rows: list[dict]) -> list[dict]:
    by_task_stage = defaultdict(list)
    for row in rows:
        criteria, kinds = _compact_candidates(row)
        gold = str(json.loads(row["gold"]).get("click_target", {}).get("label", ""))
        stage = _stage(kinds, gold)
        if criteria and stage:
            by_task_stage[(row["task_id"], stage)].append(row)

    output = []
    for (_, stage), candidates in sorted(by_task_stage.items()):
        row = candidates[0]
        criteria, kinds = _compact_candidates(row)
        dates = {label: value.removeprefix("date: ") for label, value in criteria.items()
                 if value.startswith("date: ")}
        if stage == "date":
            items = list(dates.items())
            if len(items) > 24:
                indices = sorted({round(index * (len(items) - 1) / 23) for index in range(24)})
                items = [items[index] for index in indices]
            for label, requested in items:
                output.append(structure(row, requested, label, f"date-{requested}"))
        elif stage == "next" and dates:
            label = next(key for key, kind in kinds.items() if kind == "next")
            maximum = date.fromisoformat(max(dates.values()))
            for days in (7, 14, 21, 30, 45, 60, 75, 90, 120, 150, 180, 240):
                requested = (maximum + timedelta(days=days)).isoformat()
                output.append(structure(row, requested, label, f"next-{days}"))
        elif stage == "previous" and dates:
            label = next(key for key, kind in kinds.items() if kind == "previous")
            minimum = date.fromisoformat(min(dates.values()))
            for days in (7, 14, 21, 30, 45, 60, 75, 90, 120, 150, 180, 240):
                requested = (minimum - timedelta(days=days)).isoformat()
                output.append(structure(row, requested, label, f"previous-{days}"))
        elif stage == "confirm" and _selected_date(row):
            label = next(key for key, kind in kinds.items() if kind == "confirm")
            requested = _selected_date(row)
            output.append(structure(row, requested, label, "confirm"))
    return output


def _test_rows(rows: list[dict]) -> list[dict]:
    output = []
    for row in rows:
        _, kinds = _compact_candidates(row)
        gold = str(json.loads(row["gold"]).get("click_target", {}).get("label", ""))
        if _stage(kinds, gold):
            output.append(structure(row, _requested_date(row), gold, "heldout"))
    return output


def build(source: Path, output: Path) -> dict:
    train = _training_rows(_read(source / "train.jsonl"))
    test = _test_rows(_read(source / "test.jsonl"))
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "source": str(source.resolve()),
        "train_rows": len(train),
        "test_rows": len(test),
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
