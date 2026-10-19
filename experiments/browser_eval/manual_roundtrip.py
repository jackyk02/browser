"""Run one live round-trip Google Flights task with learned CLM decisions."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import statistics
import time
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .calendar_composite import make_calendar_composite_chooser
from .protocol import DEFAULT_PROMPTS
from .runner import (
    FLIGHTS_URL,
    _core_hashes,
    _field_action,
    _install_isolated_browser_context,
    _location_matches,
    _trajectory,
    load_env,
    model_config,
)
from .stable_flight_state import make_stable_joint_action_chooser


def goal(task: dict) -> str:
    departure = date.fromisoformat(task["departure"])
    returning = date.fromisoformat(task["return"])
    return (
        f"Find round-trip flights from {task['origin']} to {task['destination']}, "
        f"departing on {departure:%B} {departure.day}, {departure.year} and returning on "
        f"{returning:%B} {returning.day}, {returning.year}, for one adult in economy. "
        "Stop when matching outbound flight options are visible. Do not select or book a flight."
    )


def city_text_helper(task: dict):
    """Supply city text only; calendar/date values remain learned browser decisions."""
    def field_text(context):
        label = str(context["field"].get("label", "")).strip()
        if label.startswith("Where from?"):
            value = task["origin"]
        elif label.startswith("Where to?"):
            value = task["destination"]
        elif label.startswith("Where else?"):
            recent = context.get("recent_actions", [])
            value = task["destination"] if any(
                str(row.get("text", "")).casefold() == task["origin"].casefold()
                for row in recent
            ) else task["origin"]
        else:
            raise ValueError(f"No city text value for field: {label}")
        return value, {
            "model": "exact-task-city-helper",
            "latency_ms": 0,
            "usage": {},
        }

    return field_text


def verify(page: dict, task: dict, history: list[dict]) -> dict:
    parsed = urlparse(page.get("url", ""))
    encoded = parse_qs(parsed.query).get("tfs", [""])[0]
    try:
        decoded = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
    except (ValueError, TypeError):
        decoded = b""
    actions = page.get("actions", [])
    values = {action["label"].strip(): action.get("value") for action in actions}
    origin = _field_action(actions, "Where from?")
    destination = _field_action(actions, "Where to?")
    flights = [action["label"] for action in actions if "Select flight" in action["label"]]
    departure = date.fromisoformat(task["departure"])
    returning = date.fromisoformat(task["return"])
    departure_short = f"{departure:%a, %b} {departure.day}"
    return_short = f"{returning:%a, %b} {returning.day}"
    departure_long = f"{departure:%A, %B} {departure.day}"
    checks = {
        "search_page": parsed.hostname == "www.google.com" and parsed.path == "/travel/flights/search",
        "round_trip": values.get("Change ticket type. Round trip") == "Round trip",
        "origin": _location_matches(origin.get("value"), task["origin"], origin.get("label", "")),
        "destination": _location_matches(
            destination.get("value"), task["destination"], destination.get("label", "")
        ),
        "departure": values.get("Departure") == departure_short,
        "return": values.get("Return") == return_short,
        "both_dates_in_url": task["departure"].encode() in decoded and task["return"].encode() in decoded,
        "results": bool(flights) and all(departure_long in flight for flight in flights),
    }
    return {"passed": all(checks.values()), "checks": checks, "visible_flights": flights[:5]}


def run(task: dict, config, calendar_model: str, output: Path, max_seconds: float, max_actions: int):
    from jev_ultrafast import agent as agent_module

    chooser = make_stable_joint_action_chooser(config, DEFAULT_PROMPTS)
    chooser = make_calendar_composite_chooser(
        config,
        calendar_model,
        DEFAULT_PROMPTS,
        preemptive=True,
        base_choose=chooser,
    )
    original_choose = agent_module.choose
    original_field_text = agent_module.field_text
    agent_module.choose = chooser
    agent_module.field_text = city_text_helper(task)
    cleanup_context = None
    agent = None
    error = None
    wall_started = time.perf_counter()
    try:
        cleanup_context = _install_isolated_browser_context()
        agent = agent_module.Agent(FLIGHTS_URL, goal(task))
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
        agent_module.field_text = original_field_text

    snapshot = agent.snapshot() if agent else {
        "status": "error",
        "page": {"url": "", "actions": [], "text": ""},
        "history": [],
        "decisions": [],
    }
    verification = verify(snapshot["page"], task, snapshot.get("history", []))
    latencies = [row.get("latency_ms") for row in snapshot.get("decisions", []) if row.get("latency_ms") is not None]
    result = {
        "task": task,
        "goal": goal(task),
        "model": {"general": config.name, "calendar": calendar_model},
        "success": verification["passed"],
        "verification": verification,
        "error": error,
        "controls": {
            "text": "exact city values only, after model-selected TYPE_TEXT field",
            "dates": "learned CLM choices; no deterministic date controller or date text helper",
            "browser": "fresh isolated context",
        },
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
        "prompt": DEFAULT_PROMPTS,
        "prompt_sha256": hashlib.sha256(json.dumps(DEFAULT_PROMPTS, sort_keys=True).encode()).hexdigest(),
        "harness_hashes": _core_hashes(),
    }
    if agent:
        agent.close()
    if cleanup_context:
        cleanup_context()
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2))
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", required=True)
    parser.add_argument("--destination", required=True)
    parser.add_argument("--departure", required=True)
    parser.add_argument("--return-date", required=True)
    parser.add_argument("--clm-url", default="http://127.0.0.1:8091")
    parser.add_argument("--clm-model", default="clm-browser-stable-incremental-r73")
    parser.add_argument("--calendar-model", default="clm-calendar-structured-v1")
    parser.add_argument("--max-seconds", type=float, default=90)
    parser.add_argument("--max-actions", type=int, default=50)
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if date.fromisoformat(args.return_date) <= date.fromisoformat(args.departure):
        parser.error("return date must be after departure")
    load_env(args.env_file)
    task = {
        "id": "manual-roundtrip",
        "kind": "google_flights_roundtrip",
        "origin": args.origin,
        "destination": args.destination,
        "departure": args.departure,
        "return": args.return_date,
    }
    config = model_config("clm", args.clm_url, args.clm_model)
    result = run(task, config, args.calendar_model, args.output, args.max_seconds, args.max_actions)
    print(json.dumps({
        "success": result["success"],
        "verification": result["verification"],
        "metrics": result["metrics"],
        "error": result["error"],
        "trace": str(args.output.resolve()),
    }, indent=2))


if __name__ == "__main__":
    main()
