"""Collect Jev recovery labels from states induced by a CLM policy on training tasks."""

from __future__ import annotations

import argparse
import json
import os
import re
from datetime import date
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

from .calendar_composite import make_calendar_composite_chooser
from .protocol import DEFAULT_PROMPTS, ModelConfig, make_chooser
from .qwen_teacher import QwenTeacherConfig, make_qwen_chooser, make_qwen_field_text
from .runner import load_env, load_tasks, model_config, run_task


def requested_date_trigger(task: dict, handoff: str) -> str | None:
    if handoff not in {"requested-date", "after-requested-date"}:
        return None
    departure = date.fromisoformat(task["date"])
    return f"{departure:%A, %B} {departure.day}, {departure.year}"


def _is_local_endpoint(url: str) -> bool:
    return urlparse(url).hostname in {"127.0.0.1", "localhost", "::1"}


def make_task_field_text(task: dict, airport_codes: bool = False):
    """Supply known task values after the policy chooses an editable field."""
    def location(raw: str) -> str:
        code = re.search(r"\(([A-Z]{3})\)\s*$", raw)
        if airport_codes and code:
            return code.group(1)
        return raw.split(" (", 1)[0]

    origin = location(task["origin"])
    destination = location(task["destination"])
    departure = date.fromisoformat(task["date"])

    def field_text(context):
        label = context["field"].get("label", "").strip()
        if label.startswith("Where from?"):
            value = origin
        elif label.startswith("Where to?"):
            value = destination
        elif label.startswith("Departure"):
            value = f"{departure:%m/%d/%Y}"
        elif label.startswith("Where else?"):
            value = origin
            for action in reversed(context.get("recent_actions", [])):
                action_label = str(action.get("action", "")).strip()
                if action_label.startswith(("Where to?", "Open Where to?")):
                    value = destination
                    break
                if action_label.startswith(("Where from?", "Open Where from?")):
                    value = origin
                    break
                if destination.casefold() in str(action.get("text", "")).casefold():
                    value = destination
                    break
                if origin.casefold() in str(action.get("text", "")).casefold():
                    value = origin
                    break
        else:
            raise ValueError(f"No exact task value for field: {label}")
        return value, {
            "model": (
                "exact-airport-code-field-helper"
                if airport_codes else "exact-task-field-helper"
            ),
            "latency_ms": 0,
            "usage": {},
        }

    return field_text


def stage_trigger(task: dict, handoff: str) -> Callable[[dict, list[dict]], bool] | None:
    """Build a trigger for recovery states that are not tied to a candidate label."""
    if handoff == "after-search":
        return lambda state, history: (
            "/flights/search" in state.get("url", "")
            or any(item.get("action") == "Search" for item in history[-2:])
        )
    if handoff in {"completed-form", "after-completed-form-action"}:
        def completed_form(state: dict, history: list[dict]) -> bool:
            del history
            fields: dict[str, str] = {}
            has_search = False
            for action in state.get("actions", []):
                label = action.get("label", "").split(" → ", 1)[0].strip()
                if action.get("kind") == "fill":
                    fields[label] = str(
                        action.get("current_value", action.get("value", ""))
                    ).strip()
                has_search |= action.get("kind") == "click" and label == "Search"
            return bool(
                has_search
                and fields.get("Where from?")
                and (fields.get("Where to?") or fields.get("Where to? "))
                and fields.get("Departure")
            )

        return completed_form
    if handoff not in {"after-origin", "after-origin-action"}:
        return None

    requested = task["origin"].split("(", 1)[0].strip().casefold()

    def origin_is_set(state: dict, history: list[dict]) -> bool:
        del history
        fields: dict[str, str] = {}
        for action in state.get("actions", []):
            if action.get("kind") != "fill":
                continue
            label = action.get("label", "").split(" → ", 1)[0].strip()
            fields[label] = str(action.get("current_value", action.get("value", ""))).strip()
        origin = fields.get("Where from?", "").casefold()
        destination = fields.get("Where to?", fields.get("Where to? ", "")).strip()
        return bool(origin and requested in origin and not destination)

    return origin_is_set


