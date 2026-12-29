"""Evaluate nonstop and maximum-price constraints on Google Flights."""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import statistics
import threading
import time
from datetime import date
from pathlib import Path

from experiments.browser_eval.calendar_multitask_composite import (
    make_calendar_multitask_composite_chooser,
)
from experiments.browser_eval.manual_roundtrip import city_text_helper
from experiments.browser_eval.protocol import DEFAULT_PROMPTS, ModelConfig, make_chooser
from experiments.browser_eval.runner import (
    FLIGHTS_URL,
    TRAVEL_MODEL,
    TRAVEL_URL,
    _core_hashes,
    _install_isolated_browser_context,
    load_env,
    mean_decision_latency_ms,
    model_config,
    verify_flights,
)
from experiments.browser_eval.stable_flight_state import make_stable_joint_action_chooser

from .browser import install_constraint_browser
from .policy import make_constraint_chooser

ROOT = Path(__file__).resolve().parents[2]
TASKS_PATH = Path(__file__).with_name("tasks.json")
PRICE_RE = re.compile(r"From\s+([0-9][0-9,]*)\s+US dollars", re.IGNORECASE)
DEPARTURE_TIME_RE = re.compile(
    r"Leaves\s+.*?\s+at\s+(\d{1,2}):(\d{2})\s+(AM|PM)",
    re.IGNORECASE,
)


def _clock_minutes(hour: str, minute: str, suffix: str) -> int:
    value = int(hour) % 12
    if suffix.casefold() == "pm":
        value += 12
    return value * 60 + int(minute)


def _constraint_trajectory(snapshot: dict) -> list[dict]:
    """Export both original harness and compact constraint requests."""
    rows = []
    for index, decision in enumerate(snapshot.get("decisions", [])):
        request = decision.get("request")
        if not request:
            continue
        target = decision.get("target")
        target_index = target.split(":", 1)[0] if target else None
        target_element = next(
            (
                element
                for element in request["state"].get("elements", [])
                if str(element.get("index")) == target_index
            ),
            None,
        )
        questions = request.get("questions", {})
        if "operation" in questions:
            from experiments.browser_eval.protocol import candidate_actions

            available = candidate_actions(request)
        else:
            question_id, question = next(iter(questions.items()))
            available = [
                {
                    "id": str(label),
                    "question": question_id,
                    "description": description,
                }
                for label, description in question.get("criteria", {}).items()
            ]
        rows.append(
            {
                "step": index,
                "browser_state": request["state"],
                "available_candidate_actions": available,
                "selected_discrete_action": {
                    "browser_action_id": decision["choice"],
                    "operation": decision["operation"],
                    "target": target,
                },
                "operation_type": decision["operation"],
                "target_browser_element": target_element,
                "confidence": decision.get("confidence"),
                "latency_ms": decision.get("latency_ms"),
                "server_latency_ms": decision.get("server_latency_ms"),
                "transport_overhead_ms": decision.get("transport_overhead_ms"),
                "usage": decision.get("usage", {}),
                "decision_model": decision.get("model"),
                "model_request": decision.get("model_request", request),
            }
        )
    return rows


def load_tasks(path: Path = TASKS_PATH) -> list[dict]:
    tasks = json.loads(path.read_text())["tasks"]
    ids = [task["id"] for task in tasks]
    if len(ids) != len(set(ids)):
        raise ValueError("Constraint task IDs must be unique")
    return tasks


def task_goal(task: dict) -> str:
    travel_date = date.fromisoformat(task["date"])
    constraints = task.get("constraints", {})
    clauses = []
    if constraints.get("nonstop"):
        clauses.append("show only nonstop flights")
    if constraints.get("max_price_usd") is not None:
        clauses.append(f"set the maximum price to ${constraints['max_price_usd']:,}")
    if constraints.get("airline"):
        clauses.append(f"show only flights from {constraints['airline']}")
    if constraints.get("carry_on_bags") is not None:
        clauses.append(f"include {int(constraints['carry_on_bags'])} carry-on bag")
    if constraints.get("departure_before_hour") is not None:
        hour = int(constraints["departure_before_hour"])
        clauses.append(f"depart no later than {hour:02d}:00")
    constraint_text = " Also " + " and ".join(clauses) + "." if clauses else ""
    return (
        f"Find one-way flights from {task['origin']} to {task['destination']} on "
        f"{travel_date:%B} {travel_date.day}, {travel_date.year}, for one adult in economy."
        f"{constraint_text} Stop when matching filtered flight options are visible. "
        "Do not select or book a flight."
    )


