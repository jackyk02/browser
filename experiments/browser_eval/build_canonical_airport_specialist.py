"""Build task-disjoint compact airport-code rows with stable action text."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from .build_airport_specialist import _task_folds
from .canonical_candidates import (
    airport_codes,
    canonical_airport_candidate,
    canonical_airport_codes,
)
from .runner import load_tasks

INSTRUCTIONS = "Choose the airport whose IATA code exactly equals requested_airport."


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def canonicalize_row(row: dict, negative_codes: list[str], negatives: int = 7) -> dict:
    questions = json.loads(row["questions"])
    gold = json.loads(row["gold"])
    question = questions.get("click_target")
    answer = gold.get("click_target")
    if not question or not answer:
        raise ValueError(f"Missing click target in {row['id']}")
    label = str(answer["label"])
    selected = question.get("criteria", {}).get(label)
    canonical = canonical_airport_candidate(selected)
    if canonical is None:
        raise ValueError(f"Gold target is not an airport option in {row['id']}")
    selected_codes = canonical_airport_codes(canonical)
    if len(selected_codes) != 1:
        raise ValueError(f"Expected one gold IATA code in {row['id']}")
    requested = selected_codes[0]

    candidate_texts = []
    for candidate_label, candidate in question.get("criteria", {}).items():
        text = canonical_airport_candidate(candidate)
        if text is not None and text not in candidate_texts:
            candidate_texts.append(text)
    used = {code for text in candidate_texts for code in canonical_airport_codes(text)}
    added = 0
    for code in negative_codes:
        if code in used or code == requested:
            continue
        candidate_texts.append(f"airport: {code}")
        used.add(code)
        added += 1
        if added >= negatives:
            break
    if canonical not in candidate_texts:
        raise ValueError(f"Gold target disappeared in {row['id']}")

    # DOM indices put the selected airport first in nearly every collected row.
    # Relabel and reorder by a per-row stable hash so neither training nor held-out
    # accuracy can be solved by always selecting the first candidate.
    candidate_texts.sort(
        key=lambda text: hashlib.sha256(f"{row['id']}|{text}".encode()).digest()
    )
    criteria = {f"option_{index}": text for index, text in enumerate(candidate_texts)}
    gold_label = next(key for key, text in criteria.items() if text == canonical)
    return {
        **row,
        "state": json.dumps({"requested_airport": requested}),
        "questions": json.dumps({
            "click_target": {
                "type": "choice",
                "criteria": criteria,
                "instructions": INSTRUCTIONS,
            }
        }),
        "gold": json.dumps({"click_target": {"label": gold_label}}),
        "representation": "canonical_airport_code_v1",
        "synthetic_hard_negative_actions": sum(key.startswith("negative:") for key in criteria),
    }


def build(sources: list[Path], output: Path, folds: int = 3, negatives: int = 7) -> dict:
    train_ids = {task["id"] for task in load_tasks() if task["split"] == "train"}
    raw = [row for source in sources for row in _read(source)]
    codes = sorted({
        code
        for row in raw
        for code in airport_codes(json.dumps(json.loads(row["questions"])))
    })
    rows = []
    for row in raw:
        if row["task_id"] not in train_ids:
            raise ValueError(f"Non-training task in airport specialist data: {row['task_id']}")
        rows.append(canonicalize_row(row, codes, negatives))
    ids = [row["id"] for row in rows]
    if len(ids) != len(set(ids)):
        raise ValueError("Airport specialist row IDs must be unique")

    task_ids = sorted({row["task_id"] for row in rows})
    fold_manifests = []
    for index, dev_tasks in enumerate(_task_folds(task_ids, folds)):
        train = [row for row in rows if row["task_id"] not in dev_tasks]
        dev = [row for row in rows if row["task_id"] in dev_tasks]
        folder = output / f"fold-{index}" / "all"
        folder.mkdir(parents=True, exist_ok=True)
        fold_manifests.append({
            "fold": index,
            "train_tasks": sorted({row["task_id"] for row in train}),
            "dev_tasks": sorted(dev_tasks),
            "train_rows": len(train),
            "dev_rows": len(dev),
            "train_sha256": _write(folder / "train.jsonl", train),
            "test_sha256": _write(folder / "test.jsonl", dev),
        })
    fit_all = output / "fit-all" / "all"
    fit_all.mkdir(parents=True, exist_ok=True)
    fit_manifest = {
        "train_rows": len(rows),
        "monitor_rows": len(rows),
        "train_sha256": _write(fit_all / "train.jsonl", rows),
        "test_sha256": _write(fit_all / "test.jsonl", rows),
    }
    manifest = {
        "representation": "canonical_airport_code_v1",
        "policy": (
            "Compact requested IATA state versus stable airport-code actions. Synthetic "
            "hard-negative codes are actions only; every state and gold action comes from "
            "a successful training trajectory."
        ),
        "sources": [str(path.resolve()) for path in sources],
        "rows": len(rows),
        "tasks": task_ids,
        "negative_actions_per_row": negatives,
        "catalog_codes": codes,
        "folds": fold_manifests,
        "fit_all": fit_manifest,
    }
    output.mkdir(parents=True, exist_ok=True)
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--folds", type=int, default=3)
    parser.add_argument("--negatives", type=int, default=7)
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.output, args.folds, args.negatives), indent=2))


if __name__ == "__main__":
    main()
