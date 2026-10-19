"""Compare cold and precomputed CLM action vectors on identical choices."""

from __future__ import annotations

import argparse
import json
import statistics
import time
from datetime import date

from .precompute_action_embeddings import airport_candidates, date_candidates
from .protocol import ModelConfig, _post_json

REAL_AIRPORT_GROUPS = [
    "JFK EWR LGA BOS IAD DCA PHL BWI LHR MAN EDI DUB CDG ORY AMS BRU".split(),
    "MUC ZRH GVA VIE PRG WAW BUD CPH FRA ARN OSL HEL BER HAM DUS CGN".split(),
    "LAX SAN SJC OAK SEA PDX LAS PHX SFO DEN DFW IAH ORD ATL MIA MCO".split(),
    "BCN LIS OPO MXP LIN FCO CIA ATH MAD VLC AGP SVQ BIO NCE MRS TLS".split(),
    "SYD AVV PER BNE ADL AKL NRT HND MEL KIX ICN HKG SIN BKK DEL BOM".split(),
]


def _request(model: str, kind: str, values: list[str]) -> tuple[dict, str]:
    requested = values[len(values) // 2]
    state_key = "requested_airport" if kind == "airports" else "requested_date"
    requested_value = requested.split(": ", 1)[1]
    body = {
        "model": model,
        "state": {state_key: requested_value},
        "questions": {
            "click_target": {
                "type": "choice",
                "criteria": {str(index): value for index, value in enumerate(values)},
                "instructions": f"Choose the candidate exactly equal to {state_key}.",
            }
        },
    }
    return body, str(len(values) // 2)


def _call(config: ModelConfig, body: dict, expected: str, cache: str) -> dict:
    started = time.perf_counter()
    result = _post_json(config, body)
    wall_ms = (time.perf_counter() - started) * 1000
    answer = result["answers"]["click_target"]
    selected = str(answer["choice"])
    return {
        "cache": cache,
        "correct": selected == expected,
        "selected": selected,
        "expected": expected,
        "server_ms": result.get("_transport", {}).get("server_latency_ms"),
        "wall_ms": round(wall_ms, 2),
        "input_tokens": int(result.get("usage", {}).get("input_tokens", 0) or 0),
    }


def benchmark(
    warm_url: str,
    cold_url: str,
    model: str,
    kind: str,
    trials: int,
    candidates_per_trial: int,
    real_airports: bool = False,
) -> dict:
    warm = ModelConfig(model, warm_url)
    cold = ModelConfig(model, cold_url)
    groups = None
    if kind == "airports" and real_airports:
        groups = [[f"airport: {code}" for code in group] for group in REAL_AIRPORT_GROUPS]
        if trials > len(groups):
            raise ValueError(f"real-airports supports at most {len(groups)} trials")
        candidates_per_trial = len(groups[0])
        catalog = [candidate for group in groups for candidate in group]
    elif kind == "airports":
        catalog = airport_candidates()
    else:
        catalog = date_candidates(date(2026, 1, 1), date(2030, 12, 31))
    if trials * candidates_per_trial > len(catalog):
        raise ValueError("requested disjoint trials exceed the candidate catalog")

    rows = []
    for trial in range(trials):
        start = trial * candidates_per_trial
        values = groups[trial] if groups else catalog[start:start + candidates_per_trial]
        body, expected = _request(model, kind, values)
        calls = ((cold, "cold"), (warm, "precomputed"))
        if trial % 2:
            calls = tuple(reversed(calls))
        trial_rows = [_call(config, body, expected, label) for config, label in calls]
        # This measures the upper bound when both state and actions repeat exactly.
        trial_rows.append(_call(warm, body, expected, "exact_repeat"))
        for row in trial_rows:
            row["trial"] = trial
        rows.extend(trial_rows)

    summary = {}
    for label in ("cold", "precomputed", "exact_repeat"):
        selected = [row for row in rows if row["cache"] == label]
        summary[label] = {
            "correct": sum(row["correct"] for row in selected),
            "trials": len(selected),
            "mean_server_ms": round(statistics.mean(row["server_ms"] for row in selected), 2),
            "median_server_ms": round(statistics.median(row["server_ms"] for row in selected), 2),
            "mean_wall_ms": round(statistics.mean(row["wall_ms"] for row in selected), 2),
            "mean_input_tokens": round(
                statistics.mean(row["input_tokens"] for row in selected), 2
            ),
        }
    cold_ms = summary["cold"]["mean_server_ms"]
    warm_ms = summary["precomputed"]["mean_server_ms"]
    summary["precomputed"]["server_reduction_percent"] = round(
        100 * (cold_ms - warm_ms) / cold_ms, 1
    )
    return {
        "kind": kind,
        "model": model,
        "candidates_per_trial": candidates_per_trial,
        "summary": summary,
        "trials": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--warm-url", default="http://127.0.0.1:8091/v1/systemone")
    parser.add_argument("--cold-url", default="http://127.0.0.1:8092/v1/systemone")
    parser.add_argument("--model", required=True)
    parser.add_argument("--kind", choices=("airports", "dates"), required=True)
    parser.add_argument("--trials", type=int, default=5)
    parser.add_argument("--candidates", type=int, default=96)
    parser.add_argument("--real-airports", action="store_true")
    args = parser.parse_args()
    print(json.dumps(benchmark(
        args.warm_url,
        args.cold_url,
        args.model,
        args.kind,
        args.trials,
        args.candidates,
        args.real_airports,
    ), indent=2))


if __name__ == "__main__":
    main()