def verify(page: dict, task: dict, history: list[dict]) -> dict:
    base = verify_flights(page, task, history)
    labels = [str(action.get("label", "")) for action in page.get("actions", [])]
    flights = base["visible_flights"]
    constraints = task.get("constraints", {})
    checks = dict(base["checks"])
    if constraints.get("nonstop"):
        checks["nonstop_filter_active"] = any(
            "stops," in label.casefold() and "nonstop" in label.casefold()
            for label in labels
        )
        checks["visible_results_nonstop"] = bool(flights) and all(
            "nonstop flight" in flight.casefold() for flight in flights
        )
    if constraints.get("max_price_usd") is not None:
        requested = int(constraints["max_price_usd"])
        active_price_labels = [
            label for label in labels
            if "price," in label.casefold() and "not selected" not in label.casefold()
        ]
        active_values = [
            int(value.replace(",", ""))
            for label in active_price_labels
            for value in re.findall(r"\$\s*([0-9][0-9,]*)", label)
        ]
        prices = [int(value.replace(",", "")) for value in PRICE_RE.findall("\n".join(flights))]
        checks["price_filter_active"] = any(
            0 <= requested - value <= 100 for value in active_values
        )
        checks["visible_results_within_price"] = bool(prices) and all(price <= requested for price in prices)
    if constraints.get("airline"):
        requested_airline = str(constraints["airline"])
        checks["airline_filter_active"] = any(
            "airlines," in label.casefold()
            and requested_airline.casefold() in label.casefold()
            for label in labels
        )
        checks["visible_results_requested_airline"] = bool(flights) and all(
            requested_airline.casefold() in flight.casefold() for flight in flights
        )
    if constraints.get("carry_on_bags") is not None:
        requested_bags = int(constraints["carry_on_bags"])
        checks["carry_on_bag_filter_active"] = any(
            "bags," in label.casefold()
            and f"{requested_bags} carry-on bag" in label.casefold()
            for label in labels
        )
    if constraints.get("departure_before_hour") is not None:
        requested_hour = int(constraints["departure_before_hour"])
        checks["departure_time_filter_active"] = any(
            "times," in label.casefold() and "not selected" not in label.casefold()
            for label in labels
        )
        departure_minutes = [
            _clock_minutes(hour, minute, suffix)
            for flight in flights
            for hour, minute, suffix in DEPARTURE_TIME_RE.findall(flight)
        ]
        checks["visible_results_depart_before"] = bool(departure_minutes) and all(
            value <= requested_hour * 60 for value in departure_minutes
        )
    return {
        "passed": all(checks.values()),
        "checks": checks,
        "visible_flights": flights[:5],
    }


def wait_for_verified_results(agent, task: dict, *, timeout: float = 6) -> bool:
    """Observe Google result settling after every requested filter is active."""
    from jev_ultrafast.browser import StalePage

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if verify(agent.state["page"], task, agent.state["history"])["passed"]:
            return True
        time.sleep(0.1)
        try:
            agent.state["page"] = agent.browser.observe(screenshot=False)
        except StalePage:
            continue
    return verify(agent.state["page"], task, agent.state["history"])["passed"]


def wait_for_results_error_clear(agent, *, timeout: float = 2) -> bool:
    """Observe after a learned Reload without issuing a duplicate mutation."""
    from jev_ultrafast.browser import StalePage

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        time.sleep(0.1)
        try:
            page = agent.browser.observe(screenshot=False)
        except StalePage:
            continue
        agent.state["page"] = page
        if "oops, something went wrong" not in str(page.get("text", "")).casefold():
            return True
    return False


