"""Run cross-domain customer-support tasks through the frozen browser harness."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import statistics
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from experiments.browser_eval.protocol import DEFAULT_PROMPTS, ModelConfig, make_chooser
from experiments.browser_eval.runner import (
    _core_hashes,
    _install_isolated_browser_context,
    _trajectory,
    load_env,
    model_config,
)

from .app import ROUTE_LABELS, load_tasks, support_server, task_url

POLICY = (
    "Use issue_refund for an authorized purchase needing money back; cancel_subscription for "
    "a recognized recurring plan that should stop; restore_account_access when login or "
    "authentication prevents the request; update_delivery_address only before shipment; and "
    "escalate_fraud_dispute for an unrecognized or unauthorized charge."
)


def task_goal(task: dict) -> str:
    return (
        f"Resolve support ticket {task['ticket_id']} for {task['customer']} about "
        f"{task['subject']}. Open it, read the customer's message, and choose the "
        f"correct resolution route. Policy: {POLICY} Set priority to {task['priority']}. Enter the "
        f"internal note exactly as: {task['note']}. Confirm that customer identity is verified, "
        "apply the resolution, and stop when the confirmation proves every requirement was applied."
    )


def make_task_field_text(task: dict):
    def field_text(context):
        label = str(context.get("field", {}).get("label", "")).casefold()
        if "internal note" not in label:
            raise ValueError(f"Unexpected support text field: {label}")
        return task["note"], {"model": "exact-task-helper", "latency_ms": 0, "usage": {}}

    return field_text


def verify_support(page: dict, task: dict) -> dict:
    parsed = urlparse(page.get("url", ""))
    query = parse_qs(parsed.query)

    def value(key):
        return query.get(key, [""])[0]
    checks = {
        "completed": value("done") == "1" and "Resolution applied" in page.get("text", ""),
        "ticket": value("ticket") == task["ticket_id"],
        "route": value("route") == task["route"],
        "priority": value("priority") == task["priority"],
        "note": value("note") == task["note"],
        "identity_verified": value("verified") == "yes",
    }
    return {"passed": all(checks.values()), "checks": checks}


def run_task(
    task: dict,
    config: ModelConfig,
    prompts: dict[str, str],
    base_url: str,
    output: Path | None = None,
    chooser_override=None,
    max_elapsed_ms: int | None = None,
    max_actions: int | None = None,
    keep_open: bool = False,
    start_at_ticket: bool = False,
    ui_mode: str = "standard",
    seed_recovery: str = "none",
    seed_progress: str = "none",
) -> dict:
    from jev_ultrafast import agent as agent_module

    chooser = chooser_override or make_chooser(config, prompts)
    original_choose = agent_module.choose
    original_field_text = agent_module.field_text
    agent_module.choose = chooser
    agent_module.field_text = make_task_field_text(task)
    agent = None
    browser_context_cleanup = None
    error = None
    wall_started = time.perf_counter()
    try:
        if not keep_open:
            browser_context_cleanup = _install_isolated_browser_context()
        state = {"ui": "staged"} if ui_mode == "staged" else {}
        if start_at_ticket or seed_recovery != "none" or seed_progress != "none":
            state["ticket"] = task["ticket_id"]
        if seed_recovery == "route":
            routes = list(ROUTE_LABELS)
            state["route"] = routes[(routes.index(task["route"]) + 1) % len(routes)]
        elif seed_recovery == "priority":
            priorities = ["low", "normal", "high", "urgent"]
            state["route"] = task["route"]
            state["priority"] = priorities[(priorities.index(task["priority"]) + 1) % len(priorities)]
        if seed_progress in {"route", "route-priority"}:
            state["route"] = task["route"]
        if seed_progress in {"priority", "route-priority"}:
            state["priority"] = task["priority"]
        if seed_progress in {"note", "note-verified"}:
            state["note"] = task["note"]
        if seed_progress in {"verified", "note-verified"}:
            state["verified"] = "yes"
        url = task_url(base_url, task, **state)
        agent = agent_module.Agent(url, task_goal(task))
        for state in agent.run():
            last = state["history"][-1] if state["history"] else {}
            print(task["id"], state["elapsed_ms"], state["status"], last.get("action", ""), flush=True)
            if max_elapsed_ms is not None and state["elapsed_ms"] >= max_elapsed_ms:
                error = f"TimeBudgetExceeded: {max_elapsed_ms} ms"
                break
            if max_actions is not None and len(state["history"]) >= max_actions:
                error = f"ActionBudgetExceeded: {max_actions} actions"
                break
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
    finally:
        agent_module.choose = original_choose
        agent_module.field_text = original_field_text

    if agent is None:
        snapshot = {"goal": task_goal(task), "status": "error", "page": {"url": "", "actions": [], "text": ""}}
    else:
        snapshot = agent.snapshot()
    verification = verify_support(snapshot["page"], task)
    latencies = [decision.get("latency_ms", 0) for decision in snapshot.get("decisions", [])]
    progress = sum(verification["checks"].values()) / len(verification["checks"])
    result = {
        "trial_id": task["id"],
        "task": task,
        "goal": task_goal(task),
        "model": {"name": config.name, "endpoint": config.endpoint},
        "prompt": prompts,
        "prompt_sha256": hashlib.sha256(json.dumps(prompts, sort_keys=True).encode()).hexdigest(),
        "start_at_ticket": start_at_ticket,
        "ui_mode": ui_mode,
        "seed_recovery": seed_recovery,
        "seed_progress": seed_progress,
        "success": verification["passed"],
        "score": 1.0 if verification["passed"] else 0.1 * progress,
        "progress": progress,
        "verification": verification,
        "error": error,
        "metrics": {
            "decision_count": len(latencies),
            "action_count": len(snapshot.get("history", [])),
            "mean_decision_latency_ms": statistics.fmean(latencies) if latencies else None,
            "median_decision_latency_ms": statistics.median(latencies) if latencies else None,
            "agent_elapsed_ms": snapshot.get("elapsed_ms"),
            "end_to_end_ms": round((time.perf_counter() - wall_started) * 1000),
        },
        "trajectory": _trajectory(snapshot),
        "snapshot": snapshot,
        "harness_commit": "1231850a0bf1a0c0341fe408ef1668dbbfdfac46",
        "harness_hashes": _core_hashes(),
    }
    if agent and not keep_open:
        try:
            agent.close()
        except Exception as exc:
            result["cleanup_error"] = f"{type(exc).__name__}: {exc}"
    if browser_context_cleanup is not None:
        try:
            browser_context_cleanup()
        except Exception as exc:
            result["cleanup_error"] = f"{type(exc).__name__}: {exc}"
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(result, indent=2))
    return result


def _qwen_chooser(args, prompts):
    from experiments.browser_eval.qwen_teacher import QwenTeacherConfig, make_qwen_chooser

    config = QwenTeacherConfig(
        endpoint=args.qwen_url,
        model=args.qwen_model,
        api_key=os.getenv("OPENROUTER_API_KEY", ""),
        reasoning_effort=args.qwen_reasoning,
    )
    return make_qwen_chooser(config, prompts), ModelConfig(args.qwen_model, args.qwen_url)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--model", choices=("jev", "clm", "qwen", "openai-decisions"), required=True
    )
    parser.add_argument("--split", choices=("train", "dev"), default="dev")
    parser.add_argument("--task-id", action="append")
    parser.add_argument("--task-prefix")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--max-seconds", type=float, default=30)
    parser.add_argument("--max-actions", type=int, default=20)
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--prompt-file", type=Path)
    parser.add_argument("--clm-url", default="http://127.0.0.1:8083")
    parser.add_argument("--clm-model", default="clm-browser-dynamic-dest-r43")
    parser.add_argument(
        "--clm-joint-action",
        action="store_true",
        help="Score complete operation-target actions in one CLM question",
    )
    parser.add_argument(
        "--clm-joint-fallback-jev",
        action="store_true",
        help="Send low-margin joint CLM decisions to Jev",
    )
    parser.add_argument(
        "--clm-joint-fallback-margin",
        type=float,
        default=0.3,
        help="Top1-minus-top2 margin below which the joint CLM decision falls back",
    )
    parser.add_argument(
        "--clm-joint-fallback-on-repeat",
        action="store_true",
        help="Also ask Jev when joint CLM repeats the immediately preceding action",
    )
    parser.add_argument("--openai-url", default="https://api.openai.com/v1/decisions")
    parser.add_argument("--openai-model", default="gpt-6-luna")
    parser.add_argument("--qwen-url", default="https://openrouter.ai/api/v1")
    parser.add_argument("--qwen-model", default="qwen/qwen3-30b-a3b-instruct-2507")
    parser.add_argument("--qwen-reasoning", default="medium")
    parser.add_argument("--keep-open", action="store_true")
    parser.add_argument("--ui-mode", choices=("standard", "staged"), default="standard")
    parser.add_argument(
        "--seed-recovery",
        choices=("none", "route", "priority"),
        default="none",
        help="Start a staged ticket with one deliberately incorrect selection",
    )
    parser.add_argument(
        "--start-at-ticket",
        action="store_true",
        help="Start with the assigned ticket already open; isolates the resolution workflow",
    )
    parser.add_argument(
        "--seed-progress",
        choices=("none", "route", "priority", "note", "verified", "route-priority", "note-verified"),
        default="none",
        help="Training-only start with a correct subset of the form already completed",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.clm_joint_fallback_jev and not (args.model == "clm" and args.clm_joint_action):
        parser.error("--clm-joint-fallback-jev requires --model clm --clm-joint-action")

    load_env(args.env_file)
    prompts = json.loads(args.prompt_file.read_text()) if args.prompt_file else DEFAULT_PROMPTS
    tasks = [task for task in load_tasks() if task["split"] == args.split]
    if args.task_id:
        tasks = [task for task in tasks if task["id"] in set(args.task_id)]
    if args.task_prefix:
        tasks = [task for task in tasks if task["id"].startswith(args.task_prefix)]
    if not tasks:
        parser.error("no matching support tasks")
    chooser_override = None
    if args.model == "qwen":
        chooser_override, config = _qwen_chooser(args, prompts)
    else:
        config = model_config(
            args.model,
            args.clm_url,
            args.clm_model,
            args.openai_url,
            args.openai_model,
        )
        if args.model == "openai-decisions":
            from experiments.browser_eval.openai_decisions import make_openai_decisions_chooser

            chooser_override = make_openai_decisions_chooser(config, prompts)
        elif args.model == "clm" and args.clm_joint_action:
            from experiments.browser_eval.joint_action import make_joint_action_chooser

            chooser_override = make_joint_action_chooser(config, prompts)
            if args.clm_joint_fallback_jev:
                from experiments.browser_eval.selective_fallback import (
                    make_selective_fallback_chooser,
                )

                fallback_config = model_config("jev", args.clm_url, args.clm_model)
                fallback_chooser = make_chooser(fallback_config, prompts)
                chooser_override = make_selective_fallback_chooser(
                    chooser_override,
                    fallback_chooser,
                    args.clm_joint_fallback_margin,
                    fallback_on_repeat=args.clm_joint_fallback_on_repeat,
                )

    args.output.mkdir(parents=True, exist_ok=True)
    results = []
    with support_server() as base_url:
        for task in tasks:
            for repeat in range(args.repeat):
                path = args.output / f"{task['id']}-r{repeat + 1}.json"
                results.append(run_task(
                    task,
                    config,
                    prompts,
                    base_url,
                    path,
                    chooser_override=chooser_override,
                    max_elapsed_ms=round(args.max_seconds * 1000),
                    max_actions=args.max_actions,
                    keep_open=args.keep_open,
                    start_at_ticket=args.start_at_ticket,
                    ui_mode=args.ui_mode,
                    seed_recovery=args.seed_recovery,
                    seed_progress=args.seed_progress,
                ))
    decision_latencies = [
        result["metrics"]["mean_decision_latency_ms"]
        for result in results if result["metrics"]["mean_decision_latency_ms"] is not None
    ]
    routed_decisions = [
        decision
        for result in results
        for decision in result.get("snapshot", {}).get("decisions", [])
        if "routing" in decision
    ]
    summary = {
        "model": args.model,
        "model_name": config.name,
        "split": args.split,
        "trials": len(results),
        "successes": sum(result["success"] for result in results),
        "task_success_rate": sum(result["success"] for result in results) / len(results),
        "mean_decision_latency_ms": statistics.fmean(decision_latencies) if decision_latencies else None,
        "mean_end_to_end_ms": statistics.fmean(result["metrics"]["end_to_end_ms"] for result in results),
        "fallback_decisions": sum(
            decision["routing"]["used_fallback"] for decision in routed_decisions
        ),
        "routed_decisions": len(routed_decisions),
    }
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
