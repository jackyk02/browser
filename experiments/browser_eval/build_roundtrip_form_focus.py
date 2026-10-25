"""Build auditable form-stage corrections from failed round-trip traces.

Failed trajectories are not treated as demonstrations. A row is emitted only
when the current form values mechanically establish the missing prerequisite:
fill origin, fill destination, or open the departure calendar. The model's
executed action is retained as the sole hard negative.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path


def _fold(value: object) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    return re.sub(
        r"[^a-z0-9]+", " ", text.encode("ascii", "ignore").decode().casefold()
    ).strip()


def _selected_label(step: dict) -> str:
    action = step["selected_discrete_action"]
    operation = str(action["operation"])
    target = action.get("target")
    return f"{operation}:{target}" if target is not None else operation


def _field(elements: list[dict], prefix: str) -> dict | None:
    return next(
        (item for item in elements if str(item.get("label", "")).startswith(prefix)),
        None,
    )


def _criterion(criteria: dict, pattern: str) -> str | None:
    regex = re.compile(pattern, re.IGNORECASE)
    return next(
        (str(label) for label, value in criteria.items() if regex.search(str(value))),
        None,
    )


def _correction(step: dict, task: dict) -> tuple[str, str] | None:
    request = step.get("model_request")
    question = (request or {}).get("questions", {}).get("action")
    if not question:
        return None
    instructions = question.get("instructions", {})
    goal = instructions.get("goal", "") if isinstance(instructions, dict) else ""
    if "round-trip flights" not in str(goal).casefold():
        return None
    criteria = question.get("criteria", {})
    elements = request.get("state", {}).get("elements", [])
    ticket = _field(elements, "Change ticket type") or _field(
        elements, "Select your ticket type"
    )
    if ticket is None or _fold(ticket.get("value")) != "round trip":
        return None

    origin = _field(elements, "Where from")
    destination = _field(elements, "Where to")
    departure = _field(elements, "Departure")
    origin_value = _fold((origin or {}).get("value"))
    destination_value = _fold((destination or {}).get("value"))

    if origin is not None and origin_value != _fold(task["origin"]):
        target = _criterion(criteria, r"^type text into (?:combobox|textbox) Where from\?")
        return (target, "fill_missing_origin") if target else None
    if destination is not None and destination_value != _fold(task["destination"]):
        target = _criterion(criteria, r"^type text into (?:combobox|textbox) Where to\?")
        return (target, "fill_missing_destination") if target else None
    if departure is not None and not _fold(departure.get("value")):
        target = _criterion(criteria, r"^click (?:textbox|button) Open Departure$")
        return (target, "open_departure_calendar") if target else None
    return None


def build(traces: list[Path], output: Path) -> dict:
    rows = []
    counts = Counter()
    seen = set()
    for trace in traces:
        result = json.loads(trace.read_text())
        if result.get("success"):
            continue
        task = result["task"]
        source_task = (
            f"roundtrip-form-train-{trace.stem}-{task['departure']}-{task['return']}"
        )
        for step in result.get("trajectory", []):
            correction = _correction(step, task)
            if correction is None:
                continue
            gold, reason = correction
            wrong = _selected_label(step)
            question = step["model_request"]["questions"]["action"]
            criteria = question["criteria"]
            if gold == wrong or gold not in criteria or wrong not in criteria:
                continue
            key = (source_task, reason, gold, wrong)
            if counts[key] >= 2:
                continue
            identity = json.dumps(
                [step["model_request"]["state"], gold, wrong],
                sort_keys=True,
                ensure_ascii=False,
            )
            digest = hashlib.sha256(identity.encode()).hexdigest()[:20]
            if digest in seen:
                continue
            seen.add(digest)
            counts[key] += 1
            rows.append({
                "id": f"roundtrip-form-focus:{digest}",
                "workflow": "all",
                "state": json.dumps(step["model_request"]["state"], ensure_ascii=False),
                "questions": json.dumps({
                    "action": {
                        **question,
                        "criteria": {gold: criteria[gold], wrong: criteria[wrong]},
                    }
                }, ensure_ascii=False),
                "gold": json.dumps({"action": {"label": gold}}, ensure_ascii=False),
                "task_id": source_task,
                "trajectory_id": source_task,
                "step_idx": step["step"],
                "representation": "stable-flight-state-v2",
                "augmentation": "observed_roundtrip_form_hard_negative",
                "hard_negative": {
                    "executed_wrong_action": wrong,
                    "correction_reason": reason,
                    "source_model": result["model"]["general"],
                    "source_trace": str(trace.resolve()),
                },
            })
    if not rows:
        raise ValueError("No mechanically verifiable round-trip form corrections found")
    text = "".join(
        json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
        for row in rows
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text)
    manifest = {
        "description": "Mechanically verified form-stage corrections from failed round-trip traces.",
        "rows": len(rows),
        "reasons": dict(sorted(Counter(
            row["hard_negative"]["correction_reason"] for row in rows
        ).items())),
        "source_traces": [str(path.resolve()) for path in traces],
        "consumed_task_ids": sorted({row["task_id"] for row in rows}),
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