def start_recording(agent, folder: Path):
    """Capture a 1x CDP screencast without adding screenshots to model state."""
    from browser_harness.helpers import drain_events

    folder.mkdir(parents=True, exist_ok=True)
    (folder / "000000.jpg").write_bytes(
        base64.b64decode(
            agent.browser.call("Page.captureScreenshot", format="jpeg", quality=85)["data"]
        )
    )
    stop = threading.Event()
    errors: list[str] = []
    epoch = time.time()

    def capture() -> None:
        try:
            while not stop.is_set():
                for event in drain_events():
                    if (
                        event["method"] != "Page.screencastFrame"
                        or event.get("session_id") != agent.browser.session
                    ):
                        continue
                    params = event["params"]
                    timestamp = max(0, round((params["metadata"]["timestamp"] - epoch) * 1000))
                    (folder / f"{timestamp:06d}.jpg").write_bytes(
                        base64.b64decode(params["data"])
                    )
                    agent.browser.call("Page.screencastFrameAck", sessionId=params["sessionId"])
                stop.wait(0.015)
        except Exception as exc:  # recording is evidence and must not alter policy behavior
            errors.append(f"{type(exc).__name__}: {exc}")

    agent.browser.call(
        "Page.startScreencast",
        format="jpeg",
        quality=80,
        maxWidth=1280,
        maxHeight=780,
        everyNthFrame=2,
    )
    worker = threading.Thread(target=capture, daemon=True)
    worker.start()
    epoch = time.time()

    def finish() -> list[str]:
        # Let the final browser mutation paint before capturing the verified
        # terminal frame; this wait is outside policy timing and model state.
        time.sleep(0.25)
        final_ms = max(0, round((time.time() - epoch) * 1000))
        try:
            (folder / f"{final_ms:06d}.jpg").write_bytes(
                base64.b64decode(
                    agent.browser.call("Page.captureScreenshot", format="jpeg", quality=85)["data"]
                )
            )
        except Exception as exc:
            errors.append(f"{type(exc).__name__}: {exc}")
        stop.set()
        worker.join(timeout=3)
        try:
            agent.browser.call("Page.stopScreencast")
        except Exception as exc:
            errors.append(f"{type(exc).__name__}: {exc}")
        return errors

    return finish, errors


def constraints_are_active(progress: dict, task: dict) -> bool:
    checks = progress["checks"]
    required = ["search_page", "one_way", "origin", "destination", "date", "year"]
    constraints = task.get("constraints", {})
    if constraints.get("nonstop"):
        required.append("nonstop_filter_active")
    if constraints.get("max_price_usd") is not None:
        required.append("price_filter_active")
    if constraints.get("airline"):
        required.append("airline_filter_active")
    if constraints.get("carry_on_bags") is not None:
        required.append("carry_on_bag_filter_active")
    if constraints.get("departure_before_hour") is not None:
        required.append("departure_time_filter_active")
    return all(checks.get(key, False) for key in required)


