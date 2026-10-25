"""Build counterbalanced ticket-type corrections from successful live traces.

Only the two mechanically verifiable ticket-type decisions are exported:

1. open the ticket selector when its current value contradicts the goal; and
2. choose the requested ticket type from the open menu.

The source action must have been executed in an end-to-end successful trace.
Each row keeps one plausible wrong action as a hard negative so the update
teaches goal-conditioned trip type selection without rehearsing an entire
route-specific trajectory.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path


def _action_label(step: dict) -> str:
    action = step["selected_discrete_action"]
    operation = str(action["operation"])
    target = action.get("target")
    return f"{operation}:{target}" if target is not None else operation


def _criterion(criteria: dict, pattern: str) -> str | None:
    regex = re.compile(pattern, re.IGNORECASE)
    return next(
        (str(label) for label, text in criteria.items() if regex.search(str(text))),
        None,
    )


def _requested_type(goal: str) -> str | None:
    folded = goal.casefold()
    if "one-way flights" in folded:
        return "One way"
    if "round-trip flights" in folded:
        return "Round trip"
    return None


def _ticket_value(state: dict) -> tuple[str | None, bool]:
    for element in state.get("elements", []):
        label = str(element.get("label", ""))
        if label.startswith(("Change ticket type", "Select your ticket type")):
            return str(element.get("value") or ""), str(
                element.get("expanded", "false")
            ).casefold() == "true"
    return None, False


def _focus_pair(step: dict, desired: str) -> tuple[str, str, str] | None:
    request = step.get("model_request") or {}
    question = request.get("questions", {}).get("action")
    if not question:
        return None
    criteria = question.get("criteria", {})
    current, expanded = _ticket_value(request.get("state", {}))
    opposite = "Round trip" if desired == "One way" else "One way"

    # Google sometimes exposes a menu-only accessibility snapshot one tick
    # after the selector opens.  Recognize the options directly rather than
    # requiring the parent combobox to remain present in that snapshot.
    desired_option = _criterion(criteria, rf"^click option {re.escape(desired)}$")
    opposite_option = _criterion(criteria, rf"^click option {re.escape(opposite)}$")
    if desired_option and opposite_option:
        gold = desired_option
        negative = opposite_option
        reason = "select_ticket_type"
    elif not expanded and current == opposite:
        gold = _criterion(criteria, r"^click combobox (?:Change|Select).*ticket type")
        negative = _criterion(
            criteria, r"^type text into (?:combobox|textbox) Where from\?"
        )
        reason = "open_ticket_type"
    elif not expanded and current == desired:
        # The paired negative is just as important as the repair: once the
        # requested ticket type is satisfied, do not reopen/toggle it.  On the
        # verified source traces the next prerequisite is the empty origin.
        gold = _criterion(
            criteria, r"^type text into (?:combobox|textbox) Where from\?"
        )
        negative = _criterion(
            criteria, r"^click combobox (?:Change|Select).*ticket type"
        )
        reason = "continue_to_origin"
    else:
        return None
    if not gold or not negative or gold == negative:
        return None
    return gold, negative, reason


def build(
    one_way: list[Path],
    roundtrip: list[Path],
    output: Path,
    *,
    full_candidates: bool = False,
) -> dict:
    rows: list[dict] = []
    seen: set[str] = set()
    counts: Counter = Counter()
    sources = [(path, "One way") for path in one_way] + [
        (path, "Round trip") for path in roundtrip
    ]
    for trace_path, expected in sources:
        trace_reasons: set[str] = set()
        result = json.loads(trace_path.read_text())
        if not result.get("success"):
            raise ValueError(f"Source trace did not pass verification: {trace_path}")
        goal = str(result.get("goal", ""))
        desired = _requested_type(goal)
        if desired != expected:
            raise ValueError(
                f"Expected a {expected} goal in {trace_path}, observed {desired!r}"
            )
        for step in result.get("trajectory", []):
            correction = _focus_pair(step, desired)
            if correction is None:
                continue
            gold, negative, reason = correction
            # A successful browser trace can contain one repeated selector
            # click while the accessibility tree is settling.  It is not an
            # expert label, so ignore it and retain the later verified choice.
            if _action_label(step) != gold:
                continue
            if reason in trace_reasons:
                continue
            trace_reasons.add(reason)
            request = step["model_request"]
            question = request["questions"]["action"]
            identity = json.dumps(
                [request["state"], goal, gold, negative],
                sort_keys=True,
                ensure_ascii=False,
            )
            digest = hashlib.sha256(identity.encode()).hexdigest()[:20]
            if digest in seen:
                continue
            seen.add(digest)
            counts[(desired, reason)] += 1
            focused_criteria = (
                question["criteria"]
                if full_candidates
                else {
                    gold: question["criteria"][gold],
                    negative: question["criteria"][negative],
                }
            )
            rows.append(
                {
                    "id": f"trip-type-focus:{digest}",
                    "workflow": "all",
                    "state": json.dumps(request["state"], ensure_ascii=False),
                    "questions": json.dumps(
                        {
                            "action": {
                                **question,
                                "criteria": focused_criteria,
                            }
                        },
                        ensure_ascii=False,
                    ),
                    "gold": json.dumps(
                        {"action": {"label": gold}}, ensure_ascii=False
                    ),
                    "task_id": f"trip-type-{desired.casefold().replace(' ', '-')}-{digest}",
                    "trajectory_id": str(result.get("trial_id", trace_path.stem)),
                    "step_idx": step["step"],
                    "representation": "stable-flight-state-v2",
                    "augmentation": "verified_trip_type_hard_negative",
                    "hard_negative": {
                        "incorrect_action": negative,
                        "correction_reason": reason,
                        "desired_ticket_type": desired,
                        "source_model": result.get("model"),
                        "source_trace": str(trace_path.resolve()),
                    },
                }
            )

    per_type = Counter(
        row["hard_negative"]["desired_ticket_type"] for row in rows
    )
    if not rows or per_type["One way"] != per_type["Round trip"]:
        raise ValueError(f"Trip-type focus rows are not counterbalanced: {per_type}")
    text = "".join(
        json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
        for row in rows
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text)
    manifest = {
        "description": "Counterbalanced ticket-type corrections from verified successful traces.",
        "candidate_mode": "full" if full_candidates else "pairwise",
        "rows": len(rows),
        "per_type": dict(sorted(per_type.items())),
        "decisions": {
            f"{ticket_type}:{reason}": count
            for (ticket_type, reason), count in sorted(counts.items())
        },
        "source_traces": [str(path.resolve()) for path, _ in sources],
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
    }
    output.with_suffix(".manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n"
    )
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--one-way-trace", type=Path, action="append", default=[])
    parser.add_argument("--roundtrip-trace", type=Path, action="append", default=[])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--full-candidates",
        action="store_true",
        help="Retain the complete observed action menu instead of one hard negative.",
    )
    args = parser.parse_args()
    if not args.one_way_trace or not args.roundtrip_trace:
        parser.error("at least one trace for each trip type is required")
    print(
        json.dumps(
            build(
                args.one_way_trace,
                args.roundtrip_trace,
                args.output,
                full_candidates=args.full_candidates,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
