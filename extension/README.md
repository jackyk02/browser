# Flights extension (test build)

Type or say a trip in Chrome's side panel, in any wording. It starts at once,
assumes missing days or the city Google detects and says so, takes follow-ups such as "leave a day later", and starts searching once it
has a route and dates. The extension opens its own window, fills in Google Flights with the fine-tuned model and lists the
results. It covers one-way and round trips for one adult in economy, with nonstop,
price, airline, carry-on and latest-departure filters. It never opens, selects or
books a flight.

- `chrome/` reads the page and performs clicks and typing. It enforces the limits.
- `speech.py` turns a recording into text with Whisper, on the model server.
- `request.py` reads each message with Qwen3-8B, together with the trip so far. Code works out the dates
  and drops anything the request does not say.
- `service.py` returns one action for the observed page, using the evaluated
  policy, exact-text helper and verifier. It accepts local connections only.
  It takes the model's highest-ranked choice that fits the confirmed trip, so
  results here are not a measure of the model alone. The panel shows how many
  choices were rejected.
- `build.py` copies the harness's page scripts into `chrome/generated/`. Rerun
  `python -m extension.build` after changing `jev_ultrafast/`.

## Run

1. On the model server: `uv run python -m extension.service`
   (expects `clm-travel` on port 8131 and, for reading requests, Qwen3-8B with a
   chat endpoint on port 8091; see `--help`). For voice, also run
   `python extension/speech.py --model <whisper folder>` with a Python that has
   torch and transformers.
2. On your computer: `ssh -N -L 8140:127.0.0.1:8140 <user>@<server>`
3. In Chrome, open `chrome://extensions`, turn on Developer mode, choose
   Load unpacked and select the `chrome` folder.

Chrome shows a bar saying the extension started debugging the browser while a
search runs. The extension uses that permission to click and type in its own
window. Cancelling the bar stops the search.

## Test

    uv run pytest tests/test_flights_extension.py
    python -m extension.tests.requests          # needs the chat model
    python -m extension.tests.e2e --case "near date"
    python -m extension.tests.e2e --sweep 7     # generated trips, from 0

The end-to-end test uses the real extension and model with a local stand-in for
Google Flights; no request reaches Google. `--voice FILE` plays a recording to the
microphone. It shows that the parts work
together, not how often searches succeed on the real site.

## Before anyone else uses it

The service has no user accounts, HTTPS or rate limits. Google's terms on
automated use and the Chrome Web Store's rules on the `debugger` permission
need review.
