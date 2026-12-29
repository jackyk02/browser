"""Run fair Jev/CLM browser trials without modifying the frozen harness package."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import statistics
import time
import unicodedata
from datetime import date
from functools import partial
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .protocol import DEFAULT_PROMPTS, ModelConfig, candidate_actions, make_chooser

ROOT = Path(__file__).resolve().parents[2]
TASKS_PATH = Path(__file__).with_name("tasks.json")
TRAVEL_MODEL = "clm-travel-shared-v4"
TRAVEL_URL = "http://127.0.0.1:8131"
TRAVEL_ALIASES = (TRAVEL_MODEL, "clm-travel")
# Pin language, market, and currency so browser states do not change with the
# machine's IP geolocation (for example, a remote GPU host resolving to CZ).
FLIGHTS_URL = "https://www.google.com/travel/flights?hl=en&gl=us&curr=USD"


def load_env(path: Path):
    if path.exists():
        for raw in path.read_text().splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))
    if os.getenv("Jev_API_key"):
        os.environ.setdefault("TYPESAFE_API_KEY", os.environ["Jev_API_key"])
    if os.getenv("OPENROUTER_API_KEY"):
        os.environ.setdefault("TEXT_MODEL_API_KEY", os.environ["OPENROUTER_API_KEY"])
        os.environ.setdefault("TEXT_MODEL_BASE_URL", "https://openrouter.ai/api/v1")
        os.environ.setdefault("TEXT_MODEL", "inception/mercury-2.5")
        os.environ.setdefault("TEXT_MODEL_REASONING", "none")
    browser_file = ROOT / "artifacts/browser/browser.json"
    if browser_file.exists():
        # This experiment owns the dedicated browser recorded in this file.
        # A stale inherited BU_CDP_WS must not silently route trials to an old
        # Chrome process after start_browser has created a new debugging port.
        os.environ["BU_CDP_WS"] = json.loads(browser_file.read_text())["ws"]
    os.environ.setdefault("BH_HOME", str(ROOT / "artifacts/browser/harness"))
    os.environ.setdefault("BH_RUNTIME_DIR", "/private/tmp/jev-gepa-browser-runtime")
    os.environ.setdefault("BH_UPDATE_CHECK", "0")


def load_tasks(path: Path = TASKS_PATH) -> list[dict]:
    data = json.loads(path.read_text())
    tasks = data["tasks"]
    ids = [task["id"] for task in tasks]
    if len(ids) != len(set(ids)):
        raise ValueError("Task IDs must be unique")
    return tasks


def task_goal(task: dict) -> str:
    day = date.fromisoformat(task["date"])
    return (
        f"Find one-way flights from {task['origin']} to {task['destination']} "
        f"on {day:%B} {day.day}, {day.year}, for one adult in economy. "
        "Stop when matching flight options are visible. Do not select or book a flight."
    )


def _normalized(value):
    return unicodedata.normalize("NFKD", value or "").encode("ascii", "ignore").decode().casefold().strip()


def _location_matches(actual, expected, label="", expected_code=None):
    actual_value = _normalized(actual)
    expected_values = {_normalized(expected), _normalized(expected.split(" (", 1)[0])}
    name_matches = any(
        actual_value == value or actual_value.startswith(value + " ") or value.startswith(actual_value + " ")
        for value in expected_values if value
    )
    code_match = re.search(r"\(([A-Z]{3})\)\s*$", expected)
    code = expected_code or (code_match.group(1) if code_match else None)
    if not code:
        return name_matches
    return name_matches and code.casefold() in _normalized(label).split()


def _field_action(actions: list[dict], prefix: str) -> dict:
    """Return the current Google Flights field even when its label includes a value."""
    return next(
        (action for action in actions
         if action.get("kind") == "fill" and action.get("label", "").strip().startswith(prefix)),
        {},
    )


def verify_flights(page: dict, task: dict, history: list[dict] | None = None) -> dict:
    parsed = urlparse(page["url"])
    encoded = parse_qs(parsed.query).get("tfs", [""])[0]
    try:
        date_in_url = task["date"].encode() in base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
    except (ValueError, TypeError):
        date_in_url = False
    actions = page["actions"]
    values = {action["label"].strip(): action.get("value") for action in actions}
    origin = _field_action(actions, "Where from?")
    destination = _field_action(actions, "Where to?")
    executed_labels = [_normalized(item.get("action")) for item in (history or [])]
    origin_choice = _normalized(task.get("origin_choice"))
    destination_choice = _normalized(task.get("destination_choice"))
    flights = [action["label"] for action in actions if "Select flight" in action["label"]]
    day = date.fromisoformat(task["date"])
    short_date = f"{day:%a, %b} {day.day}"
    long_date = f"{day:%A, %B} {day.day}"
    checks = {
        "search_page": parsed.hostname == "www.google.com" and parsed.path == "/travel/flights/search",
        "one_way": values.get("Change ticket type. One way") == "One way",
        "origin": (
            origin_choice in executed_labels if origin_choice else _location_matches(
                origin.get("value"), task["origin"], origin.get("label", ""), task.get("origin_code")
            )
        ),
        "destination": (
            destination_choice in executed_labels if destination_choice else _location_matches(
                destination.get("value"),
                task["destination"],
                destination.get("label", ""),
                task.get("destination_code"),
            )
        ),
        "date": values.get("Departure") == short_date,
        "year": date_in_url or f"departing {task['date']}" in page["text"],
        "results": bool(flights) and all(long_date in flight for flight in flights),
    }
    return {"passed": all(checks.values()), "checks": checks, "visible_flights": flights}


def _trajectory(snapshot: dict) -> list[dict]:
    rows = []
    for index, decision in enumerate(snapshot.get("decisions", [])):
        request = decision.get("request")
        if not request:
            continue
        target = decision.get("target")
        target_index = target.split(":", 1)[0] if target else None
        target_element = next(
            (element for element in request["state"].get("elements", [])
             if element.get("index") == target_index),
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
            "transport_overhead_ms": decision.get("transport_overhead_ms"),
            "usage": decision.get("usage", {}),
            "decision_model": decision.get("model"),
            "provider_request_id": decision.get("provider_request_id"),
            "model_request": decision.get("model_request"),
        })
    return rows


def _core_hashes() -> dict[str, str]:
    folder = ROOT / "jev_ultrafast"
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in folder.iterdir() if path.suffix in {".py", ".js"}
    }


def _install_isolated_browser_context():
    """Route this trial's new page into a fresh, disposable Chrome context.

    Google Flights persists route and date state across tabs in the default
    browser profile.  The frozen harness creates its own target, so the
    experiment layer temporarily adds a browserContextId to that one CDP
    command and restores the harness module immediately after the trial.
    """
    from jev_ultrafast import browser as browser_module

    # Context creation happens before Agent constructs Browser, so ensure the
    # shared CDP daemon is alive here instead of relying on Browser.__init__.
    browser_module.ensure_daemon()
    original_cdp = browser_module.cdp
    response = original_cdp("Target.createBrowserContext")
    context_id = response["browserContextId"]
    cleaned = False

    def isolated_cdp(method: str, **params):
        if method == "Target.createTarget":
            params = dict(params)
            params.setdefault("browserContextId", context_id)
        result = original_cdp(method, **params)
        if method == "Target.attachToTarget":
            # Data-center IPs may receive Google's consent interstitial before
            # Flights. Seed consent on the new page session before navigation,
            # keeping that setup outside the timed/model policy.
            for name, value in (
                ("CONSENT", "YES+cb.20210720-07-p0.en+FX+410"),
                (
                    "SOCS",
                    "CAESNQgjEitib3FfaWRlbnRpdHlmcm9udGVuZHVpc2VydmVyXzIwMjYxMDA3LjA4X3AwGgJlbiACGgYIgICm1gY",
                ),
            ):
                original_cdp(
                    "Network.setCookie",
                    session_id=result["sessionId"],
                    name=name,
                    value=value,
                    domain=".google.com",
                    path="/",
                    secure=True,
                    sameSite="Lax",
                )
        return result

    def cleanup():
        nonlocal cleaned
        if cleaned:
            return
        cleaned = True
        browser_module.cdp = original_cdp
        original_cdp("Target.disposeBrowserContext", browserContextId=context_id)

    browser_module.cdp = isolated_cdp
    return cleanup


def _wait_backoff_delay_ms(history: list[dict], base_ms: int) -> int:
    """Return bounded exponential backoff for a consecutive WAIT streak."""
    if base_ms <= 0 or not history or history[-1].get("kind") != "wait":
        return 0
    streak = 0
    for item in reversed(history):
        if item.get("kind") != "wait":
            break
        streak += 1
    return min(base_ms * 2 ** (streak - 1), 2000)


def run_task(
    task: dict,
    config: ModelConfig,
    prompts: dict[str, str],
    output: Path | None = None,
    trial_id: str | None = None,
    max_elapsed_ms: int | None = None,
    max_actions: int | None = None,
    chooser_override=None,
    keep_open: bool = False,
    field_text_override=None,
    isolate_browser: bool = True,
    wait_backoff_ms: int = 0,
) -> dict:
    from jev_ultrafast import agent as agent_module

    if task["kind"] != "google_flights":
        raise ValueError(f"Unsupported task kind: {task['kind']}")
    chooser = chooser_override or make_chooser(config, prompts)
    original_choose = agent_module.choose
    original_field_text = agent_module.field_text
    agent_module.choose = chooser
    if field_text_override is not None:
        agent_module.field_text = field_text_override
    agent = None
    browser_context_cleanup = None
    error = None
    interrupted = False
    wall_started = time.perf_counter()
    try:
        if isolate_browser and not keep_open:
            browser_context_cleanup = _install_isolated_browser_context()
        agent = agent_module.Agent(FLIGHTS_URL, task_goal(task))
        for state in agent.run():
            last = state["history"][-1] if state["history"] else {}
            print(task["id"], state["elapsed_ms"], state["status"], last.get("action", ""), flush=True)
            if max_elapsed_ms is not None and state["elapsed_ms"] >= max_elapsed_ms:
                error = f"TimeBudgetExceeded: {max_elapsed_ms} ms"
                break
            if max_actions is not None and len(state["history"]) >= max_actions:
                error = f"ActionBudgetExceeded: {max_actions} actions"
                break
            delay_ms = _wait_backoff_delay_ms(state["history"], wait_backoff_ms)
            if delay_ms:
                time.sleep(delay_ms / 1000)
    except Exception as exc:  # individual failures are evaluation results
        error = f"{type(exc).__name__}: {exc}"
    except KeyboardInterrupt:
        interrupted = True
        error = "KeyboardInterrupt: trial interrupted"
    finally:
        agent_module.choose = original_choose
        agent_module.field_text = original_field_text
    if agent is None:
        snapshot = {"goal": task_goal(task), "status": "error", "page": {"url": "", "actions": [], "text": ""}}
    else:
        snapshot = agent.snapshot()
    verification = verify_flights(snapshot["page"], task, snapshot.get("history")) if agent else {
        "passed": False,
        "checks": {},
        "visible_flights": [],
    }
    latencies = [decision.get("latency_ms", 0) for decision in snapshot.get("decisions", [])]
    progress = sum(verification["checks"].values()) / max(1, len(verification["checks"]))
    result = {
        "trial_id": trial_id or task["id"],
        "task": task,
        "goal": task_goal(task),
        "model": {"name": config.name, "endpoint": config.endpoint},
        "prompt": prompts,
        "prompt_sha256": hashlib.sha256(json.dumps(prompts, sort_keys=True).encode()).hexdigest(),
        "browser_isolation": (
            "fresh_incognito_context_per_trial"
            if isolate_browser and not keep_open
            else "shared_context"
        ),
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
    cleanup_error = None
    if agent and not keep_open:
        try:
            agent.close()
        except Exception as exc:  # a page may close itself after the final snapshot
            cleanup_error = f"{type(exc).__name__}: {exc}"
    if browser_context_cleanup is not None:
        try:
            browser_context_cleanup()
        except Exception as exc:
            context_error = f"{type(exc).__name__}: {exc}"
            cleanup_error = f"{cleanup_error}; {context_error}" if cleanup_error else context_error
    result["cleanup_error"] = cleanup_error
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(result, indent=2))
    if interrupted:
        raise KeyboardInterrupt
    return result


def model_config(
    name: str,
    clm_url: str,
    clm_model: str,
    openai_url: str = "https://api.openai.com/v1/decisions",
    openai_model: str = "gpt-6-luna",
) -> ModelConfig:
    if name == "jev":
        return ModelConfig(
            name=os.getenv("TYPESAFE_MODEL", "jev-latest"),
            endpoint="https://api.typesafe.ai/v1/systemone",
            api_key=os.environ["TYPESAFE_API_KEY"],
        )
    if name == "openai-decisions":
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise RuntimeError(
                "OPENAI_API_KEY is required for --model openai-decisions. "
                "Add it to the selected --env-file or export it in this shell."
            )
        return ModelConfig(
            name=openai_model,
            endpoint=openai_url,
            api_key=api_key,
        )
    return ModelConfig(name=clm_model, endpoint=clm_url.rstrip("/") + "/v1/systemone")


def mean_decision_latency_ms(results: list[dict]) -> float | None:
    """Give every measured browser decision the same weight across tasks."""
    timed = [r["metrics"] for r in results if r["metrics"]["mean_decision_latency_ms"] is not None]
    count = sum(row["decision_count"] for row in timed)
    if not count:
        return None
    return sum(row["mean_decision_latency_ms"] * row["decision_count"] for row in timed) / count


def configure_flight_policy(parser, args):
    """Match the shared travel run's menus while preserving explicit baseline configurations."""
    separate_calendar = (
        args.clm_calendar_model
        or args.clm_calendar_stage_model
        or args.clm_calendar_multitask_model
        or getattr(args, "clm_calendar_action_model", None)
    )
    if args.unified_flight_model:
        if args.model != "clm":
            parser.error("--unified-flight-model requires --model clm")
        if separate_calendar:
            parser.error("--unified-flight-model cannot be combined with a separate calendar model")
        args.clm_model = args.unified_flight_model
    elif args.clm_model is None:
        legacy = separate_calendar or args.clm_joint_action or args.exact_calendar
        args.clm_model = "clm-latest" if legacy else TRAVEL_MODEL

    travel = args.model == "clm" and args.clm_model in TRAVEL_ALIASES
    if travel:
        args.goal_conditioned_trip_type = True
        args.autocomplete_match_status = True
        args.autocomplete_match_mode = True
        args.results_evidence_gate = True
    if args.unified_flight_model or (travel and not separate_calendar):
        args.stable_flight_state = True
        args.clm_calendar_multitask_model = args.clm_model
    if args.clm_url is None:
        args.clm_url = TRAVEL_URL if travel else "http://127.0.0.1:8080"
    if args.wait_backoff_ms is None:
        args.wait_backoff_ms = 200 if travel else 0


