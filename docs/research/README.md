# CLM browser-agent research package

This directory is the entry point for the research work built on top of the
Jev Ultrafast browser harness. It separates the current reproducible pipeline
from the chronological experiment history.

## Research question

Can a fine-tuned Contrastive Language Model (CLM) replace a hosted browser
decision model while preserving a small discrete action protocol and lowering
decision latency? The main testbed is Google Flights. Booking.com, Expedia, a
local customer-support workflow, and Mind2Web are transfer tests.

## Current answer

- Released/raw CLM did not complete the initial Google Flights pilot.
- `clm-browser-triptype-r166` is the current mixed-ticket checkpoint. It keeps
  r160's general and learned-calendar weights and adds a rank-16 autocomplete
  adapter. On the current Google UI it completed 18/18 matched one-way runs and
  5/5 newly composed one-way routes. In a direct five-route round-trip pilot,
  all pages started in One way; r166 switched the ticket type and submitted the
  correct route plus both dates on 5/5, with 4/5 strict completions. The one
  strict miss had the correct submitted query but no visible result cards when
  verification ran. Mean round-trip decision latency was 114.6 ms and mean
  end-to-end time was 10.32 seconds.
- `clm-browser-unified-r134` is the final one-way-only development checkpoint.
  It is retained as the frozen historical baseline, rather than the current
  default deployment. A four-row conservative repair fixed r132's
  destination-before-calendar failure. It
  completed **18/18** development regressions on the six-route suite at 44.1 ms
  weighted decision latency and 7.44 seconds mean task time. Because one route
  supplied the repair rows, this is a regression result rather than a sealed-
  holdout claim.
- On the cleaner five-route regression excluding that repair route, r134 passed
  **15/15** at 47.2 ms per decision and 7.95 seconds per task. The two-checkpoint
  r73 + calendar reference passed 14/15 at 52.6 ms and 8.32 seconds.
- Fine-tuning on verified successful trajectories produced a useful browser
  policy. `r73` completed 16/18 Google Flights development runs in the matched
  three-attempt study, versus 7/18 for its predecessor and 18/18 for Jev. That
  historical study used an exact calendar controller to isolate the general
  browser policy.
- The fully shared `clm-browser-unified-r128` checkpoint worked in small pilots
  but scored 8/18 on the fresh promotion set. Calendar training had weakened
  parts of the general policy.
- `clm-browser-unified-r132` packages the retained general policy and a
  conditional low-rank calendar adapter into one checkpoint. It completed
  **17/18**, matching the r73 + learned-calendar reference on the identical
  routes. This is one deployable artifact with two scoring modes, rather than
  one projection used identically for every request.
- Exact airports remain the main shared weakness. r73 + calendar and r128
  completed only 2/10 IATA-qualified attempts in that diagnostic. On ordinary
  city tasks, r128 completed 9/14 versus 11/14 for the earlier pair.
- The separate round-trip r138 policy completed 6/6 in its matched pilot. When
  fresh pages were deliberately initialized to One way, it selected Round trip
  on 8/8 ordinary routes and completed 7/8 strictly on the first valid attempt.
  A narrowly trained successor reduced offline validation accuracy and was
  rejected rather than replacing r138.
- r160 superseded that split one-way/round-trip deployment for mixed-ticket
  experiments. It binds the full user goal to candidate text only on ambiguous
  ticket-type states, then uses the ordinary shared policy representation for
  the rest of the form. This is a learned representation change, not a
  deterministic ticket rule.
- r166 retains that mixed-ticket behavior and conditionally applies a compact
  autocomplete relation adapter only when a location menu is visible. It is
  one served checkpoint and one request per browser decision; ticket type,
  autocomplete, calendar movement, and both dates remain learned choices.
- Precomputed, price-free date candidates make repeated date scoring cheap
  without using a deterministic calendar controller.
- Google/Booking/Expedia co-training produced cross-site transfer. The current
  pair, `r125 + r115`, submitted 2/2 Booking and 2/2 Expedia development queries.
  On the once-opened four-route sealed set it achieved 2/4 planned successes,
  or 2/3 among tasks that reached the model; one Expedia task was blocked by an
  anti-bot page before any model decision.
- Qwen-27B hard negatives improved focused offline discrimination but did not
  reliably improve end-to-end completion. This negative result is retained.

These are small research pilots, not claims of broad browser-agent reliability.

## Recommended entry points

- Use **r134 for one-way flight searches**. It is the final checkpoint from the
  dedicated one-way development line and has the simpler base-plus-calendar
  design.
- Use **r166 for round-trip searches or mixed one-way/round-trip evaluations**.
  It adds learned ticket-type conditioning and autocomplete repair while
  retaining one-way capability.
- Treat these as complementary endpoints. In the contemporary one-way rerun,
  r134 was slightly faster per decision, while r166 completed more runs on the
  changed Google UI. The matched figures remain in `RESULTS.md`.
- Read [`RESULTS.md`](RESULTS.md) for matched numbers, then the
  [r166](reports/google-flights-autocomplete-r166.md) or
  [r134](reports/google-flights-unified-r134.md) report for protocol details.

Here, a *checkpoint* is the saved set of fine-tuned CLM scoring weights. A
conditional *adapter* is a small learned update stored inside that checkpoint
and activated for a recognizable UI state such as a calendar or autocomplete
menu. It is not another language model or another network request.

## What is learned and what is controlled

