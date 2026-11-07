# CLM browser-agent research package

For a concise public-facing overview, start with the repository
[`README.md`](../../README.md). Copy-ready descriptions for Azalea and Discord
are in [`PROJECT_SUMMARY.md`](PROJECT_SUMMARY.md), and the longer narrative is
in [`BLOG_DRAFT.md`](BLOG_DRAFT.md). This document remains the technical index
and chronological research guide.

This directory is the entry point for the research work built on top of the
Jev Ultrafast browser harness. It separates the current reproducible pipeline
from the chronological experiment history.

## Research question

Can a fine-tuned Contrastive Language Model (CLM) replace a hosted browser
decision model while preserving a small discrete action protocol and lowering
decision latency? The main testbed is Google Flights. Google Hotels, Google
Vacation Rentals, Booking.com, Expedia, a local customer-support workflow, and
Mind2Web are transfer tests.

## Current answer

- Current post-diagnosis regression status is **18/18 strict** for the balanced
  Flights suite with r206 and **12/12 strict** for the Hotels/Vacation Rentals
  suite with r196. The checkpoints are unchanged; generic result settling,
  price-slider commit timing, and singular-result verification were repaired.
  These are regression scores after failure inspection, not fresh sealed
  estimates. See the
  [November 5 report](reports/perfect-regression-20261105.md).

- Released/raw CLM did not complete the initial Google Flights pilot.
- `clm-flights-unified-r206` is the selected unified Flights checkpoint. It is
  one checkpoint and one endpoint for one-way, round-trip, and the implemented
  result constraints. It passed **18/18** matched one-way runs, **5/5** strict
  round trips, and **8/8** tasks in the frozen post-training constraint audit.
  Weighted decision latency was 61.9 ms, 121.5 ms, and 83.3 ms respectively.
  r206 restores r166's ordinary base exactly and rebases r205's already-trained
  constraint modes into the same artifact; it is composition of learned
  weights, not a rule-based action router. See the
  [r206 report](reports/google-flights-unified-r206.md).
- After r206 was frozen, all 18 remaining sealed Flights tasks were opened
  once. r206 configured **18/18** correctly and passed **13/18** under the
  stricter visible-results verifier. All five raw failures had the correct
  route/date query but no visible result cards when verification ran; none was
  retried. See the
  [sealed evaluation report](reports/google-flights-r206-sealed-evaluation.md).
- A later long-horizon calendar stress test found a real r206 weakness on
  dates many months beyond the visible window. Experimental
  `clm-flights-unified-r212` replaces only r206's calendar mode with a learned,
  route-independent requested-date relation representation. On a fresh sealed
  six-route set 298–328 days ahead, it submitted the correct route and exact
  date on **6/6** and passed strict visible-results verification on **5/6**.
  Calendar decisions averaged 6.8 ms and 128/133 required zero new encoder
  tokens. No deterministic calendar was used. See the
  [r212 report](reports/google-flights-r212-calendar-generalization.md).
- `clm-browser-triptype-r166` is the frozen mixed-ticket reference and the
  ordinary Flights base used by r206. It keeps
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
- Google lodging transfer progressed from r183's 0/6 live result to r189's 6/6
  mixed Hotels/Vacation Rentals result and then to selected
  `clm-flights-lodging-r194`. r194 completed two Hotels-only probe sets
  (**14/14** locations total), two Vacation Rentals-only probe sets (**10/10**
  training-absent locations), retained **6/6** on a strict mixed-development
  rerun, and passed an r166-style Flights smoke test. It adds a rank-4
  long-horizon navigation adapter while preserving r189's Flights base and
  lodging modes.
- The `clm-flights-lodging-filters-r196` extension adds guest-rating and
  amenity selection. After the initial 12/18 negative gate, generic calendar,
  location-settle, and filter-observation races were repaired and a new
  current-UI manifest was frozen. r196 then reached 16/18 raw scheduled trials
  (two zero-decision infrastructure failures), **18/18 valid policy trials**
  after replacing only those invalid slots, and **6/6** on the ordinary lodging
  regression. The matched r194 control passed 5/6. Property type was excluded
  before the new gate because Google had removed or emptied that selector.
