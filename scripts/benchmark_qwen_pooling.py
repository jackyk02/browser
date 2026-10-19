#!/usr/bin/env python3
"""Benchmark the Qwen pooling endpoint with browser-like request shapes."""

from __future__ import annotations

import argparse
import json
import statistics
import time
import uuid
from pathlib import Path

import requests


def words(count: int, seed: str) -> str:
    vocabulary = (
        "button field airport calendar departure return autocomplete suggestion selected "
        "expanded search flight route current value element click type text target goal"
    ).split()
    return " ".join(vocabulary[i % len(vocabulary)] for i in range(count)) + f" {seed}"


def post(session: requests.Session, url: str, inputs: list[str]) -> dict:
    started = time.perf_counter()
    response = session.post(
        url,
        json={
            "model": "qwen3-8b",
            "input": inputs,
            "encoding_format": "base64",
            "truncate_prompt_tokens": 8192,
        },
        timeout=300,
    )
    response.raise_for_status()
    payload = response.json()
    return {
        "wall_ms": (time.perf_counter() - started) * 1000,
        "tokens": int((payload.get("usage") or {}).get("prompt_tokens", 0) or 0),
        "inputs": len(inputs),
    }


def chunks(values: list[str], size: int) -> list[list[str]]:
    return [values[i : i + size] for i in range(0, len(values), size)]


def run_case(
    session: requests.Session,
    url: str,
    name: str,
    repeat: int,
    candidate_batch: int,
) -> dict:
    nonce = uuid.uuid4().hex[:10]
    if name == "tiny":
        batches = [[
            f"state goal {nonce}",
            "move left",
            "move right",
            "wait",
        ]]
    elif name == "form":
        state = words(500, f"form-{nonce}")
        candidates = [f"candidate-{i} airport form control {nonce}" for i in range(36)]
        batches = [[state + f" question-{i}" for i in range(3)], *chunks(candidates, candidate_batch)]
    elif name == "calendar":
        state = words(1800, f"calendar-{nonce}")
        candidates = [f"calendar option {i} date June {i % 30 + 1} 2027 {nonce}" for i in range(90)]
        batches = [[state + f" question-{i}" for i in range(3)], *chunks(candidates, candidate_batch)]
    else:
        raise ValueError(name)
    calls = [post(session, url, batch) for batch in batches]
    return {
        "case": name,
        "repeat": repeat,
        "wall_ms": sum(call["wall_ms"] for call in calls),
        "tokens": sum(call["tokens"] for call in calls),
        "calls": calls,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8090/v1/embeddings")
    parser.add_argument("--label", required=True)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--candidate-batch", type=int, default=32)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    session = requests.Session()
    post(session, args.url, ["warm up the pooling endpoint"])
    rows = [
        run_case(session, args.url, case, repeat, args.candidate_batch)
        for repeat in range(args.repeats)
        for case in ("tiny", "form", "calendar")
    ]
    summary = {}
    for case in ("tiny", "form", "calendar"):
        values = [row["wall_ms"] for row in rows if row["case"] == case]
        summary[case] = {
            "mean_ms": statistics.mean(values),
            "median_ms": statistics.median(values),
            "min_ms": min(values),
            "max_ms": max(values),
        }
    result = {"label": args.label, "summary": summary, "rows": rows}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result["summary"], indent=2))


if __name__ == "__main__":
    main()