The policies are fine-tuned CLM projection heads over a frozen Qwen3-8B encoder.
The one-way checkpoint, `clm-browser-unified-r134`, and the mixed-ticket
checkpoint, `clm-browser-triptype-r166`, each use a retained general
path for ordinary actions and a conditional rank-128 calendar adapter for
calendar stages and exact dates. r166 also contains a rank-16 autocomplete
adapter selected only for visible location menus. The older two-checkpoint reference loads
`clm-browser-stable-incremental-r73` and `clm-calendar-multitask-v1` separately.
The harness recognizes a dense calendar and presents a compact choice question;
the configured learned checkpoint still chooses the stage and exact date.

For `TYPE_TEXT`, the evaluation helper supplies the task's exact city or airport
text after the policy has chosen the correct field. Independent verifiers inspect
the resulting route, date, and provider result state; choosing `DONE` is never
sufficient for success.

The current cross-site configuration uses `r125` for the general policy and
`r115` for the learned calendar policy.

## Repository map

```text
clm-browser-agent-research/
├── jev_ultrafast/                 # Small browser loop, model protocol, DOM snapshot, executor
├── experiments/
│   ├── browser_eval/              # Google Flights data, training adapters, replay and live eval
│   ├── multisite_flights/         # Booking/Expedia co-training and transfer evaluation
│   ├── support_browser/           # Local cross-domain browser benchmark
│   ├── customer_service/          # Non-browser routing control
│   └── mind2web/                  # Offline transfer probe
├── scripts/                       # Recording, rendering, cache and guard utilities
├── tests/                         # Offline unit/integration tests
├── research_data/                 # Selected sanitized training/test rows and summaries
├── research_models/               # Checkpoint manifest; weights are separate ignored backups
├── docs/research/
│   ├── RESULTS.md                 # Compact result table and interpretation
│   ├── REPRODUCE.md               # Setup and supported commands
│   ├── SERVING.md                 # Endpoint map and service startup
│   ├── CHECKPOINTS.md             # Model aliases, hashes and intended use
│   └── reports/                   # Selected detailed experiment reports
└── artifacts/                     # Ignored local traces, datasets, recordings and checkpoints
```

## Data integrity

- Google tasks are frozen in `experiments/browser_eval/tasks.json`: 57 train,
  7 development, 6 evaluation, and 6 final-evaluation routes.
- Booking/Expedia tasks are frozen in `experiments/multisite_flights/tasks.json`:
  12 train, 4 development, and 4 evaluation routes.
- Dataset exporters accept only independently verified successful trajectories.
- Development and evaluation IDs are rejected from training exports.
- The four cross-site evaluation routes were opened once after the development
  gate and were not used for retraining.

Raw artifacts are intentionally excluded from Git because the local evidence
directory is about 12 GB. Selected Google, trip-type, autocomplete, and
cross-site datasets and training summaries are included in `research_data/`;
compact headline results are included in `docs/research/evidence/`. Selected
reports, checkpoint hashes, task manifests,
and all code needed to regenerate them are also included. See
[`REPRODUCE.md`](REPRODUCE.md) for the expected external model service and
[`ARTIFACTS.md`](ARTIFACTS.md) for the local evidence and sharing policy.

The fine-tuned `.pt` files are distributed separately. A recipient can inspect
and test the repository without them, but needs the r134/r166 weights plus the
Qwen3-8B embedding service for live reproduction. Expected filenames, byte
sizes, and SHA-256 hashes are recorded in `research_models/MANIFEST.json`.

## Key code paths

| File | Responsibility |
| --- | --- |
| `jev_ultrafast/agent.py` | Observe → decide → execute loop and TYPE_TEXT helper handoff |
| `jev_ultrafast/snapshot.js` | One atomic DOM snapshot and indexed candidate action table |
| `jev_ultrafast/browser.py` | Freshness guards, browser execution, and effect-based settling |
| `jev_ultrafast/model.py` | Original Jev operation/target request and text helper |
| `experiments/browser_eval/protocol.py` | Common Jev/CLM request boundary and candidate construction |
| `experiments/browser_eval/runner.py` | Frozen Google task runner, metrics, budgets, and verifier |
| `experiments/browser_eval/stable_flight_state.py` | Compact, cache-friendly Google state representation |
| `experiments/browser_eval/export_successful.py` | Success-only trace and CLM row export with split checks |
| `experiments/multisite_flights/state.py` | Provider-neutral Booking/Expedia state and candidate status tags |
| `experiments/multisite_flights/runner.py` | Cross-site collection, live evaluation, and independent verification |
| `experiments/multisite_flights/build_cotrain_dataset.py` | Leakage-checked Google/Booking/Expedia co-training dataset |

## Running the models

The fine-tuned heads are served by the official CLM runtime, with Qwen3-8B as
the embedding encoder. See [`SERVING.md`](SERVING.md) for the active endpoint
map, SSH-tunnel setup, exact `clm-serve` commands, and co-located GPU examples.
See [`REPRODUCE.md`](REPRODUCE.md) for the browser evaluation commands.

## Current harness delta

The model protocol and indexed action executor remain the Jev design. One
necessary browser-layer change is present in `jev_ultrafast/browser.py`: dense
calendar controls are matched by stable date semantics while volatile sibling
prices are ignored, and the observer waits for an actual calendar/menu effect
instead of a fixed delay. The logic uses roles, labels, and date-grid structure;
it contains no route, airport, requested date, provider name, selector, or
hardcoded action plan. The behavior is covered by offline tests in
`tests/test_agent.py`.
