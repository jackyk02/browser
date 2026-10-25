"""Apply the live price-sort candidate representation to focused JSONL rows."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from .stable_flight_state import goal_condition_sort_body


def build(source: Path, output: Path) -> dict:
    rows = [json.loads(line) for line in source.read_text().splitlines() if line.strip()]
    conditioned = []
    changed = 0
    for row in rows:
        body = {
            "state": json.loads(row["state"]),
            "questions": json.loads(row["questions"]),
        }
        result = goal_condition_sort_body(body)
        if result["questions"] != body["questions"]:
            changed += 1
        conditioned.append(
            {
                **row,
                "questions": json.dumps(result["questions"], ensure_ascii=False),
                "representation": "goal_conditioned_sort_candidate_v2_status",
            }
        )
    if not rows or changed != len(rows):
        raise ValueError(f"Expected every sort row to be conditioned: {changed}/{len(rows)}")
    text = "".join(
        json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n"
        for row in conditioned
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(text)
    manifest = {
        "description": "Full-goal candidate conditioning on observed price-sort states.",
        "source": str(source.resolve()),
        "rows": len(rows),
        "conditioned_rows": changed,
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