def run_task(
    task: dict,
    config,
    output: Path,
    max_seconds: float,
    max_actions: int,
    *,
    flight_form_stage: bool = False,
    record: bool = False,
    jev_native_protocol: bool = False,
    chooser_override=None,
    clm_native_protocol: bool = False,
) -> dict:
    from jev_ultrafast import agent as agent_module

    is_jev = config.name.startswith("jev")
    if chooser_override is not None:
        base_choose = chooser_override
    elif is_jev or clm_native_protocol:
        base_choose = make_chooser(config, DEFAULT_PROMPTS)
    else:
        base_choose = make_stable_joint_action_chooser(
            config,
            DEFAULT_PROMPTS,
            goal_conditioned_trip_type=True,
            autocomplete_match_status=True,
            autocomplete_match_mode=True,
        )
        if flight_form_stage:
            from experiments.browser_eval.form_stage_composite import (
                make_form_stage_composite_chooser,
            )

            base_choose = make_form_stage_composite_chooser(
                config,
                config.name,
                DEFAULT_PROMPTS,
                base_choose=base_choose,
            )
        base_choose = make_calendar_multitask_composite_chooser(
            config,
            config.name,
            DEFAULT_PROMPTS,
            base_choose=base_choose,
        )
    native_protocol = chooser_override is not None or clm_native_protocol or (
        is_jev and jev_native_protocol
    )
    chooser = (
        base_choose
        if native_protocol
        else make_constraint_chooser(config, DEFAULT_PROMPTS, task, base_choose)
    )
    original_choose = agent_module.choose
    original_field_text = agent_module.field_text
    agent_module.choose = chooser
    agent_module.field_text = city_text_helper(task)
    cleanup_context = cleanup_constraint_browser = None
    finish_recording = None
    recording_errors: list[str] = []
    record_dir = output.parent / f"{output.stem}-frames" if record else None
    agent = None
    error = None
    wall_started = time.perf_counter()
    try:
        cleanup_context = _install_isolated_browser_context()
        cleanup_constraint_browser = install_constraint_browser(task)
        agent = agent_module.Agent(FLIGHTS_URL, task_goal(task))
        if record_dir:
            finish_recording, recording_errors = start_recording(agent, record_dir)
        for state in agent.run():
            last = state["history"][-1] if state["history"] else {}
            print(task["id"], state["elapsed_ms"], state["status"], last.get("action", ""), flush=True)
            progress = verify(agent.state["page"], task, agent.state["history"])
            if constraints_are_active(progress, task):
                page_error = "oops, something went wrong" in str(
                    agent.state["page"].get("text", "")
                ).casefold()
                if progress["passed"] or (not page_error and wait_for_verified_results(agent, task)):
                    break
            if state["elapsed_ms"] >= max_seconds * 1000:
                error = f"TimeBudgetExceeded: {max_seconds * 1000:.0f} ms"
                break
            if len(state["history"]) >= max_actions:
                error = f"ActionBudgetExceeded: {max_actions} actions"
                break
            if last.get("kind") == "wait":
                time.sleep(0.1)
            if str(last.get("action", "")).casefold() == "reload":
                wait_for_results_error_clear(agent)
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
    finally:
        agent_module.choose = original_choose
        agent_module.field_text = original_field_text
    if finish_recording:
        finish_recording()
    snapshot = agent.snapshot() if agent else {
        "page": {"url": "", "actions": [], "text": ""},
        "history": [],
        "decisions": [],
    }
    verification = verify(snapshot["page"], task, snapshot.get("history", []))
    latencies = [
        row["latency_ms"]
        for row in snapshot.get("decisions", [])
        if row.get("latency_ms") is not None
    ]
    server_latencies = [
        row["server_latency_ms"]
        for row in snapshot.get("decisions", [])
        if row.get("server_latency_ms") is not None
    ]
    result = {
        "task": task,
        "goal": task_goal(task),
        "model": config.name,
        "success": verification["passed"],
        "verification": verification,
        "error": error,
        "metrics": {
            "decision_count": len(latencies),
            "action_count": len(snapshot.get("history", [])),
            "mean_decision_latency_ms": statistics.fmean(latencies) if latencies else None,
            "median_decision_latency_ms": statistics.median(latencies) if latencies else None,
            "mean_server_latency_ms": statistics.fmean(server_latencies) if server_latencies else None,
            "agent_elapsed_ms": snapshot.get("elapsed_ms"),
            "end_to_end_ms": round((time.perf_counter() - wall_started) * 1000),
        },
        "trajectory": _constraint_trajectory(snapshot),
        "snapshot": snapshot,
        "harness_hashes": _core_hashes(),
        "controls": {
            "text": "exact task city after the policy chooses the field",
            "calendar": "policy chooses observed calendar actions",
            "constraints": (
                "CLM chooses observed filter, stop option, price threshold, and airline option"
            ),
            "decision_protocol": (
                "provider-native operation/target or complete-candidate questions"
                if native_protocol
                else "compact constraint choice question on routed filter states"
            ),
            "verifier": "route, date, active filter labels, and visible filtered results",
        },
        "recording": {
            "mode": "continuous_cdp_screencast" if record else None,
            "frame_count": len(list(record_dir.glob("*.jpg"))) if record_dir else 0,
            "errors": recording_errors,
        },
    }
    if agent:
        agent.close()
    if cleanup_constraint_browser:
        cleanup_constraint_browser()
    if cleanup_context:
        cleanup_context()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2) + "\n")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--model",
        choices=("clm", "jev", "qwen", "openai-decisions"),
        default="clm",
    )
    parser.add_argument("--split", choices=("dev", "eval"), default="dev")
    parser.add_argument("--allow-eval", action="store_true")
    parser.add_argument("--task-id", action="append")
    parser.add_argument("--tasks-path", type=Path, default=TASKS_PATH)
    parser.add_argument("--clm-url", default=TRAVEL_URL)
    parser.add_argument("--clm-model", default=TRAVEL_MODEL)
    parser.add_argument("--openai-url", default="https://api.openai.com/v1/decisions")
    parser.add_argument("--openai-model", default="gpt-6-luna")
    parser.add_argument("--qwen-url", default="http://127.0.0.1:8000/v1")
    parser.add_argument("--qwen-model", default="qwen3-8b-generate")
    parser.add_argument("--qwen-api-key-env", default="QWEN_API_KEY")
    parser.add_argument("--qwen-reasoning-effort", default="medium")
    parser.add_argument("--qwen-max-tokens", type=int, default=192)
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--max-seconds", type=float, default=45)
    parser.add_argument("--max-actions", type=int, default=35)
    parser.add_argument(
        "--flight-form-stage",
        action="store_true",
        help="Use the checkpoint's learned compact form-stage mode before calendar routing",
    )
    parser.add_argument("--record", action="store_true", help="Capture verified 1x CDP frames")
    parser.add_argument(
        "--jev-native-protocol",
        action="store_true",
        help=(
            "For Jev, retain its normal operation/target request on filter states instead of "
            "the experiment's compact CLM constraint question."
        ),
    )
    parser.add_argument(
        "--clm-native-protocol",
        action="store_true",
        help="Use the released CLM operation/target protocol without specialized adapters",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.split == "eval" and not args.allow_eval:
        parser.error("constraint eval is sealed; pass --allow-eval only after checkpoint selection")
    load_env(args.env_file)
    tasks = [task for task in load_tasks(args.tasks_path) if task["split"] == args.split]
    if args.task_id:
        tasks = [task for task in tasks if task["id"] in set(args.task_id)]
    if not tasks:
        parser.error("no matching constraint tasks")
    qwen_config = None
    if args.model == "qwen":
        from experiments.browser_eval.qwen_teacher import QwenTeacherConfig

        qwen_config = QwenTeacherConfig(
            endpoint=args.qwen_url,
            model=args.qwen_model,
            api_key=os.getenv(args.qwen_api_key_env, ""),
            reasoning_effort=args.qwen_reasoning_effort,
            max_tokens=args.qwen_max_tokens,
        )
        config = ModelConfig(
            name=args.qwen_model,
            endpoint=args.qwen_url.rstrip("/") + "/chat/completions",
        )
    else:
        config = model_config(
            args.model,
            args.clm_url,
            args.clm_model,
            args.openai_url,
            args.openai_model,
        )
    chooser_override = None
    if qwen_config is not None:
        from experiments.browser_eval.qwen_teacher import make_qwen_chooser

        chooser_override = make_qwen_chooser(qwen_config, DEFAULT_PROMPTS)
    elif args.model == "openai-decisions":
        from experiments.browser_eval.openai_decisions import make_openai_decisions_chooser

        chooser_override = make_openai_decisions_chooser(config, DEFAULT_PROMPTS)
    args.output.mkdir(parents=True, exist_ok=True)
    results = [
        run_task(
            task,
            config,
            args.output / f"{task['id']}.json",
            args.max_seconds,
            args.max_actions,
            flight_form_stage=args.flight_form_stage,
            record=args.record,
            jev_native_protocol=args.jev_native_protocol,
            chooser_override=chooser_override,
            clm_native_protocol=args.clm_native_protocol,
        )
        for task in tasks
    ]
    successful = sum(result["success"] for result in results)
    summary = {
        "checkpoint": config.name,
        "split": args.split,
        "trials": len(results),
        "successes": successful,
        "task_success_rate": successful / len(results),
        "mean_decision_latency_ms": mean_decision_latency_ms(results),
        "mean_end_to_end_ms": statistics.fmean(r["metrics"]["end_to_end_ms"] for r in results),
        "results": [
            {
                "task_id": result["task"]["id"],
                "success": result["success"],
                "checks": result["verification"]["checks"],
                "metrics": result["metrics"],
                "error": result["error"],
            }
            for result in results
        ],
    }
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
