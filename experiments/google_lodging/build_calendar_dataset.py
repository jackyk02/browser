"""Build a lodging-calendar CLM dataset from verified successful traces."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from experiments.browser_eval.calendar_composite import _candidate_date

from .calendar import STAGE_QUESTION_ID, STAGE_TEXT
from .export_verified import _read_results
from .runner import load_tasks


def _criteria(elements: list[dict], question: dict) -> dict[str, str]:
    values = {
        _candidate_date(str(element.get("label", ""))) for element in elements if element.get("role") == "gridcell"
    }
    # Off-screen requested dates are deliberately injected as ordinary click
    # candidates by the lodging snapshot adapter, so read the executed model
    # request as well as the compact browser-state elements.
    descriptions = [
        value.get("element", "") if isinstance(value, dict) else str(value)
        for value in question.get("criteria", {}).values()
    ]
    values.update(_candidate_date(str(value)) for value in descriptions)
    result = {f"date:{value}": f"select lodging date {value}" for value in sorted(value for value in values if value)}
    if any(str(element.get("label", "")).casefold().startswith("done") for element in elements) or any(
        "done" in str(value).casefold() for value in descriptions
    ):
        result["confirm"] = STAGE_TEXT["confirm"]
    result["wait"] = STAGE_TEXT["wait"]
    return result


def _row(
    task: dict,
    selected_in,
    selected_out,
    gold: str,
    suffix: str,
    *,
    last_action: str = "none",
) -> dict:
    stage = (
        "check_in"
        if selected_in != task["check_in"]
        else ("check_out" if selected_out != task["check_out"] else "confirm")
    )
    requested = task["check_in"] if stage == "check_in" else task["check_out"]
    state = {
        "check_in": task["check_in"],
        "check_out": task["check_out"],
        "requested_date": requested,
        "calendar_stage": stage,
        "selected_check_in": selected_in,
        "selected_check_out": selected_out,
        "last_calendar_action": last_action,
    }
    # Keep the live action menu matched across every stage. In particular,
    # Done is a hard negative before both requested dates are selected.
    criteria = {
        "select_date": STAGE_TEXT["select_date"],
        "confirm": STAGE_TEXT["confirm"],
        "wait": STAGE_TEXT["wait"],
    }
    questions = {
        STAGE_QUESTION_ID: {
            "type": "choice",
            "criteria": criteria,
            "instructions": (
                "Choose the next lodging-calendar action. Select check-in first, then "
                "check-out, then confirm. Choose WAIT only while the picker is settling."
            ),
        }
    }
    return {
        "id": f"{task['id']}:{suffix}",
        "workflow": "all",
        "state": json.dumps(state, separators=(",", ":")),
        "questions": json.dumps(questions, separators=(",", ":")),
        "gold": json.dumps({STAGE_QUESTION_ID: {"label": gold}}, separators=(",", ":")),
        "task_id": task["id"],
        "source": "verified_lodging_calendar",
    }


def _rows_for_task(task: dict, result: dict) -> list[dict]:
    candidates = []
    for step in result["trajectory"]:
        request = step.get("model_request", {})
        elements = request.get("state", {}).get("elements", [])
        question = next(iter(request.get("questions", {}).values()), {})
        criteria = _criteria(elements, question)
        if len([key for key in criteria if key.startswith("date:")]) >= 14:
            candidates.append(criteria)
    if not candidates:
        raise ValueError(f"{task['id']} has no dense verified calendar snapshot")
    # The accessibility tree may expose check-in and check-out on successive
    # snapshots rather than in one frame. Union only candidates observed in
    # this verified run, and add the stable Done candidate used by the live
    # compact request once both requested dates have been selected.
    criteria = {}
    for candidate_set in candidates:
        criteria.update(candidate_set)
    criteria["confirm"] = STAGE_TEXT["confirm"]
    observed_dates = sorted(key.removeprefix("date:") for key in criteria if key.startswith("date:"))
    wrong = [value for value in observed_dates if value not in {task["check_in"], task["check_out"]}]
    if len(wrong) < 2:
        raise ValueError(f"{task['id']} has too few counterfactual calendar dates")
    return [
        _row(task, None, None, "select_date", "check-in"),
        _row(task, task["check_in"], None, "select_date", "check-out"),
        _row(task, task["check_in"], task["check_out"], "confirm", "confirm"),
        _row(task, wrong[0], wrong[1], "select_date", "wrong-both"),
        _row(task, task["check_in"], wrong[1], "select_date", "wrong-check-out"),
        _row(task, None, None, "wait", "settle-after-date", last_action="select_date"),
    ]


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def build(train_inputs: list[Path], dev_inputs: list[Path], output: Path, copies: int) -> dict:
    tasks = load_tasks()
    selected = {
        "train": _read_results(train_inputs, "train"),
        "dev": _read_results(dev_inputs, "dev"),
    }
    rows = {}
    for split in ("train", "dev"):
        split_tasks = [task for task in tasks if task["split"] == split]
        missing = {task["id"] for task in split_tasks} - selected[split].keys()
        if missing:
            raise ValueError(f"Missing verified {split} trajectories: {sorted(missing)}")
        canonical = [row for task in split_tasks for row in _rows_for_task(task, selected[split][task["id"]])]
        rows[split] = canonical * (copies if split == "train" else 1)

    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "policy": (
            "verified trajectories plus counterfactual wrong-selection and settling "
            "states derived from each verified date grid"
        ),
        "question_id": STAGE_QUESTION_ID,
        "train_tasks": 8,
        "dev_tasks": 6,
        "train_rows": len(rows["train"]),
        "dev_rows": len(rows["dev"]),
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
    parser.add_argument("--copies", type=int, default=32)
    args = parser.parse_args()
    print(json.dumps(build(args.train_input, args.dev_input, args.output, args.copies), indent=2))


if __name__ == "__main__":
    main()
