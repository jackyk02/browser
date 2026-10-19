"""Optimize CLM's two frozen-harness prompt components with GEPA."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

import gepa
from gepa import EvaluationBatch

from .protocol import DEFAULT_PROMPTS
from .runner import load_env, load_tasks, model_config, run_task


class BrowserGEPAAdapter:
    propose_new_texts = None

    def __init__(self, config, output: Path):
        self.config = config
        self.output = output
        self.calls = 0

    def evaluate(self, batch, candidate, capture_traces=False):
        outputs, scores, trajectories, objectives = [], [], [], []
        for task in batch:
            self.calls += 1
            path = self.output / "rollouts" / f"{self.calls:04d}-{task['id']}.json"
            result = run_task(task, self.config, candidate, path)
            output = {
                "task_id": task["id"],
                "success": result["success"],
                "score": result["score"],
                "progress": result["progress"],
                "verification": result["verification"],
                "error": result["error"],
                "metrics": result["metrics"],
            }
            outputs.append(output)
            scores.append(result["score"])
            objectives.append({
                "task_success": float(result["success"]),
                "progress": result["progress"],
            })
            if capture_traces:
                trajectories.append(result)
        return EvaluationBatch(
            outputs=outputs,
            scores=scores,
            trajectories=trajectories if capture_traces else None,
            objective_scores=objectives,
            num_metric_calls=len(batch),
        )

    def make_reflective_dataset(self, candidate, eval_batch, components_to_update):
        datasets = {component: [] for component in components_to_update}
        for trace in eval_batch.trajectories or []:
            actions = [
                {
                    "step": step["step"],
                    "operation": step["operation_type"],
                    "target": step["target_browser_element"],
                    "confidence": step["confidence"],
                }
                for step in trace["trajectory"][-20:]
            ]
            failed = [name for name, passed in trace["verification"]["checks"].items() if not passed]
            feedback = (
                "Task succeeded. Preserve the behavior while improving generality."
                if trace["success"]
                else "Task failed. Failed independent checks: " + ", ".join(failed)
            )
            if trace["error"]:
                feedback += f". Runtime error: {trace['error']}"
            if actions:
                feedback += f". Final chosen operation: {actions[-1]['operation']}"
            record = {
                "Inputs": {"goal": trace["goal"]},
                "Generated Outputs": {"actions": actions},
                "Feedback": feedback,
                "score": trace["score"],
            }
            for component in components_to_update:
                datasets[component].append(record)
        return datasets


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--clm-url", default="http://127.0.0.1:8080")
    parser.add_argument("--clm-model", default="clm-latest")
    parser.add_argument("--reflection-model", default="openrouter/openai/gpt-4.1-mini")
    parser.add_argument("--max-metric-calls", type=int, default=30)
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    load_env(args.env_file)
    os.environ.setdefault("OPENROUTER_API_KEY", os.environ["TEXT_MODEL_API_KEY"])
    tasks = load_tasks()
    train = [task for task in tasks if task["split"] == "train"]
    dev = [task for task in tasks if task["split"] == "dev"]
    if any(task["split"] == "eval" for task in train + dev):
        raise ValueError("Evaluation leakage detected")
    adapter = BrowserGEPAAdapter(model_config("clm", args.clm_url, args.clm_model), args.output)
    result = gepa.optimize(
        seed_candidate=dict(DEFAULT_PROMPTS),
        trainset=train,
        valset=dev,
        adapter=adapter,
        reflection_lm=args.reflection_model,
        reflection_lm_kwargs={"temperature": 0.7, "max_tokens": 3000},
        max_metric_calls=args.max_metric_calls,
        reflection_minibatch_size=min(2, len(train)),
        module_selector="round_robin",
        frontier_type="hybrid",
        run_dir=str(args.output / "gepa-run"),
        cache_evaluation=False,
        seed=args.seed,
        display_progress_bar=True,
    )
    (args.output / "result.json").write_text(json.dumps(result.to_dict(), indent=2))
    (args.output / "best_prompt.json").write_text(json.dumps(result.best_candidate, indent=2))
    print(json.dumps({
        "best_idx": result.best_idx,
        "best_score": result.val_aggregate_scores[result.best_idx],
        "candidates": result.num_candidates,
        "metric_calls": result.total_metric_calls,
        "best_prompt": result.best_candidate,
    }, indent=2))


if __name__ == "__main__":
    main()
