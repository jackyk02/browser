"""Run an arbitrary Google Flights task through the evaluation protocol."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from .protocol import DEFAULT_PROMPTS
from .runner import load_env, load_tasks, model_config, run_task


def _task_id(origin: str, destination: str, departure: str) -> str:
    value = f"manual-{origin}-{destination}-{departure}".casefold()
    return re.sub(r"[^a-z0-9]+", "-", value).strip("-")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--model", choices=("jev", "clm", "openai-decisions"), default="clm"
    )
    parser.add_argument("--origin", required=True)
    parser.add_argument("--destination", required=True)
    parser.add_argument("--date", required=True, help="Departure date as YYYY-MM-DD")
    parser.add_argument("--clm-url", default="http://127.0.0.1:8080")
    parser.add_argument("--clm-model", default="clm-latest")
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
    parser.add_argument(
        "--tagged-unified-policy",
        action="store_true",
        help=(
            "Use explicit action/calendar question tags for one shared CLM checkpoint; "
            "requires --stable-flight-state and the same general/calendar model string"
        ),
    )
    parser.add_argument("--openai-url", default="https://api.openai.com/v1/decisions")
    parser.add_argument("--openai-model", default="gpt-6-luna")
    parser.add_argument(
        "--clm-calendar-model",
        help="Optional compact date specialist; the general CLM still handles all other decisions",
    )
    parser.add_argument(
        "--clm-calendar-stage-model",
        help="Optional compact learned Next/Previous/Date/Confirm/Wait calendar-stage head",
    )
    parser.add_argument(
        "--clm-calendar-action-model",
        help="Optional single learned calendar head for navigation, dates, confirmation, and wait",
    )
    parser.add_argument(
        "--clm-calendar-multitask-model",
        help="Optional one-checkpoint calendar policy with stage and exact-date questions",
    )
    parser.add_argument(
        "--clm-form-stage-model",
        help="Optional compact learned origin/destination/departure/search stage head",
    )
    parser.add_argument(
        "--preemptive-calendar",
        action="store_true",
        help=(
            "Route a provable exact-controller step, or a visible requested date for a learned "
            "calendar specialist, before the general CLM call"
        ),
    )
    parser.add_argument(
        "--clm-airport-model",
        help="Optional airport autocomplete specialist; the general CLM handles all other decisions",
    )
    parser.add_argument(
        "--canonical-airport-cache",
        action="store_true",
        help="Use stable airport-code candidate text so action embeddings can be precomputed",
    )
    parser.add_argument(
        "--preemptive-airport",
        action="store_true",
        help="Use the airport specialist before the general CLM when the requested IATA option is visible",
    )
    parser.add_argument(
        "--clm-field-model",
        help="Optional origin/destination text-target specialist",
    )
    parser.add_argument(
        "--clm-field-goal-conditioned",
        action="store_true",
        help="Use goal-conditioned candidate texts for the field specialist",
    )
    parser.add_argument(
        "--clm-progress-model",
        help="Optional Departure-versus-Search click-target specialist",
    )
    parser.add_argument(
        "--clm-terminal-model",
        help="Optional WAIT-versus-DONE recovery specialist for Flights result pages",
    )
    parser.add_argument(
        "--preemptive-terminal",
        action="store_true",
        help="Let the learned terminal head choose WAIT or DONE before the general CLM",
    )
    parser.add_argument(
        "--exact-task-text-helper",
        action="store_true",
        help="Type the requested origin, destination, and date after the policy chooses a field",
    )
    parser.add_argument(
        "--exact-calendar",
        action="store_true",
        help="Use the deterministic exact-date controller across decision providers",
    )
    parser.add_argument(
        "--exact-airport-code-text-helper",
        action="store_true",
        help="Type requested IATA codes for airport-qualified origin and destination fields",
    )
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--max-seconds", type=float, default=90)
    parser.add_argument("--max-actions", type=int, default=50)
    parser.add_argument(
        "--wait-backoff-ms",
        type=int,
        default=0,
        help=(
            "Optional base delay after WAIT actions; consecutive waits use exponential backoff "
            "capped at two seconds"
        ),
    )
    parser.add_argument("--keep-open", action="store_true", help="Leave the owned browser tab open after the run")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    if args.unified_flight_model:
        if args.model != "clm":
            parser.error("--unified-flight-model requires --model clm")
        if (
            args.clm_calendar_model
            or args.clm_calendar_stage_model
            or args.clm_calendar_action_model
            or args.clm_calendar_multitask_model
        ):
            parser.error(
                "--unified-flight-model cannot be combined with a separate calendar model"
            )
        args.clm_model = args.unified_flight_model
        args.stable_flight_state = True
        args.clm_calendar_multitask_model = args.unified_flight_model

    task = {
        "id": _task_id(args.origin, args.destination, args.date),
        "kind": "google_flights",
        "split": "manual",
        "origin": args.origin,
        "destination": args.destination,
        "date": args.date,
    }
    sealed = {
        (item["origin"].casefold(), item["destination"].casefold(), item["date"]): item
        for item in load_tasks()
        if item["split"] in {"eval", "final_eval"}
    }
    key = (args.origin.casefold(), args.destination.casefold(), args.date)
    if key in sealed:
        match = sealed[key]
        parser.error(f"{match['id']} belongs to the sealed {match['split']} split")

    load_env(args.env_file)
    config = model_config(
        args.model,
        args.clm_url,
        args.clm_model,
        args.openai_url,
        args.openai_model,
    )
    chooser_override = None
    if args.model == "openai-decisions":
        from .openai_decisions import make_openai_decisions_chooser

        chooser_override = make_openai_decisions_chooser(config, DEFAULT_PROMPTS)
    if args.stable_flight_state:
        if args.model != "clm":
            parser.error("--stable-flight-state requires --model clm")
        from .stable_flight_state import make_stable_joint_action_chooser

        chooser_override = make_stable_joint_action_chooser(
            config,
            DEFAULT_PROMPTS,
            tagged_unified_policy=args.tagged_unified_policy,
            goal_conditioned_trip_type=args.goal_conditioned_trip_type,
            trip_type_context_all_form=args.trip_type_context_all_form,
            autocomplete_match_status=args.autocomplete_match_status,
            autocomplete_match_mode=args.autocomplete_match_mode,
        )
    elif args.clm_joint_action:
        if args.model != "clm":
            parser.error("--clm-joint-action requires --model clm")
        from .joint_action import make_joint_action_chooser

        chooser_override = make_joint_action_chooser(config, DEFAULT_PROMPTS)
    if args.clm_form_stage_model:
        if args.model != "clm":
            parser.error("--clm-form-stage-model requires CLM")
        from .form_stage_composite import make_form_stage_composite_chooser

        chooser_override = make_form_stage_composite_chooser(
            config,
            args.clm_form_stage_model,
            DEFAULT_PROMPTS,
            base_choose=chooser_override,
        )
    if args.clm_calendar_multitask_model:
        if args.model != "clm":
            parser.error("--clm-calendar-multitask-model requires CLM")
        if (
            args.tagged_unified_policy
            and args.clm_calendar_multitask_model != args.clm_model
        ):
            parser.error("--tagged-unified-policy requires one shared general/calendar model")
        if (
            args.clm_calendar_action_model
            or args.clm_calendar_stage_model
            or args.clm_calendar_model
        ):
            parser.error("Use only one calendar policy configuration")
        from .calendar_multitask_composite import make_calendar_multitask_composite_chooser
        from .protocol import make_chooser

        chooser_override = make_calendar_multitask_composite_chooser(
            config,
            args.clm_calendar_multitask_model,
            DEFAULT_PROMPTS,
            base_choose=chooser_override or make_chooser(config, DEFAULT_PROMPTS),
            tagged_unified_policy=args.tagged_unified_policy,
        )
    elif args.clm_calendar_action_model:
        if args.model != "clm":
            parser.error("--clm-calendar-action-model requires CLM")
        if args.clm_calendar_stage_model or args.clm_calendar_model:
            parser.error("Use either the single calendar-action head or the legacy calendar heads")
        from .calendar_action_composite import make_calendar_action_composite_chooser
        from .protocol import make_chooser

        chooser_override = make_calendar_action_composite_chooser(
            config,
            args.clm_calendar_action_model,
            DEFAULT_PROMPTS,
            base_choose=chooser_override or make_chooser(config, DEFAULT_PROMPTS),
        )
    elif args.clm_calendar_stage_model:
        if args.model != "clm" or not args.clm_calendar_model:
            parser.error("--clm-calendar-stage-model requires CLM and --clm-calendar-model")
        from .calendar_stage_composite import make_calendar_stage_composite_chooser

        chooser_override = make_calendar_stage_composite_chooser(
            config,
            args.clm_calendar_stage_model,
            args.clm_calendar_model,
            DEFAULT_PROMPTS,
            base_choose=chooser_override,
        )
    elif args.clm_calendar_model:
        if args.model != "clm":
            parser.error("--clm-calendar-model requires --model clm")
        from .calendar_composite import make_calendar_composite_chooser

        chooser_override = make_calendar_composite_chooser(
            config,
            args.clm_calendar_model,
            DEFAULT_PROMPTS,
            preemptive=args.preemptive_calendar,
            base_choose=chooser_override,
        )
    elif args.preemptive_calendar:
        parser.error("--preemptive-calendar requires --clm-calendar-model")
    if args.tagged_unified_policy and not (
        args.stable_flight_state and args.clm_calendar_multitask_model
    ):
        parser.error(
            "--tagged-unified-policy requires --stable-flight-state and "
            "--clm-calendar-multitask-model"
        )
    if args.clm_field_model:
        if args.model != "clm":
            parser.error("--clm-field-model requires --model clm")
        from .field_composite import make_field_composite_chooser

        chooser_override = make_field_composite_chooser(
            config,
            args.clm_field_model,
            DEFAULT_PROMPTS,
            chooser_override,
            goal_conditioned=args.clm_field_goal_conditioned,
        )
    if args.clm_progress_model:
        if args.model != "clm":
            parser.error("--clm-progress-model requires --model clm")
        from .progress_composite import make_progress_composite_chooser

        chooser_override = make_progress_composite_chooser(
            config,
            args.clm_progress_model,
            DEFAULT_PROMPTS,
            chooser_override,
        )
    if args.clm_airport_model:
        if args.model != "clm":
            parser.error("--clm-airport-model requires --model clm")
        from .airport_composite import make_airport_composite_chooser

        chooser_override = make_airport_composite_chooser(
            config,
            args.clm_airport_model,
            DEFAULT_PROMPTS,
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
            DEFAULT_PROMPTS,
            chooser_override,
            preemptive=args.preemptive_terminal,
        )
    elif args.preemptive_terminal:
        parser.error("--preemptive-terminal requires --clm-terminal-model")
    if args.exact_calendar:
        from .calendar_composite import make_exact_calendar_controller_chooser
        from .protocol import make_chooser

        chooser_override = make_exact_calendar_controller_chooser(
            chooser_override or make_chooser(config, DEFAULT_PROMPTS),
            config,
            DEFAULT_PROMPTS,
        )
    field_text_override = None
    if args.exact_task_text_helper and args.exact_airport_code_text_helper:
        parser.error("Choose only one exact text helper")
    if args.exact_task_text_helper or args.exact_airport_code_text_helper:
        from .collect_recovery import make_task_field_text

        field_text_override = make_task_field_text(
            task,
            airport_codes=args.exact_airport_code_text_helper,
        )
    args.output.mkdir(parents=True, exist_ok=True)
    result = run_task(
        task,
        config,
        DEFAULT_PROMPTS,
        args.output / "result.json",
        task["id"],
        round(args.max_seconds * 1000),
        args.max_actions,
        chooser_override,
        keep_open=args.keep_open,
        field_text_override=field_text_override,
        wait_backoff_ms=args.wait_backoff_ms,
    )
    print(json.dumps({
        "success": result["success"],
        "verification": result["verification"],
        "metrics": result["metrics"],
        "error": result["error"],
        "trace": str((args.output / "result.json").resolve()),
    }, indent=2))


if __name__ == "__main__":
    main()
