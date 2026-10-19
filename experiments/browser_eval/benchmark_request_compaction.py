"""Measure whether smaller recorded CLM requests preserve the same choices."""

from __future__ import annotations

import argparse
import copy
import json
import statistics
import time
from collections import Counter, defaultdict
from pathlib import Path

import httpx


def _stage(request: dict) -> str:
    labels = " ".join(
        str(value.get("element", ""))
        for value in request.get("questions", {}).get("click_target", {}).get("criteria", {}).values()
        if isinstance(value, dict)
    ).casefold()
    if "departure date" in labels or ("] next" in labels and "] done" in labels):
        return "calendar"
    if "where from" in labels or "where to" in labels:
        return "form"
    return "other"


def _compact(request: dict, variant: str) -> dict:
    result = copy.deepcopy(request)
    state = result["state"]
    if variant in {"no_page_text", "compact_state"}:
        state["page"]["text"] = ""
    if variant == "compact_state":
        compact = []
        for element in state.get("elements", []):
            stateful = any(
                element.get(key) not in (None, "", False)
                for key in ("value", "checked", "selected", "expanded")
            )
            editable = any(
                operation in {"TYPE_TEXT", "SELECT"}
                for operation in element.get("operations", [])
            )
            if not stateful and not editable:
                continue
            compact.append({
                key: element[key]
                for key in ("label", "operations", "value", "checked", "selected", "expanded")
                if key in element
            })
        state["elements"] = compact
        state["recent_actions"] = state.get("recent_actions", [])[-5:]
    return result


def _post(client: httpx.Client, endpoint: str, body: dict) -> dict:
    started = time.perf_counter()
    response = client.post(endpoint, json=body, timeout=60)
    response.raise_for_status()
    return {
        "answers": response.json()["answers"],
        "wall_ms": (time.perf_counter() - started) * 1000,
        "server_ms": float(response.headers["x-clm-latency-ms"]),
    }


def _choices(answers: dict) -> dict[str, str]:
    return {
        question: answer["choice"]
        for question, answer in answers.items()
        if isinstance(answer, dict) and "choice" in answer
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", type=Path, action="append", required=True)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--per-stage", type=int, default=6)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    by_stage = defaultdict(list)
    for path in args.trace:
        result = json.loads(path.read_text())
        for decision in result["snapshot"].get("decisions", []):
            request = decision.get("request")
            if request:
                by_stage[_stage(request)].append(request)
    requests = [
        request
        for stage in ("calendar", "form", "other")
        for request in by_stage[stage][: args.per_stage]
    ]

    rows = []
    with httpx.Client(http2=True) as client:
        for index, original in enumerate(requests):
            baseline_body = copy.deepcopy(original)
            baseline_body["model"] = args.model
            baseline = _post(client, args.endpoint, baseline_body)
            for variant in ("no_page_text", "compact_state"):
                body = _compact(original, variant)
                body["model"] = args.model
                result = _post(client, args.endpoint, body)
                baseline_choices = _choices(baseline["answers"])
                choices = _choices(result["answers"])
                shared = set(baseline_choices) & set(choices)
                rows.append({
                    "request": index,
                    "stage": _stage(original),
                    "variant": variant,
                    "exact_request_agreement": choices == baseline_choices,
                    "question_agreement": sum(
                        choices[key] == baseline_choices[key] for key in shared
                    ) / max(1, len(shared)),
                    "baseline_wall_ms": baseline["wall_ms"],
                    "baseline_server_ms": baseline["server_ms"],
                    "wall_ms": result["wall_ms"],
                    "server_ms": result["server_ms"],
                    "baseline_bytes": len(json.dumps(baseline_body)),
                    "bytes": len(json.dumps(body)),
                })

    summary = {}
    for variant in ("no_page_text", "compact_state"):
        selected = [row for row in rows if row["variant"] == variant]
        summary[variant] = {
            "requests": len(selected),
            "exact_request_agreement": sum(row["exact_request_agreement"] for row in selected) / len(selected),
            "mean_question_agreement": statistics.fmean(row["question_agreement"] for row in selected),
            "mean_payload_reduction": statistics.fmean(
                1 - row["bytes"] / row["baseline_bytes"] for row in selected
            ),
            "median_server_ms": statistics.median(row["server_ms"] for row in selected),
            "median_wall_ms": statistics.median(row["wall_ms"] for row in selected),
            "stage_exact": dict(Counter(
                f"{row['stage']}:{row['exact_request_agreement']}" for row in selected
            )),
        }
    output = {"summary": summary, "rows": rows}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
