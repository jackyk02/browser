"""Convert calendar rows to compact exact-date matching questions."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import date
from pathlib import Path

from .augment_calendar_counterfactuals import DATE_LABEL_RE, INDEX_RE, TASK_DATE_RE


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    data = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(data)
    return hashlib.sha256(data.encode()).hexdigest()


def _candidate_date(description) -> str | None:
    element = (
        description.get("element", description.get("label", ""))
        if isinstance(description, dict)
        else str(description)
    )
    match = DATE_LABEL_RE.match(INDEX_RE.sub("", element))
    if not match:
        return None
    parsed = date.fromisoformat(
        f"{match.group('year')}-{_month_number(match.group('month')):02d}-{int(match.group('day')):02d}"
    )
    return parsed.isoformat()


def _month_number(name: str) -> int:
    return (
        "January", "February", "March", "April", "May", "June",
        "July", "August", "September", "October", "November", "December",
    ).index(name) + 1


def _requested_date(row: dict) -> str:
    if row.get("counterfactual_date"):
        return row["counterfactual_date"]
    match = TASK_DATE_RE.search(row["task_id"])
    if not match:
        raise ValueError(f"No requested date in row {row['id']}")
    return match.group("date")


def structure_row(row: dict) -> dict:
    questions = json.loads(row["questions"])
    gold = json.loads(row["gold"])
    criteria = {}
    for key, description in questions["click_target"]["criteria"].items():
        candidate = _candidate_date(description)
        if candidate:
            criteria[str(key)] = f"date: {candidate}"
    label = str(gold["click_target"]["label"])
    if label not in criteria:
        raise ValueError(f"Gold date target {label} missing after structuring row {row['id']}")
    requested = _requested_date(row)
    return {
        **row,
        "id": f"{row['id']}:structured",
        "state": json.dumps({"requested_date": requested}),
        "questions": json.dumps({
            "click_target": {
                "type": "choice",
                "criteria": criteria,
                "instructions": "Choose the candidate date exactly equal to requested_date.",
            },
        }),
        "gold": json.dumps({"click_target": {"label": label}}),
        "augmentation": "structured_calendar_exact_match",
    }


def build(source: Path, output: Path) -> dict:
    train = [structure_row(row) for row in _read(source / "train.jsonl")]
    test = [structure_row(row) for row in _read(source / "test.jsonl")]
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "source": str(source.resolve()),
        "representation": "requested_date ISO string versus candidate date ISO strings",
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
