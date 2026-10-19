"""Add target-only calendar examples by changing the requested date in training states."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import date
from pathlib import Path

MONTHS = (
    "January|February|March|April|May|June|July|August|September|October|November|December"
)
DATE_LABEL_RE = re.compile(
    rf"^(?:click\s+(?:button|link)\s+)?"
    rf"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday), "
    rf"(?P<month>{MONTHS}) (?P<day>\d{{1,2}}), (?P<year>\d{{4}}).*$",
    re.IGNORECASE,
)
TASK_DATE_RE = re.compile(r"(?P<date>\d{4}-\d{2}-\d{2})$")
INDEX_RE = re.compile(r"^\[\d+\]\s*")


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    data = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(data)
    return hashlib.sha256(data.encode()).hexdigest()


def _date_from_task(task_id: str) -> date | None:
    match = TASK_DATE_RE.search(task_id)
    return date.fromisoformat(match.group("date")) if match else None


def _natural(value: date) -> str:
    return f"{value.strftime('%B')} {value.day}, {value.year}"


def _replace_goal_date(value, old: str, new: str):
    if isinstance(value, str):
        return value.replace(old, new)
    if isinstance(value, list):
        return [_replace_goal_date(item, old, new) for item in value]
    if isinstance(value, dict):
        return {key: _replace_goal_date(item, old, new) for key, item in value.items()}
    return value


def _calendar_options(row: dict) -> list[tuple[str, date]]:
    questions = json.loads(row["questions"])
    click = questions.get("click_target", {})
    options = []
    for key, description in click.get("criteria", {}).items():
        element = description.get("element", "") if isinstance(description, dict) else str(description)
        label = INDEX_RE.sub("", element)
        match = DATE_LABEL_RE.match(label)
        if match:
            parsed = date(
                int(match.group("year")),
                list(MONTHS.split("|")).index(match.group("month")) + 1,
                int(match.group("day")),
            )
            options.append((str(key), parsed))
    return options


def _evenly_spaced(options: list[tuple[str, date]], count: int) -> list[tuple[str, date]]:
    if len(options) <= count:
        return options
    indices = [(i * (len(options) - 1)) // (count - 1) for i in range(count)]
    return [options[index] for index in dict.fromkeys(indices)]


def augment(source: Path, output: Path, per_state: int = 8, minimum_options: int = 10) -> dict:
    if per_state < 1:
        raise ValueError("per_state must be positive")
    train = _read(source / "train.jsonl")
    test = _read(source / "test.jsonl")
    added = []
    source_states = 0
    for row in train:
        if row.get("augmentation"):
            continue
        original_date = _date_from_task(row["task_id"])
        questions = json.loads(row["questions"])
        options = _calendar_options(row)
        if original_date is None or "click_target" not in questions or len(options) < minimum_options:
            continue
        source_states += 1
        old = _natural(original_date)
        for target, requested in _evenly_spaced(options, per_state):
            click_question = _replace_goal_date(questions["click_target"], old, _natural(requested))
            added.append({
                **row,
                "id": f"{row['id']}:datecf:{requested.isoformat()}",
                "questions": json.dumps({"click_target": click_question}, ensure_ascii=False),
                "gold": json.dumps({"click_target": {"label": target}}, ensure_ascii=False),
                "augmentation": "calendar_date_counterfactual",
                "counterfactual_date": requested.isoformat(),
                "source_row_id": row["id"],
            })
    augmented = train + added
    ids = [row["id"] for row in augmented]
    if len(ids) != len(set(ids)):
        raise ValueError("Calendar counterfactual augmentation produced duplicate row IDs")

    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "source": str(source.resolve()),
        "augmentation": "target-only counterfactual requested dates on real training calendar states",
        "per_state": per_state,
        "minimum_options": minimum_options,
        "source_calendar_states": source_states,
        "added_train_rows": len(added),
        "train_rows": len(augmented),
        "test_rows": len(test),
        "train_sha256": _write(output / "train.jsonl", augmented),
        "test_sha256": _write(output / "test.jsonl", test),
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--per-state", type=int, default=8)
    parser.add_argument("--minimum-options", type=int, default=10)
    args = parser.parse_args()
    print(json.dumps(augment(args.source, args.output, args.per_state, args.minimum_options), indent=2))


if __name__ == "__main__":
    main()
