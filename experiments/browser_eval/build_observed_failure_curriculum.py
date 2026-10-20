"""Build a small CLM curriculum from auditable mistakes in live flight traces.

The builder never treats a failed trajectory as an expert demonstration.  It
extracts only states where the requested next action is mechanically
verifiable from the form state: fill the first missing route field, select an
exact city autocomplete option, correct a mismatched route value, or wait for
already-submitted results.  The model's executed mistake is retained as the
single hard negative.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def _fold(value: object) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    return re.sub(r"[^a-z0-9]+", " ", text.encode("ascii", "ignore").decode().casefold()).strip()


def _action_label(step: dict) -> str:
    action = step["selected_discrete_action"]
    operation = str(action["operation"])
    target = action.get("target")
    return f"{operation}:{target}" if target is not None else operation


def _field(elements: list[dict], prefix: str) -> dict | None:
    return next(
        (item for item in elements if str(item.get("label", "")).strip().startswith(prefix)),
        None,
    )


def _criterion_for(criteria: dict, pattern: str) -> str | None:
    regex = re.compile(pattern, re.IGNORECASE)
    return next((str(label) for label, text in criteria.items() if regex.search(str(text))), None)


def _exact_option(criteria: dict, city: str) -> str | None:
    desired = _fold(city)
    matches = []
    for label, text in criteria.items():
        folded = _fold(text)
        if folded.startswith(f"click option {desired} ") or folded == f"click option {desired}":
            matches.append(str(label))
    return matches[0] if matches else None


def _correction(step: dict, task: dict) -> tuple[str, str] | None:
    request = step.get("model_request")
    if not request or "action" not in request.get("questions", {}):
        return None
    state = request["state"]
    criteria = request["questions"]["action"].get("criteria", {})
    actual = _action_label(step)
    page_text = str(state.get("page", {}).get("text", ""))

    elements = state.get("elements", [])
    recent = state.get("recent_actions", [])
    last_fill = next((item for item in reversed(recent) if item.get("kind") == "fill"), None)
    if last_fill:
        field_name = str(last_fill.get("action", ""))
        city = task["origin"] if field_name.strip().startswith("Where from") else task["destination"]
        target = _exact_option(criteria, city)
        if target:
            return None if actual == target else (target, "wrong_autocomplete_option")

    ticket_type = _field(elements, "Change ticket type")
    if ticket_type is None or _fold(ticket_type.get("value")) != "one way":
        # Changing the ticket type and selecting One way are valid prerequisites;
        # do not relabel those states as route-field mistakes. Autocomplete
        # overlays omit that control, so their exact-option check runs first.
        return None

    origin = _field(elements, "Where from")
    destination = _field(elements, "Where to")
    if origin and str(origin.get("expanded", "false")) == "false":
        origin_target = _criterion_for(criteria, r"^type text into combobox Where from\?")
        origin_value = _fold(origin.get("value"))
        if not origin_value or origin_value != _fold(task["origin"]):
            if origin_target:
                if actual == origin_target:
                    return None
                reason = "missing_origin" if not origin_value else "mismatched_origin"
                return origin_target, reason

    if destination and str(destination.get("expanded", "false")) == "false":
        destination_target = _criterion_for(criteria, r"^type text into combobox Where to\?")
        destination_value = _fold(destination.get("value"))
        if not destination_value or destination_value != _fold(task["destination"]):
            if destination_target:
                if actual == destination_target:
                    return None
                reason = "missing_destination" if not destination_value else "mismatched_destination"
                return destination_target, reason

    departure = _field(elements, "Departure")
    search_target = _criterion_for(criteria, r"^click button Search$")
    url = str(state.get("page", {}).get("url", ""))
    route_ready = (
        origin
        and destination
        and departure
        and _fold(origin.get("value")) == _fold(task["origin"])
        and _fold(destination.get("value")) == _fold(task["destination"])
        and bool(_fold(departure.get("value")))
    )
    if (
        route_ready
        and search_target
        and "/travel/flights/search" not in url
        and actual != search_target
    ):
        return search_target, "ready_to_search"

    if "flight results: not yet visible" in page_text:
        return ("WAIT", "submitted_results_loading") if actual != "WAIT" else None
    return None


def build(base: Path, traces: list[Path], output: Path, copies: int = 6) -> dict:
    if copies < 1:
        raise ValueError("copies must be positive")
    base_train = _read(base / "train.jsonl")
    base_test_path = base / "test.jsonl"
    base_test = _read(base_test_path)

    focused = []
    seen = set()
    per_issue_task = Counter()
    for trace_path in traces:
        result = json.loads(trace_path.read_text())
        if result.get("success"):
            continue
        task = result["task"]
        for step in result.get("trajectory", []):
            correction = _correction(step, task)
            if correction is None:
                continue
            gold, reason = correction
            actual = _action_label(step)
            request = step["model_request"]
            question = request["questions"]["action"]
            criteria = question["criteria"]
            if gold not in criteria or actual not in criteria or gold == actual:
                continue
            # Repeated WAIT loops can expose the same mistake with only a longer
            # recent-action list.  Two examples per task/issue/negative are enough.
            bucket = (task["id"], reason, gold, actual)
            if per_issue_task[bucket] >= 2:
                continue
            identity = json.dumps(
                [request["state"], gold, actual], sort_keys=True, ensure_ascii=False
            )
            digest = hashlib.sha256(identity.encode()).hexdigest()[:20]
            if digest in seen:
                continue
            seen.add(digest)
            per_issue_task[bucket] += 1
            focused_question = {
                **question,
                "criteria": {gold: criteria[gold], actual: criteria[actual]},
            }
            focused.append({
                "id": f"observed-failure:{digest}",
                "workflow": "all",
                "state": json.dumps(request["state"], ensure_ascii=False),
                "questions": json.dumps({"action": focused_question}, ensure_ascii=False),
                "gold": json.dumps({"action": {"label": gold}}, ensure_ascii=False),
                "task_id": task["id"],
                "trajectory_id": result["trial_id"],
                "step_idx": step["step"],
                "representation": "stable-flight-state-v2",
                "augmentation": "observed_failure_hard_negative",
                "hard_negative": {
                    "executed_wrong_action": actual,
                    "correction_reason": reason,
                    "source_model": result["model"]["name"],
                    "source_trace": str(trace_path.resolve()),
                },
            })

    if not focused:
        raise ValueError("No mechanically verifiable corrections found")
    rehearsed = [
        {**row, "augmentation_id": f"{row['id']}:copy:{copy_index}"}
        for copy_index in range(copies)
        for row in focused
    ]
    train = base_train + rehearsed
    train_tasks = {row["task_id"] for row in train}
    test_tasks = {row["task_id"] for row in base_test}
    overlap = train_tasks & test_tasks
    if overlap:
        raise ValueError(f"Task leakage between train and test: {sorted(overlap)}")

    data = output / "all"
    train_sha = _write(data / "train.jsonl", train)
    test_sha = _write(data / "test.jsonl", base_test)
    if test_sha != hashlib.sha256(base_test_path.read_bytes()).hexdigest():
        raise ValueError("Held-out test rows changed")
    reasons = Counter(row["hard_negative"]["correction_reason"] for row in focused)
    manifest = {
        "base": str(base.resolve()),
        "policy": (
            "Use failed live trajectories only for mechanically verifiable recovery states. "
            "Each focused row contains the corrected executable action and the exact wrong "
            "action executed by the model. These source tasks are consumed by training and "
            "must not be reused for evaluation."
        ),
        "source_traces": [str(path.resolve()) for path in traces],
        "focused_rows": len(focused),
        "copies": copies,
        "rehearsal_rows": len(rehearsed),
        "base_train_rows": len(base_train),
        "train_rows": len(train),
        "test_rows": len(base_test),
        "reasons": dict(sorted(reasons.items())),
        "consumed_task_ids": sorted({row["task_id"] for row in focused}),
        "task_overlap": [],
        "train_sha256": train_sha,
        "test_sha256": test_sha,
        "test_unchanged_from_base": True,
    }
    output.mkdir(parents=True, exist_ok=True)
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--trace", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--copies", type=int, default=6)
    args = parser.parse_args()
    print(json.dumps(build(args.base, args.trace, args.output, args.copies), indent=2))


if __name__ == "__main__":
    main()