- With the weights unchanged, a later already-opened ten-task lodging audit
  passed **10/10 strict** after the experiment runner stopped exposing
  off-screen virtualized dates, waited for the post-location form to stabilize,
  and rebound the exact model-selected date/filter-close control before its
  pointer event. This is a development regression, not the still-sealed
  original lodging evaluation.
- The original six-task sealed lodging set was then opened once. r196 passed
  **5/6** overall: Hotels 3/3 and Vacation Rentals 2/3. The miss was an unseen
  geographic descriptor in Google's autocomplete menu and was not retried.
  See the [sealed lodging report](reports/google-lodging-r196-sealed-evaluation.md).
- Generic place-entity and query-retry fixes were developed on different
  locations before a broader second manifest was frozen. The development gate
  passed 6/6; the fresh final split passed **11/12**: Hotels 6/6 and Vacation
  Rentals 5/6. The retained failure selected the search suggestion
  `baku azerbaijan continent` instead of the real geographic option; Google's
  anti-bot page then triggered the surface-preservation guard. See the
  [lodging generalization report](reports/google-lodging-r196-generalization-v2.md).
  A generic candidate-classification fix then passed an explicitly
  post-evaluation Baku regression plus 2/2 fresh, training-absent Vacation
  Rentals probes. These do not change the frozen 11/12 score.
- A new post-fix twelve-task manifest was then frozen and opened once. r196
  configured **12/12** correctly and passed **11/12** strictly: Hotels 6/6 and
  Vacation Rentals 5/6. The only strict miss had the correct Dushanbe surface,
  dates, adults, and Pool setting. Audit later found the visible singular count
  `1 result`, which the plural-only verifier rejected. With that generic regex
  corrected, unchanged r196 passed the complete regression **12/12 strict**.
  The original 11/12 remains the untouched historical score. See the
  [post-fix report](reports/google-lodging-r196-generalization-v3.md).
- On the strict fourteen-route Hotels rerun, decisions averaged roughly 58–62
  ms client-side. Fresh-state checks averaged roughly 57 ms on the first run
  of four new rental routes; a warm six-route
  rental repeat averaged 12.0 ms client-side and 6.2 ms inside CLM. The rental
  verifier was tightened to require the actually selected UI tab after Google
  was found to preserve its URL flag during a silent switch back to Hotels.
  Qwen state encoding, browser settling, and Google result loading still
  dominate a new task. See the
  [r196 post-training audit](reports/google-lodging-r196-posttrain-audit-v2.md),
  the [r196 filter report](reports/google-lodging-filters-r196.md), the
  [r194 lodging report](reports/google-lodging-transfer-r194.md), and the
  chronological [r189](reports/google-lodging-transfer-r189.md) and
  [r183](reports/google-lodging-transfer-r183.md) reports.
- A later finite-date calendar settle retained **6/6** on the warm Hotels
  regression. On a cache-matched three-route long-horizon comparison it cut
  learned-agent time from 10.79 to 9.38 seconds and end-to-end time from 15.05
  to 13.18 seconds, without changing r194's weights or learned choices.
- `clm-flights-constraints-r203` keeps r202's base and constraint weights and
  adds one compact form-stage adapter. It completed **6/6** established live
  development routes. On six fresh route/date probes it passed 5/6 strictly
  and configured the requested route, date, and filters on 6/6; the remaining
  low-price task had no qualifying result cards. On the five routes shared
  with r202's successful set, decision latency fell 21.7% and task time fell
  16.9%. The constraint evaluation was still sealed during this model-selection
  stage and was later opened once with frozen r206. See the
  [r203 report](reports/google-flight-constraints-r203.md).
