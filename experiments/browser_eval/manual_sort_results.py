"""Evaluate learned CLM sorting on an existing Google Flights results page."""

from __future__ import annotations

import argparse
import json
import re
import statistics
import time
from pathlib import Path

from .protocol import DEFAULT_PROMPTS
from .runner import _install_isolated_browser_context, _trajectory, load_env, model_config
from .stable_flight_state import make_stable_joint_action_chooser

GOAL = (
    "Sort the visible Google Flights results from lowest to highest price. "
    "Stop when the page visibly says the results are sorted by price. "
    "Do not select or book a flight."
)
PRICE_RE = re.compile(r"From\s+([0-9][0-9,]*)\s+US dollars", re.IGNORECASE)


def verify(page: dict) -> dict:
    labels = [str(action.get("label", "")) for action in page.get("actions", [])]
    text = "\n".join([str(page.get("text", "")), *labels])
    sorted_by_price = bool(re.search(r"Sorted by price", text, re.IGNORECASE))
    prices = [int(value.replace(",", "")) for value in PRICE_RE.findall(text)]
    return {
        "passed": sorted_by_price and bool(prices),
        "checks": {
            "sorted_by_price_control": sorted_by_price,
            "visible_priced_results": bool(prices),
        },
        "visible_prices": prices[:10],
    }


def run(
    start_url: str,
    config,
    output: Path,
    max_seconds: float,
    max_actions: int,
    *,
    goal_conditioned_sort: bool = False,
) -> dict:
    from jev_ultrafast import agent as agent_module

    chooser = make_stable_joint_action_chooser(
        config,
        DEFAULT_PROMPTS,
        goal_conditioned_sort=goal_conditioned_sort,
    )
    original_choose = agent_module.choose
    agent_module.choose = chooser
    cleanup_context = None
    agent = None
    error = None
    started = time.perf_counter()
    try:
        cleanup_context = _install_isolated_browser_context()
        agent = agent_module.Agent(start_url, GOAL)
        for state in agent.run():
            last = state["history"][-1] if state["history"] else {}
            print(state["elapsed_ms"], state["status"], last.get("action", ""), flush=True)
            if state["elapsed_ms"] >= max_seconds * 1000:
                error = f"TimeBudgetExceeded: {max_seconds * 1000:.0f} ms"
                break
            if len(state["history"]) >= max_actions:
                error = f"ActionBudgetExceeded: {max_actions} actions"
                break
            if last.get("kind") == "wait":
                time.sleep(0.1)
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
    finally:
        agent_module.choose = original_choose

    snapshot = agent.snapshot() if agent else {
        "page": {"actions": [], "text": ""},
        "history": [],
        "decisions": [],
    }
    verification = verify(snapshot["page"])
    latencies = [
        row["latency_ms"]
        for row in snapshot.get("decisions", [])
        if row.get("latency_ms") is not None
    ]
    result = {
        "task": {"id": "manual-sort-flight-results", "kind": "google_flights_sort"},
        "goal": GOAL,
        "model": {"name": config.name},
        "success": verification["passed"],
        "verification": verification,
        "error": error,
        "controls": {"browser": "fresh isolated context opened on an existing results URL"},
        "metrics": {
            "decision_count": len(latencies),
            "action_count": len(snapshot.get("history", [])),
            "mean_decision_latency_ms": statistics.fmean(latencies) if latencies else None,
            "median_decision_latency_ms": statistics.median(latencies) if latencies else None,
            "agent_elapsed_ms": snapshot.get("elapsed_ms"),
            "end_to_end_ms": round((time.perf_counter() - started) * 1000),
        },
        "trajectory": _trajectory(snapshot),
        "snapshot": snapshot,
    }
    if agent:
        agent.close()
    if cleanup_context:
        cleanup_context()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + "\n")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start-url", required=True)
    parser.add_argument("--clm-url", default="http://127.0.0.1:8109")
    parser.add_argument("--clm-model", default="clm-browser-roundtrip-r138")
    parser.add_argument("--max-seconds", type=float, default=30)
    parser.add_argument("--max-actions", type=int, default=12)
    parser.add_argument(
        "--goal-conditioned-sort",
        action="store_true",
        help="Bind the price-sort goal to candidates on sort-control states",
    )
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    load_env(args.env_file)
    result = run(
        args.start_url,
        model_config("clm", args.clm_url, args.clm_model),
        args.output,
        args.max_seconds,
        args.max_actions,
        goal_conditioned_sort=args.goal_conditioned_sort,
    )
    print(json.dumps({
        "success": result["success"],
        "verification": result["verification"],
        "metrics": result["metrics"],
        "error": result["error"],
        "trace": str(args.output.resolve()),
    }, indent=2))


if __name__ == "__main__":
    main()
