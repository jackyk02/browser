"""Compare fresh and pooled HTTP clients on one recorded CLM decision."""

from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path

import httpx


def _request(client, endpoint: str, body: dict) -> dict:
    started = time.perf_counter()
    response = client.post(endpoint, json=body, timeout=60)
    response.raise_for_status()
    response.json()
    return {
        "wall_ms": (time.perf_counter() - started) * 1000,
        "server_ms": float(response.headers["x-clm-latency-ms"]),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", type=Path, required=True)
    parser.add_argument("--decision", type=int, default=0)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--repeats", type=int, default=10)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    trace = json.loads(args.trace.read_text())
    body = trace["snapshot"]["decisions"][args.decision]["request"]
    body["model"] = args.model

    with httpx.Client(http2=True) as warmup:
        _request(warmup, args.endpoint, body)

    fresh = [
        _request(httpx, args.endpoint, body)
        for _ in range(args.repeats)
    ]
    with httpx.Client(http2=True) as pooled_client:
        pooled = [
            _request(pooled_client, args.endpoint, body)
            for _ in range(args.repeats)
        ]
    summary = {
        "trace": str(args.trace.resolve()),
        "decision": args.decision,
        "model": args.model,
        "repeats": args.repeats,
        "fresh_client": {
            "mean_wall_ms": statistics.fmean(item["wall_ms"] for item in fresh),
            "median_wall_ms": statistics.median(item["wall_ms"] for item in fresh),
            "mean_server_ms": statistics.fmean(item["server_ms"] for item in fresh),
        },
        "pooled_client": {
            "mean_wall_ms": statistics.fmean(item["wall_ms"] for item in pooled),
            "median_wall_ms": statistics.median(item["wall_ms"] for item in pooled),
            "mean_server_ms": statistics.fmean(item["server_ms"] for item in pooled),
        },
        "raw": {"fresh_client": fresh, "pooled_client": pooled},
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
