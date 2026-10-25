"""Build auditable round-trip corrections from failed live CLM traces.

Only the ticket-type prerequisite is relabelled.  A row is accepted when the
goal explicitly requests a round trip and the current Google Flights control
shows either the already-correct Round trip value, its open option menu, or an
incorrect One way value.  The executed wrong action is retained as the single
hard negative.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path


def _selected_label(step: dict) -> str:
    action = step["selected_discrete_action"]
    operation = str(action["operation"])
    target = action.get("target")
    return f"{operation}:{target}" if target is not None else operation


def _find(criteria: dict, pattern: str) -> str | None:
    regex = re.compile(pattern, re.IGNORECASE)
    return next((str(key) for key, value in criteria.items() if regex.search(str(value))), None)


def _correction(step: dict) -> tuple[str, str] | None:
    request = step.get("model_request")
    if not request:
        return None
    question = request.get("questions", {}).get("action")
    if not question:
        return None
    instructions = question.get("instructions", {})
    goal = instructions.get("goal", "") if isinstance(instructions, dict) else ""
    if "round-trip flights" not in str(goal).casefold():
        return None
    criteria = question.get("criteria", {})
    page_text = str(request.get("state", {}).get("page", {}).get("text", ""))

    if "Change ticket type. Round trip = Round trip (expanded=false)" in page_text:
        gold = _find(criteria, r"^type text into combobox Where from\?")
        return (gold, "preserve_satisfied_round_trip") if gold else None
    if "Change ticket type. Round trip = Round trip (expanded=true)" in page_text:
        gold = _find(criteria, r"^click option Round trip$")
        return (gold, "close_round_trip_menu_without_switching") if gold else None
    if "Change ticket type. One way = One way (expanded=false)" in page_text:
        gold = _find(criteria, r"^click combobox Change ticket type\. One way$")
        return (gold, "recover_one_way_to_round_trip") if gold else None
    return None


def build(traces: list[Path], output: Path) -> dict:
    rows = []
    consumed = set()
    per_task_reason = Counter()
    for trace in traces:
        result = json.loads(trace.read_text())
        task = result["task"]
        source_task = (
            f"roundtrip-train-{trace.stem}-{task['departure']}-{task['return']}"
        )
        for step in result.get("trajectory", []):
            correction = _correction(step)
            if correction is None:
                continue
            gold, reason = correction
            bucket = (source_task, reason)
            if per_task_reason[bucket] >= 2:
                continue
            wrong = _selected_label(step)
            request = step["model_request"]
            question = request["questions"]["action"]
            criteria = question["criteria"]
            if wrong == gold or wrong not in criteria or gold not in criteria:
                continue
            digest = hashlib.sha256(
                json.dumps(
                    [request["state"], question["instructions"], gold, wrong],
                    ensure_ascii=False,
                    sort_keys=True,
                ).encode()
            ).hexdigest()[:20]
            rows.append({
                "id": f"roundtrip-focus:{digest}",
                "workflow": "all",
                "state": json.dumps(request["state"], ensure_ascii=False),
                "questions": json.dumps({
                    "action": {
                        **question,
                        "criteria": {gold: criteria[gold], wrong: criteria[wrong]},
                    },
                }, ensure_ascii=False),
                "gold": json.dumps({"action": {"label": gold}}, ensure_ascii=False),
                "task_id": source_task,
                "trajectory_id": source_task,
                "step_idx": step["step"],
                "representation": "stable-flight-state-v2",
                "augmentation": "observed_roundtrip_hard_negative",
                "hard_negative": {
                    "executed_wrong_action": wrong,
                    "correction_reason": reason,
                    "source_model": result["model"]["general"],
                    "source_trace": str(trace.resolve()),
                },
            })
            per_task_reason[bucket] += 1
            consumed.add(source_task)
    ids = [row["id"] for row in rows]
    if not rows or len(ids) != len(set(ids)):
        raise ValueError("Expected non-empty unique round-trip focus rows")
    text = "".join(
        json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
        for row in rows
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text)
    manifest = {
        "description": (
            "Mechanically verified ticket-type corrections from failed r134 "
            "round-trip traces; source tasks are consumed by training."
        ),
        "rows": len(rows),
        "source_traces": [str(path.resolve()) for path in traces],
        "consumed_task_ids": sorted(consumed),
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
    }
    output.with_suffix(".manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.trace, args.output), indent=2))


if __name__ == "__main__":
    main()
