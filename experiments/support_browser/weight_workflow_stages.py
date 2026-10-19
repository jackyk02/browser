"""Balance the sparse support-browser stages that gate end-to-end completion."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def _operation(row: dict) -> str:
    return json.loads(row["gold"])["operation"]["label"]


def _last_action_kind(row: dict) -> str | None:
    recent = json.loads(row["state"]).get("recent_actions", [])
    return recent[-1].get("kind") if recent else None


def build(
    source: Path,
    output: Path,
    ticket_copies: int,
    select_copies: int,
    type_copies: int,
    post_type_copies: int,
) -> dict:
    train = _read(source / "train.jsonl")
    test = _read(source / "test.jsonl")
    stages = {
        "ticket": ([row for row in train if row.get("step_idx") == 0], ticket_copies),
        "select": ([row for row in train if _operation(row) == "SELECT"], select_copies),
        "type": ([row for row in train if _operation(row) == "TYPE_TEXT"], type_copies),
        "post_type": ([row for row in train if _last_action_kind(row) == "fill"], post_type_copies),
    }
    weighted = list(train)
    for stage, (rows, copies) in stages.items():
        if copies < 1:
            raise ValueError(f"{stage}_copies must be positive")
        for copy in range(2, copies + 1):
            weighted.extend({**row, "weighted_stage": stage, "stage_copy": copy} for row in rows)
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "source": str(source.resolve()),
        "policy": (
            "repeat only verified ticket-identification, dropdown-selection, and note-entry "
            "states; retain source IDs so identical copies remain in one recipe split"
        ),
        "base_train_rows": len(train),
        "stages": {
            stage: {"unique_rows": len(rows), "copies": copies}
            for stage, (rows, copies) in stages.items()
        },
        "train_rows": len(weighted),
        "test_rows": len(test),
        "train_sha256": _write(output / "train.jsonl", weighted),
        "test_sha256": _write(output / "test.jsonl", test),
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--ticket-copies", type=int, default=6)
    parser.add_argument("--select-copies", type=int, default=4)
    parser.add_argument("--type-copies", type=int, default=6)
    parser.add_argument("--post-type-copies", type=int, default=6)
    args = parser.parse_args()
    result = build(
        args.source,
        args.output,
        args.ticket_copies,
        args.select_copies,
        args.type_copies,
        args.post_type_copies,
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
