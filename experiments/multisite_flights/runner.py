"""Collect and evaluate matched Booking/Expedia flight-search trajectories."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import statistics
import time
import unicodedata
from datetime import date
from pathlib import Path
from urllib.parse import unquote, urlparse

from experiments.browser_eval.joint_action import joint_request
from experiments.browser_eval.protocol import (
    ModelConfig,
    _post_json,
    _validate_choice,
    build_request,
    candidate_actions,
)
from experiments.browser_eval.runner import (
    _core_hashes,
    _install_isolated_browser_context,
    load_env,
    model_config,
)

from .prompts import MULTISITE_PROMPTS
from .state import normalize_travel_body

TASKS_PATH = Path(__file__).with_name("tasks.json")
SITE_URLS = {
    # Booking's public query parameter selects the one-way form. Its custom
    # trip-type control is not exposed as an actionable accessibility node.
    "booking": "https://www.booking.com/flights/index.en-us.html?type=ONEWAY",
    "expedia": "https://www.expedia.com/Flights",
}


def task_start_url(
    task: dict,
    *,
    booking_prefill_route: bool = False,
    booking_prefill_origin: bool = False,
) -> str:
    if task["site"] != "booking" or not (
        booking_prefill_route or booking_prefill_origin
    ):
        return SITE_URLS[task["site"]]
    origin = re.search(r"\(([A-Z]{3})\)", task["origin"])
    destination = re.search(r"\(([A-Z]{3})\)", task["destination"])
    if origin is None or destination is None:
        raise ValueError("Booking route-prefill tasks require IATA codes")
    url = SITE_URLS["booking"] + f"&from={origin.group(1)}.AIRPORT"
    if booking_prefill_route:
        url += f"&to={destination.group(1)}.AIRPORT"
    return url


def load_tasks(path: Path = TASKS_PATH) -> list[dict]:
    tasks = json.loads(path.read_text())["tasks"]
    ids = [task["id"] for task in tasks]
    if len(ids) != len(set(ids)):
        raise ValueError("Task IDs must be unique")
    return tasks


def task_goal(task: dict) -> str:
    day = date.fromisoformat(task["date"])
    site_name = "Booking.com" if task["site"] == "booking" else "Expedia"
    return (
        f"Find one-way flights from {task['origin']} to {task['destination']} "
        f"on {day:%B} {day.day}, {day.year}, for one adult in economy on {site_name}. "
        "Stop when matching flight options are visible. Do not select or book a flight."
    )


def make_site_chooser(config, task: dict):
    """Score the same compact joint-action representation for every provider."""
    site = task["site"]

    def choose(state, goal, history):
        base, targets, controls, _ = build_request(
            state, goal, history, config.name, MULTISITE_PROMPTS,
        )
        body, actions = joint_request(base, config.name)
        record_body = normalize_travel_body(body, site, retain_indices=True)
        body = normalize_travel_body(body, site)
        actions = {
            label: action
            for label, action in actions.items()
            if label in body["questions"]["action"]["criteria"]
        }
        started = time.perf_counter()
        result = _post_json(config, body)
        answer = _validate_choice(result["answers"].get("action", {}), actions)
        label = answer["choice"]
        operation, target = actions[label]
        if target is not None:
            choice = targets[operation][target]["id"]
        else:
            choice = controls[operation]["id"] if operation in controls else operation
        latency_ms = round((time.perf_counter() - started) * 1000)
        server_latency_ms = result.get("_transport", {}).get("server_latency_ms")
        return {
            "choice": choice,
            "operation": operation,
            "target": target,
            "confidence": answer["confidence"],
            "probabilities": {
                (
                    targets[candidate_operation][candidate_target]["id"]
                    if candidate_target is not None
                    else controls[candidate_operation]["id"]
                    if candidate_operation in controls
                    else candidate_operation
                ): probability
                for candidate_label, probability in answer["probabilities"].items()
                for candidate_operation, candidate_target in [actions[candidate_label]]
            },
            "operation_probabilities": {
                candidate_operation: sum(
                    probability
                    for candidate_label, probability in answer["probabilities"].items()
                    if actions[candidate_label][0] == candidate_operation
                )
                for candidate_operation in {value[0] for value in actions.values()}
            },
            "target_probabilities": {
                candidate_target: probability
                for candidate_label, probability in answer["probabilities"].items()
                if actions[candidate_label][0] == operation
                and (candidate_target := actions[candidate_label][1]) is not None
            },
            "target_confidence": answer["confidence"],
            "raw_answers": result["answers"],
            "model": result["model"],
            "usage": result.get("usage", {}),
            "latency_ms": latency_ms,
            "server_latency_ms": server_latency_ms,
            "transport_overhead_ms": (
                max(0, latency_ms - server_latency_ms)
                if server_latency_ms is not None else None
            ),
            "request": record_body,
            "model_request": body,
            "joint_action_label": label,
            "multisite_travel_state": True,
        }

    return choose


def _route_value(task: dict, field: str) -> str:
    value = str(task[field])
    # City names reliably trigger both providers' autocomplete services. The
    # model must still select the exact matching airport option afterward.
    return value.split(" (", 1)[0]


def make_route_text_helper(task: dict):
    """Supply a task value only after the policy chooses an editable field."""
    origin = _route_value(task, "origin")
    destination = _route_value(task, "destination")

    def field_text(context):
        label = str(context["field"].get("label", "")).strip().casefold()
        recent = "\n".join(
            str(item.get("action", ""))
            for item in context.get("recent_actions", [])[-2:]
        ).casefold()
        if any(marker in label for marker in ("going to", "where to", "destination", "arriving at")):
            value = destination
        elif any(marker in label for marker in ("leaving from", "where from", "origin", "departing from")):
            value = origin
        elif "going to" in recent:
            value = destination
        elif "leaving from" in recent:
            value = origin
        else:
            raise ValueError(f"No exact task value for field: {label}")
        return value, {
            "model": "exact-task-route-helper",
            "latency_ms": 0,
            "usage": {},
        }

    return field_text


def _usable_form(page: dict, site: str) -> bool:
    labels = "\n".join(str(action.get("label", "")) for action in page.get("actions", [])).casefold()
    return "leaving from" in labels and (
        "going to" in labels or site == "booking"
    )


def _prepare_page(agent, site: str) -> list[str]:
    """Wait through site setup and dismiss only non-task overlays."""
    from jev_ultrafast.browser import StalePage

    dismissed: list[str] = []
    deadline = time.monotonic() + (25 if site == "booking" else 15)
    page = agent.state["page"]
    while time.monotonic() < deadline:
        title = str(page.get("title", "")).casefold()
        text = str(page.get("text", "")).casefold()
        if "bot or not" in title or "show us your human side" in text:
            raise RuntimeError(f"{site} anti-bot page")
        if _usable_form(page, site):
            break
        time.sleep(0.5)
        try:
            page = agent.browser.observe(screenshot=False)
        except StalePage:
            continue
    else:
        raise RuntimeError(f"{site} search form did not become usable")

    for wanted in ("Close", "Decline", "Dismiss sign-in info."):
        action = next(
            (
                item for item in page.get("actions", [])
                if item.get("kind") == "click"
                and str(item.get("label", "")).strip() == wanted
            ),
            None,
        )
        if action is None:
            continue
        agent.browser.act(action, page)
        dismissed.append(wanted)
        time.sleep(0.4)
        page = agent.browser.observe(screenshot=False)
    agent.state["page"] = page
    return dismissed


def _fold(value: object) -> str:
    return unicodedata.normalize("NFKD", str(value or "")).encode(
        "ascii", "ignore",
    ).decode().casefold()


def _route_tokens(value: str) -> set[str]:
    folded = _fold(value)
    tokens = {folded, folded.split(" (", 1)[0]}
    code = re.search(r"\(([a-z]{3})\)", folded)
    if code:
        tokens.add(code.group(1))
    return {token for token in tokens if token}


def verify_search(page: dict, task: dict) -> dict:
    """Verify a result page independently of the model's DONE decision."""
    site = task["site"]
    parsed = urlparse(str(page.get("url", "")))
    evidence = _fold(unquote(str(page.get("url", "")))) + "\n" + _fold(page.get("text", ""))
    evidence += "\n" + _fold("\n".join(
        str(action.get("label", "")) for action in page.get("actions", [])
    ))
    origin = any(token in evidence for token in _route_tokens(task["origin"]))
    destination = any(token in evidence for token in _route_tokens(task["destination"]))
    day = date.fromisoformat(task["date"])
    date_markers = {
        task["date"],
        _fold(f"{day:%B} {day.day}, {day.year}"),
        _fold(f"{day:%a}, {day:%b} {day.day}"),
        _fold(f"{day:%m}/{day:%d}/{day:%Y}"),
        f"{day.month}/{day.day}/{day.year}",
        f"{day.year}-{day.month}-{day.day}",
    }
    result_markers = (
        "select flight",
        "choose departing flight",
        "view flight",
        "sort by",
        "recommended flights",
        "flight results",
    )
    if site == "booking":
        result_page = bool(
            parsed.hostname and parsed.hostname.endswith("booking.com")
            and "/flights/" in parsed.path
            and parsed.hostname.startswith("flights.")
        )
        one_way = "type=oneway" in evidence or "one-way" in evidence
    else:
        result_page = bool(
            parsed.hostname and parsed.hostname.endswith("expedia.com")
            and ("flight-search" in parsed.path.casefold() or "flights-search" in parsed.path.casefold())
        )
        one_way = "flight-type=on" in evidence or "one-way" in evidence
    checks = {
        "result_page": result_page,
        "one_way": one_way,
        "origin": origin,
        "destination": destination,
        "date": any(marker in evidence for marker in date_markers),
        "visible_results": any(marker in evidence for marker in result_markers),
    }
    return {
        "passed": all(checks.values()),
        "query_submitted": all(
            value for key, value in checks.items() if key != "visible_results"
        ),
        "checks": checks,
        "url": page.get("url", ""),
    }


