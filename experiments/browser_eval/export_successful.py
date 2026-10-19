"""Export successful, training-only browser trajectories as CLM choice rows."""

from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))


def successful_results(folder: Path, split: str) -> list[dict]:
    results = []
    for path in sorted(folder.glob("*.json")):
        result = json.loads(path.read_text())
        if (
            isinstance(result, dict)
            and result.get("success")
            and result.get("task", {}).get("split") == split
            and result.get("trajectory") is not None
        ):
            results.append(result)
    return results


def executed_decision_indices(result: dict, decision_model: str | None = None) -> list[int]:
    """Match model decisions to actions that the frozen harness actually executed."""
    decisions = result["snapshot"].get("decisions", [])
    indices = []
    cursor = 0
    for action in result["snapshot"].get("history", []):
        matches = [
            index for index in range(cursor, len(decisions))
            if decisions[index].get("choice") == action.get("choice")
            and decisions[index].get("operation") == action.get("operation")
            and decisions[index].get("target") == action.get("target")
            and decisions[index].get("elapsed_ms", 0) <= action.get("executed_ms", float("inf"))
        ]
        if not matches:
            raise ValueError(f"No decision found for executed action {action.get('choice')}")
        selected = matches[-1]
        if decision_model is None or decisions[selected].get("model") == decision_model:
            indices.append(selected)
        cursor = selected + 1
    if result["snapshot"].get("status") == "done":
        terminal = [
            index for index in range(cursor, len(decisions))
            if decisions[index].get("choice") == "DONE"
        ]
        if terminal and (decision_model is None or decisions[terminal[-1]].get("model") == decision_model):
            indices.append(terminal[-1])
    return indices


def choice_rows(result: dict, decision_model: str | None = None) -> list[dict]:
    decisions = result["snapshot"].get("decisions", [])
    selected_indices = executed_decision_indices(result, decision_model)
    identity = {
        "trial_id": result.get("trial_id", result["task"]["id"]),
        "prompt_sha256": result["prompt_sha256"],
        "decision_model": decision_model,
        "executed_decisions": [
            {
                "operation": decisions[index].get("operation"),
                "target": decisions[index].get("target"),
                "choice": decisions[index].get("choice"),
                "state": decisions[index].get("request", {}).get("state"),
            }
            for index in selected_indices
        ],
    }
    trajectory_id = hashlib.sha256(
        json.dumps(identity, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()[:20]
    rows = []
    for step_idx, decision_index in enumerate(selected_indices):
        decision = decisions[decision_index]
        if not decision.get("request"):
            raise ValueError("Executed decision is missing its model request")
        operation = decision["operation"]
        target = decision.get("target")
        request = decision["request"]
        questions = request["questions"]
        if "action" in questions:
            # Stable-flight policies already score complete operation-target
            # actions in one question. Preserve that request directly instead
            # of trying to reconstruct the older operation/target fan-out.
            label = decision.get("joint_action_label") or (
                operation if target is None else f"{operation}:{target}"
            )
            if label not in questions["action"]["criteria"]:
                raise ValueError(f"Missing selected joint action {label}")
            gold = {"action": {"label": label}}
        else:
            gold = {"operation": {"label": operation}}
            question_id = operation.lower() + "_target"
            if target is not None:
                if question_id not in questions or target not in questions[question_id]["criteria"]:
                    raise ValueError(f"Missing selected target {operation}:{target}")
                gold[question_id] = {"label": target}
        rows.append({
            "id": f"{trajectory_id}:{step_idx}",
            "workflow": "all",
            "state": json.dumps(request["state"], ensure_ascii=False),
            "questions": json.dumps(questions, ensure_ascii=False),
            "gold": json.dumps(gold, ensure_ascii=False),
            "task_id": result["task"]["id"],
            "trajectory_id": trajectory_id,
            "step_idx": step_idx,
        })
    return rows


def export(
    folder: Path,
    output: Path,
    split: str = "train",
    decision_model: str | None = None,
) -> dict:
    if split not in {"train", "dev"}:
        raise ValueError("Only train and dev results may be exported")
    results = successful_results(folder, split)
    if not results:
        raise ValueError(f"No successful {split} trajectories found")
    output.mkdir(parents=True, exist_ok=True)
    trajectories = [
        {
            "task": result["task"],
            "goal": result["goal"],
            "prompt_sha256": result["prompt_sha256"],
            "trajectory": [
                {**result["trajectory"][index], "executed": True}
                for index in executed_decision_indices(result, decision_model)
            ],
        }
        for result in results
    ]
    rows = [row for result in results for row in choice_rows(result, decision_model)]
    if not rows:
        raise ValueError(f"No executed decisions matched model {decision_model!r}")
    _write_jsonl(output / "trajectories.jsonl", trajectories)
    filename = "train.jsonl" if split == "train" else "test.jsonl"
    _write_jsonl(output / filename, rows)
    operations = Counter(
        (
            parsed["operation"]["label"]
            if "operation" in parsed
            else parsed["action"]["label"].split(":", 1)[0]
        )
        for row in rows
        for parsed in (json.loads(row["gold"]),)
    )
    summary = {
        "source": str(folder.resolve()),
        "split": split,
        "successful_trajectories": len(trajectories),
        "tasks": [result["task"]["id"] for result in results],
        "choice_rows": len(rows),
        "operation_counts": dict(sorted(operations.items())),
        "held_out_rows": 0,
        "decision_model": decision_model,
    }
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--split", choices=("train", "dev"), default="train")
    parser.add_argument("--decision-model")
    args = parser.parse_args()
    print(json.dumps(export(args.input, args.output, args.split, args.decision_model), indent=2))


if __name__ == "__main__":
    main()
