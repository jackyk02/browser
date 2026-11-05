"""Build matched lodging-only and Flights+lodging CLM datasets."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def _repeat(rows: list[dict], count: int, source: str) -> list[dict]:
    return [
        {
            **row,
            "id": f"{row['id']}:{source}:repeat-{repeat}",
            "cotrain_source": source,
        }
        for repeat in range(count)
        for row in rows
    ]


def _question_id(row: dict) -> str:
    return next(iter(json.loads(row["gold"])))


def _stats(rows: list[dict]) -> dict:
    sources = Counter(row.get("cotrain_source", "untagged") for row in rows)
    questions = Counter(next(iter(json.loads(row["gold"]))) for row in rows)
    return {
        "rows": len(rows),
        "tasks": len({row["task_id"] for row in rows}),
        "sources": dict(sorted(sources.items())),
        "questions": dict(sorted(questions.items())),
    }


def _emit(folder: Path, train: list[dict], test: list[dict], policy: str) -> dict:
    ids = [row["id"] for row in train + test]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate row IDs")
    train_tasks = {row["task_id"] for row in train}
    test_tasks = {row["task_id"] for row in test}
    if overlap := train_tasks & test_tasks:
        raise ValueError(f"Task leakage: {sorted(overlap)}")
    manifest = {
        "format": "official-clm-typed-choice",
        "policy": policy,
        "train": _stats(train),
        "test": _stats(test),
        "train_sha256": _write(folder / "train.jsonl", train),
        "test_sha256": _write(folder / "test.jsonl", test),
        "lodging_eval_opened": False,
    }
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def build(flights: Path, lodging: Path, output: Path, lodging_repeat: int) -> dict:
    # r166 already contains independently trained calendar and autocomplete
    # adapters.  These experiments update only its general ``action`` policy;
    # the existing adapters are reattached unchanged after training.
    lodging_train = [row for row in _read(lodging / "train.jsonl") if _question_id(row) == "action"]
    lodging_dev = [row for row in _read(lodging / "test.jsonl") if _question_id(row) == "action"]
    repeated = _repeat(lodging_train, lodging_repeat, "lodging_verified_train")
    lodging_only = _emit(
        output / "lodging_only" / "all",
        repeated,
        [{**row, "cotrain_source": "lodging_location_disjoint_dev"} for row in lodging_dev],
        (
            "Only verified lodging general-policy rows; r166 calendar/autocomplete "
            "adapters remain fixed. Train repetitions preserve a matched lodging "
            "exposure budget."
        ),
    )
    flights_train = [
        {**row, "id": f"{row['id']}:flights-rehearsal", "cotrain_source": "r73_flights_rehearsal"}
        for row in _read(flights / "train.jsonl")
    ]
    flights_dev = [
        {**row, "id": f"{row['id']}:flights-dev", "cotrain_source": "r73_fixed_dev"}
        for row in _read(flights / "test.jsonl")
    ]
    cotrain = _emit(
        output / "flights_lodging" / "all",
        flights_train + repeated,
        flights_dev
        + [
            {**row, "id": f"{row['id']}:lodging-dev", "cotrain_source": "lodging_location_disjoint_dev"}
            for row in lodging_dev
        ],
        (
            "Retain all r73 Flights rehearsal rows and add the same verified lodging "
            "general-policy exposure used by lodging-only; r166 calendar/autocomplete "
            "adapters remain fixed."
        ),
    )
    summary = {"lodging_repeat": lodging_repeat, "lodging_only": lodging_only, "flights_lodging": cotrain}
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--flights", type=Path, required=True)
    parser.add_argument("--lodging", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--lodging-repeat", type=int, default=8)
    args = parser.parse_args()
    print(json.dumps(build(args.flights, args.lodging, args.output, args.lodging_repeat), indent=2))


if __name__ == "__main__":
    main()
