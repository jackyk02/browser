"""Build matched long-horizon lodging calendar-navigation choice rows."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import date
from pathlib import Path

QUESTION_ID = "lodging_calendar_navigation"
CRITERIA = {
    "next_month": "move the calendar to later dates",
    "previous_month": "move the calendar to earlier dates",
    "confirm": "confirm the selected requested date",
    "wait": "wait for the calendar animation to settle",
}
INSTRUCTIONS = (
    "Choose the next calendar stage needed to reach requested_date. "
    "After a navigation click, wait once for the calendar to settle."
)


def _month(year: int, month: int, offset: int) -> date:
    index = year * 12 + month - 1 + offset
    return date(index // 12, index % 12 + 1, 1)


def _row(
    *,
    row_id: str,
    visible_start: date,
    visible_end: date,
    requested: date,
    gold: str,
    last_action: str,
) -> dict:
    state = {
        "requested_date": requested.isoformat(),
        "visible_date_min": visible_start.isoformat(),
        "visible_date_max": visible_end.isoformat(),
        "selected_date": None,
        "last_calendar_action": last_action,
    }
    questions = {
        QUESTION_ID: {
            "type": "choice",
            "criteria": CRITERIA,
            "instructions": INSTRUCTIONS,
        }
    }
    return {
        "id": row_id,
        "workflow": "all",
        "state": json.dumps(state, separators=(",", ":")),
        "questions": json.dumps(questions, separators=(",", ":")),
        "gold": json.dumps({QUESTION_ID: {"label": gold}}, separators=(",", ":")),
        "task_id": row_id,
        "source": "synthetic_long_horizon_calendar_relation",
    }


def _rows(starts: list[tuple[int, int]], offsets: tuple[int, ...], split: str) -> list[dict]:
    rows = []
    for year, month in starts:
        start = _month(year, month, 0)
        for width in (1, 2):
            end = _month(year, month, width)
            for offset in offsets:
                if offset > width:
                    requested, gold = _month(year, month, offset), "next_month"
                elif offset < 0:
                    requested, gold = _month(year, month, offset), "previous_month"
                else:
                    continue
                for last in ("none", "wait"):
                    row_id = f"nav-{split}-{year:04d}-{month:02d}-w{width}-o{offset:+03d}-{last}"
                    rows.append(
                        _row(
                            row_id=row_id,
                            visible_start=start,
                            visible_end=end,
                            requested=requested,
                            gold=gold,
                            last_action=last,
                        )
                    )
    return rows


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def build(output: Path, copies: int = 8) -> dict:
    # Live 2026-10 -> 2027-08 failures are not included. Training and offline
    # validation use other calendar origins/years so the subsequent live rerun
    # remains a held-out architecture check.
    train = _rows(
        [(2025, 1), (2025, 4), (2025, 7), (2025, 10), (2026, 2), (2026, 5), (2027, 3), (2027, 9)],
        (-10, -7, -4, -2, 3, 5, 7, 9, 11, 13),
        "train",
    )
    test = _rows(
        [(2024, 3), (2024, 8), (2028, 2), (2028, 11)],
        (-9, -5, -3, 4, 6, 8, 10, 12),
        "test",
    )
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "policy": (
            "Synthetic semantic navigation relations; opposite calendar direction is "
            "a hard negative; WAIT is retained as a matched live hard negative; live "
            "2026-10 to 2027-08 failure states excluded."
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
    parser.add_argument("--copies", type=int, default=8)
    args = parser.parse_args()
    print(json.dumps(build(args.output, args.copies), indent=2))


if __name__ == "__main__":
    main()
