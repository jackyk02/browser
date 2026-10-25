"""Build auditable rows for Google Flights price sorting."""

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


def _candidate_text(value) -> str:
    if isinstance(value, dict) and "candidate" in value:
        return str(value["candidate"])
    return str(value)


def _price_menu_visible(step: dict | None) -> bool:
    question = ((step or {}).get("model_request") or {}).get("questions", {}).get(
        "action", {}
    )
    return any(
        re.search(r"^click menuitemradio Price$", _candidate_text(value), re.IGNORECASE)
        for value in question.get("criteria", {}).values()
    )


def build(traces: list[Path], output: Path) -> dict:
    rows = []
    counts = Counter()
    seen = set()
    for trace in traces:
        result = json.loads(trace.read_text())
        task_id = f"sort-train-{trace.stem}"
        trajectory = result.get("trajectory", [])
        for index, step in enumerate(trajectory):
            request = step.get("model_request")
            question = (request or {}).get("questions", {}).get("action")
            if not question:
                continue
            question = json.loads(json.dumps(question))
            instructions = question.get("instructions", {})
            goal = instructions.get("goal", "") if isinstance(instructions, dict) else ""
            if not re.search(r"sort.+(?:lowest|price)", str(goal), re.IGNORECASE):
                continue
            criteria = question.get("criteria", {})
            price_option = next((
                str(label)
                for label, value in criteria.items()
                if re.search(
                    r"^click menuitemradio Price$",
                    _candidate_text(value),
                    re.IGNORECASE,
                )
            ), None)
            sort_control = next((
                str(label)
                for label, value in criteria.items()
                if re.search(
                    r"^click button Sorted by top flights",
                    _candidate_text(value),
                    re.IGNORECASE,
                )
            ), None)
            sorted_control = next((
                str(label)
                for label, value in criteria.items()
                if re.search(
                    r"^click button Sorted by price",
                    _candidate_text(value),
                    re.IGNORECASE,
                )
            ), None)
            done = "DONE" if "DONE" in criteria else None
            gold = done if sorted_control else price_option or sort_control
            if gold is None:
                continue
            wrong = _selected_label(step)
            verified_open = bool(
                sort_control
                and wrong == gold
                and _price_menu_visible(
                    trajectory[index + 1] if index + 1 < len(trajectory) else None
                )
            )
            if wrong == gold and not verified_open:
                continue
            if wrong != gold and wrong not in criteria:
                continue
            bucket = (task_id, gold, wrong)
            if counts[bucket] >= 1:
                continue
            identity = json.dumps(
                [request["state"], gold, wrong], sort_keys=True, ensure_ascii=False
            )
            digest = hashlib.sha256(identity.encode()).hexdigest()[:20]
            if digest in seen:
                continue
            seen.add(digest)
            counts[bucket] += 1
            question["criteria"] = {
                str(label): _candidate_text(value)
                for label, value in criteria.items()
            }
            rows.append({
                "id": f"sort-focus:{digest}",
                "workflow": "all",
                "state": json.dumps(request["state"], ensure_ascii=False),
                # Preserve the complete live menu. Sorting must outrank every
                # visible filter, ticket control, result link, help link, and
                # terminal action—not only the action executed in this run.
                "questions": json.dumps({"action": question}, ensure_ascii=False),
                "gold": json.dumps({"action": {"label": gold}}, ensure_ascii=False),
                "task_id": task_id,
                "trajectory_id": task_id,
                "step_idx": step["step"],
                "representation": "stable-flight-state-v2",
                "augmentation": (
                    "observed_sort_verified_menu_open"
                    if verified_open
                    else "observed_sort_full_candidate_correction"
                ),
                "hard_negative": {
                    "executed_wrong_action": None if verified_open else wrong,
                    "correction_reason": (
                        "verified_open_price_sort_menu"
                        if verified_open
                        else "finish_sorted_by_price"
                        if sorted_control
                        else "choose_price_sort_option"
                        if price_option
                        else "open_price_sort_menu"
                    ),
                    "source_model": result["model"]["name"],
                    "source_trace": str(trace.resolve()),
                },
            })
    if not rows:
        raise ValueError("No mechanically verifiable sort corrections found")
    text = "".join(
        json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
        for row in rows
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text)
    manifest = {
        "description": (
            "Observed full-menu price-sort corrections, menu-opening actions "
            "verified by the following state, and verified sorted-state DONE rows."
        ),
        "rows": len(rows),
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
