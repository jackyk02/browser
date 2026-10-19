"""Build a Flights + multisite + Mind2Web CLM co-training ablation."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from .adapter import task_to_choice_rows

EXCLUDED_WEBSITES = {"booking", "booking.com", "expedia", "google flights", "googleflights"}


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def _heldout_website(website: str) -> bool:
    digest = int(hashlib.sha1(website.casefold().encode()).hexdigest()[:8], 16)
    return digest % 5 == 0


def _balanced_cap(rows: list[dict], maximum: int) -> list[dict]:
    if len(rows) <= maximum:
        return rows
    groups: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        groups[str(row["mind2web_website"])].append(row)
    selected: list[dict] = []
    indices = defaultdict(int)
    sites = sorted(groups)
    while len(selected) < maximum:
        progressed = False
        for site in sites:
            index = indices[site]
            if index < len(groups[site]):
                selected.append(groups[site][index])
                indices[site] += 1
                progressed = True
                if len(selected) == maximum:
                    break
        if not progressed:
            break
    return selected


def _balance_operations(rows: list[dict], minimum: int) -> list[dict]:
    """Rehearse scarce valid operations without changing the held-out set."""
    if minimum <= 0:
        return rows
    result = list(rows)
    groups: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        groups[str(row["mind2web_operation"])].append(row)
    for operation, group in sorted(groups.items()):
        needed = max(0, minimum - len(group))
        for index in range(needed):
            source = group[index % len(group)]
            result.append({
                **source,
                "id": f"{source['id']}:operation-balance:{operation}:{index}",
                "augmentation": "mind2web_operation_balance_v1",
            })
    return result


def build(
    base: Path,
    sample: Path,
    output: Path,
    max_train_rows: int,
    max_dev_rows: int,
    minimum_operation_rows: int = 0,
) -> dict:
    base_train = _read(base / "train.jsonl")
    base_test = _read(base / "test.jsonl")
    tasks = _read(sample)
    tasks = [
        task for task in tasks
        if str(task["website"]).strip().casefold() not in EXCLUDED_WEBSITES
    ]
    train_tasks = [task for task in tasks if not _heldout_website(str(task["website"]))]
    dev_tasks = [task for task in tasks if _heldout_website(str(task["website"]))]
    train_rows = _balanced_cap(
        [row for task in train_tasks for row in task_to_choice_rows(task)], max_train_rows,
    )
    unbalanced_train_rows = list(train_rows)
    train_rows = _balance_operations(train_rows, minimum_operation_rows)
    dev_rows = _balanced_cap(
        [row for task in dev_tasks for row in task_to_choice_rows(task)], max_dev_rows,
    )
    train_task_ids = {row["task_id"] for row in train_rows}
    dev_task_ids = {row["task_id"] for row in dev_rows}
    if overlap := train_task_ids & dev_task_ids:
        raise ValueError(f"Mind2Web task leakage: {sorted(overlap)}")
    train_websites = {row["mind2web_website"] for row in train_rows}
    dev_websites = {row["mind2web_website"] for row in dev_rows}
    if overlap := train_websites & dev_websites:
        raise ValueError(f"Mind2Web website leakage: {sorted(overlap)}")

    tagged_base_train = [{**row, "cotrain_source": "r112_flights_rehearsal"} for row in base_train]
    tagged_base_test = [{**row, "cotrain_source": "r112_fixed_dev"} for row in base_test]
    train = [*tagged_base_train, *({**row, "cotrain_source": "mind2web_train"} for row in train_rows)]
    test = [*tagged_base_test, *({**row, "cotrain_source": "mind2web_website_holdout"} for row in dev_rows)]
    ids = [row["id"] for row in train + test]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate row IDs in Mind2Web co-training set")
    folder = output / "all"
    train_sha = _write(folder / "train.jsonl", train)
    test_sha = _write(folder / "test.jsonl", test)

    def stats(rows: list[dict]) -> dict:
        return {
            "rows": len(rows),
            "tasks": len({row["task_id"] for row in rows}),
            "websites": len({row.get("mind2web_website") for row in rows if row.get("mind2web_website")}),
            "operations": dict(sorted(Counter(
                row.get("mind2web_operation", "flights") for row in rows
            ).items())),
        }

    manifest = {
        "format": "official-clm-typed-choice",
        "policy": (
            "Initialize from r112. Retain every r112 Google/Booking/Expedia rehearsal row; "
            "add a site-balanced sample of Mind2Web train steps. Hold out complete Mind2Web "
            "websites and exclude Booking, Expedia, and Google Flights from Mind2Web."
        ),
        "base": str(base),
        "mind2web_sample": str(sample),
        "representation": "mind2web-compact-candidates-v1",
        "train": stats(train),
        "test": stats(test),
        "mind2web_train": stats(train_rows),
        "mind2web_train_before_operation_balance": stats(unbalanced_train_rows),
        "mind2web_dev": stats(dev_rows),
        "mind2web_train_websites": sorted(train_websites),
        "mind2web_dev_websites": sorted(dev_websites),
        "train_sha256": train_sha,
        "test_sha256": test_sha,
        "sealed_flights_eval": "unchanged and unopened",
    }
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--sample", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-train-rows", type=int, default=900)
    parser.add_argument("--max-dev-rows", type=int, default=300)
    parser.add_argument("--minimum-operation-rows", type=int, default=0)
    args = parser.parse_args()
    print(json.dumps(build(
        args.base,
        args.sample,
        args.output,
        args.max_train_rows,
        args.max_dev_rows,
        args.minimum_operation_rows,
    ), indent=2))


if __name__ == "__main__":
    main()
