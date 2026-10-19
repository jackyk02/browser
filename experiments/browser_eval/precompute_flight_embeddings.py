"""Precompute stable joint-action and calendar candidate embeddings for Flights."""

from __future__ import annotations

import argparse
import itertools
import json
import string
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path

from .build_form_stage_dataset import STAGE_TEXT as FORM_STAGE_TEXT
from .calendar_stage_composite import STAGE_TEXT
from .precompute_action_embeddings import date_candidates, warm_actions
from .protocol import ModelConfig, _post_json


def joint_airport_candidates() -> list[str]:
    """Cover every syntactically valid three-letter IATA code."""
    return [
        f"click option airport {''.join(chars)}"
        for chars in itertools.product(string.ascii_uppercase, repeat=3)
    ]


def joint_date_candidates(start: date, end: date) -> list[str]:
    if end < start:
        raise ValueError("end date must not precede start date")
    return [
        f"click button date {start + timedelta(days=offset)}"
        for offset in range((end - start).days + 1)
    ]


def load_candidates(path: Path | None) -> list[object]:
    if path is None:
        return []
    values = json.loads(path.read_text())
    if not isinstance(values, list):
        raise ValueError(f"{path} must contain a JSON list")
    return values


def unique(values: list[object]) -> list[object]:
    seen: set[str] = set()
    result = []
    for value in values:
        key = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        if key not in seen:
            seen.add(key)
            result.append(value)
    return result


def requested_date_query(day: date, model: str) -> dict:
    """Build the exact production query side for one requested date.

    Date-answer vectors are warmed separately. This request additionally warms
    the state/question vector that CLM compares with those answers.
    """
    neighbor = day + timedelta(days=1)
    return {
        "model": model,
        "state": {"requested_date": day.isoformat()},
        "questions": {
            "click_target": {
                "type": "choice",
                "criteria": {
                    "0": f"date: {day.isoformat()}",
                    "1": f"date: {neighbor.isoformat()}",
                },
                "instructions": "Choose the candidate date exactly equal to requested_date.",
            }
        },
    }


def warm_requested_date_queries(
    config: ModelConfig,
    start: date,
    end: date,
    workers: int = 8,
) -> dict:
    """Warm the finite requested-date query catalog through the public API."""
    if end < start:
        raise ValueError("end date must not precede start date")
    if workers < 1:
        raise ValueError("workers must be positive")
    days = [
        start + timedelta(days=offset)
        for offset in range((end - start).days + 1)
    ]
    started = time.perf_counter()

    def warm(day: date) -> int:
        result = _post_json(config, requested_date_query(day, config.name))
        return int(result.get("usage", {}).get("input_tokens", 0) or 0)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        tokens = sum(pool.map(warm, days))
    return {
        "model": config.name,
        "requested_dates": len(days),
        "calls": len(days),
        "encoder_tokens": tokens,
        "workers": workers,
        "elapsed_ms": round((time.perf_counter() - started) * 1000),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8080/v1/systemone")
    parser.add_argument("--joint-model", required=True)
    parser.add_argument("--calendar-model", required=True)
    parser.add_argument(
        "--calendar-stage-model",
        help="Optional compact learned calendar-stage head to warm",
    )
    parser.add_argument(
        "--form-stage-model",
        help="Optional compact learned route-form stage head to warm",
    )
    parser.add_argument("--start", type=date.fromisoformat, default=date(2026, 1, 1))
    parser.add_argument("--end", type=date.fromisoformat, default=date(2030, 12, 31))
    parser.add_argument(
        "--shared-candidates",
        type=Path,
        help="Optional cross-route joint-action catalog to warm with airports and dates",
    )
    parser.add_argument("--batch", type=int, default=96)
    parser.add_argument(
        "--query-workers",
        type=int,
        default=8,
        help="Concurrent requests used to warm requested-date query vectors",
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    joint = unique([
        *load_candidates(args.shared_candidates),
        *joint_airport_candidates(),
        *joint_date_candidates(args.start, args.end),
        "click button next month",
        "click button previous month",
        "click button confirm calendar",
    ])
    calendar = date_candidates(args.start, args.end)
    result = {
        "scope": {
            "all_three_letter_airport_codes": 26**3,
            "date_start": args.start.isoformat(),
            "date_end": args.end.isoformat(),
            "shared_candidates": (
                str(args.shared_candidates.resolve()) if args.shared_candidates else None
            ),
        },
        "joint": warm_actions(
            ModelConfig(args.joint_model, args.url), joint, args.batch
        ),
        "calendar": warm_actions(
            ModelConfig(args.calendar_model, args.url), calendar, args.batch
        ),
        "calendar_requested_dates": warm_requested_date_queries(
            ModelConfig(args.calendar_model, args.url),
            args.start,
            args.end,
            args.query_workers,
        ),
    }
    if args.calendar_stage_model:
        result["calendar_stage"] = warm_actions(
            ModelConfig(args.calendar_stage_model, args.url),
            list(STAGE_TEXT.values()),
            args.batch,
        )
    if args.form_stage_model:
        result["form_stage"] = warm_actions(
            ModelConfig(args.form_stage_model, args.url),
            list(FORM_STAGE_TEXT.values()),
            args.batch,
        )
    serialized = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(serialized)
    print(serialized, end="")


if __name__ == "__main__":
    main()
