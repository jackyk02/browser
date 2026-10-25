"""Extract mechanically verified ticket-type corrections from failed traces.

The failed trajectory is never treated as a demonstration.  A row is emitted
only when the requested trip type and the observed selector/menu make the next
action unambiguous.  The complete observed action menu is retained so the CLM
update matches live inference rather than a two-choice diagnostic.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from experiments.browser_eval.build_trip_type_focus import (
    _action_label,
    _criterion,
    _requested_type,
    _ticket_value,
)


def _correction(step: dict, desired: str) -> tuple[str, str] | None:
    request = step.get("model_request") or {}
    question = request.get("questions", {}).get("action")
    if not question:
        return None
    criteria = question.get("criteria", {})
    current, expanded = _ticket_value(request.get("state", {}))
    opposite = "Round trip" if desired == "One way" else "One way"
    desired_option = _criterion(criteria, rf"^click option {re.escape(desired)}$")
    opposite_option = _criterion(criteria, rf"^click option {re.escape(opposite)}$")
    if desired_option and opposite_option:
        return desired_option, "select_ticket_type"
    if not expanded and current == opposite:
        selector = _criterion(criteria, r"^click combobox (?:Change|Select).*ticket type")
        return (selector, "open_ticket_type") if selector else None
    return None


def build(traces: list[Path], output: Path) -> dict:
    rows: list[dict] = []
    seen: set[str] = set()
    counts: Counter = Counter()
    for trace_path in traces:
        result = json.loads(trace_path.read_text())
        if result.get("success"):
            raise ValueError(f"Expected a failed trace: {trace_path}")
        goal = str(result.get("goal", ""))
        desired = _requested_type(goal)
        if desired is None:
            raise ValueError(f"No supported trip type in {trace_path}")
        trace_reasons: set[str] = set()
        for step in result.get("trajectory", []):
            correction = _correction(step, desired)
            if correction is None:
                continue
            gold, reason = correction
            wrong = _action_label(step)
            question = step["model_request"]["questions"]["action"]
            if wrong == gold or wrong not in question["criteria"]:
                continue
            # One correction for opening and one for choosing are sufficient
            # even if the browser repeats a transient accessibility snapshot.
            if reason in trace_reasons:
                continue
            trace_reasons.add(reason)
            identity = json.dumps(
                [step["model_request"]["state"], goal, gold, wrong],
                sort_keys=True,
                ensure_ascii=False,
            )
            digest = hashlib.sha256(identity.encode()).hexdigest()[:20]
            if digest in seen:
                continue
            seen.add(digest)
            counts[(desired, reason)] += 1
            rows.append(
                {
                    "id": f"trip-type-failure:{digest}",
                    "workflow": "all",
                    "state": json.dumps(
                        step["model_request"]["state"], ensure_ascii=False
                    ),
                    "questions": json.dumps(
                        {"action": question}, ensure_ascii=False
                    ),
                    "gold": json.dumps(
                        {"action": {"label": gold}}, ensure_ascii=False
                    ),
                    "task_id": f"trip-type-failure-{digest}",
                    "trajectory_id": str(result.get("trial_id", trace_path.stem)),
                    "step_idx": step["step"],
                    "representation": "stable-flight-state-v2",
                    "augmentation": "observed_trip_type_failure_correction",
                    "hard_negative": {
                        "executed_wrong_action": wrong,
                        "correction_reason": reason,
                        "desired_ticket_type": desired,
                        "source_model": result.get("model"),
                        "source_trace": str(trace_path.resolve()),
                    },
                }
            )
    if not rows:
        raise ValueError("No mechanically verifiable ticket-type mistakes found")
    text = "".join(
        json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
        for row in rows
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text)
    manifest = {
        "description": "Full-menu ticket-type corrections from observed failed traces.",
        "rows": len(rows),
        "decisions": {
            f"{ticket_type}:{reason}": count
            for (ticket_type, reason), count in sorted(counts.items())
        },
        "source_traces": [str(path.resolve()) for path in traces],
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
    }
    output.with_suffix(".manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n"
    )
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.trace, args.output), indent=2))


if __name__ == "__main__":
    main()
