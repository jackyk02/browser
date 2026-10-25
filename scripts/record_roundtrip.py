"""Record a verified learned-CLM round-trip Google Flights run at 1x."""

from __future__ import annotations

import argparse
import base64
import json
import threading
import time
from pathlib import Path

from experiments.browser_eval.manual_roundtrip import run
from experiments.browser_eval.runner import load_env, model_config


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", required=True)
    parser.add_argument("--destination", required=True)
    parser.add_argument("--departure", required=True)
    parser.add_argument("--return-date", required=True)
    parser.add_argument("--clm-url", default="http://127.0.0.1:8109")
    parser.add_argument("--unified-flight-model", default="clm-browser-roundtrip-r138")
    parser.add_argument("--max-seconds", type=float, default=40)
    parser.add_argument("--max-actions", type=int, default=30)
    parser.add_argument(
        "--start-one-way",
        action="store_true",
        help="Begin recording after the controlled One way setup is complete",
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
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    args.output.mkdir(parents=True, exist_ok=False)
    capture_root = args.output / "capture"
    frames = capture_root / "frames"
    frames.mkdir(parents=True)
    load_env(args.env_file)

    from browser_harness.helpers import drain_events

    from jev_ultrafast import agent as agent_module

    recording = {"errors": [], "frame_count": 0}
    original_agent = agent_module.Agent

    class RecordingAgent(original_agent):
        def __init__(self, *agent_args, **agent_kwargs):
            super().__init__(*agent_args, **agent_kwargs)
            self._record_stop = threading.Event()
            self._record_stopped = False
            self._record_started = False
            self._record_epoch = 0.0
            self._record_thread = None

        def _start_recording(self) -> None:
            if self._record_started:
                return
            self._record_started = True
            (capture_root / "initial.jpg").write_bytes(
                base64.b64decode(
                    self.browser.call(
                        "Page.captureScreenshot", format="jpeg", quality=86,
                    )["data"]
                )
            )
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
                except Exception as exc:  # recording must not alter agent behavior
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
            # manual_roundtrip applies any controlled initial ticket state
            # before entering Agent.run(), so footage starts at the policy's
            # true initial observation rather than showing experiment setup.
            self._start_recording()
            yield from super().run()

        def _stop_recording(self) -> None:
            if self._record_stopped:
                return
            self._record_stopped = True
            if not self._record_started:
                return
            try:
                timestamp = max(0, round((time.time() - self._record_epoch) * 1000))
                (frames / f"{timestamp:06d}.jpg").write_bytes(
                    base64.b64decode(
                        self.browser.call(
                            "Page.captureScreenshot", format="jpeg", quality=88,
                        )["data"]
                    )
                )
                time.sleep(0.1)
                self._record_stop.set()
                self._record_thread.join(timeout=3)
                self.browser.call("Page.stopScreencast")
            except Exception as exc:
                recording["errors"].append(f"{type(exc).__name__}: {exc}")
            recording["frame_count"] = len(list(frames.glob("*.jpg")))

        def close(self):
            self._stop_recording()
            return super().close()

    task = {
        "id": "recorded-roundtrip",
        "kind": "google_flights_roundtrip",
        "origin": args.origin,
        "destination": args.destination,
        "departure": args.departure,
        "return": args.return_date,
    }
    config = model_config("clm", args.clm_url, args.unified_flight_model)
    agent_module.Agent = RecordingAgent
    try:
        result = run(
            task,
            config,
            args.unified_flight_model,
            args.output / "result.json",
            args.max_seconds,
            args.max_actions,
            unified=True,
            initial_ticket_type="One way" if args.start_one_way else None,
            goal_conditioned_trip_type=args.goal_conditioned_trip_type,
            trip_type_context_all_form=args.trip_type_context_all_form,
        )
    finally:
        agent_module.Agent = original_agent

    result["recording"] = recording
    (args.output / "result.json").write_text(json.dumps(result, indent=2))
    print(json.dumps({
        "success": result["success"],
        "verification": result["verification"],
        "metrics": result["metrics"],
        "recording": recording,
    }, indent=2))
    if not result["success"] or recording["errors"] or not recording["frame_count"]:
        raise SystemExit("Recording did not produce a verified successful run")


if __name__ == "__main__":
    main()
