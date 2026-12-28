# Flight and hotel search extension (test build)

Type or say a trip, a place to stay, or both in Chrome's side panel, in any wording. The search
starts at once. Missing details are assumed and shown, and follow-ups such as "leave a day later"
change the current search. A message about both runs the two searches at the same time, each in its
own window. The extension fills in Google Flights or Google Hotels with the fine-tuned model and
lists the results. It never selects, reserves or books anything.

- Flights: one adult, one-way or round trip, any cabin, with nonstop, price, airline, carry-on and
  latest-departure filters. Code sets the cabin, because the model was trained on economy only.
- Hotels and vacation rentals: up to 6 adults, with amenities, guest rating and hotel class.
  A price limit is applied to the list in the panel, not on Google. So is hotel class when Google
  does not offer that filter; the panel says so.

- `chrome/` reads the page and performs clicks and typing. It enforces the limits.
- `speech.py` turns a recording into text with Whisper, on the model server.
- `hotels.py` and `stay.py` do the same for places to stay; `steps.py` and `wording.py` are shared.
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
    python -m extension.tests.e2e --stay 7      # generated stays, from 0
    python -m extension.tests.hard              # 20 difficult prompts, reading only
    python -m extension.tests.hard --unseen     # 10 more, written after the first fixes
    python -m extension.tests.hard --browser 3  # one of them through the extension

The end-to-end test uses the real extension and model with a local stand-ins for
Google Flights and Google Hotels; no request reaches Google. `--voice FILE` plays a recording to the
microphone. It shows that the parts work
together, not how often searches succeed on the real sites.

The first score on the 20 difficult prompts was 6. They were then used to fix the code, so later
scores on them are not a fair measure. The 10 unseen prompts first scored 6, and some of those
misses have been fixed since.

## Before anyone else uses it

The service has no user accounts, HTTPS or rate limits. Google's terms on
automated use and the Chrome Web Store's rules on the `debugger` permission
need review.
