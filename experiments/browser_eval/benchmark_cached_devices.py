"""Compare CPU and CUDA CLM heads after identical action-cache warm-up."""

from __future__ import annotations

import argparse
import json
import statistics
import time
from datetime import date

from .precompute_action_embeddings import airport_candidates, date_candidates
from .protocol import ModelConfig, _post_json


def _request(model: str, kind: str, values: list[str]) -> dict:
    requested = values[len(values) // 2].split(": ", 1)[1]
    key = "requested_airport" if kind == "airports" else "requested_date"
    return {
        "model": model,
        "state": {key: requested},
        "questions": {
            "click_target": {
                "type": "choice",
                "criteria": {str(index): value for index, value in enumerate(values)},
                "instructions": f"Choose the candidate exactly equal to {key}.",
            }
        },
    }


def _call(config: ModelConfig, body: dict, device: str, phase: str) -> dict:
    started = time.perf_counter()
    result = _post_json(config, body)
    wall_ms = (time.perf_counter() - started) * 1000
    return {
        "device": device,
        "phase": phase,
        "choice": str(result["answers"]["click_target"]["choice"]),
        "server_ms": result["_transport"]["server_latency_ms"],
        "wall_ms": round(wall_ms, 3),
        "input_tokens": int(result.get("usage", {}).get("input_tokens", 0) or 0),
    }


def _summary(rows: list[dict]) -> dict:
    result = {}
    for device in ("cpu", "cuda"):
        result[device] = {}
        for phase in ("fresh_state", "exact_repeat"):
            selected = [
                row for row in rows if row["device"] == device and row["phase"] == phase
            ]
            server = sorted(row["server_ms"] for row in selected)
            result[device][phase] = {
                "calls": len(selected),
                "mean_server_ms": round(statistics.mean(server), 3),
                "median_server_ms": round(statistics.median(server), 3),
                "p95_server_ms": round(server[max(0, int(0.95 * len(server)) - 1)], 3),
                "mean_wall_ms": round(statistics.mean(row["wall_ms"] for row in selected), 3),
                "mean_input_tokens": round(
                    statistics.mean(row["input_tokens"] for row in selected), 3
                ),
            }
    return result


def benchmark(
    cpu_url: str,
    cuda_url: str,
    model: str,
    kind: str,
    trials: int,
    candidates_per_trial: int,
) -> dict:
    catalog = (
        airport_candidates()
        if kind == "airports"
        else date_candidates(date(2026, 1, 1), date(2030, 12, 31))
    )
    if trials * candidates_per_trial > len(catalog):
        raise ValueError("requested disjoint trials exceed the candidate catalog")
    configs = {
        "cpu": ModelConfig(model, cpu_url),
        "cuda": ModelConfig(model, cuda_url),
    }
    rows = []
    agreement = 0
    for trial in range(trials):
        start = trial * candidates_per_trial
        body = _request(model, kind, catalog[start:start + candidates_per_trial])
        order = ("cpu", "cuda") if trial % 2 == 0 else ("cuda", "cpu")
        first = {}
        for device in order:
            row = _call(configs[device], body, device, "fresh_state")
            row["trial"] = trial
            rows.append(row)
            first[device] = row["choice"]
        agreement += first["cpu"] == first["cuda"]
        for device in reversed(order):
            row = _call(configs[device], body, device, "exact_repeat")
            row["trial"] = trial
            rows.append(row)
    return {
        "kind": kind,
        "model": model,
        "trials": trials,
        "candidates_per_trial": candidates_per_trial,
        "cpu_cuda_choice_agreement": agreement,
        "summary": _summary(rows),
        "rows": rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cpu-url", default="http://127.0.0.1:8091/v1/systemone")
    parser.add_argument("--cuda-url", default="http://127.0.0.1:8092/v1/systemone")
    parser.add_argument("--model", required=True)
    parser.add_argument("--kind", choices=("airports", "dates"), required=True)
    parser.add_argument("--trials", type=int, default=20)
    parser.add_argument("--candidates", type=int, default=90)
    args = parser.parse_args()
    print(json.dumps(benchmark(
        args.cpu_url,
        args.cuda_url,
        args.model,
        args.kind,
        args.trials,
        args.candidates,
    ), indent=2))


if __name__ == "__main__":
    main()
