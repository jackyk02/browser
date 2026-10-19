"""Benchmark price-free calendar state and reusable date-action embeddings."""

from __future__ import annotations

import argparse
import copy
import json
import statistics
import time
from datetime import date, timedelta
from pathlib import Path

import httpx


def _endpoint(base_url: str) -> str:
    return base_url.rstrip("/") + "/v1/systemone"


def _health(client: httpx.Client, base_url: str) -> dict:
    response = client.get(base_url.rstrip("/") + "/health", timeout=30)
    response.raise_for_status()
    return response.json()


def _pool_stats(health: dict) -> dict:
    return dict((health.get("cache") or {}).get("pools", {}).get("512", {}))


def _call(client: httpx.Client, base_url: str, body: dict) -> dict:
    before = _pool_stats(_health(client, base_url))
    started = time.perf_counter()
    response = client.post(_endpoint(base_url), json=body, timeout=180)
    wall_ms = (time.perf_counter() - started) * 1000
    response.raise_for_status()
    result = response.json()
    after = _pool_stats(_health(client, base_url))
    answer = result["answers"]["action"]
    return {
        "choice": answer["choice"],
        "confidence": answer.get("confidence"),
        "wall_ms": round(wall_ms, 3),
        "server_ms": float(response.headers["x-clm-latency-ms"]),
        "input_tokens": int(result.get("usage", {}).get("input_tokens", 0) or 0),
        "cache_delta": {
            key: int(after.get(key, 0)) - int(before.get(key, 0))
            for key in ("hits", "misses", "used", "evictions")
        },
    }


def _date_actions(start: date, end: date) -> list[str]:
    return [
        f"click button date {start + timedelta(days=offset)}"
        for offset in range((end - start).days + 1)
    ]


def _warm_actions(
    client: httpx.Client,
    base_url: str,
    model: str,
    candidates: list[str],
    batch: int,
) -> dict:
    started = time.perf_counter()
    calls = tokens = 0
    for offset in range(0, len(candidates), batch):
        chunk = candidates[offset : offset + batch]
        body = {
            "model": model,
            "state": {"cache_warmup": "price_free_calendar_catalog"},
            "questions": {
                "action": {
                    "type": "choice",
                    "criteria": {str(index): value for index, value in enumerate(chunk)},
                    "instructions": "Warm reusable action vectors; ignore the answer.",
                }
            },
        }
        response = client.post(_endpoint(base_url), json=body, timeout=180)
        response.raise_for_status()
        result = response.json()
        tokens += int(result.get("usage", {}).get("input_tokens", 0) or 0)
        calls += 1
    return {
        "candidates": len(candidates),
        "calls": calls,
        "input_tokens": tokens,
        "elapsed_ms": round((time.perf_counter() - started) * 1000, 3),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old-url", required=True)
    parser.add_argument("--new-url", required=True)
    parser.add_argument("--old-request", type=Path, required=True)
    parser.add_argument("--new-request", type=Path, required=True)
    parser.add_argument("--start", type=date.fromisoformat, default=date(2026, 1, 1))
    parser.add_argument("--end", type=date.fromisoformat, default=date(2030, 12, 31))
    parser.add_argument("--batch", type=int, default=96)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    old = json.loads(args.old_request.read_text())
    new = json.loads(args.new_request.read_text())
    model = str(new["model"])
    common = [
        "click button previous month",
        "click button next month",
        "click button confirm calendar",
        "scroll down",
        "wait",
        "done",
        "blocked",
    ]
    catalog = list(dict.fromkeys([*_date_actions(args.start, args.end), *common]))

    with httpx.Client() as client:
        result = {
            "protocol": {
                "model": model,
                "old_url": args.old_url,
                "new_url": args.new_url,
                "date_start": args.start.isoformat(),
                "date_end": args.end.isoformat(),
                "fresh_state_probe": True,
            },
            "old_bytes": len(json.dumps(old, ensure_ascii=False)),
            "new_bytes": len(json.dumps(new, ensure_ascii=False)),
            "cold_price_bearing": _call(client, args.old_url, old),
            "cold_price_free": _call(client, args.new_url, new),
        }
        result["warmup"] = _warm_actions(
            client, args.new_url, model, catalog, args.batch
        )
        warm_calls = []
        for repeat in range(args.repeats):
            probe = copy.deepcopy(new)
            probe["state"]["cache_probe_nonce"] = f"fresh-state-{repeat}"
            warm_calls.append(_call(client, args.new_url, probe))
        result["precomputed_dates_fresh_state"] = {
            "calls": warm_calls,
            "mean_server_ms": round(statistics.fmean(row["server_ms"] for row in warm_calls), 3),
            "median_server_ms": round(statistics.median(row["server_ms"] for row in warm_calls), 3),
            "mean_input_tokens": round(
                statistics.fmean(row["input_tokens"] for row in warm_calls), 3
            ),
        }
        repeat_body = copy.deepcopy(new)
        repeat_body["state"]["cache_probe_nonce"] = "exact-repeat"
        result["exact_repeat_first"] = _call(client, args.new_url, repeat_body)
        result["exact_repeat_second"] = _call(client, args.new_url, repeat_body)
        result["final_health"] = _health(client, args.new_url)

    text = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text)
    print(text, end="")


if __name__ == "__main__":
    main()
