"""Build a compact learned route-form stage dataset from successful trajectories."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path

STAGE_TEXT = {
    "fill_origin": "fill the requested origin field",
    "fill_destination": "fill the requested destination field",
    "open_departure": "open the departure-date picker",
    "search": "submit the completed flight search",
    "wait": "wait for the submitted search to start loading",
}
GOAL_RE = re.compile(r"flights from (?P<origin>.+?) to (?P<destination>.+?) on ", re.I)


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _json(value):
    return json.loads(value) if isinstance(value, str) else value


def _plain(value: str) -> str:
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()


def _goal_and_values(row: dict) -> tuple[str, str, str, str, str] | None:
    questions = _json(row["questions"])
    instructions = questions["operation"].get("instructions", {})
    goal = instructions.get("goal", "") if isinstance(instructions, dict) else ""
    match = GOAL_RE.search(goal)
    if not match:
        return None
    state = _json(row["state"])
    page = state["page"]
    values = {str(item.get("label", "")).strip(): str(item.get("value", "")).strip()
              for item in (page.get("elements") or state.get("elements", []))}
    return (
        match.group("origin"),
        match.group("destination"),
        values.get("Where from?", ""),
        values.get("Where to?", ""),
        values.get("Departure", ""),
    )


def _stage(row: dict) -> str | None:
    questions = _json(row["questions"])
    gold = _json(row["gold"])
    operation = gold.get("operation", {}).get("label")
    question = "type_text_target" if operation == "TYPE_TEXT" else "click_target"
    target = gold.get(question, {}).get("label")
    candidate = questions.get(question, {}).get("criteria", {}).get(str(target), {})
    element = candidate.get("element", "") if isinstance(candidate, dict) else str(candidate)
    element = re.sub(r"^\[\d+\]\s*", "", element).strip()
    if operation == "TYPE_TEXT" and element.startswith("Where from?"):
        return "fill_origin"
    if operation == "TYPE_TEXT" and element.startswith("Where to?"):
        return "fill_destination"
    if operation == "CLICK" and element == "Open Departure":
        return "open_departure"
    if operation == "CLICK" and element == "Search":
        return "search"
    return None


def _structured(
    row: dict,
    *,
    stage_override: str | None = None,
    last_form_action: str = "none",
    suffix: str = "observed",
) -> dict | None:
    observed_stage = _stage(row)
    stage = stage_override or observed_stage
    values = _goal_and_values(row)
    if observed_stage is None or stage is None or values is None:
        return None
    requested_origin, requested_destination, origin, destination, departure = values
    state = {
        "origin_matches_requested": bool(origin) and _plain(requested_origin) in _plain(origin),
        "destination_matches_requested": (
            bool(destination) and _plain(requested_destination) in _plain(destination)
        ),
        "departure_complete": bool(departure),
    }
    expected = (
        "fill_origin"
        if not state["origin_matches_requested"]
        else "fill_destination"
        if not state["destination_matches_requested"]
        else "open_departure"
        if not state["departure_complete"]
        else "search"
    )
    if observed_stage != expected:
        return None
    state["last_form_action"] = last_form_action
    return {
        **row,
        "id": f"{row['id']}:form-stage-v2:{suffix}",
        "state": json.dumps(state, separators=(",", ":")),
        "questions": json.dumps({
            "form_stage": {
                "type": "choice",
                "criteria": STAGE_TEXT,
                "instructions": "Choose the next incomplete route-form stage.",
            },
        }, separators=(",", ":")),
        "gold": json.dumps({"form_stage": {"label": stage}}, separators=(",", ":")),
        "augmentation": "compact_route_form_stage_v2",
    }


def _write(path: Path, rows: list[dict]) -> str:
    data = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(data)
    return hashlib.sha256(data.encode()).hexdigest()


def build(source: Path, output: Path) -> dict:
    splits = {}
    for split in ("train", "test"):
        rows = []
        for source_row in _read(source / f"{split}.jsonl"):
            item = _structured(source_row)
            if item:
                rows.append(item)
                if split == "train" and _stage(source_row) == "search":
                    rows.extend([
                        _structured(
                            source_row,
                            stage_override="wait",
                            last_form_action="search",
                            suffix="wait-after-search",
                        ),
                        _structured(
                            source_row,
                            stage_override="search",
                            last_form_action="wait",
                            suffix="search-after-wait",
                        ),
                    ])
        rows = [row for row in rows if row]
        unique = {}
        for row in rows:
            key = (row["task_id"], row["state"], row["gold"])
            unique.setdefault(key, row)
        splits[split] = list(unique.values())
    if not splits["train"] or not splits["test"]:
        raise ValueError("Form-stage dataset needs non-empty train and held-out rows")
    train_tasks = {row["task_id"] for row in splits["train"]}
    test_tasks = {row["task_id"] for row in splits["test"]}
    overlap = train_tasks & test_tasks
    if overlap:
        raise ValueError(f"Task leakage between train and test: {sorted(overlap)}")
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "source": str(source.resolve()),
        "representation": (
            "three factual form-completion flags, last action; five semantic stage candidates"
        ),
        "policy": (
            "Form snapshots come only from successful trajectories. Search rows add learned "
            "wait-after-submit and retry-after-wait markers. Held-out rows retain only observed "
            "expert stages in a task-disjoint split."
        ),
        "train_rows": len(splits["train"]),
        "test_rows": len(splits["test"]),
        "train_tasks": len(train_tasks),
        "test_tasks": len(test_tasks),
        "train_stage_counts": dict(Counter(_json(r["gold"])["form_stage"]["label"] for r in splits["train"])),
        "test_stage_counts": dict(Counter(_json(r["gold"])["form_stage"]["label"] for r in splits["test"])),
        "train_sha256": _write(output / "train.jsonl", splits["train"]),
        "test_sha256": _write(output / "test.jsonl", splits["test"]),
        "task_overlap": [],
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.output), indent=2))


if __name__ == "__main__":
    main()
