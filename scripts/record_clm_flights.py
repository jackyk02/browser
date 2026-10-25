"""Record a verified fine-tuned CLM Google Flights run via CDP screencast."""

from __future__ import annotations

import argparse
import base64
import json
import os
import threading
import time
from pathlib import Path

from experiments.browser_eval.calendar_composite import make_calendar_composite_chooser
from experiments.browser_eval.collect_recovery import make_task_field_text
from experiments.browser_eval.joint_action import make_joint_action_chooser
from experiments.browser_eval.protocol import DEFAULT_PROMPTS
from experiments.browser_eval.runner import load_env, model_config, run_task
from experiments.browser_eval.stable_flight_state import make_stable_joint_action_chooser


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", default="Zurich")
    parser.add_argument("--destination", default="London")
    parser.add_argument("--date", default="2026-10-28")
    parser.add_argument("--clm-url", default="http://127.0.0.1:8084")
    parser.add_argument("--clm-model", default="clm-browser-dynamic-dest-r43")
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
        help="Use the normalized Flights state representation used by the r73 policy",
    )
    parser.add_argument(
        "--goal-conditioned-trip-type",
        action="store_true",
        help="Bind the requested ticket type to candidates on ticket-type states",
    )
    parser.add_argument(
        "--trip-type-context-all-form",
        action="store_true",
        help="Retain requested/current ticket-type context across the pre-search form",
    )
    parser.add_argument(
        "--calendar-model",
        help="Optional learned calendar date-target scorer",
    )
    parser.add_argument(
        "--calendar-stage-model",
        help="Optional learned Next/Previous/Date/Confirm/Wait calendar-stage scorer",
    )
    parser.add_argument(
        "--calendar-multitask-model",
        help="Optional one-checkpoint calendar policy for stage and exact-date choices",
    )
    parser.add_argument(
        "--form-stage-model",
        help="Optional learned origin/destination/departure/search stage scorer",
    )
    parser.add_argument(
        "--terminal-model",
        help="Optional learned WAIT-versus-DONE result-page scorer",
    )
    parser.add_argument(
        "--preemptive-terminal",
        action="store_true",
        help="Route result-page WAIT/DONE decisions to the learned terminal scorer first",
    )
    parser.add_argument("--field-model", help="Optional learned origin/destination field scorer")
    parser.add_argument(
        "--field-goal-conditioned",
        action="store_true",
        help="Condition field candidates on the requested route",
    )
    parser.add_argument("--airport-model", help="Optional learned airport autocomplete scorer")
    parser.add_argument(
        "--canonical-airport-cache",
        action="store_true",
        help="Use stable airport-code candidate text for reusable embeddings",
    )
    parser.add_argument(
        "--preemptive-airport",
        action="store_true",
        help="Route visible requested airport choices to the learned airport scorer first",
    )
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--max-seconds", type=float, default=60)
    parser.add_argument("--max-actions", type=int, default=40)
    parser.add_argument("--wait-backoff-ms", type=int, default=0)
    parser.add_argument(
        "--text-helper",
        choices=("exact", "lm"),
        default="exact",
        help=(
            "How to produce text after CLM selects TYPE_TEXT and its target. "
            "'lm' uses the harness's OpenAI-compatible lightweight text model; "
            "'exact' preserves the previous experiment control."
        ),
    )
    parser.add_argument(
        "--text-model-base-url",
        help="Optional OpenAI-compatible base URL used with --text-helper lm",
    )
    parser.add_argument(
        "--text-model",
        help="Optional model name used with --text-helper lm",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    if args.unified_flight_model:
        if args.calendar_model or args.calendar_stage_model or args.calendar_multitask_model:
            parser.error(
                "--unified-flight-model cannot be combined with a separate calendar model"
            )
        args.clm_model = args.unified_flight_model
        args.stable_flight_state = True
        args.calendar_multitask_model = args.unified_flight_model

    task = {
        "id": "recorded-ft-clm-demo",
        "kind": "google_flights",
        "split": "manual",
        "origin": args.origin,
        "destination": args.destination,
        "date": args.date,
    }
    args.output.mkdir(parents=True, exist_ok=False)
    capture_root = args.output / "capture"
    frames = capture_root / "frames"
    frames.mkdir(parents=True)

    load_env(args.env_file)
    if args.text_helper == "lm":
        if args.text_model_base_url:
            os.environ["TEXT_MODEL_BASE_URL"] = args.text_model_base_url.rstrip("/")
        if args.text_model:
            os.environ["TEXT_MODEL"] = args.text_model
        if not os.environ.get("TEXT_MODEL_API_KEY"):
            parser.error(
                "--text-helper lm requires TEXT_MODEL_API_KEY (or OPENROUTER_API_KEY) "
                "in the environment file"
            )
    from browser_harness.helpers import drain_events

    config = model_config("clm", args.clm_url, args.clm_model)
    if args.stable_flight_state and args.clm_joint_action:
        parser.error("choose only one of --stable-flight-state and --clm-joint-action")
    if args.stable_flight_state:
        base_choose = make_stable_joint_action_chooser(
            config,
            DEFAULT_PROMPTS,
            goal_conditioned_trip_type=args.goal_conditioned_trip_type,
            trip_type_context_all_form=args.trip_type_context_all_form,
        )
    elif args.clm_joint_action:
        base_choose = make_joint_action_chooser(config, DEFAULT_PROMPTS)
    else:
        base_choose = None
    chooser = base_choose
    if args.form_stage_model:
        from experiments.browser_eval.form_stage_composite import make_form_stage_composite_chooser

        chooser = make_form_stage_composite_chooser(
            config,
            args.form_stage_model,
            DEFAULT_PROMPTS,
            base_choose=chooser,
        )
    if args.calendar_multitask_model:
        if args.calendar_stage_model or args.calendar_model:
            parser.error("Use only one calendar policy configuration")
        from experiments.browser_eval.calendar_multitask_composite import (
            make_calendar_multitask_composite_chooser,
        )
        from experiments.browser_eval.protocol import make_chooser

        chooser = make_calendar_multitask_composite_chooser(
            config,
            args.calendar_multitask_model,
            DEFAULT_PROMPTS,
            base_choose=chooser or make_chooser(config, DEFAULT_PROMPTS),
        )
    elif args.calendar_stage_model:
        if not args.calendar_model:
            parser.error("--calendar-stage-model requires --calendar-model")
        from experiments.browser_eval.calendar_stage_composite import (
            make_calendar_stage_composite_chooser,
        )

        chooser = make_calendar_stage_composite_chooser(
            config,
            args.calendar_stage_model,
            args.calendar_model,
            DEFAULT_PROMPTS,
            base_choose=chooser,
        )
    elif args.calendar_model:
        chooser = make_calendar_composite_chooser(
            config,
            args.calendar_model,
            DEFAULT_PROMPTS,
            # Match the evaluated composite: once the requested date is visible,
            # route that state to the learned calendar scorer before the general policy.
            preemptive=True,
            base_choose=chooser,
        )
    if args.field_model:
        from experiments.browser_eval.field_composite import make_field_composite_chooser

        chooser = make_field_composite_chooser(
            config,
            args.field_model,
            DEFAULT_PROMPTS,
            chooser,
            goal_conditioned=args.field_goal_conditioned,
        )
    if args.airport_model:
        from experiments.browser_eval.airport_composite import make_airport_composite_chooser

        chooser = make_airport_composite_chooser(
            config,
            args.airport_model,
            DEFAULT_PROMPTS,
            chooser,
            canonical=args.canonical_airport_cache,
            preemptive=args.preemptive_airport,
        )
    if args.terminal_model:
        from experiments.browser_eval.terminal_composite import make_terminal_composite_chooser

        chooser = make_terminal_composite_chooser(
            config,
            args.terminal_model,
            DEFAULT_PROMPTS,
            chooser,
            preemptive=args.preemptive_terminal,
        )
    elif args.preemptive_terminal:
        parser.error("--preemptive-terminal requires --terminal-model")
    field_text = make_task_field_text(task) if args.text_helper == "exact" else None

    from jev_ultrafast import agent as agent_module

    original_agent = agent_module.Agent
    recording = {"errors": [], "frame_count": 0}

    class RecordingAgent(original_agent):
        def __init__(self, *agent_args, **agent_kwargs):
            super().__init__(*agent_args, **agent_kwargs)
            (capture_root / "initial.jpg").write_bytes(
                base64.b64decode(
                    self.browser.call("Page.captureScreenshot", format="jpeg", quality=86)["data"]
                )
            )
            self._record_stop = threading.Event()
            self._record_epoch = time.time()

            def capture() -> None:
                try:
                    while not self._record_stop.is_set():
                        for event in drain_events():
                            if (
                                event["method"] != "Page.screencastFrame"
                                or event.get("session_id") != self.browser.session
                            ):
                                continue
                            params = event["params"]
                            timestamp = max(0, round((params["metadata"]["timestamp"] - self._record_epoch) * 1000))
                            (frames / f"{timestamp:06d}.jpg").write_bytes(base64.b64decode(params["data"]))
                            self.browser.call("Page.screencastFrameAck", sessionId=params["sessionId"])
                except Exception as exc:  # recording must not change policy behavior
                    recording["errors"].append(f"{type(exc).__name__}: {exc}")

            self.browser.call(
                "Page.startScreencast",
                format="jpeg",
                quality=88,
                maxWidth=1120,
                maxHeight=780,
                everyNthFrame=1,
            )
            self._record_thread = threading.Thread(target=capture, daemon=True)
            self._record_thread.start()
            self._record_epoch = time.time()

        def run(self):
            try:
                yield from super().run()
            finally:
                # A navigation may stop emitting screencast frames immediately
                # after verification. Capture the verified final page explicitly
                # so the rendered demo always shows the outcome it was scored on.
                time.sleep(0.1)
                final_timestamp = max(
                    0,
                    round((time.time() - self._record_epoch) * 1000),
                )
                (frames / f"{final_timestamp:06d}.jpg").write_bytes(
                    base64.b64decode(
                        self.browser.call(
                            "Page.captureScreenshot",
                            format="jpeg",
                            quality=88,
                        )["data"]
                    )
                )
                self._record_stop.set()
                self._record_thread.join(timeout=3)
                self.browser.call("Page.stopScreencast")
                recording["frame_count"] = len(list(frames.glob("*.jpg")))

    agent_module.Agent = RecordingAgent
    try:
        result = run_task(
            task,
            config,
            DEFAULT_PROMPTS,
            args.output / "result.json",
            task["id"],
            round(args.max_seconds * 1000),
            args.max_actions,
            chooser_override=chooser,
            field_text_override=field_text,
            wait_backoff_ms=args.wait_backoff_ms,
        )
    finally:
        agent_module.Agent = original_agent

    result["recording"] = recording
    (args.output / "result.json").write_text(json.dumps(result, indent=2))
    print(json.dumps({"success": result["success"], "metrics": result["metrics"], "recording": recording}, indent=2))
    if not result["success"] or recording["errors"] or not recording["frame_count"]:
        raise SystemExit("Recording did not produce a verified successful run")


if __name__ == "__main__":
    main()
