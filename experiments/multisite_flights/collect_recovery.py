"""Collect verified Expedia teacher recoveries from a real wrong-origin state."""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from experiments.browser_eval.runner import load_env, model_config

from .runner import load_tasks, run_task


def _observe(agent, timeout: float = 4.0) -> dict:
    from jev_ultrafast.browser import StalePage

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            page = agent.browser.observe(screenshot=False)
            agent.state["page"] = page
            return page
        except StalePage:
            continue
    raise RuntimeError("Expedia recovery setup did not settle")


def _click(agent, page: dict, label: str) -> dict:
    action = next(
        (
            item for item in page["actions"]
            if item.get("kind") == "click"
            and str(item.get("label", "")).strip() == label
        ),
        None,
    )
    if action is None:
        raise RuntimeError(f"Recovery setup could not find click target {label!r}")
    agent.browser.act(action, page)
    time.sleep(0.35)
    return _observe(agent)


def make_wrong_origin_setup(decoy: str):
    """Prepare a real one-way form with a selected but incorrect origin."""

    def setup(agent, task: dict) -> dict:
        if task["site"] != "expedia":
            raise ValueError("Wrong-origin recovery setup is Expedia-only")
        if decoy.casefold() in str(task["origin"]).casefold():
            raise ValueError("Recovery decoy must differ from the requested origin")

        page = agent.state["page"]
        trip_type = next(
            (
                item for item in page["actions"]
                if item.get("kind") == "click"
                and str(item.get("label", "")).strip() in {"Roundtrip", "Round trip"}
            ),
            None,
        )
        if trip_type is not None:
            agent.browser.act(trip_type, page)
            time.sleep(0.25)
            page = _observe(agent)
            page = _click(agent, page, "One-way")

        origin = next(
            (
                item for item in page["actions"]
                if item.get("kind") == "fill"
                and "leaving from" in str(item.get("label", "")).casefold()
            ),
            None,
        )
        if origin is None:
            raise RuntimeError("Recovery setup could not find the origin field")
        agent.browser.act(origin, page, text=decoy)
        time.sleep(0.4)
        page = _observe(agent)
        suggestions = [
            item for item in page["actions"]
            if item.get("kind") == "click"
            and decoy.casefold() in str(item.get("label", "")).casefold()
        ]
        selected_suggestion = False
        if suggestions:
            preferred = next(
                (
                    item for item in suggestions
                    if "sfo" in str(item.get("label", "")).casefold()
                    or "international" in str(item.get("label", "")).casefold()
                    or "intl" in str(item.get("label", "")).casefold()
                ),
                suggestions[0],
            )
            agent.browser.act(preferred, page)
            selected_suggestion = True
            time.sleep(0.5)
            page = _observe(agent)
        field = next(
            (
                item for item in page["actions"]
                if item.get("kind") == "fill"
                and "leaving from" in str(item.get("label", "")).casefold()
            ),
            None,
        )
        if field is None or decoy.casefold() not in str(field.get("value", "")).casefold():
            raise RuntimeError("Recovery setup did not preserve the wrong nonempty origin")
        return {
            "kind": (
                "real_browser_wrong_origin_selected"
                if selected_suggestion else "real_browser_wrong_origin_query"
            ),
            "trip_type": "one-way",
            "decoy_origin": field.get("value"),
            "requested_origin": task["origin"],
            "autocomplete_suggestion_selected": selected_suggestion,
            "actions_excluded_from_training_trajectory": True,
        }

    return setup


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task-id", action="append", required=True)
    parser.add_argument("--decoy-origin", default="San Francisco")
    parser.add_argument(
        "--env-file", type=Path,
        default=Path(".env"),
    )
    parser.add_argument("--max-seconds", type=float, default=90)
    parser.add_argument("--max-actions", type=int, default=40)
    parser.add_argument("--viewport-width", type=int, default=1440)
    parser.add_argument(
        "--shared-browser-context", action="store_true",
        help="Use the dedicated experiment profile when fresh contexts are externally blocked",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    load_env(args.env_file)
    requested = set(args.task_id)
    tasks = [
        task for task in load_tasks()
        if task["id"] in requested
        and task["split"] == "train"
        and task["site"] == "expedia"
    ]
    if {task["id"] for task in tasks} != requested:
        parser.error("every task must be an Expedia training task")

    config = model_config("jev", "", "")
    setup = make_wrong_origin_setup(args.decoy_origin)
    args.output.mkdir(parents=True, exist_ok=False)
    results = []
    for task in tasks:
        results.append(run_task(
            task,
            config,
            args.output / f"{task['id']}.json",
            args.max_seconds,
            args.max_actions,
            stop_after_query_submitted=True,
            viewport_width=args.viewport_width,
            setup_override=setup,
            isolate_browser=not args.shared_browser_context,
        ))
    summary = {
        "teacher": config.name,
        "verification_scope": "independently verified route/date query submission",
        "setup": "real one-way Expedia form with selected wrong nonempty origin",
        "trials": len(results),
        "verified_submissions": sum(
            result["verification"]["query_submitted"] for result in results
        ),
        "results": [
            {
                "task_id": result["task"]["id"],
                "query_submitted": result["verification"]["query_submitted"],
                "checks": result["verification"]["checks"],
                "metrics": result["metrics"],
                "error": result["error"],
                "setup": result["controls"]["recovery_setup"],
            }
            for result in results
        ],
    }
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
