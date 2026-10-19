"""Convert verified browser choice rows into one complete-action question."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from .joint_action import flatten_questions


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


OPERATION_DESCRIPTIONS = {
    "CLICK": "Click an element, button, menu option, autocomplete suggestion, or calendar day.",
    "TYPE_TEXT": "Enter or replace text in an editable field.",
    "SELECT": "Select an observed dropdown value.",
}


def _operation_instructions(question: dict) -> object:
    instructions = question.get("instructions", {})
    if not isinstance(instructions, dict):
        return instructions
    rules = instructions.get("rules")
    if isinstance(rules, list) and rules:
        rules = rules[0]
    return {
        key: value
        for key, value in (("goal", instructions.get("goal")), ("rules", rules))
        if value is not None
    }


def joint_action_row(row: dict, include_focused: bool = False) -> dict | None:
    questions = json.loads(row["questions"])
    gold = json.loads(row["gold"])
    if set(questions) == {"action"} and set(gold) == {"action"}:
        label = gold["action"].get("label")
        if label not in questions["action"].get("criteria", {}):
            return None
        return {
            **row,
            "id": f"{row['id']}:joint-action-v1",
            "representation": "joint_canonical_action_v1",
            "joint_source_question": "action",
        }
    operation_answer = gold.get("operation")
    if not operation_answer:
        focused = [
            (question_id, answer)
            for question_id, answer in gold.items()
            if question_id.endswith("_target")
        ]
        if not include_focused or len(focused) != 1:
            return None
        target_question, target_answer = focused[0]
        operation = target_question.removesuffix("_target").upper()
        if operation not in OPERATION_DESCRIPTIONS or target_question not in questions:
            return None
        focused_question = questions[target_question]
        questions = {
            "operation": {
                "type": "choice",
                "criteria": {operation: OPERATION_DESCRIPTIONS[operation]},
                "instructions": _operation_instructions(focused_question),
            },
            target_question: focused_question,
        }
    else:
        operation = str(operation_answer["label"])
        target_question = operation.casefold() + "_target"
        target_answer = gold.get(target_question)
    if target_question in questions and not target_answer:
        # An operation-only rehearsal does not identify an executable target.
        return None
    criteria, _ = flatten_questions(questions)
    gold_label = operation if not target_answer else f"{operation}:{target_answer['label']}"
    if gold_label not in criteria:
        return None
    source_instructions = questions["operation"].get("instructions", {})
    transformed = {
        **row,
        "id": f"{row['id']}:joint-action-v1",
        "questions": json.dumps({
            "action": {
                "type": "choice",
                "criteria": criteria,
                "instructions": source_instructions,
            }
        }, ensure_ascii=False),
        "gold": json.dumps({"action": {"label": gold_label}}, ensure_ascii=False),
        "representation": "joint_canonical_action_v1",
        "joint_source_question": target_question if not operation_answer else "operation",
    }
    return transformed


def _counts(rows: list[dict]) -> dict[str, int]:
    return dict(sorted(Counter(
        json.loads(row["gold"])["action"]["label"].split(":", 1)[0]
        for row in rows
    ).items()))


def build(source: Path, output: Path, include_focused: bool = False) -> dict:
    source_train = _read(source / "train.jsonl")
    source_test = _read(source / "test.jsonl")
    train = [
        converted
        for row in source_train
        if (converted := joint_action_row(row, include_focused))
    ]
    test = [
        converted
        for row in source_test
        if (converted := joint_action_row(row, include_focused))
    ]
    train_tasks = {row["task_id"] for row in train}
    test_tasks = {row["task_id"] for row in test}
    overlap = train_tasks & test_tasks
    if overlap:
        raise ValueError(f"Task leakage between train and test: {sorted(overlap)}")
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "source": str(source.resolve()),
        "representation": "joint_canonical_action_v1",
        "include_focused_target_rows": include_focused,
        "policy": (
            "One choice scores complete operation-target actions. DOM indices, current values, "
            "and prices are excluded from candidate identity; the original full state is retained."
        ),
        "train_source_rows": len(source_train),
        "train_rows": len(train),
        "train_dropped_without_complete_action": len(source_train) - len(train),
        "train_tasks": len(train_tasks),
        "train_operations": _counts(train),
        "test_source_rows": len(source_test),
        "test_rows": len(test),
        "test_dropped_without_complete_action": len(source_test) - len(test),
        "test_tasks": len(test_tasks),
        "test_operations": _counts(test),
        "train_sha256": _write(output / "train.jsonl", train),
        "test_sha256": _write(output / "test.jsonl", test),
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--include-focused", action="store_true")
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.output, args.include_focused), indent=2))


if __name__ == "__main__":
    main()
