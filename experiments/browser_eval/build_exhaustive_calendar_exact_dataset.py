"""Build date-disjoint exact-calendar training with adjacent hard negatives."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from datetime import date, timedelta
from pathlib import Path

INSTRUCTIONS = "Choose the candidate date exactly equal to requested_date."


def _write(path: Path, rows: list[dict]) -> str:
    payload = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(payload)
    return hashlib.sha256(payload.encode()).hexdigest()


def example(requested: date, radius: int) -> dict:
    """Create a position-balanced exact-match question around one date."""
    candidates = [
        requested + timedelta(days=offset)
        for offset in range(-radius, radius + 1)
    ]
    random.Random(f"{requested.isoformat()}:{radius}").shuffle(candidates)
    criteria = {
        str(index): f"date: {candidate.isoformat()}"
        for index, candidate in enumerate(candidates)
    }
    gold = next(
        label
        for label, candidate in criteria.items()
        if candidate == f"date: {requested.isoformat()}"
    )
    return {
        "id": f"calendar-exact-{requested.isoformat()}-r{radius}",
        "workflow": "all",
        "state": json.dumps(
            {"requested_date": requested.isoformat()}, separators=(",", ":")
        ),
        "questions": json.dumps(
            {
                "click_target": {
                    "type": "choice",
                    "criteria": criteria,
                    "instructions": INSTRUCTIONS,
                }
            },
            separators=(",", ":"),
        ),
        "gold": json.dumps(
            {"click_target": {"label": gold}}, separators=(",", ":")
        ),
        "task_id": f"calendar-exact-{requested.isoformat()}",
        "augmentation": "finite_date_exact_match_adjacent_hard_negatives_v2",
    }


def build(start: date, end: date, output: Path) -> dict:
    if end < start:
        raise ValueError("end date must not precede start date")
    requested_dates = [
        start + timedelta(days=offset)
        for offset in range((end - start).days + 1)
    ]
    # Hold out every fifth requested date. No requested date appears in both
    # splits, even though neighboring dates deliberately appear as negatives.
    test_dates = {day for day in requested_dates if day.toordinal() % 5 == 0}
    train_dates = [day for day in requested_dates if day not in test_dates]
    train = [
        example(day, radius)
        for day in train_dates
        for radius in (3, 15, 31)
    ]
    test = [
        example(day, radius)
        for day in sorted(test_dates)
        for radius in (15, 31)
    ]
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "representation": "requested date versus shuffled nearby date candidates",
        "requested_date_start": start.isoformat(),
        "requested_date_end": end.isoformat(),
        "split": "requested-date-disjoint ordinal modulo 5",
        "train_requested_dates": len(train_dates),
        "test_requested_dates": len(test_dates),
        "train_rows": len(train),
        "test_rows": len(test),
        "train_radii": [3, 15, 31],
        "test_radii": [15, 31],
        "train_sha256": _write(output / "train.jsonl", train),
        "test_sha256": _write(output / "test.jsonl", test),
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=date.fromisoformat, default=date(2026, 1, 1))
    parser.add_argument("--end", type=date.fromisoformat, default=date(2030, 12, 31))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.start, args.end, args.output), indent=2))


if __name__ == "__main__":
    main()
