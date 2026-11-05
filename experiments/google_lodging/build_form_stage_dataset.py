"""Build a learned lodging workflow-stage dataset from verified trajectories."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from .export_verified import _read_results
from .form_stage import QUESTION_ID, _stage_for_candidate, lodging_stage_request
from .runner import load_tasks


def _selected_label(step: dict) -> str | None:
    operation = step.get("operation_type")
    target = step.get("selected_discrete_action", {}).get("target")
    if operation in {"WAIT", "DONE", "BLOCKED"}:
        return operation
    if operation and target is not None:
        return f"{operation}:{target}"
    return None


def _rows_for_task(task: dict, result: dict) -> list[dict]:
    rows = []
    seen = set()
    for step in result["trajectory"]:
        request = step.get("model_request", {})
        elements = request.get("state", {}).get("elements", [])
        if any(element.get("role") == "gridcell" for element in elements):
            continue
        question = next(iter(request.get("questions", {}).values()), {})
        selected = _selected_label(step)
        description = question.get("criteria", {}).get(selected, "")
        gold = _stage_for_candidate(str(selected), description) if selected else None
        target = step.get("target_browser_element") or {}
        if target.get("role") == "option":
            continue
        if gold is None:
            # The trace's indexed target is authoritative when the compact
            # question omitted a transient control description.
            label = str(target.get("label") or "")
            synthetic = f"{step.get('operation_type')} {label}"
            gold = _stage_for_candidate(str(selected or ""), synthetic)
        if gold is None:
            continue
        routed = lodging_stage_request(request, task)
        if routed is None:
            continue
        stage_request, _ = routed
        if gold not in stage_request["questions"][QUESTION_ID]["criteria"]:
            continue
        identity = (
            json.dumps(stage_request["state"], sort_keys=True),
            json.dumps(stage_request["questions"], sort_keys=True),
            gold,
        )
        if identity in seen:
            continue
        seen.add(identity)
        rows.append(
            {
                "id": f"{task['id']}:lodging-stage:{len(rows)}",
                "workflow": "all",
                "state": json.dumps(stage_request["state"], ensure_ascii=False),
                "questions": json.dumps(stage_request["questions"], ensure_ascii=False),
                "gold": json.dumps({QUESTION_ID: {"label": gold}}, ensure_ascii=False),
                "task_id": task["id"],
                "source": "verified_lodging_stage",
            }
        )
    return rows


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def build(train_inputs: list[Path], dev_inputs: list[Path], output: Path, copies: int) -> dict:
    tasks = load_tasks()
    selected = {"train": _read_results(train_inputs, "train"), "dev": _read_results(dev_inputs, "dev")}
    rows = {}
    for split in ("train", "dev"):
        split_tasks = [task for task in tasks if task["split"] == split]
        missing = {task["id"] for task in split_tasks} - selected[split].keys()
        if missing:
            raise ValueError(f"Missing verified {split} trajectories: {sorted(missing)}")
        base = [row for task in split_tasks for row in _rows_for_task(task, selected[split][task["id"]])]
        rows[split] = [
            {**row, "id": f"{row['id']}:repeat-{repeat}"}
            for repeat in range(copies if split == "train" else 1)
            for row in base
        ]
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "policy": "semantic lodging stages derived only from independently verified successful trajectories",
        "question_id": QUESTION_ID,
        "train_rows": len(rows["train"]),
        "dev_rows": len(rows["dev"]),
        "train_tasks": 8,
        "dev_tasks": 6,
        "train_copies": copies,
        "train_sha256": _write(output / "train.jsonl", rows["train"]),
        "dev_sha256": _write(output / "test.jsonl", rows["dev"]),
        "eval_split_opened": False,
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train-input", type=Path, action="append", required=True)
    parser.add_argument("--dev-input", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--copies", type=int, default=16)
    args = parser.parse_args()
    print(json.dumps(build(args.train_input, args.dev_input, args.output, args.copies), indent=2))


if __name__ == "__main__":
    main()
