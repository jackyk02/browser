"""Build a year-disjoint exact-date matching dataset for lodging calendars."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import date, timedelta
from pathlib import Path

QUESTION_ID = "lodging_exact_date"
INSTRUCTIONS = "Choose the candidate date exactly equal to requested_date."


def _row(row_id: str, start: date, width: int, requested_offset: int) -> dict:
    candidates = [start + timedelta(days=offset) for offset in range(width)]
    requested = candidates[requested_offset]
    criteria = {f"d{offset:03d}": f"date: {candidate.isoformat()}" for offset, candidate in enumerate(candidates)}
    return {
        "id": row_id,
        "workflow": "all",
        "state": json.dumps(
            {"requested_date": requested.isoformat()},
            separators=(",", ":"),
        ),
        "questions": json.dumps(
            {
                QUESTION_ID: {
                    "type": "choice",
                    "criteria": criteria,
                    "instructions": INSTRUCTIONS,
                }
            },
            separators=(",", ":"),
        ),
        "gold": json.dumps(
            {QUESTION_ID: {"label": f"d{requested_offset:03d}"}},
            separators=(",", ":"),
        ),
        "task_id": row_id,
        "source": "synthetic_exact_date_relation",
    }


def _rows(years: tuple[int, ...], split: str) -> list[dict]:
    rows = []
    # Candidate sets deliberately contain adjacent dates and are similar in
    # size to Google's dense picker.  The live 2027 development dates remain
    # absent so the subsequent browser rerun tests a learned relation rather
    # than memorized date strings.
    for year in years:
        for month in range(1, 13):
            start = date(year, month, 1) - timedelta(days=28)
            for width, positions in ((62, (7, 21, 40, 55)), (92, (12, 35, 61, 84))):
                for position in positions:
                    rows.append(
                        _row(
                            f"exact-{split}-{year:04d}-{month:02d}-w{width}-p{position:02d}",
                            start,
                            width,
                            position,
                        )
                    )
    return rows


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def build(output: Path, copies: int = 6) -> dict:
    train = _rows((2023, 2024, 2025), "train")
    test = _rows((2029,), "test")
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "policy": (
            "Synthetic exact-date equality with dense adjacent-date hard negatives; "
            "training/test years are disjoint and all live 2027 lodging dates are absent."
        ),
        "question_id": QUESTION_ID,
        "train_unique_rows": len(train),
        "train_rows": len(train) * copies,
        "test_rows": len(test),
        "train_copies": copies,
        "train_sha256": _write(output / "train.jsonl", train * copies),
        "test_sha256": _write(output / "test.jsonl", test),
        "eval_split_opened": False,
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--copies", type=int, default=6)
    args = parser.parse_args()
    print(json.dumps(build(args.output, args.copies), indent=2))


if __name__ == "__main__":
    main()