- `clm-flights-constraints-r204` added exact-airline selection and transferred
  zero-shot to the carry-on counter. `r205` then repaired r204's adjacent-hour
  errors on the Latest departure slider. Hours 12 and 18 were excluded from
  both serialized training and offline test rows; r205 passed those fixed live
  probes twice (**4/4**) while retaining **2/2** airline, **2/2** carry-on, and
  **2/2** compound-filter checks. The original six-task regression was 5/6 raw
  with the sole strict UI-label miss passing unchanged retry. The sealed
  constraint evaluation was not used to select r205 and was later opened once
  with frozen r206. See the
  [r204/r205 report](reports/filter-generalization-r204.md).
- A later post-training audit froze 18 entirely new route/location/date tasks
  before execution and allowed no retries or repairs. The selected Flights and
  lodging policies passed **15/18 raw**: r205 7/8, r194 3/4, and r196 5/6. A
  separate `Africa` probe exposed a false positive in which CLM selected
  `Africa Town Plaza`; entity-aware candidate filtering and verification now
  reject that outcome. The unchanged checkpoint then completed an entity-safe
  `Africa resorts` follow-up and retained a normal Hanoi smoke test. One
  corrected run still does not establish broad-region support. See the
  [frozen generalization audit](reports/frozen-generalization-audit-v1.md).

These are small research pilots, not claims of broad browser-agent reliability.

## Recommended entry points

- Use **r134 for one-way flight searches**. It is the final checkpoint from the
  dedicated one-way development line and has the simpler base-plus-calendar
  design.
- Use **r206 for current one-way, round-trip, or constrained Flights work**.
  Keep r134, r166, r203, and r205 as frozen comparison points.
- Use **r212 for the long-horizon one-way calendar experiment**. It improves
  late-date generalization while retaining r206's non-calendar weights, but it
  does not replace r206 broadly until mixed-ticket and constraint regressions
  are complete.
- Use **r166 for historical round-trip or mixed-ticket comparisons**.
  It adds learned ticket-type conditioning and autocomplete repair while
  retaining one-way capability.
- Use **r196 for current Google Hotels and Vacation Rentals development**, both
  plain searches and tasks with supported guest-rating or amenity filters. It
  passes the complete post-diagnosis regression 12/12 strictly; the frozen
  pre-correction pass remains recorded as 11/12. Use r194 as the simpler frozen
  no-filter ablation.
- Use **r205 as the frozen source/reference for one-way Flights tasks that add nonstop-only,
  maximum-price, exact-airline, one carry-on, or latest-departure constraints**.
  It also passed 5/5 round trips in a unified-coverage gate, but reached 15/18
  on the matched ordinary one-way suite versus r166's 18/18. Use r203 as the
  simpler nonstop/price reference; ordinary one-way and round-trip
  historical recommendations remain r134 and r166 respectively. r206 supersedes
  this split deployment after passing all three gates. See the
  [r205 gate](reports/r205-unified-flights-gate.md).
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

The selected lodging runner additionally labels each observed date candidate
as `exact requested date` or `other date`. CLM chooses the action from that
menu; this equality relation is structured preprocessing and is reported as a
control rather than as raw date-string reasoning.

The current cross-site configuration uses `r125` for the general policy and
`r115` for the learned calendar policy.

## Repository map

```text
clm-browser-agent-research/
├── jev_ultrafast/                 # Small browser loop, model protocol, DOM snapshot, executor
├── experiments/
│   ├── browser_eval/              # Google Flights data, training adapters, replay and live eval
│   ├── google_lodging/            # Hotels/Vacation Rentals transfer, collection and co-training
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
| `experiments/google_lodging/runner.py` | Hotels/Vacation Rentals matched live evaluation and verifier |
| `experiments/google_lodging/export_verified.py` | Success-only lodging trajectory export |
| `experiments/google_lodging/build_cotrain_dataset.py` | Matched lodging-only and Flights+lodging curricula |
| `experiments/google_flight_constraints/runner.py` | Google Flights nonstop, price, airline, and carry-on evaluation with independent filter verification |
| `experiments/google_flight_constraints/state.py` | Compact constraint status and relation-based candidate representation |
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
