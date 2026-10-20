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
- Fine-tuning on verified successful trajectories produced a useful browser
  policy. `r73` completed 16/18 Google Flights development runs in the matched
  three-seed study, versus 7/18 for its predecessor and 18/18 for Jev.
- A second learned CLM head handles dense calendar states. Precomputed,
  price-free date candidates make repeated date scoring cheap without using a
  deterministic calendar controller.
- Google/Booking/Expedia co-training produced cross-site transfer. The current
  pair, `r125 + r115`, submitted 2/2 Booking and 2/2 Expedia development queries.
  On the once-opened four-route sealed set it achieved 2/4 planned successes,
  or 2/3 among tasks that reached the model; one Expedia task was blocked by an
  anti-bot page before any model decision.
- Qwen-27B hard negatives improved focused offline discrimination but did not
  reliably improve end-to-end completion. This negative result is retained.

These are small research pilots, not claims of broad browser-agent reliability.

## What is learned and what is controlled

The general and calendar policies are fine-tuned CLM projection heads over a
frozen Qwen3-8B encoder. The policy chooses an operation and an observed browser
target. For `TYPE_TEXT`, the evaluation helper supplies the task's exact city or
airport text after the policy has chosen the correct field. Independent
verifiers inspect the resulting route, date, and provider result state; choosing
`DONE` is never sufficient for success.

The current Google configuration has two learned heads:

1. `clm-browser-stable-incremental-r73` for ticket type, route fields,
   autocomplete, Search, WAIT, and DONE.
2. `clm-calendar-multitask-v1` for calendar navigation, exact date selection,
   confirmation, and calendar waits.

The current cross-site configuration uses `r125` for the general policy and
`r115` for the learned calendar policy.

## Repository map

```text
browser-zero-shot-gepa/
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
directory is about 12 GB. The selected r73, calendar, r125, and r115 decision
datasets are included in `research_data/`; selected reports, checkpoint hashes,
task manifests, and all code needed to regenerate them are also included. See
[`REPRODUCE.md`](REPRODUCE.md) for the expected external model service and
[`ARTIFACTS.md`](ARTIFACTS.md) for the local evidence and sharing policy.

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