def flight_text_helper(parser, args):
    if args.exact_task_text_helper and args.exact_airport_code_text_helper:
        parser.error("choose only one exact text helper")
    if args.exact_task_text_helper or args.exact_airport_code_text_helper:
        from .collect_recovery import make_task_field_text

        return partial(make_task_field_text, airport_codes=args.exact_airport_code_text_helper)
    if args.model == "clm" and args.clm_model in TRAVEL_ALIASES:
        from .manual_roundtrip import city_text_helper

        return city_text_helper
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--model",
        choices=("jev", "clm", "qwen", "openai-decisions"),
        required=True,
    )
    parser.add_argument("--split", choices=("train", "dev", "eval", "final_eval"), default="dev")
    parser.add_argument("--task-id", action="append")
    parser.add_argument("--tasks-path", type=Path, default=TASKS_PATH)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--max-seconds", type=float)
    parser.add_argument("--max-actions", type=int)
    parser.add_argument("--allow-eval", action="store_true")
    parser.add_argument("--allow-final-eval", action="store_true")
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--prompt-file", type=Path)
    parser.add_argument("--clm-url", help=f"CLM service (V4 default: {TRAVEL_URL})")
    parser.add_argument("--clm-model", help=f"CLM checkpoint (default: {TRAVEL_MODEL})")
    parser.add_argument("--wait-backoff-ms", type=int, help="Base delay after WAIT (V4 default: 200 ms)")
    parser.add_argument(
        "--unified-flight-model",
        help=(
            "Use one shared CLM checkpoint for both the stable general policy "
            "and multitask calendar policy"
        ),
    )
    parser.add_argument(
        "--clm-joint-action",
        action="store_true",
        help="Score complete operation-target actions in one CLM question",
    )
    parser.add_argument(
        "--stable-flight-state",
        action="store_true",
        help="Use the normalized Flights state representation with a joint CLM policy",
    )
    parser.add_argument(
        "--results-evidence-gate",
        action="store_true",
        help="Keep DONE invalid on a submitted Flights page until result cards are visible",
    )
    parser.add_argument(
        "--goal-conditioned-trip-type",
        action="store_true",
        help="Bind the goal to candidates on ticket-type states for a matched policy",
    )
    parser.add_argument(
        "--trip-type-context-all-form",
        action="store_true",
        help="Apply matched trip-type context throughout the pre-search form",
    )
    parser.add_argument(
        "--autocomplete-match-status",
        action="store_true",
        help="Add query-relative status to visible autocomplete option candidates",
    )
    parser.add_argument(
        "--autocomplete-match-mode",
        action="store_true",
        help="Use a checkpoint's autocomplete adapter on visible location options",
    )
    parser.add_argument("--openai-url", default="https://api.openai.com/v1/decisions")
    parser.add_argument("--openai-model", default="gpt-6-luna")
    parser.add_argument("--qwen-url", default="http://127.0.0.1:8000/v1")
    parser.add_argument("--qwen-model", default="qwen3-8b-generate")
    parser.add_argument("--qwen-api-key-env", default="QWEN_API_KEY")
    parser.add_argument("--qwen-reasoning-effort", default="medium")
    parser.add_argument("--qwen-max-tokens", type=int, default=192)
    parser.add_argument(
        "--clm-calendar-model",
        help="Optional compact date specialist; the general CLM still handles all other decisions",
    )
    parser.add_argument(
        "--clm-calendar-stage-model",
        help="Optional compact learned Next/Previous/Date/Confirm/Wait calendar-stage head",
    )
    parser.add_argument(
        "--clm-calendar-multitask-model",
        help="Optional one-checkpoint calendar policy for stage and exact-date questions",
    )
    parser.add_argument(
        "--abstract-calendar-stage-state",
        action="store_true",
        help=(
            "Use the learned calendar checkpoint's compact before/visible/after "
            "request format; requires a checkpoint trained on that format"
        ),
    )
    parser.add_argument(
        "--clm-form-stage-model",
        help="Optional compact learned origin/destination/departure/search stage head",
    )
    parser.add_argument(
        "--clm-airport-model",
        help="Optional airport autocomplete specialist used only to collect teacher trajectories",
    )
    parser.add_argument(
        "--canonical-airport-cache",
        action="store_true",
        help="Use stable airport-code candidate text for teacher collection",
    )
    parser.add_argument(
        "--preemptive-airport",
        action="store_true",
        help="Use the airport teacher whenever the requested IATA option is visible",
    )
    parser.add_argument(
        "--clm-terminal-model",
        help="Optional learned WAIT/DONE specialist used only to collect teacher trajectories",
    )
    parser.add_argument(
        "--preemptive-terminal",
        action="store_true",
        help="Use the terminal teacher before the general policy on result pages",
    )
    parser.add_argument(
        "--exact-task-text-helper",
        action="store_true",
        help="Type each task's known origin, destination, and date after the policy chooses a field",
    )
    parser.add_argument(
        "--exact-airport-code-text-helper",
        action="store_true",
        help="Type requested IATA codes for airport-qualified origin and destination fields",
    )
    parser.add_argument(
        "--exact-calendar",
        action="store_true",
        help="Use the same deterministic exact-date controller across decision providers",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    configure_flight_policy(parser, args)
    if args.split == "eval" and not args.allow_eval:
        parser.error("eval is frozen; pass --allow-eval only after prompt/model selection")
    if args.split == "final_eval" and not args.allow_final_eval:
        parser.error("final_eval is sealed; pass --allow-final-eval only after the fine-tuning recipe is locked")
    load_env(args.env_file)
    prompts = json.loads(args.prompt_file.read_text()) if args.prompt_file else DEFAULT_PROMPTS
    tasks = [task for task in load_tasks(args.tasks_path) if task["split"] == args.split]
    if args.task_id:
        tasks = [task for task in tasks if task["id"] in set(args.task_id)]
    if not tasks:
        parser.error("no matching tasks")
    qwen_config = None
    if args.model == "qwen":
        from .qwen_teacher import QwenTeacherConfig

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
        from .qwen_teacher import make_qwen_chooser

        chooser_override = make_qwen_chooser(qwen_config, prompts)
    elif args.model == "openai-decisions":
        from .openai_decisions import make_openai_decisions_chooser

        chooser_override = make_openai_decisions_chooser(config, prompts)
    if args.clm_joint_action:
        if args.model != "clm":
            parser.error("--clm-joint-action requires --model clm")
        from .joint_action import make_joint_action_chooser

        chooser_override = make_joint_action_chooser(config, prompts)
    if args.stable_flight_state:
        if args.model != "clm":
            parser.error("--stable-flight-state requires --model clm")
        if args.clm_joint_action:
            parser.error("choose only one of --clm-joint-action or --stable-flight-state")
        from .stable_flight_state import make_stable_joint_action_chooser

        chooser_override = make_stable_joint_action_chooser(
            config,
            prompts,
            goal_conditioned_trip_type=args.goal_conditioned_trip_type,
            trip_type_context_all_form=args.trip_type_context_all_form,
            autocomplete_match_status=args.autocomplete_match_status,
            autocomplete_match_mode=args.autocomplete_match_mode,
            results_evidence_gate=args.results_evidence_gate,
        )
    if args.clm_form_stage_model:
        if args.model != "clm":
            parser.error("--clm-form-stage-model requires CLM")
        from .form_stage_composite import make_form_stage_composite_chooser

        chooser_override = make_form_stage_composite_chooser(
            config,
            args.clm_form_stage_model,
            prompts,
            base_choose=chooser_override,
        )
    if args.clm_calendar_multitask_model:
        if args.model != "clm":
            parser.error("--clm-calendar-multitask-model requires CLM")
        if args.clm_calendar_stage_model or args.clm_calendar_model:
            parser.error("Use only one calendar policy configuration")
        from .calendar_multitask_composite import make_calendar_multitask_composite_chooser
        from .protocol import make_chooser

        chooser_override = make_calendar_multitask_composite_chooser(
            config,
            args.clm_calendar_multitask_model,
            prompts,
            base_choose=chooser_override or make_chooser(config, prompts),
            abstract_calendar_stage_state=args.abstract_calendar_stage_state,
        )
    elif args.clm_calendar_stage_model:
        if args.model != "clm" or not args.clm_calendar_model:
            parser.error("--clm-calendar-stage-model requires CLM and --clm-calendar-model")
        from .calendar_stage_composite import make_calendar_stage_composite_chooser

        chooser_override = make_calendar_stage_composite_chooser(
            config,
            args.clm_calendar_stage_model,
            args.clm_calendar_model,
            prompts,
            base_choose=chooser_override,
        )
    elif args.clm_calendar_model:
        if args.model != "clm":
            parser.error("--clm-calendar-model requires --model clm")
        from .calendar_composite import make_calendar_composite_chooser

        chooser_override = make_calendar_composite_chooser(
            config,
            args.clm_calendar_model,
            prompts,
            base_choose=chooser_override,
        )
    if args.clm_airport_model:
        if args.model != "clm":
            parser.error("--clm-airport-model requires --model clm")
        from .airport_composite import make_airport_composite_chooser

        chooser_override = make_airport_composite_chooser(
            config,
            args.clm_airport_model,
            prompts,
            chooser_override,
            canonical=args.canonical_airport_cache,
            preemptive=args.preemptive_airport,
        )
    elif args.canonical_airport_cache or args.preemptive_airport:
        parser.error("--canonical-airport-cache and --preemptive-airport require --clm-airport-model")
    if args.clm_terminal_model:
        if args.model != "clm":
            parser.error("--clm-terminal-model requires --model clm")
        from .terminal_composite import make_terminal_composite_chooser

        chooser_override = make_terminal_composite_chooser(
            config,
            args.clm_terminal_model,
            prompts,
            chooser_override,
            preemptive=args.preemptive_terminal,
        )
    elif args.preemptive_terminal:
        parser.error("--preemptive-terminal requires --clm-terminal-model")
    if args.exact_calendar:
        from .calendar_composite import make_exact_calendar_controller_chooser

        chooser_override = make_exact_calendar_controller_chooser(
            chooser_override or make_chooser(config, prompts),
            config,
            prompts,
        )
    field_text_override = flight_text_helper(parser, args)
    args.output.mkdir(parents=True, exist_ok=True)
    results = []
    for task in tasks:
        for repeat in range(args.repeat):
            path = args.output / f"{task['id']}-r{repeat + 1}.json"
            results.append(run_task(
                task,
                config,
                prompts,
                path,
                path.stem,
                round(args.max_seconds * 1000) if args.max_seconds is not None else None,
                args.max_actions,
                chooser_override,
                field_text_override=(
                    field_text_override(task) if field_text_override is not None else None
                ),
                wait_backoff_ms=args.wait_backoff_ms,
            ))
    summary = {
        "model": args.model,
        "checkpoint": config.name,
        "split": args.split,
        "trials": len(results),
        "successes": sum(result["success"] for result in results),
        "task_success_rate": sum(result["success"] for result in results) / len(results),
        "mean_decision_latency_ms": mean_decision_latency_ms(results),
        "mean_end_to_end_ms": statistics.fmean(result["metrics"]["end_to_end_ms"] for result in results),
    }
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
