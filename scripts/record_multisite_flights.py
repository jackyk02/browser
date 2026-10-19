"""Record a live Booking.com or Expedia CLM flight-search run at 1x."""

from __future__ import annotations

import argparse
import base64
import json
import threading
import time
from pathlib import Path

from experiments.browser_eval.runner import load_env, model_config
from experiments.multisite_flights.calendar import make_multisite_calendar_chooser
from experiments.multisite_flights.prompts import MULTISITE_PROMPTS
from experiments.multisite_flights.runner import (
    load_tasks,
    make_site_chooser,
    run_task,
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--task-id", required=True)
    parser.add_argument("--clm-url", default="http://127.0.0.1:18095")
    parser.add_argument("--clm-model", default="clm-browser-multisite-expedia-date-r120")
    parser.add_argument("--clm-calendar-model", default="clm-calendar-multisite-r115")
    parser.add_argument("--viewport-width", type=int, default=1440)
    parser.add_argument("--max-seconds", type=float, default=60)
    parser.add_argument("--max-actions", type=int, default=40)
    parser.add_argument(
        "--env-file", type=Path,
        default=Path(".env"),
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    matches = [task for task in load_tasks() if task["id"] == args.task_id]
    if len(matches) != 1:
        parser.error(f"expected one task named {args.task_id!r}; found {len(matches)}")
    task = matches[0]
    if task["split"] == "eval":
        parser.error("sealed evaluation tasks cannot be recorded during development")

    args.output.mkdir(parents=True, exist_ok=False)
    capture_root = args.output / "capture"
    frames = capture_root / "frames"
    frames.mkdir(parents=True)
    load_env(args.env_file)
    # Import only after load_env pins the browser-harness runtime directory.
    from browser_harness.helpers import drain_events

    config = model_config("clm", args.clm_url, args.clm_model)
    chooser = make_multisite_calendar_chooser(
        config,
        args.clm_calendar_model,
        MULTISITE_PROMPTS,
        base_choose=make_site_chooser(config, task),
    )

    from jev_ultrafast import agent as agent_module

    original_agent = agent_module.Agent
    recording = {"errors": [], "frame_count": 0}

    class RecordingAgent(original_agent):
        def __init__(self, *agent_args, **agent_kwargs):
            super().__init__(*agent_args, **agent_kwargs)
            (capture_root / "initial.jpg").write_bytes(
                base64.b64decode(
                    self.browser.call(
                        "Page.captureScreenshot", format="jpeg", quality=86,
                    )["data"]
                )
            )
            self._record_stop = threading.Event()
            self._record_stopped = False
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
                            timestamp = max(
                                0,
                                round(
                                    (params["metadata"]["timestamp"] - self._record_epoch)
                                    * 1000
                                ),
                            )
                            (frames / f"{timestamp:06d}.jpg").write_bytes(
                                base64.b64decode(params["data"])
                            )
                            self.browser.call(
                                "Page.screencastFrameAck",
                                sessionId=params["sessionId"],
                            )
                except Exception as exc:  # recording must not change agent behavior
                    recording["errors"].append(f"{type(exc).__name__}: {exc}")

            self.browser.call(
                "Page.startScreencast",
                format="jpeg",
                quality=88,
                maxWidth=args.viewport_width,
                maxHeight=780,
                everyNthFrame=1,
            )
            self._record_thread = threading.Thread(target=capture, daemon=True)
            self._record_thread.start()
            self._record_epoch = time.time()

        def _stop_recording(self) -> None:
            if self._record_stopped:
                return
            self._record_stopped = True
            time.sleep(0.1)
            self._record_stop.set()
            self._record_thread.join(timeout=3)
            try:
                self.browser.call("Page.stopScreencast")
            except Exception as exc:
                recording["errors"].append(f"{type(exc).__name__}: {exc}")
            recording["frame_count"] = len(list(frames.glob("*.jpg")))

        def close(self):
            self._stop_recording()
            return super().close()

    agent_module.Agent = RecordingAgent
    try:
        result = run_task(
            task,
            config,
            args.output / "result.json",
            args.max_seconds,
            args.max_actions,
            chooser_override=chooser,
            stop_after_query_submitted=True,
            viewport_width=args.viewport_width,
        )
    finally:
        agent_module.Agent = original_agent

    result["recording"] = recording
    (args.output / "result.json").write_text(json.dumps(result, indent=2))
    print(json.dumps({
        "query_submitted": result["verification"]["query_submitted"],
        "verification": result["verification"],
        "metrics": result["metrics"],
        "recording": recording,
    }, indent=2))
    if (
        not result["verification"]["query_submitted"]
        or recording["errors"]
        or not recording["frame_count"]
    ):
        raise SystemExit("Recording did not produce a verified query submission")


if __name__ == "__main__":
    main()
