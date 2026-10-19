"""Export verified cross-site form submissions while excluding blocked results."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from experiments.browser_eval.export_successful import choice_rows, executed_decision_indices

from .runner import verify_search


def _read_results(folder: Path, split: str) -> list[dict]:
    results = []
    for path in sorted(folder.glob("*.json")):
        if path.name == "summary.json":
            continue
        result = json.loads(path.read_text())
        if result.get("task", {}).get("split") != split:
            continue
        verification = verify_search(result["snapshot"]["page"], result["task"])
        result["verification"] = verification
        if verification["query_submitted"]:
            results.append(result)
    return results


def _submission_prefix(result: dict) -> dict:
    """Keep actions only through the first independently verified result URL."""
    task = result["task"]
    history = result["snapshot"].get("history", [])
    cutoff = None
    for index, action in enumerate(history):
        verification = verify_search(
            {"url": action.get("url", ""), "text": "", "actions": []},
            task,
        )
        if verification["query_submitted"]:
            cutoff = index + 1
            break
    if cutoff is None:
        raise ValueError(f"No verified submission transition for {task['id']}")
    truncated = json.loads(json.dumps(result))
    truncated["snapshot"]["history"] = history[:cutoff]
    truncated["snapshot"]["status"] = "ready"
    truncated["success"] = True
    return truncated


def export(folder: Path, output: Path, split: str) -> dict:
    if split not in {"train", "dev"}:
        raise ValueError("Only train and dev submissions may be exported")
    results = [_submission_prefix(result) for result in _read_results(folder, split)]
    if not results:
        raise ValueError(f"No verified {split} submissions found")
    output.mkdir(parents=True, exist_ok=True)
    rows = [row for result in results for row in choice_rows(result)]
    filename = "train.jsonl" if split == "train" else "test.jsonl"
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    (output / filename).write_text(text)

    trajectories = []
    for result in results:
        indices = executed_decision_indices(result)
        trajectories.append({
            "task": result["task"],
            "goal": result["goal"],
            "verification_scope": "correct query submitted; visible results blocked externally",
            "trajectory": [
                {**result["trajectory"][index], "executed": True}
                for index in indices
            ],
        })
    trajectory_text = "".join(
        json.dumps(row, ensure_ascii=False) + "\n" for row in trajectories
    )
    (output / "trajectories.jsonl").write_text(trajectory_text)
    summary = {
        "source": str(folder.resolve()),
        "split": split,
        "verification_scope": (
            "route/date query encoded in provider result URL; visible-results failures excluded "
            "from end-to-end success claims"
        ),
        "successful_submissions": len(results),
        "tasks": [result["task"]["id"] for result in results],
        "choice_rows": len(rows),
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
    }
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--split", choices=("train", "dev"), default="train")
    args = parser.parse_args()
    print(json.dumps(export(args.input, args.output, args.split), indent=2))


if __name__ == "__main__":
    main()
