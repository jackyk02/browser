"""Build focused choice rows from real, model-confusing browser actions."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from difflib import SequenceMatcher
from pathlib import Path

from .runner import load_tasks


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def _candidate_text(value: object) -> str:
    text = json.dumps(value, ensure_ascii=False, sort_keys=True) if isinstance(value, dict) else str(value)
    return re.sub(r"\[?\b\d+\b\]?", " ", text).casefold()


def _semantic_similarity(left: object, right: object) -> float:
    return SequenceMatcher(None, _candidate_text(left), _candidate_text(right)).ratio()


def build(
    base: Path,
    sources: list[Path],
    scores: list[Path],
    output: Path,
    top_k: int = 3,
    min_probability_ratio: float = 0.3,
    selected_questions: set[str] | None = None,
) -> dict:
    if len(sources) != len(scores):
        raise ValueError("Each source dataset requires a matching score file")
    if top_k < 1:
        raise ValueError("top_k must be positive")
    if not 0 <= min_probability_ratio <= 1:
        raise ValueError("min_probability_ratio must be between zero and one")

    train_task_ids = {task["id"] for task in load_tasks() if task["split"] == "train"}
    focused = []
    skipped_easy = 0
    question_counts: dict[str, int] = {}
    incorrect_counts: dict[str, int] = {}
    source_rows = 0

    for source, score_path in zip(sources, scores, strict=True):
        rows = _read(source)
        predictions = {row["id"]: row for row in _read(score_path)}
        source_rows += len(rows)
        for row in rows:
            if row["task_id"] not in train_task_ids:
                raise ValueError(f"Non-training task in hard-negative source: {row['task_id']}")
            prediction = predictions.get(row["id"])
            if prediction is None:
                raise ValueError(f"Missing baseline score for row {row['id']}")
            questions = json.loads(row["questions"])
            gold = json.loads(row["gold"])
            for question_name, gold_answer in gold.items():
                if selected_questions and question_name not in selected_questions:
                    continue
                comparison = prediction.get("comparisons", {}).get(question_name)
                if comparison is None:
                    raise ValueError(f"Missing {question_name} score for row {row['id']}")
                criteria = questions[question_name]["criteria"]
                gold_label = str(gold_answer["label"])
                probabilities = comparison["probabilities"]
                wrong = [label for label in criteria if str(label) != gold_label]
                if not wrong:
                    continue

                probability_rank = sorted(
                    wrong,
                    key=lambda label: probabilities.get(str(label), 0.0),
                    reverse=True,
                )
                semantic_rank = sorted(
                    wrong,
                    key=lambda label: _semantic_similarity(
                        criteria[gold_label], criteria[str(label)]
                    ),
                    reverse=True,
                )
                chosen = []
                for label in [comparison["predicted"], semantic_rank[0], *probability_rank]:
                    label = str(label)
                    if label != gold_label and label in criteria and label not in chosen:
                        chosen.append(label)
                    if len(chosen) == top_k:
                        break

                top_wrong_probability = max(
                    probabilities.get(label, 0.0) for label in wrong
                )
                gold_probability = probabilities.get(gold_label, 0.0)
                ratio = top_wrong_probability / max(gold_probability, 1e-12)
                is_incorrect = not comparison["correct"]
                if not is_incorrect and ratio < min_probability_ratio:
                    skipped_easy += 1
                    continue

                selected = {gold_label, *chosen}
                focused_criteria = {
                    str(label): value
                    for label, value in criteria.items()
                    if str(label) in selected
                }
                focused_question = {
                    **questions[question_name],
                    "criteria": focused_criteria,
                }
                hard_negative_scores = [
                    {
                        "label": label,
                        "model_probability": probabilities.get(label, 0.0),
                        "semantic_similarity": _semantic_similarity(
                            criteria[gold_label], criteria[label]
                        ),
                    }
                    for label in chosen
                ]
                focused.append({
                    **row,
                    "id": f"{row['id']}:hardneg:{question_name}",
                    "questions": json.dumps(
                        {question_name: focused_question}, ensure_ascii=False
                    ),
                    "gold": json.dumps(
                        {question_name: gold_answer}, ensure_ascii=False
                    ),
                    "augmentation": "observed_action_hard_negatives",
                    "hard_negative": {
                        "question": question_name,
                        "baseline_model": prediction.get("model"),
                        "baseline_predicted": comparison["predicted"],
                        "baseline_correct": comparison["correct"],
                        "gold_probability": gold_probability,
                        "top_wrong_probability": top_wrong_probability,
                        "probability_ratio": ratio,
                        "negatives": hard_negative_scores,
                    },
                })
                question_counts[question_name] = question_counts.get(question_name, 0) + 1
                if is_incorrect:
                    incorrect_counts[question_name] = incorrect_counts.get(question_name, 0) + 1

    ids = [row["id"] for row in focused]
    if len(ids) != len(set(ids)):
        raise ValueError("Hard-negative row IDs are not unique")

    output.mkdir(parents=True, exist_ok=True)
    test = _read(base / "test.jsonl")
    manifest = {
        "base": str(base.resolve()),
        "sources": [str(path.resolve()) for path in sources],
        "scores": [str(path.resolve()) for path in scores],
        "policy": (
            "For each real verified row, retain the ground-truth choice and up to top_k "
            "observed incorrect choices selected by baseline confusion and lexical-semantic "
            "similarity. Keep baseline errors plus low-margin correct decisions."
        ),
        "top_k": top_k,
        "min_probability_ratio": min_probability_ratio,
        "selected_questions": sorted(selected_questions) if selected_questions else "all",
        "source_rows": source_rows,
        "focused_rows": len(focused),
        "skipped_easy_questions": skipped_easy,
        "question_counts": dict(sorted(question_counts.items())),
        "baseline_incorrect_counts": dict(sorted(incorrect_counts.items())),
        "tasks": sorted({row["task_id"] for row in focused}),
        "train_sha256": _write(output / "train.jsonl", focused),
        "test_sha256": _write(output / "test.jsonl", test),
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--source", type=Path, action="append", required=True)
    parser.add_argument("--scores", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--min-probability-ratio", type=float, default=0.3)
    parser.add_argument(
        "--question",
        action="append",
        choices=("operation", "click_target", "type_text_target"),
    )
    args = parser.parse_args()
    print(json.dumps(build(
        args.base,
        args.source,
        args.scores,
        args.output,
        args.top_k,
        args.min_probability_ratio,
        set(args.question) if args.question else None,
    ), indent=2))


if __name__ == "__main__":
    main()
