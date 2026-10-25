"""Balance verified form-progression rows after the ticket type is satisfied.

The unified policy can learn the initial one-way/round-trip choice while still
reopening that control later in the form.  This builder selects successful
training rows where the requested and visible ticket types already match and
the gold action advances the route, calendar, or search.  It then samples the
same number of one-way and round-trip rows per stage so route volume cannot
turn the ticket selector into a default action.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
from collections import defaultdict
from pathlib import Path


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _ticket_type(goal: str) -> str | None:
    folded = re.sub(r"\s+", " ", goal).casefold()
    if "one-way flights" in folded:
        return "One way"
    if "round-trip flights" in folded:
        return "Round trip"
    return None


def _visible_ticket_type(state: dict) -> str | None:
    for element in state.get("elements", []):
        label = str(element.get("label", ""))
        value = str(element.get("value") or "").strip()
        if label.startswith(("Change ticket type", "Select your ticket type")):
            if value in {"One way", "Round trip"}:
                return value
        if (
            element.get("role") == "option"
            and str(element.get("selected", "false")).casefold() == "true"
            and label in {"One way", "Round trip"}
        ):
            return label
    return None


def _stage(candidate: str) -> str | None:
    folded = re.sub(r"\s+", " ", candidate).strip().casefold()
    if folded == "type text into combobox where from?":
        return "type_origin"
    if folded == "type text into combobox where to?":
        return "type_destination"
    if folded == "click textbox open departure":
        return "open_departure"
    if folded == "click textbox open return":
        return "open_return"
    if folded == "click button search":
        return "search"
    return None


def classify(row: dict) -> tuple[str, str] | None:
    state = json.loads(row["state"])
    questions = json.loads(row["questions"])
    gold = json.loads(row["gold"])
    question = questions.get("action", {})
    instructions = question.get("instructions", {})
    goal = instructions.get("goal", "") if isinstance(instructions, dict) else ""
    requested = _ticket_type(str(goal))
    if requested is None or _visible_ticket_type(state) != requested:
        return None
    label = gold.get("action", {}).get("label")
    candidate = question.get("criteria", {}).get(str(label))
    if not isinstance(candidate, str):
        return None
    stage = _stage(candidate)
    return (requested, stage) if stage else None


def build(
    source: Path,
    output: Path,
    seed: int = 160,
    max_each_per_stage: int = 8,
) -> dict:
    if max_each_per_stage < 1:
        raise ValueError("max_each_per_stage must be positive")
    buckets: dict[tuple[str, str], list[dict]] = defaultdict(list)
    seen: set[tuple[str, str, str, str]] = set()
    for row in _read(source):
        key = classify(row)
        identity = (
            str(row["id"]),
            str(row["state"]),
            str(row["questions"]),
            str(row["gold"]),
        )
        if key is not None and identity not in seen:
            seen.add(identity)
            buckets[key].append(row)

    rng = random.Random(seed)
    selected: list[dict] = []
    counts: dict[str, dict[str, int]] = {}
    for stage in sorted({stage for _, stage in buckets}):
        one_way = list(buckets[("One way", stage)])
        round_trip = list(buckets[("Round trip", stage)])
        count = min(len(one_way), len(round_trip), max_each_per_stage)
        if not count:
            continue
        rng.shuffle(one_way)
        rng.shuffle(round_trip)
        selected.extend(one_way[:count])
        selected.extend(round_trip[:count])
        counts[stage] = {
            "one_way_available": len(one_way),
            "round_trip_available": len(round_trip),
            "selected_each": count,
        }

    selected.sort(key=lambda row: (str(row.get("task_id")), str(row["id"])))
    if not selected:
        raise ValueError("No balanced progression rows found")
    text = "".join(
        json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
        for row in selected
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text)
    manifest = {
        "description": (
            "Verified form-progression rows with requested and visible ticket "
            "types already matched, balanced by ticket type within each stage."
        ),
        "source": str(source.resolve()),
        "seed": seed,
        "max_each_per_stage": max_each_per_stage,
        "rows": len(selected),
        "stages": counts,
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
    parser.add_argument("--seed", type=int, default=160)
    parser.add_argument("--max-each-per-stage", type=int, default=8)
    args = parser.parse_args()
    print(
        json.dumps(
            build(
                args.source,
                args.output,
                args.seed,
                args.max_each_per_stage,
            ),
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
