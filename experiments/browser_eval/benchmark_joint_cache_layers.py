"""Measure reusable action caching on fresh, held-out joint-action states.

The benchmark compares two identical CLM services. The warm service receives
the complete training action catalog before evaluation; the cold service does
not. Every held-out state receives a unique nonce, so neither service can reuse
the state embedding. An exact-repeat phase then measures the upper bound when
the complete request is cached.
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import httpx


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _load_rows(path: Path) -> list[dict[str, Any]]:
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    if not rows:
        raise ValueError(f"no rows in {path}")
    return rows


def _question(row: dict[str, Any]) -> dict[str, Any]:
    questions = json.loads(row["questions"])
    if set(questions) != {"action"}:
        raise ValueError(f"{row['id']} is not a joint-action row")
    question = questions["action"]
    if question.get("type") != "choice" or not question.get("criteria"):
        raise ValueError(f"{row['id']} has no action choices")
    return question


def _catalog(rows: list[dict[str, Any]]) -> list[object]:
    unique: dict[str, object] = {}
    for row in rows:
        for value in _question(row)["criteria"].values():
            unique.setdefault(_canonical(value), value)
    return list(unique.values())


def _requests(
    rows: list[dict[str, Any]],
    model: str,
    unique_states_only: bool,
) -> list[dict[str, Any]]:
    state_counts = Counter(row["state"] for row in rows)
    requests = []
    for row in rows:
        if unique_states_only and state_counts[row["state"]] != 1:
            continue
        state = json.loads(row["state"])
        requests.append({
            "id": row["id"],
            "task_id": row["task_id"],
            "gold": str(json.loads(row["gold"])["action"]["label"]),
            "body": {
                "model": model,
                "state": state,
                "questions": {"action": _question(row)},
            },
        })
    return requests


def _endpoint(base_url: str) -> str:
    return base_url.rstrip("/") + "/v1/systemone"


def _health(client: httpx.Client, base_url: str) -> dict[str, Any]:
    response = client.get(base_url.rstrip("/") + "/health", timeout=30)
    response.raise_for_status()
    return response.json()


def _cache_counters(health: dict[str, Any]) -> dict[str, int]:
    totals = {"hits": 0, "misses": 0, "used": 0}

    def visit(value: object) -> None:
        if isinstance(value, dict):
            for key in totals:
                item = value.get(key)
                if isinstance(item, int):
                    totals[key] += item
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(health.get("cache", {}))
    return totals


def _counter_delta(after: dict[str, int], before: dict[str, int]) -> dict[str, int]:
    return {key: after[key] - before[key] for key in before}


def _warm_catalog(
    client: httpx.Client,
    base_url: str,
    model: str,
    catalog: list[object],
    batch_size: int,
) -> dict[str, Any]:
    if batch_size < 2:
        raise ValueError("batch size must be at least two")
    started = time.perf_counter()
    calls = tokens = 0
    for offset in range(0, len(catalog), batch_size):
        chunk = catalog[offset:offset + batch_size]
        response = client.post(_endpoint(base_url), json={
            "model": model,
            "state": {"cache_warmup": "joint_action_training_catalog"},
            "questions": {
                "action": {
                    "type": "choice",
                    "criteria": {str(index): value for index, value in enumerate(chunk)},
                    "instructions": "Warm reusable action vectors; ignore the selected answer.",
                }
            },
        }, timeout=180)
        response.raise_for_status()
        result = response.json()
        calls += 1
        tokens += int(result.get("usage", {}).get("input_tokens", 0) or 0)
    return {
        "candidates": len(catalog),
        "calls": calls,
        "encoder_tokens": tokens,
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 3),
    }


def _call(client: httpx.Client, base_url: str, body: dict[str, Any]) -> dict[str, Any]:
    started = time.perf_counter()
    response = client.post(_endpoint(base_url), json=body, timeout=180)
    wall_ms = (time.perf_counter() - started) * 1000
    response.raise_for_status()
    result = response.json()
    answer = result["answers"]["action"]
    return {
        "choice": str(answer["choice"]),
        "probability": answer.get("probability"),
        "server_ms": float(response.headers["x-clm-latency-ms"]),
        "wall_ms": round(wall_ms, 3),
        "input_tokens": int(result.get("usage", {}).get("input_tokens", 0) or 0),
    }


def _stats(rows: list[dict[str, Any]]) -> dict[str, Any]:
    server = [row["server_ms"] for row in rows]
    wall = [row["wall_ms"] for row in rows]
    return {
        "requests": len(rows),
        "correct": sum(row["correct"] for row in rows),
        "accuracy": round(sum(row["correct"] for row in rows) / len(rows), 4),
        "mean_server_ms": round(statistics.fmean(server), 3),
        "median_server_ms": round(statistics.median(server), 3),
        "p95_server_ms": round(sorted(server)[max(0, int(len(server) * 0.95) - 1)], 3),
        "mean_wall_ms": round(statistics.fmean(wall), 3),
        "median_wall_ms": round(statistics.median(wall), 3),
        "total_server_ms": round(sum(server), 3),
        "total_input_tokens": sum(row["input_tokens"] for row in rows),
    }


def _by_task(rows: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[row["task_id"]].append(row)
    return {task_id: _stats(items) for task_id, items in sorted(grouped.items())}


def _workload_stats(rows: list[dict[str, Any]]) -> dict[str, float]:
    return {
        "mean_input_tokens": round(statistics.fmean(row["input_tokens"] for row in rows), 3),
        "mean_candidates": round(statistics.fmean(row["candidates"] for row in rows), 3),
        "mean_catalog_coverage": round(statistics.fmean(row["coverage"] for row in rows), 4),
    }


def benchmark(
    train: Path,
    test: Path,
    cold_url: str,
    warm_url: str,
    model: str,
    batch_size: int = 96,
    unique_states_only: bool = True,
) -> dict[str, Any]:
    train_rows = _load_rows(train)
    test_rows = _load_rows(test)
    catalog = _catalog(train_rows)
    catalog_keys = {_canonical(value) for value in catalog}
    requests = _requests(test_rows, model, unique_states_only)

    coverage = {}
    for item in requests:
        values = list(item["body"]["questions"]["action"]["criteria"].values())
        covered = sum(_canonical(value) in catalog_keys for value in values)
        coverage[item["id"]] = {
            "candidates": len(values),
            "covered": covered,
            "coverage": covered / len(values),
        }

    phase_rows: dict[str, list[dict[str, Any]]] = {
        "natural_cold": [],
        "action_precomputed": [],
        "exact_repeat": [],
    }
    with httpx.Client() as cold, httpx.Client() as warm:
        initial = {
            "cold": _cache_counters(_health(cold, cold_url)),
            "warm": _cache_counters(_health(warm, warm_url)),
        }
        warmup = _warm_catalog(warm, warm_url, model, catalog, batch_size)
        after_warmup = _cache_counters(_health(warm, warm_url))

        for index, item in enumerate(requests):
            variants = (
                (("natural_cold", cold, cold_url), ("action_precomputed", warm, warm_url))
                if index % 2 == 0
                else (("action_precomputed", warm, warm_url), ("natural_cold", cold, cold_url))
            )
            for phase, client, url in variants:
                row = _call(client, url, item["body"])
                row.update({
                    "index": index,
                    "id": item["id"],
                    "task_id": item["task_id"],
                    "gold": item["gold"],
                    "correct": row["choice"] == item["gold"],
                    **coverage[item["id"]],
                })
                phase_rows[phase].append(row)

        after_fresh = {
            "cold": _cache_counters(_health(cold, cold_url)),
            "warm": _cache_counters(_health(warm, warm_url)),
        }

        for index, item in enumerate(requests):
            row = _call(warm, warm_url, item["body"])
            row.update({
                "index": index,
                "id": item["id"],
                "task_id": item["task_id"],
                "gold": item["gold"],
                "correct": row["choice"] == item["gold"],
                **coverage[item["id"]],
            })
            phase_rows["exact_repeat"].append(row)

        final = _cache_counters(_health(warm, warm_url))

    summary = {phase: _stats(rows) for phase, rows in phase_rows.items()}
    cold_by_id = {row["id"]: row for row in phase_rows["natural_cold"]}
    warm_by_id = {row["id"]: row for row in phase_rows["action_precomputed"]}
    summary["choice_agreement_cold_vs_precomputed"] = round(
        sum(cold_by_id[key]["choice"] == warm_by_id[key]["choice"] for key in cold_by_id)
        / len(cold_by_id),
        4,
    )
    # Both CLM services share one Qwen encoder. The second call for an identical
    # state can therefore inherit the encoder's prefix cache. Compare only the
    # alternating first calls, which use disjoint but balanced held-out states.
    cold_first = [row for row in phase_rows["natural_cold"] if row["index"] % 2 == 0]
    warm_first = [row for row in phase_rows["action_precomputed"] if row["index"] % 2 == 1]
    cold_first_stats = _stats(cold_first)
    warm_first_stats = _stats(warm_first)
    summary["first_touch_disjoint"] = {
        "natural_cold": {**cold_first_stats, **_workload_stats(cold_first)},
        "action_precomputed": {**warm_first_stats, **_workload_stats(warm_first)},
        "server_reduction_percent": round(
            100
            * (cold_first_stats["mean_server_ms"] - warm_first_stats["mean_server_ms"])
            / cold_first_stats["mean_server_ms"],
            2,
        ),
        "note": (
            "Each state is sent once and only to its assigned service; alternating rows "
            "keeps state length, candidate count, and route mix comparable."
        ),
    }
    coverage_values = [item["coverage"] for item in coverage.values()]
    return {
        "protocol": {
            "train": str(train.resolve()),
            "test": str(test.resolve()),
            "model": model,
            "test_rows": len(requests),
            "tasks": sorted({item["task_id"] for item in requests}),
            "training_catalog_candidates": len(catalog),
            "mean_test_candidate_coverage": round(statistics.fmean(coverage_values), 4),
            "fully_covered_test_rows": sum(value == 1 for value in coverage_values),
            "state_cache_control": (
                "Only test rows whose original serialized state appears once are included; "
                "the two services start empty."
                if unique_states_only
                else "All test states are included without modification."
            ),
            "order": "Cold-first and precomputed-first alternate by row.",
        },
        "warmup": warmup,
        "summary": summary,
        "per_task": {
            phase: _by_task(rows) for phase, rows in phase_rows.items()
        },
        "cache_counters": {
            "initial": initial,
            "warmup_delta": _counter_delta(after_warmup, initial["warm"]),
            "fresh_cold_delta": _counter_delta(after_fresh["cold"], initial["cold"]),
            "fresh_precomputed_delta": _counter_delta(after_fresh["warm"], after_warmup),
            "exact_repeat_delta": _counter_delta(final, after_fresh["warm"]),
        },
        "rows": phase_rows,
        "notes": {
            "natural_cold": "Fresh states begin with an empty service cache; actions recur naturally across rows.",
            "action_precomputed": (
                "Fresh states use the complete training action catalog preloaded "
                "into the served head."
            ),
            "exact_repeat": "The same precomputed-service requests repeat after their first evaluation.",
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train", type=Path, required=True)
    parser.add_argument("--test", type=Path, required=True)
    parser.add_argument("--cold-url", required=True)
    parser.add_argument("--warm-url", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--batch-size", type=int, default=96)
    parser.add_argument(
        "--include-duplicate-states",
        action="store_true",
        help="Include repeated original state strings instead of restricting to unique states.",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = benchmark(
        args.train,
        args.test,
        args.cold_url,
        args.warm_url,
        args.model,
        args.batch_size,
        not args.include_duplicate_states,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({
        "protocol": result["protocol"],
        "warmup": result["warmup"],
        "summary": result["summary"],
        "cache_counters": result["cache_counters"],
    }, indent=2))


if __name__ == "__main__":
    main()
