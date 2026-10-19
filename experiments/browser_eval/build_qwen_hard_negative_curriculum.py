"""Mine Qwen hard-negative rows that remain difficult for the current CLM policy."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def build(
    base: Path,
    focused: Path,
    scores: Path,
    output: Path,
    min_probability_ratio: float = 0.2,
    copies: int = 4,
) -> dict:
    if not 0 <= min_probability_ratio <= 1:
        raise ValueError("min_probability_ratio must be between zero and one")
    if copies < 1:
        raise ValueError("copies must be positive")
    base_train = _read(base / "train.jsonl")
    base_test_path = base / "test.jsonl"
    base_test = _read(base_test_path)
    focused_rows = _read(focused)
    scored = {row["id"]: row for row in _read(scores)}

    selected = []
    incorrect = 0
    for row in focused_rows:
        comparison = scored[row["id"]]["comparisons"]["action"]
        probabilities = comparison["probabilities"]
        gold = str(comparison["gold"])
        gold_probability = float(probabilities[gold])
        top_wrong_probability = max(
            float(value) for label, value in probabilities.items() if str(label) != gold
        )
        ratio = top_wrong_probability / max(gold_probability, 1e-12)
        if comparison["correct"] and ratio < min_probability_ratio:
            continue
        incorrect += not comparison["correct"]
        selected.append({
            **row,
            "hard_negative_mining": {
                "baseline_model": "clm-browser-stable-incremental-r73",
                "baseline_correct": bool(comparison["correct"]),
                "baseline_predicted": str(comparison["predicted"]),
                "gold_probability": gold_probability,
                "top_wrong_probability": top_wrong_probability,
                "probability_ratio": ratio,
            },
        })

    rehearsed = []
    for copy_index in range(copies):
        for row in selected:
            rehearsed.append({
                **row,
                # Preserve the source group ID so every copy remains in the same split.
                "augmentation_id": f"{row['id']}:qwen-hardneg-curriculum:{copy_index}",
            })
    train_tasks = {row["task_id"] for row in base_train}
    test_tasks = {row["task_id"] for row in base_test}
    overlap = train_tasks & test_tasks
    if overlap:
        raise ValueError(f"Task leakage between train and test: {sorted(overlap)}")

    data_dir = output / "all"
    train_sha = _write(data_dir / "train.jsonl", base_train + rehearsed)
    test_sha = _write(data_dir / "test.jsonl", base_test)
    source_test_sha = hashlib.sha256(base_test_path.read_bytes()).hexdigest()
    if test_sha != source_test_sha:
        raise ValueError("Held-out test rows changed while building hard-negative curriculum")
    manifest = {
        "base": str(base.resolve()),
        "focused_source": str(focused.resolve()),
        "score_source": str(scores.resolve()),
        "policy": (
            "Retain Qwen-generated focused rows that r73 gets wrong or whose strongest wrong "
            "candidate has at least min_probability_ratio times the gold probability. Rehearse "
            "only these difficult rows while preserving their source split group IDs."
        ),
        "min_probability_ratio": min_probability_ratio,
        "copies": copies,
        "focused_rows_scored": len(focused_rows),
        "selected_unique_rows": len(selected),
        "selected_baseline_errors": incorrect,
        "selected_low_margin_correct": len(selected) - incorrect,
        "rehearsal_rows": len(rehearsed),
        "base_train_rows": len(base_train),
        "train_rows": len(base_train) + len(rehearsed),
        "test_rows": len(base_test),
        "selected_tasks": sorted({row["task_id"] for row in selected}),
        "task_overlap": [],
        "train_sha256": train_sha,
        "test_sha256": test_sha,
        "test_unchanged_from_base": True,
    }
    output.mkdir(parents=True, exist_ok=True)
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--focused", type=Path, required=True)
    parser.add_argument("--scores", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--min-probability-ratio", type=float, default=0.2)
    parser.add_argument("--copies", type=int, default=4)
    args = parser.parse_args()
    print(json.dumps(build(
        args.base,
        args.focused,
        args.scores,
        args.output,
        args.min_probability_ratio,
        args.copies,
    ), indent=2))


if __name__ == "__main__":
    main()