def _trajectory(snapshot: dict) -> list[dict]:
    rows = []
    for index, decision in enumerate(snapshot.get("decisions", [])):
        request = decision.get("request")
        if not request:
            continue
        target = decision.get("target")
        target_index = target.split(":", 1)[0] if target else None
        target_element = next(
            (
                element for element in request["state"].get("elements", [])
                if str(element.get("index")) == target_index
            ),
            None,
        )
        rows.append({
            "step": index,
            "browser_state": request["state"],
            "available_candidate_actions": candidate_actions(request),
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
            "decision_model": decision.get("model"),
            "model_request": decision.get("model_request"),
        })
    return rows


def run_task(
    task: dict,
    config,
    output: Path,
    max_seconds: float,
    max_actions: int,
    chooser_override=None,
    isolate_browser: bool = True,
    booking_prefill_route: bool = False,
    stop_after_query_submitted: bool = False,
    viewport_width: int | None = None,
    setup_override=None,
    booking_prefill_origin: bool = False,
) -> dict:
    from jev_ultrafast import agent as agent_module

    original_choose = agent_module.choose
    original_field_text = agent_module.field_text
    agent_module.choose = chooser_override or make_site_chooser(config, task)
    agent_module.field_text = make_route_text_helper(task)
    cleanup_context = None
    agent = None
    error = None
    overlays: list[str] = []
    setup_controls: dict = {}
    wall_started = None
    stopped_after_submission = False
    try:
        if isolate_browser:
            cleanup_context = _install_isolated_browser_context()
        agent = agent_module.Agent(
            task_start_url(
                task,
                booking_prefill_route=booking_prefill_route,
                booking_prefill_origin=booking_prefill_origin,
            ),
            task_goal(task),
        )
        if viewport_width is not None:
            from jev_ultrafast.browser import StalePage

            agent.browser.call(
                "Emulation.setDeviceMetricsOverride",
                width=viewport_width,
                height=780,
                deviceScaleFactor=1,
                mobile=False,
            )
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                try:
                    agent.state["page"] = agent.browser.observe(screenshot=False)
                    break
                except StalePage:
                    continue
        overlays = _prepare_page(agent, task["site"])
        if setup_override is not None:
            setup_controls = setup_override(agent, task) or {}
        wall_started = time.perf_counter()
        for state in agent.run():
            last = state["history"][-1] if state["history"] else {}
            print(
                task["id"], state["elapsed_ms"], state["status"],
                last.get("action", ""), flush=True,
            )
            if (
                stop_after_query_submitted
                and verify_search(state["page"], task)["query_submitted"]
            ):
                stopped_after_submission = True
                break
            if state["elapsed_ms"] >= max_seconds * 1000:
                error = f"TimeBudgetExceeded: {max_seconds * 1000:.0f} ms"
                break
            if len(state["history"]) >= max_actions:
                error = f"ActionBudgetExceeded: {max_actions} actions"
                break
            action_label = str(last.get("action", "")).strip().casefold()
            if action_label in {"one-way", "roundtrip", "multi-city"}:
                # Expedia briefly removes its form while changing trip type.
                # Let the browser settle; the next tick will re-observe if the
                # page fingerprint changed. This does not select an action.
                time.sleep(0.8)
            elif last.get("kind") == "wait":
                time.sleep(0.25)
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"
    finally:
        agent_module.choose = original_choose
        agent_module.field_text = original_field_text

    snapshot = (
        agent.snapshot()
        if agent is not None
        else {"status": "error", "page": {"url": "", "actions": [], "text": ""}}
    )
    verification = verify_search(snapshot["page"], task)
    latencies = [
        float(decision["latency_ms"])
        for decision in snapshot.get("decisions", [])
        if decision.get("latency_ms") is not None
    ]
    server_latencies = [
        float(decision["server_latency_ms"])
        for decision in snapshot.get("decisions", [])
        if decision.get("server_latency_ms") is not None
    ]
    result = {
        "trial_id": task["id"],
        "task": task,
        "goal": task_goal(task),
        "model": {"name": config.name, "endpoint": config.endpoint},
        "success": verification["passed"],
        "verification": verification,
        "error": error,
        "termination": (
            "verified_query_submission"
            if stopped_after_submission else snapshot.get("status")
        ),
        "controls": {
            "setup_overlays_dismissed": overlays,
            "text_helper": "exact task route value after model-selected field",
            "calendar": "model controlled; no deterministic date controller",
            "representation": "site-neutral compact joint-action request",
            "browser": (
                "fresh isolated context per trial"
                if isolate_browser else "persistent dedicated experiment profile"
            ),
            "booking_route_prefilled": bool(
                task["site"] == "booking" and booking_prefill_route
            ),
            "booking_origin_prefilled": bool(
                task["site"] == "booking" and booking_prefill_origin
            ),
            "viewport_width": viewport_width or 1120,
            "recovery_setup": setup_controls,
        },
        "metrics": {
            "decision_count": len(latencies),
            "action_count": len(snapshot.get("history", [])),
            "mean_decision_latency_ms": statistics.fmean(latencies) if latencies else None,
            "median_decision_latency_ms": statistics.median(latencies) if latencies else None,
            "mean_server_latency_ms": (
                statistics.fmean(server_latencies) if server_latencies else None
            ),
            "agent_elapsed_ms": snapshot.get("elapsed_ms"),
            "end_to_end_ms": (
                round((time.perf_counter() - wall_started) * 1000)
                if wall_started else None
            ),
        },
        "trajectory": _trajectory(snapshot),
        "snapshot": snapshot,
        "prompt": MULTISITE_PROMPTS,
        "prompt_sha256": hashlib.sha256(
            json.dumps(MULTISITE_PROMPTS, sort_keys=True).encode(),
        ).hexdigest(),
        "harness_hashes": _core_hashes(),
    }
    cleanup_error = None
    if agent is not None:
        try:
            agent.close()
        except Exception as exc:
            cleanup_error = f"{type(exc).__name__}: {exc}"
    if cleanup_context is not None:
        try:
            cleanup_context()
        except Exception as exc:
            cleanup_error = f"{type(exc).__name__}: {exc}"
    result["cleanup_error"] = cleanup_error
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2))
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=("jev", "clm", "qwen"), required=True)
    parser.add_argument("--split", choices=("train", "dev", "eval"), default="dev")
    parser.add_argument("--site", choices=("booking", "expedia"), action="append")
    parser.add_argument("--task-id", action="append")
    parser.add_argument("--allow-eval", action="store_true")
    parser.add_argument("--clm-url", default="http://127.0.0.1:8080")
    parser.add_argument("--clm-model", default="clm-browser-stable-incremental-r73")
    parser.add_argument(
        "--clm-calendar-model",
        help="Route dense calendars to this learned CLM checkpoint",
    )
    parser.add_argument("--qwen-url", default="https://openrouter.ai/api/v1")
    parser.add_argument("--qwen-model", default="qwen/qwen3.8-27b")
    parser.add_argument("--qwen-api-key-env", default="OPENROUTER_API_KEY")
    parser.add_argument("--qwen-reasoning-effort", default="medium")
    parser.add_argument("--qwen-max-tokens", type=int, default=1024)
    parser.add_argument(
        "--env-file", type=Path,
        default=Path(".env"),
    )
    parser.add_argument("--max-seconds", type=float, default=90)
    parser.add_argument("--max-actions", type=int, default=40)
    parser.add_argument(
        "--shared-browser-context", action="store_true",
        help="Use the dedicated persistent Chrome profile instead of an incognito context",
    )
    parser.add_argument(
        "--booking-prefill-route", action="store_true",
        help="Prefill Booking origin/destination through its public URL; date remains model-controlled",
    )
    parser.add_argument(
        "--booking-prefill-origin", action="store_true",
        help="Prefill only Booking origin; destination, date, and Search remain model-controlled",
    )
    parser.add_argument(
        "--stop-after-query-submitted", action="store_true",
        help="Stop after route/date appear in a provider result URL, before external result blocking",
    )
    parser.add_argument(
        "--viewport-width", type=int,
        help="Override the harness viewport width for provider-layout diagnostics",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.split == "eval" and not args.allow_eval:
        parser.error("eval is sealed; pass --allow-eval only after checkpoint selection")
    if args.booking_prefill_route and args.booking_prefill_origin:
        parser.error("choose only one Booking prefill control")
    load_env(args.env_file)
    tasks = [task for task in load_tasks() if task["split"] == args.split]
    if args.site:
        tasks = [task for task in tasks if task["site"] in set(args.site)]
    if args.task_id:
        tasks = [task for task in tasks if task["id"] in set(args.task_id)]
    if not tasks:
        parser.error("no matching tasks")
    qwen_config = None
    if args.model == "qwen":
        from experiments.browser_eval.qwen_teacher import QwenTeacherConfig

        api_key = os.getenv(args.qwen_api_key_env, "")
        if not api_key:
            parser.error(f"Qwen requires {args.qwen_api_key_env}")
        qwen_config = QwenTeacherConfig(
            endpoint=args.qwen_url,
            model=args.qwen_model,
            api_key=api_key,
            reasoning_effort=args.qwen_reasoning_effort,
            max_tokens=args.qwen_max_tokens,
        )
        config = ModelConfig(
            name=args.qwen_model,
            endpoint=args.qwen_url.rstrip("/") + "/chat/completions",
        )
    else:
        config = model_config(args.model, args.clm_url, args.clm_model)
    args.output.mkdir(parents=True, exist_ok=True)
    results = []
    for task in tasks:
        chooser_override = None
        if qwen_config is not None:
            from .qwen import make_qwen_site_chooser

            chooser_override = make_qwen_site_chooser(qwen_config, task)
        elif args.model == "clm" and args.clm_calendar_model:
            from .calendar import make_multisite_calendar_chooser

            chooser_override = make_multisite_calendar_chooser(
                config,
                args.clm_calendar_model,
                MULTISITE_PROMPTS,
                base_choose=make_site_chooser(config, task),
            )
        results.append(run_task(
            task,
            config,
            args.output / f"{task['id']}.json",
            args.max_seconds,
            args.max_actions,
            chooser_override=chooser_override,
            isolate_browser=not args.shared_browser_context,
            booking_prefill_route=args.booking_prefill_route,
            stop_after_query_submitted=args.stop_after_query_submitted,
            viewport_width=args.viewport_width,
            booking_prefill_origin=args.booking_prefill_origin,
        ))
    summary = {
        "model": args.model,
        "checkpoint": config.name,
        "split": args.split,
        "sites": sorted({task["site"] for task in tasks}),
        "trials": len(results),
        "successes": sum(result["success"] for result in results),
        "task_success_rate": sum(result["success"] for result in results) / len(results),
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
