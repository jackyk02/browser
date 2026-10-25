"""Build paired one-way/round-trip decisions from identical browser states.

Each source row must come from a verified successful trace and expose either a
closed ticket-type selector or its open option menu.  The exporter keeps the
observed page and complete action menu fixed, then creates both possible goals.
This prevents the policy from associating a particular route with a ticket
type: only the goal wording changes between the paired examples.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

ONE_WAY_RE = re.compile(
    r"^Find one-way flights from (?P<origin>.+?) to (?P<destination>.+?) "
    r"on (?P<departure>.+?), for one adult in economy\.",
    re.IGNORECASE,
)
ROUND_TRIP_RE = re.compile(
    r"^Find round-trip flights from (?P<origin>.+?) to (?P<destination>.+?), "
    r"departing on (?P<departure>.+?) and returning on (?P<return_date>.+?), "
    r"for one adult in economy\.",
    re.IGNORECASE,
)
def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _criterion(criteria: dict, pattern: str) -> str | None:
    regex = re.compile(pattern, re.IGNORECASE)
    return next(
        (str(label) for label, value in criteria.items() if regex.search(str(value))),
        None,
    )


def _trip_details(goal: str) -> dict[str, str]:
    match = ONE_WAY_RE.search(goal) or ROUND_TRIP_RE.search(goal)
    if match is None:
        raise ValueError(f"Unsupported flight goal: {goal}")
    details = match.groupdict()
    if not details.get("return_date"):
        departure = datetime.strptime(details["departure"], "%B %d, %Y")
        value = departure + timedelta(days=5)
        details["return_date"] = f"{value.strftime('%B')} {value.day}, {value.year}"
    return details


def _goal(details: dict[str, str], desired: str) -> str:
    if desired == "One way":
        return (
            f"Find one-way flights from {details['origin']} to "
            f"{details['destination']} on {details['departure']}, for one adult in "
            "economy. Stop when matching flight options are visible. "
            "Do not select or book a flight."
        )
    return (
        f"Find round-trip flights from {details['origin']} to "
        f"{details['destination']}, departing on {details['departure']} and returning "
        f"on {details['return_date']}, for one adult in economy. "
        "Stop when matching outbound flight options are visible. "
        "Do not select or book a flight."
    )


def _ticket_value(state: dict) -> str | None:
    for element in state.get("elements", []):
        label = str(element.get("label", ""))
        if label.startswith(("Change ticket type", "Select your ticket type")):
            return str(element.get("value") or "")
    return None


def _gold(criteria: dict, state: dict, desired: str) -> tuple[str, str]:
    desired_option = _criterion(criteria, rf"^click option {re.escape(desired)}$")
    other = "Round trip" if desired == "One way" else "One way"
    other_option = _criterion(criteria, rf"^click option {re.escape(other)}$")
    if desired_option and other_option:
        return desired_option, "select_ticket_type"

    current = _ticket_value(state)
    selector = _criterion(criteria, r"^click combobox (?:Change|Select).*ticket type")
    origin = _criterion(
        criteria, r"^type text into (?:combobox|textbox) Where from\?"
    )
    if not current or not selector or not origin:
        raise ValueError("Source row is not a supported initial ticket-type state")
    if current == desired:
        return origin, "continue_to_origin"
    if current == other:
        return selector, "open_ticket_type"
    raise ValueError(f"Unexpected current ticket type: {current}")


def build(source: Path, output: Path) -> dict:
    rows: list[dict] = []
    counts: Counter = Counter()
    for source_row in _read(source):
        question_bundle = json.loads(source_row["questions"])
        question = question_bundle["action"]
        state = json.loads(source_row["state"])
        details = _trip_details(str(question["instructions"]["goal"]))
        group_digest = hashlib.sha256(
            json.dumps(
                [source_row["id"], state, question["criteria"]],
                sort_keys=True,
                ensure_ascii=False,
            ).encode()
        ).hexdigest()[:20]
        group_id = f"trip-type-counterfactual:{group_digest}"
        for desired in ("One way", "Round trip"):
            gold, reason = _gold(question["criteria"], state, desired)
            paired_question = json.loads(json.dumps(question))
            paired_question["instructions"]["goal"] = _goal(details, desired)
            rows.append(
                {
                    **source_row,
                    "id": group_id,
                    "task_id": group_id,
                    "trajectory_id": group_id,
                    "questions": json.dumps(
                        {"action": paired_question}, ensure_ascii=False
                    ),
                    "gold": json.dumps(
                        {"action": {"label": gold}}, ensure_ascii=False
                    ),
                    "augmentation": "paired_trip_type_counterfactual",
                    "counterfactual_group": group_id,
                    "counterfactual": {
                        "desired_ticket_type": desired,
                        "decision": reason,
                        "verified_source_id": source_row["id"],
                    },
                }
            )
            counts[(desired, reason)] += 1

    if not rows or len(rows) % 2:
        raise ValueError("Expected non-empty paired counterfactual rows")
    groups = Counter(row["counterfactual_group"] for row in rows)
    if set(groups.values()) != {2}:
        raise ValueError("Every browser state must have exactly two goal variants")
    text = "".join(
        json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
        for row in rows
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text)
    manifest = {
        "description": (
            "Paired one-way and round-trip goals over identical verified browser "
            "states and complete action menus."
        ),
        "source": str(source.resolve()),
        "source_rows": len(rows) // 2,
        "rows": len(rows),
        "groups": len(groups),
        "decisions": {
            f"{desired}:{reason}": count
            for (desired, reason), count in sorted(counts.items())
        },
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
    }
    output.with_suffix(".manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n"
    )
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.output), indent=2))


if __name__ == "__main__":
    main()
