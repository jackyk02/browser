"""Convert exact-date curriculum rows into auxiliary supervision for one joint head."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import date
from pathlib import Path


def transform(row: dict) -> dict:
    state = json.loads(row["state"])
    requested = date.fromisoformat(state["requested_date"])
    source = json.loads(row["questions"])["click_target"]
    criteria = {
        f"CLICK:{label}": f"click button {value.replace(':', '', 1)}"
        for label, value in source["criteria"].items()
    }
    source_gold = json.loads(row["gold"])["click_target"]["label"]
    return {
        **row,
        "id": f"{row['id']}:unified-date-aux-v1",
        "state": json.dumps({"requested_date": requested.isoformat()}, separators=(",", ":")),
        "questions": json.dumps({
            "action": {
                "type": "choice",
                "criteria": criteria,
                "instructions": {
                    "goal": (
                        "Find one-way flights on "
                        f"{requested:%B} {requested.day}, {requested.year}."
                    ),
                    "rules": "Choose the next executable browser action.",
                },
            }
        }, separators=(",", ":")),
        "gold": json.dumps(
            {"action": {"label": f"CLICK:{source_gold}"}},
            separators=(",", ":"),
        ),
        "representation": "unified_exact_date_auxiliary_v1",
    }


def build(source: Path, output: Path, start: date, end: date) -> dict:
    rows = [json.loads(line) for line in source.read_text().splitlines() if line.strip()]
    selected = [
        transform(row)
        for row in rows
        if start <= date.fromisoformat(json.loads(row["state"])["requested_date"]) <= end
    ]
    output.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in selected)
    (output / "train.jsonl").write_text(text)
    (output / "test.jsonl").write_text("")
    manifest = {
        "source": str(source),
        "policy": (
            "Auxiliary exact-date choices train the same unified CLM head. Runtime still scores "
            "the complete live action set; no date controller or specialist is used."
        ),
        "date_start": start.isoformat(),
        "date_end": end.isoformat(),
        "rows": len(selected),
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--start", type=date.fromisoformat, default=date(2026, 10, 1))
    parser.add_argument("--end", type=date.fromisoformat, default=date(2027, 12, 31))
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.output, args.start, args.end), indent=2))


if __name__ == "__main__":
    main()
