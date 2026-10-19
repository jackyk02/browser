"""Export direct wrong-origin replacements from verified Expedia trajectories."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from experiments.browser_eval.export_successful import executed_decision_indices

from .runner import verify_search


def _direct_origin_row(result: dict, source: Path) -> tuple[dict, dict] | None:
    """Return the first executed TYPE_TEXT that replaces a wrong nonempty origin."""
    task = result["task"]
    decisions = result["snapshot"].get("decisions", [])
    requested = str(task["origin"]).split(" (", 1)[0].casefold()
    for decision_index in executed_decision_indices(result):
        decision = decisions[decision_index]
        if decision.get("operation") != "TYPE_TEXT" or not decision.get("request"):
            continue
        target = str(decision.get("target", ""))
        state = decision["request"]["state"]
        element = next(
            (
                item for item in state.get("elements", [])
                if str(item.get("index")) == target
            ),
            None,
        )
        if element is None or "leaving from" not in str(
            element.get("label", "")
        ).casefold():
            continue
        wrong_value = str(element.get("value", "")).strip()
        if not wrong_value or requested in wrong_value.casefold():
            continue

        questions = decision["request"]["questions"]
        label = decision.get("joint_action_label") or f"TYPE_TEXT:{target}"
        if label not in questions.get("action", {}).get("criteria", {}):
            raise ValueError(f"Missing direct recovery candidate {label}")
        identity = {
            "task_id": task["id"],
            "state": state,
            "label": label,
            "source": str(source.resolve()),
        }
        row_id = hashlib.sha256(
            json.dumps(identity, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()[:20]
        row = {
            "id": f"direct-recovery:{row_id}",
            "workflow": "all",
            "state": json.dumps(state, ensure_ascii=False),
            "questions": json.dumps(questions, ensure_ascii=False),
            "gold": json.dumps({"action": {"label": label}}, ensure_ascii=False),
            "task_id": task["id"],
            "trajectory_id": row_id,
            "step_idx": 0,
            "curation": "executed_direct_wrong_nonempty_origin_replacement",
            "wrong_origin_value": wrong_value,
            "source_result": str(source.resolve()),
        }
        evidence = {
            "task": task,
            "goal": result["goal"],
            "verification": result["verification"],
            "source_result": str(source.resolve()),
            "executed_decision_index": decision_index,
            "selected_discrete_action": {
                "operation": decision["operation"],
                "target": decision.get("target"),
                "label": label,
            },
            "wrong_origin_value": wrong_value,
        }
        return row, evidence
    return None


def export(inputs: list[Path], output: Path) -> dict:
    selected: dict[str, tuple[dict, dict]] = {}
    inspected = 0
    verified = 0
    for folder in inputs:
        for path in sorted(folder.glob("*.json")):
            if path.name == "summary.json":
                continue
            inspected += 1
            result = json.loads(path.read_text())
            task = result.get("task", {})
            if task.get("split") != "train" or task.get("site") != "expedia":
                continue
            verification = verify_search(result["snapshot"]["page"], task)
            if not verification["query_submitted"]:
                continue
            verified += 1
            result["verification"] = verification
            candidate = _direct_origin_row(result, path)
            if candidate is not None:
                selected.setdefault(task["id"], candidate)

    if not selected:
        raise ValueError("No executed direct wrong-origin replacements found")
    output.mkdir(parents=True, exist_ok=False)
    ordered = [selected[key] for key in sorted(selected)]
    rows = [item[0] for item in ordered]
    evidence = [item[1] for item in ordered]
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    (output / "train.jsonl").write_text(text)
    (output / "evidence.jsonl").write_text(
        "".join(json.dumps(item, ensure_ascii=False) + "\n" for item in evidence)
    )
    summary = {
        "policy": (
            "Only independently verified training trajectories are eligible. Keep one "
            "actually executed TYPE_TEXT action per task where the observed origin was "
            "nonempty and wrong; exclude Clear/Open and all unrelated workflow actions."
        ),
        "input_folders": [str(path.resolve()) for path in inputs],
        "inspected_results": inspected,
        "verified_submissions": verified,
        "choice_rows": len(rows),
        "tasks": sorted(selected),
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
    }
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(export(args.input, args.output), indent=2))


if __name__ == "__main__":
    main()