def recovery_chooser(
    clm: ModelConfig,
    expert: ModelConfig,
    prompts: dict[str, str],
    switch_after: int,
    trigger_text: str | None = None,
    trigger: Callable[[dict, list[dict]], bool] | None = None,
    expert_steps: int = 2,
    trigger_delay: int = 0,
    calendar_model: str | None = None,
    expert_chooser=None,
):
    """Run a CLM prefix or ask Jev for a short recovery at a requested-date state."""
    clm_choose = (
        make_calendar_composite_chooser(clm, calendar_model, prompts)
        if calendar_model else make_chooser(clm, prompts)
    )
    expert_choose = expert_chooser or make_chooser(expert, prompts)
    calls = 0
    expert_remaining = 0
    trigger_delay_remaining = 0
    triggered = False

    def choose(state, goal, history):
        nonlocal calls, expert_remaining, trigger_delay_remaining, triggered
        if (trigger_text or trigger) and not triggered:
            triggered = bool(
                (trigger_text and any(
                    trigger_text in action.get("label", "")
                    for action in state.get("actions", [])
                ))
                or (trigger and trigger(state, history))
            )
            if triggered:
                trigger_delay_remaining = trigger_delay
                if not trigger_delay_remaining:
                    expert_remaining = expert_steps
        if trigger_text or trigger:
            if trigger_delay_remaining:
                use_expert = False
                trigger_delay_remaining -= 1
                if not trigger_delay_remaining:
                    expert_remaining = expert_steps
            else:
                use_expert = expert_remaining > 0
        else:
            use_expert = calls >= switch_after
        if (trigger_text or trigger) and use_expert:
            expert_remaining -= 1
        chooser = expert_choose if use_expert else clm_choose
        calls += 1
        decision = chooser(state, goal, history)
        if isinstance(decision, dict):
            decision["recovery_router"] = {
                "source": "expert" if use_expert else "clm",
                "expert_remaining": expert_remaining,
                "triggered": triggered,
            }
        return decision

    return choose


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task-id", action="append", required=True)
    parser.add_argument("--clm-url", default="http://127.0.0.1:8080")
    parser.add_argument("--clm-model", required=True)
    parser.add_argument("--clm-calendar-model")
    parser.add_argument("--switch-after", type=int, default=12)
    parser.add_argument(
        "--handoff",
        choices=(
            "prefix",
            "requested-date",
            "after-requested-date",
            "after-origin",
            "after-origin-action",
            "after-search",
            "completed-form",
            "after-completed-form-action",
        ),
        default="prefix",
    )
    parser.add_argument("--expert-steps", type=int, default=2)
    parser.add_argument("--expert", choices=("jev", "qwen"), default="jev")
    parser.add_argument("--qwen-url", default="https://openrouter.ai/api/v1")
    parser.add_argument("--qwen-model", default="qwen/qwen3.8-27b:free")
    parser.add_argument("--qwen-api-key-env", default="OPENROUTER_API_KEY")
    parser.add_argument(
        "--qwen-reasoning-effort",
        choices=("low", "medium", "high", "xhigh"),
        default="medium",
    )
    parser.add_argument(
        "--qwen-text-helper",
        action="store_true",
        help="Use the selected Qwen model for TYPE_TEXT values during Qwen collection.",
    )
    parser.add_argument(
        "--exact-task-text-helper",
        action="store_true",
        help=(
            "Supply the known training-task origin, destination, and date after the policy "
            "chooses a field. This does not choose operations or targets."
        ),
    )
    parser.add_argument(
        "--exact-airport-code-text-helper",
        action="store_true",
        help=(
            "For airport-qualified training tasks, type the IATA code instead of the city "
            "name after the policy chooses an origin or destination field."
        ),
    )
    parser.add_argument("--max-seconds", type=float, default=120)
    parser.add_argument("--max-actions", type=int, default=60)
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--prompt-file", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.switch_after < 0:
        parser.error("--switch-after must be non-negative")
    if args.expert_steps < 1:
        parser.error("--expert-steps must be positive")
    if sum((
        args.qwen_text_helper,
        args.exact_task_text_helper,
        args.exact_airport_code_text_helper,
    )) > 1:
        parser.error("choose only one text helper")

    load_env(args.env_file)
    prompts = json.loads(args.prompt_file.read_text()) if args.prompt_file else DEFAULT_PROMPTS
    selected = set(args.task_id)
    tasks = [task for task in load_tasks() if task["id"] in selected]
    missing = selected - {task["id"] for task in tasks}
    if missing:
        parser.error(f"unknown task IDs: {', '.join(sorted(missing))}")
    if any(task["split"] != "train" for task in tasks):
        parser.error("recovery collection is restricted to training tasks")

    clm = model_config("clm", args.clm_url, args.clm_model)
    expert_chooser = None
    field_text_override = None
    if args.expert == "jev":
        expert = model_config("jev", args.clm_url, args.clm_model)
    else:
        qwen_api_key = os.getenv(args.qwen_api_key_env, "")
        if not qwen_api_key and not _is_local_endpoint(args.qwen_url):
            parser.error(
                f"Qwen expert requires {args.qwen_api_key_env} for a non-local endpoint"
            )
        if args.qwen_text_helper:
            os.environ["TEXT_MODEL_API_KEY"] = qwen_api_key or "local-no-auth"
            os.environ["TEXT_MODEL_BASE_URL"] = args.qwen_url
            os.environ["TEXT_MODEL"] = args.qwen_model
            os.environ["TEXT_MODEL_REASONING"] = "none"
        expert = ModelConfig(
            name=args.qwen_model,
            endpoint=args.qwen_url.rstrip("/") + "/chat/completions",
        )
        expert_chooser = make_qwen_chooser(
            QwenTeacherConfig(
                endpoint=args.qwen_url,
                model=args.qwen_model,
                api_key=qwen_api_key,
                reasoning_effort=args.qwen_reasoning_effort,
            ),
            prompts,
        )
        if args.qwen_text_helper:
            field_text_override = make_qwen_field_text(
                QwenTeacherConfig(
                    endpoint=args.qwen_url,
                    model=args.qwen_model,
                    api_key=qwen_api_key,
                    reasoning_effort=args.qwen_reasoning_effort,
                )
            )
    hybrid = ModelConfig(
        name=f"{clm.name}-then-{expert.name}",
        endpoint=f"{clm.endpoint} -> {expert.endpoint}",
    )
    args.output.mkdir(parents=True, exist_ok=True)
    results = []
    for task in tasks:
        trial_id = f"{task['id']}-recovery"
        task_field_text_override = (
            make_task_field_text(task, airport_codes=args.exact_airport_code_text_helper)
            if args.exact_task_text_helper or args.exact_airport_code_text_helper
            else field_text_override
        )
        result = run_task(
            task,
            hybrid,
            prompts,
            args.output / f"{trial_id}.json",
            trial_id,
            round(args.max_seconds * 1000),
            args.max_actions,
            recovery_chooser(
                clm,
                expert,
                prompts,
                args.switch_after,
                requested_date_trigger(task, args.handoff),
                stage_trigger(task, args.handoff),
                args.expert_steps,
                1 if args.handoff in {
                    "after-requested-date",
                    "after-origin-action",
                    "after-completed-form-action",
                } else 0,
                args.clm_calendar_model,
                expert_chooser,
            ),
            field_text_override=task_field_text_override,
        )
        results.append(result)
    summary = {
        "tasks": len(results),
        "successes": sum(result["success"] for result in results),
        "switch_after": args.switch_after,
        "handoff": args.handoff,
        "expert_steps": args.expert_steps,
        "clm_model": clm.name,
        "expert_model": expert.name,
    }
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
