"""Warm stable CLM action vectors for dates and IATA airport codes."""

from __future__ import annotations

import argparse
import itertools
import json
import string
import time
from datetime import date, timedelta

from .protocol import ModelConfig, _post_json


def date_candidates(start: date, end: date) -> list[str]:
    if end < start:
        raise ValueError("end date must not precede start date")
    return [
        f"date: {start + timedelta(days=offset)}"
        for offset in range((end - start).days + 1)
    ]


def airport_candidates(codes: list[str] | None = None) -> list[str]:
    values = codes or ["".join(chars) for chars in itertools.product(string.ascii_uppercase, repeat=3)]
    normalized = []
    for value in values:
        code = value.strip().upper()
        if len(code) != 3 or not code.isalpha() or not code.isascii():
            raise ValueError(f"invalid IATA code {value!r}")
        normalized.append(f"airport: {code}")
    return list(dict.fromkeys(normalized))


def warm_actions(config: ModelConfig, candidates: list[object], batch: int = 96) -> dict:
    """Populate the served head's action-vector cache through the public API."""
    if batch < 2:
        raise ValueError("batch must be at least two because choice questions need alternatives")
    started = time.perf_counter()
    calls = tokens = 0
    for offset in range(0, len(candidates), batch):
        chunk = candidates[offset:offset + batch]
        if len(chunk) == 1:
            # The server requires a non-empty choice, while a singleton remains
            # valid. Keep this branch explicit so catalog coverage stays exact.
            criteria = {"0": chunk[0]}
        else:
            criteria = {str(index): value for index, value in enumerate(chunk)}
        result = _post_json(config, {
            "model": config.name,
            "state": {"cache_warmup": "stable_action_catalog"},
            "questions": {
                "catalog": {
                    "type": "choice",
                    "criteria": criteria,
                    "instructions": "Warm reusable action vectors; the selected answer is ignored.",
                }
            },
        })
        calls += 1
        tokens += int(result.get("usage", {}).get("input_tokens", 0) or 0)
    return {
        "model": config.name,
        "candidates": len(candidates),
        "calls": calls,
        "encoder_tokens": tokens,
        "elapsed_ms": round((time.perf_counter() - started) * 1000),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8080/v1/systemone")
    parser.add_argument("--model", required=True)
    parser.add_argument("--kind", choices=("dates", "airports"), required=True)
    parser.add_argument("--start", type=date.fromisoformat, default=date(2026, 1, 1))
    parser.add_argument("--end", type=date.fromisoformat, default=date(2030, 12, 31))
    parser.add_argument("--airport-code", action="append", default=[])
    parser.add_argument("--batch", type=int, default=96)
    args = parser.parse_args()

    candidates = (
        date_candidates(args.start, args.end)
        if args.kind == "dates"
        else airport_candidates(args.airport_code or None)
    )
    print(json.dumps(
        warm_actions(ModelConfig(args.model, args.url), candidates, args.batch),
        indent=2,
    ))


if __name__ == "__main__":
    main()
