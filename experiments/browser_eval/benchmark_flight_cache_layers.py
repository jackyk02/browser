"""Measure cold, candidate-warm, and exact-repeat CLM latency on one flight trace."""

from __future__ import annotations

import argparse
import copy
import json
import statistics
import time
import uuid
from pathlib import Path

import httpx


def _requests(trace: Path, model: str) -> list[dict]:
    result = json.loads(trace.read_text())
    requests = []
    for decision in result.get("snapshot", {}).get("decisions", []):
        request = decision.get("request")
        if not request:
            continue
        body = copy.deepcopy(request)
        body["model"] = model
        # Force a state-cache miss in both services without changing the action
        # candidates. This isolates the value of precomputed candidate vectors.
        body.setdefault("state", {})["cache_benchmark_nonce"] = str(uuid.uuid4())
        requests.append(body)
    if not requests:
        raise ValueError(f"no recorded model requests in {trace}")
    return requests


def _call(client: httpx.Client, endpoint: str, body: dict) -> dict:
    started = time.perf_counter()
    response = client.post(endpoint, json=body, timeout=90)
    response.raise_for_status()
    result = response.json()
    choices = {
        question: answer.get("choice")
        for question, answer in result.get("answers", {}).items()
    }
    operation = choices.get("operation")
    selected_target = choices.get(f"{str(operation).lower()}_target")
    return {
        "wall_ms": round((time.perf_counter() - started) * 1000, 3),
        "server_ms": float(response.headers["x-clm-latency-ms"]),
        "input_tokens": int(result.get("usage", {}).get("input_tokens", 0) or 0),
        "choices": choices,
        "executed_action": [operation, selected_target],
    }


def _summary(rows: list[dict]) -> dict:
    server = [row["server_ms"] for row in rows]
    wall = [row["wall_ms"] for row in rows]
    return {
        "requests": len(rows),
        "total_server_ms": round(sum(server), 3),
        "mean_server_ms": round(statistics.fmean(server), 3),
        "median_server_ms": round(statistics.median(server), 3),
        "total_wall_ms": round(sum(wall), 3),
        "mean_wall_ms": round(statistics.fmean(wall), 3),
        "median_wall_ms": round(statistics.median(wall), 3),
        "total_input_tokens": sum(row["input_tokens"] for row in rows),
    }


def benchmark(trace: Path, cold_url: str, warm_url: str, model: str) -> dict:
    bodies = _requests(trace, model)
    rows = {"cold": [], "candidate_warm": [], "exact_repeat": []}
    cold_endpoint = cold_url.rstrip("/") + "/v1/systemone"
    warm_endpoint = warm_url.rstrip("/") + "/v1/systemone"
    with httpx.Client(http2=True) as cold, httpx.Client(http2=True) as warm:
        for index, body in enumerate(bodies):
            # Alternate request order so the shared encoder's prefix cache does
            # not systematically favor one CLM service.
            order = ("cold", "candidate_warm") if index % 2 == 0 else ("candidate_warm", "cold")
            first = {}
            for phase in order:
                client, endpoint = (
                    (cold, cold_endpoint) if phase == "cold" else (warm, warm_endpoint)
                )
                row = _call(client, endpoint, body)
                row["index"] = index
                rows[phase].append(row)
                first[phase] = row["choices"]
            repeated = _call(warm, warm_endpoint, body)
            repeated["index"] = index
            repeated["agrees_with_candidate_warm"] = repeated["choices"] == first["candidate_warm"]
            rows["exact_repeat"].append(repeated)

    summary = {phase: _summary(values) for phase, values in rows.items()}
    summary["candidate_warm_choice_agreement_with_cold"] = round(
        sum(
            cold["choices"] == warm["choices"]
            for cold, warm in zip(rows["cold"], rows["candidate_warm"], strict=True)
        ) / len(bodies),
        4,
    )
    summary["candidate_warm_action_agreement_with_cold"] = round(
        sum(
            cold["executed_action"] == warm["executed_action"]
            for cold, warm in zip(rows["cold"], rows["candidate_warm"], strict=True)
        ) / len(bodies),
        4,
    )
    summary["exact_repeat_choice_agreement"] = round(
        sum(row["agrees_with_candidate_warm"] for row in rows["exact_repeat"]) / len(bodies),
        4,
    )
    return {
        "trace": str(trace.resolve()),
        "model": model,
        "summary": summary,
        "rows": rows,
        "notes": {
            "cold": "Fresh state and no projected candidate cache in the CLM service.",
            "candidate_warm": "Fresh state with reusable candidate vectors precomputed.",
            "exact_repeat": "Identical state and candidates repeated after the warm call.",
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", type=Path, required=True)
    parser.add_argument("--cold-url", required=True)
    parser.add_argument("--warm-url", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = benchmark(args.trace, args.cold_url, args.warm_url, args.model)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    main()
