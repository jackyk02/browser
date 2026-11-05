# CLM fine-tuning for browser agents

This repository tests whether a fine-tuned Contrastive Language Model (CLM) can
choose browser actions quickly and reliably from a dynamic, indexed action
space. The main testbed is Google Flights; Booking.com, Expedia, a controlled
customer-support workflow, and Mind2Web are transfer experiments.

The work covers the complete experimental loop:

1. run browser tasks through one shared harness;
2. collect successful Jev and Qwen teacher trajectories;
3. record the state, all candidate actions, selected action, operation, and
   target element at every step;
4. export only independently verified successes while keeping evaluation tasks
   out of training;
5. fine-tune CLM projection heads over a frozen Qwen3-8B encoder;
6. compare offline decisions, live task completion, and latency;
7. test caching, hard negatives, recovery data, and cross-site co-training.

Start with the [research guide](docs/research/README.md). The
[results](docs/research/RESULTS.md),
[reproduction guide](docs/research/REPRODUCE.md),
[serving guide](docs/research/SERVING.md), and
[checkpoint registry](docs/research/CHECKPOINTS.md) contain the concise record
of the experiments.

Latest regression status: the selected r206 Flights checkpoint passes the
balanced suite **18/18 strictly**, and the selected r196 lodging checkpoint
passes the Hotels/Vacation Rentals suite **12/12 strictly**. These November 5
results follow generic runtime/verifier repairs after the earlier misses were
inspected; they are regression evidence, not fresh sealed-holdout claims. See
the [full report](docs/research/reports/perfect-regression-20261105.md).

## Which checkpoint should I use?

Use one checkpoint for the current Google Flights surface:

| Checkpoint | Use it for | Why it is retained |
| --- | --- | --- |
| **`clm-flights-unified-r206`** | **One-way, round-trip, and implemented result constraints** | Selected unified checkpoint: 18/18 matched one-way, 5/5 strict round trip, 8/8 frozen constraint audit, and 18/18 balanced post-diagnosis regression |
| `clm-flights-unified-r212` | Experimental long-horizon one-way searches | Replaces only r206's calendar mode; 6/6 exact route/date and 5/6 strict on a fresh sealed stress set 298–328 days ahead |
| `clm-browser-unified-r134` | Frozen one-way reference | 18/18 in its original development regression, with the simpler base-plus-calendar design |
| `clm-browser-triptype-r166` | Frozen mixed-ticket reference | Supplies r206's exact ordinary Flights base; 18/18 matched one-way and 5/5 correct round-trip queries |
| **`clm-flights-constraints-r203`** | **Experimental one-way searches with nonstop-only and/or a maximum price** | Extends r202 with a compact form-stage adapter; 6/6 on the established development routes and 5/6 strict on six fresh probes, with all six fresh routes configured correctly |
| `clm-flights-constraints-r205` | Frozen constraint-source reference | Passed 5/5 round trips and 7/8 frozen constraint tasks, but reached only 15/18 on ordinary one-way |

**r206 is now the default Flights model.** It restores r166's ordinary base
exactly and rebases r205's already-trained constraint modes into the same
artifact. The resulting checkpoint passed all three promotion gates: 18/18
matched one-way runs, 5/5 strict round trips, and 8/8 frozen constraint tasks.
See the [r206 report](docs/research/reports/google-flights-unified-r206.md).
r134, r166, r203, and r205 remain available as frozen references so the
experimental lineage is auditable.

After checkpoint selection, r206 was run once on all 18 remaining sealed
Flights tasks. It produced the correct route/date/filter configuration on
**18/18** and passed strict visible-results verification on **13/18**. Every
strict miss had the correct submitted query but no visible result cards at the
verification boundary; no task was retried. See the
[sealed evaluation report](docs/research/reports/google-flights-r206-sealed-evaluation.md).

A later calendar-specific stress test exposed that r206 could confuse Next and
Previous on dates many months beyond the visible window. The experimental
`clm-flights-unified-r212` checkpoint replaces only the learned calendar mode
with a route-independent requested-date relation representation. On a fresh
sealed six-route set 298–328 days ahead, it submitted the correct route and
exact date on **6/6** and passed strict visible-results verification on **5/6**.
Calendar decisions averaged 6.8 ms and 128/133 required no new encoder tokens.
See the [r212 report](docs/research/reports/google-flights-r212-calendar-generalization.md).
r206 remains the broad default until r212 completes mixed-ticket and constraint
regressions.

The r206 alias refers to one served checkpoint file, rather than a chain of
LLMs. It contains the main CLM scoring weights plus small conditional
**adapters**. An adapter is a lightweight learned adjustment used for a
particular kind of state. r206 retains r166's calendar and location-autocomplete
adapters and adds r205's form and constraint adapters. The harness decides
which request format matches the visible UI, while CLM still chooses the
discrete action. No rule chooses the ticket type, airport option, calendar
movement, date, or result filter.

The reported browser evaluations do use one explicit control: after CLM chooses
`TYPE_TEXT` and the correct field, an exact-text helper supplies the city named
in the task. CLM then chooses the autocomplete option. This separates action
selection from free-form text generation and is applied consistently across
the compared checkpoints.

## Main findings

### Google Flights

Released/raw CLM completed 0/6 initial routes. Fine-tuning made the same
architecture capable of completing live searches. The main learned-calendar
suite uses six route/date pairs with three fresh-browser attempts per route.
Every policy chose its own calendar actions and exact date; all used the same
exact-text control after choosing a field.

| Learned policy | Deployment | Strict completion | Correct query | Decision latency | Task time |
| --- | --- | ---: | ---: | ---: | ---: |
| r128 | One fully shared projection | 8/18 | 12/18 | 47.5 ms | 7.84 s |
| r73 + calendar | Two checkpoint files | 17/18 | 17/18 | 53.6 ms | 7.89 s |
| r132 | One file: base + calendar adapter | 17/18 | 17/18 | 62.1 ms | 8.54 s |
| **r134** | **One file: base + calendar adapter** | **18/18** | **18/18** | **44.1 ms** | **7.44 s** |

“Correct route/date query” means the browser submitted the requested one-way
route, date, and year. “Strict completion” additionally requires visible flight
results, so a correctly submitted search can still fail while Google is loading.

r73, r128, and r132 were compared when all six routes were still unused by
their training artifacts. r134 is a later development regression on the same
suite: Vienna–Hamburg supplied its four focused repair rows, and the remaining
five routes were reused unchanged. Its 18/18 is therefore evidence that the
repair fixed the observed failure without breaking the suite, not a sealed
holdout claim. The r134 latency was measured in that later regression, so the
counterbalanced easy-calendar result and five-route comparison below are the
stronger speed checks.

r128 tested one completely shared projection head for every decision. Small
pilots were promising, but the larger matched check exposed interference:
calendar training weakened some field, autocomplete, and Search decisions.
r132 kept one endpoint and one checkpoint file while retaining the strong
general policy and storing calendar behavior as a conditional low-rank adapter.
It matches the previous two-checkpoint policy's 17/18 completion on the same
fresh routes. The systems remain distinct internally: r73 + calendar loads two
full checkpoints, while r132 loads one checkpoint with two request modes.

A later failure-driven micro-update produced **r134**, the final one-way-only
development checkpoint. Vienna–Hamburg exposed r132 opening Departure while the destination
was empty. A large repair fixed that state but regressed Oslo autocomplete, so
it was rejected. The accepted update used one conservative epoch over two
destination-before-calendar rows and two counterbalanced Search rows. It kept
fixed general held-out accuracy at 93.20% and retained the same calendar
adapter.

For mixed ticket types, **r166** was the selected predecessor and now supplies
r206's ordinary Flights base. It keeps r160's
general and learned-calendar weights and adds a small autocomplete adapter to
distinguish exact location matches from nearby or duplicate options. On a
contemporary rerun of six one-way routes, r166 passed **18/18**, versus 15/18
for r160 and 13/18 for r134 on the same current Google UI. It also passed 5/5
newly composed one-way routes.

A separate five-route round-trip pilot started every page in One way, requiring
the learned policy to switch the ticket type before filling the route and both
dates. r166 produced the correct round-trip query on **5/5** routes and passed
strictly on **4/5**. The remaining Zurich–London run submitted the correct trip
type, route, departure, and return date, but ended before visible result cards
appeared; a repeat had the same outcome. Weighted decision latency was 114.6 ms
and mean end-to-end time was 10.32 seconds. See the
[r166 report](docs/research/reports/google-flights-autocomplete-r166.md).

| Current r166 check | Strict completion | Correct query | Decision latency | Task time |
| --- | ---: | ---: | ---: | ---: |
| Matched one-way rerun | **18/18** | **18/18** | 59.6 ms | 7.86 s |
| Newly composed one-way routes | **5/5** | **5/5** | — | — |
| Round-trip pilot | **4/5** | **5/5** | 114.6 ms | 10.32 s |

The later **r206 unified checkpoint** preserves r166's ordinary policy exactly
while adding the effective r205 constraint modes to the same file. In its
promotion gate it passed **18/18** matched one-way runs at 61.9 ms per decision
and 6.76 seconds per task, **5/5** strict round trips at 121.5 ms and 9.22
seconds, and **8/8** tasks in the frozen post-training constraint audit at
83.3 ms and 8.71 seconds. It is therefore the current deployment recommendation
for all implemented Flights tasks. These remain development/regression and
frozen-audit results, not a sealed final evaluation.

For a cleaner regression check, the repair route was removed. On the other five
routes, r134 preserved r132's completion while reducing deployed decision and
task latency:

| Policy | Strict completion | Weighted decision latency | Mean task time |
| --- | ---: | ---: | ---: |
| r128 fully shared | 7/15 | **46.2 ms** | 8.22 s |
| r73 + calendar | 14/15 | 52.6 ms | 8.32 s |
| r132 | **15/15** | 61.5 ms | 8.68 s |
| **r134** | **15/15** | 47.2 ms | **7.95 s** |

A separate, previously unused immediately-visible-date route was run three
times per policy in rotated order. r73 passed 3/3 in 4.97 seconds on average,
r132 passed 1/3 in 8.04 seconds, and r134 passed 3/3 in 5.00 seconds. These are
development/regression results. The final slices were later opened once with
frozen r206 and are reported separately.

An earlier milestone used an exact calendar controller to isolate the general
browser policy; it produced 7/18 for r71, 16/18 for r73, and 18/18 for Jev.
Those numbers are historical diagnostics and are not mixed into the learned
calendar table above. Live measurements vary with Google state and result
loading, which is why protocol and date are reported with every table.

All latency figures are deployed request/response measurements at the browser
harness boundary. CLM and Chrome were co-located on the GPU host; hosted Jev
crossed the public network. They are system measurements, not kernel-only GPU
timings. Full protocols and failure analysis are in the
[r134 report](docs/research/reports/google-flights-unified-r134.md). The earlier
[r132 report](docs/research/reports/google-flights-unified-r132.md) and
[r128 report](docs/research/reports/google-flights-unified-r128.md) document
the fully shared ablation and why its small pilot did not generalize.

Prices are removed from date labels before scoring. Stable date candidates can
therefore reuse cached embeddings across routes without replacing the learned
calendar decision with a deterministic controller.

### Extended result constraints

The selected **r203** checkpoint preserves r202's general and constraint
weights, then adds a compact conditional adapter for the pre-filter flight
form. On the established six-route development set, released r196 completed
0/6, r202 completed 5/6, r203 completed **6/6**, and Jev completed 6/6. On the
five routes already completed by r202, r203 reduced weighted decision latency
from 106.9 to 83.7 ms and mean end-to-end time from 9.34 to 7.76 seconds.

Six additional development probes used new route/date combinations. r203
passed **5/6 strictly** and configured the requested route, date, nonstop, and
price settings on **6/6**. The remaining $450 Glasgow–Berlin run exposed no
qualifying result cards, so it failed the strict visible-results check rather
than choosing the wrong controls. The final split was still sealed at this
model-selection stage and was later opened once with frozen r206.

Maximum-price steps are derived from the live slider. If an exact requested
amount is unavailable, CLM chooses the highest selectable value that does not
exceed it (for example, $480 for a $500 request on a $30-step route). The v3
curriculum includes same-control hard negatives, requested-option relations,
and Reload recovery states. At runtime, the price candidate set is bounded to
the live endpoints and the requested threshold's local neighborhood. This cut
the typical price question from 31 to 7 candidates and reduced its cold-trace
mean from 226.7 to 152.8 ms while leaving CLM responsible for the choice. See
the [r203 report](docs/research/reports/google-flight-constraints-r203.md).

r204 then added exact-airline selection and transferred without bag-specific
training to Google's carry-on counter. r205 repaired the observed
latest-departure error: r204 opened the right Times dialog but selected the
adjacent hour on both fixed probes, while r205 passed those probes 2/2 and then
2/2 on a warm repeat. The requested hours, 12 and 18, were excluded from both
training and offline-test rows. It also retained 2/2 airline, 2/2 carry-on, and
2/2 airline-plus-nonstop-plus-price checks. The constraint split was still
sealed at this model-selection stage and was later opened once with frozen
r206; see the
[r204/r205 report](docs/research/reports/filter-generalization-r204.md).

### Verified r203 constraint demonstrations

![Porto to Geneva: nonstop only](docs/research/media/r203-porto-geneva-nonstop.jpg)

**Porto → Geneva, nonstop only.** GPU-local r203 completed the learned flow in
4.12 seconds of agent time. Raw recordings are retained outside Git.

![Bristol to Amsterdam: price and nonstop](docs/research/media/r203-bristol-amsterdam-both.jpg)

**Bristol → Amsterdam, nonstop and at most $500.** The live slider exposed $30
steps, so CLM selected $480, the highest available value below the request,
then selected nonstop. Agent time was 5.53 seconds. Raw recordings are retained
outside Git.

### Verified r134 demonstrations

[![Berlin to Prague: immediately visible date](docs/research/media/r134-berlin-prague-visible-date.jpg)](docs/research/media/r134-berlin-prague-visible-date.mp4)

**Berlin → Prague, November 5, 2026.** The requested date was already visible.
The browser portion took 5.63 seconds; end to end including setup and teardown
was 7.30 seconds. [Open the 1× MP4](docs/research/media/r134-berlin-prague-visible-date.mp4).

[![Paris to Oslo: multiple calendar advances](docs/research/media/r134-paris-oslo-multi-month.jpg)](docs/research/media/r134-paris-oslo-multi-month.mp4)

**Paris → Oslo, April 15, 2027.** CLM chose five `Next` actions before selecting
the exact date. The browser portion took 6.83 seconds; end to end was 8.87
seconds. [Open the 1× MP4](docs/research/media/r134-paris-oslo-multi-month.mp4).

Both recordings use the same r134 checkpoint, learned calendar decisions, and
the exact task-text helper described below. Neither uses a deterministic
calendar controller.

### Booking.com and Expedia transfer

Google-only r73 did not transfer directly to Booking.com development tasks.
Provider-neutral state normalization and co-training produced a useful
cross-site policy:

| Policy | Booking development | Expedia development |
| --- | ---: | ---: |
| Google-only r73 | 0/2 | — |
| Cross-site `r125 + r115` | **2/2** | **2/2** |

On the once-opened four-route evaluation set, the cross-site pair completed 2/4
planned tasks, or 2/3 tasks that reached the model; one Expedia task was stopped
by an anti-bot page before any model decision. This shows partial transfer, not
general browser reliability.

### Training ablations

- InfoNCE beat cross-entropy for the main Flights ablation: **85.6% vs. 81.4%**
  held-out exact decision accuracy.
- Qwen-27B generated **3,732** plausible incorrect actions across **1,244** real
  states. Focused accuracy rose from 95.45% to 96.73%, but task-disjoint accuracy
  stayed at 93.20%, so that gain did not reliably improve live completion.
- Candidate-status tags helped more on Expedia recovery. They describe facts
  such as `already selected` or `different value present` without encoding a
  provider-specific action plan.
- The controlled customer-support experiment confirmed that fine-tuning changes
  CLM behavior, while also exposing catastrophic forgetting and weak transfer:
  held-out row accuracy improved from 20.0% to 65.7%, but only 2/10 live tasks
  completed.

See [Results at a glance](docs/research/RESULTS.md) for the full interpretation
and links to the individual reports.

### Google Hotels and Vacation Rentals

The base Flights-retaining lodging checkpoint is
`clm-flights-lodging-r194`. It completed two Hotels-only development probes
(**14/14** locations total), completed two Vacation Rentals-only probes
(**10/10** training-absent locations), retained **6/6** on a stricter rerun of
the original mixed Hotels/Vacation Rentals development set, and passed a valid
r166-style Flights smoke test. The sealed lodging evaluation set remains
unopened at this historical r194 selection point.

r194 adds a small conditional adapter for long-horizon lodging-calendar
navigation. Stable exact-date candidates use a cacheable equality relation;
CLM still selects the observed action, but this is structured preprocessing,
not evidence that raw independent date embeddings learned arbitrary equality.
The strict fourteen-route Hotels rerun averaged roughly 58–62 ms per decision.
The fresh four-location rental probe averaged 57.2 ms
client-side and 50.4 ms inside CLM; a warm six-location rental repeat averaged
12.0 ms and 6.2 ms. The rental verifier checks the visibly selected tab rather
than trusting Google's URL flag. See the
[r194 report](docs/research/reports/google-lodging-transfer-r194.md) for
evidence and verified 1× demos.

A later systems-only pass aligned lodging recording with the Flights
continuous screencast and stopped serializing calendar actions behind property
card loading. The same r194 weights retained the checked routes: learned action
execution took 2.17 seconds for Cape Town Hotels and 3.15 seconds for a
nearby-date Savannah Vacation Rentals run; their verified 1× videos finish at
3.88 and 5.56 seconds. Ambiguous hotel/resort suggestions remain slower because
Google may redirect Vacation Rentals back to Hotels after selection.

A further effect-based calendar settle waits for the visible finite date set
rather than Google's whole mutation stream. On three cache-matched,
long-horizon Hotels routes, it retained 3/3 completion while reducing mean
agent time from 10.79 to 9.38 seconds and end-to-end time from 15.05 to 13.18
seconds. The full warm six-route Hotels regression passed 6/6 at 7.78 seconds
mean agent time. A representative final frame is retained in the lodging report;
raw recordings remain outside Git.

The `clm-flights-lodging-filters-r196` extension adds learned guest-rating and
amenity selection while retaining r194 for plain lodging searches. After the
original 12/18 negative gate, shared location/calendar/filter observation
races were repaired and a new current-UI manifest was frozen. r196 reached
**16/18 raw scheduled trials** (two zero-decision infrastructure failures),
**18/18 valid policy trials** after replacing only those invalid slots, and
**6/6** on the ordinary lodging regression. The matched r194 control passed
5/6. Property type was excluded before the new gate because Google had removed
or emptied that selector. See the
[r196 report](docs/research/reports/google-lodging-filters-r196.md).

The latest already-opened post-training audit covers ten explicit Hotels and
Vacation Rentals tasks: four plain searches, a cross-year calendar, 1–3
adults, and Spa, Free breakfast, Hot tub, Kitchen, and 4+ rating filters. With
the checkpoint unchanged and generic stale-node/form-settling races repaired,
r196 passed **10/10 strict**. This is development evidence rather than the
later frozen evaluation. See the
[task-by-task audit](docs/research/reports/google-lodging-r196-posttrain-audit-v2.md).

The original six-task sealed evaluation was then opened once. r196 passed
**5/6** overall: Hotels 3/3 and Vacation Rentals 2/3. A broader second manifest
was frozen after generic autocomplete fixes were developed on different
locations. Its development gate passed 6/6 and its fresh final split passed
**11/12**: Hotels 6/6 and Vacation Rentals 5/6. The only final miss selected the
search suggestion `baku azerbaijan continent` instead of the real geographic
option; Google's anti-bot page then triggered the surface guard. See the
[original sealed report](docs/research/reports/google-lodging-r196-sealed-evaluation.md)
and [broader generalization report](docs/research/reports/google-lodging-r196-generalization-v2.md).
After the score was frozen, the candidate classifier was tightened generically;
an explicitly post-evaluation Baku rerun and two fresh, training-absent rental
probes passed. The sealed score remains 11/12.

A new post-fix manifest was then frozen before opening. On twelve entirely new
locations, r196 configured the requested surface, location, exact dates,
adults, and filters on **12/12** and passed strict visible-results verification
on **11/12** (Hotels 6/6, Vacation Rentals 5/6). The sole strict miss had the
correct Dushanbe configuration; audit later found `Dushanbe · 1 result`, which
the plural-only verifier rejected. After correcting that generic regex, the
unchanged checkpoint passed the complete live regression **12/12 strict**. See the
[post-fix lodging evaluation](docs/research/reports/google-lodging-r196-generalization-v3.md).
For current lodging development, use **r196 for both plain and filtered
searches**; retain r194 as the simpler frozen ablation.

## How the browser policy works

The browser harness observes the current page and builds a fresh set of valid,
indexed actions:

```text
goal + browser state
        ↓
valid actions: CLICK [3], TYPE_TEXT [7], WAIT, DONE, ...
        ↓
CLM scores the candidates and selects one discrete action
        ↓
harness resolves the observed target and executes it
        ↓
new browser state → repeat
```

CLM never emits selectors, coordinates, JavaScript, or free-form browser
commands. Every target must correspond to an element observed by the harness.
The executor rechecks page freshness and clickability before mutating the page.

For `TYPE_TEXT`, the matched evaluation uses an exact-text helper after the
policy chooses the operation and correct field. The helper supplies the task's
requested city or airport text; it does not choose which field to fill. Success
is decided by an independent verifier that checks trip type, route, date, year,
and visible results. A model choosing `DONE` is never sufficient by itself.

## Repository map

```text
clm-browser-agent-research/
├── jev_ultrafast/                 # Indexed browser loop, DOM snapshot, executor
├── experiments/
│   ├── browser_eval/              # Google data, collection, replay, and live eval
│   ├── multisite_flights/         # Booking/Expedia co-training and transfer
│   ├── support_browser/           # Controlled browser-transfer benchmark
│   ├── customer_service/          # Non-browser routing control
│   └── mind2web/                  # Offline transfer diagnostic
├── research_data/                 # Selected sanitized train/test decision rows
├── research_models/               # Checkpoint aliases, sizes, and SHA-256 hashes
├── runtime_patches/                # Minimal CLM support for conditional adapters
├── docs/research/                 # Results, reports, reproduction, artifact policy
├── scripts/                       # Recording, rendering, caching, and packaging tools
└── tests/                         # Offline unit and integration tests
```

`experiments/browser_eval/` also contains named one-purpose ablations from the
research process. They are retained for auditability but are not part of the
recommended runtime. The supported paths are indexed in
[`experiments/README.md`](experiments/README.md).

## Quick start

```bash
git clone https://github.com/jatin6/clm-browser-agent-research.git
cd clm-browser-agent-research
uv sync --dev
uv run pytest
uv run ruff check .
```

The offline test suite does not call paid APIs.

For a one-way search, start a browser and use the unified r206 endpoint:

```bash
uv run python -m experiments.browser_eval.start_browser

uv run python -m experiments.browser_eval.manual_flight \
  --model clm \
  --clm-url http://127.0.0.1:8131 \
  --unified-flight-model clm-flights-unified-r206 \
  --exact-task-text-helper \
  --goal-conditioned-trip-type \
  --autocomplete-match-status \
  --autocomplete-match-mode \
  --results-evidence-gate \
  --origin Zurich --destination London --date 2026-11-14 \
  --output artifacts/manual/clm-r206-zurich-london
```

For a round trip, use `experiments.browser_eval.manual_roundtrip` with the same
r206 endpoint (`8131`) and alias,
`--goal-conditioned-trip-type`, and `--autocomplete-match-mode`. Full commands
for both paths are in the [reproduction guide](docs/research/REPRODUCE.md).

To reproduce the previous two-checkpoint policy, use port `8094` and replace
the model configuration block with:

```bash
--clm-url http://127.0.0.1:8094 \
--clm-model clm-browser-stable-incremental-r73 \
--stable-flight-state \
--clm-calendar-multitask-model clm-calendar-multitask-v1 \
--preemptive-calendar
```

The service and fine-tuning implementation come from the official
[`Contrastive-LM/CLM`](https://github.com/Contrastive-LM/CLM) project. The
released starting checkpoint and recipe are documented on the
[`CLM-v0.1-8B` model card](https://huggingface.co/Contrastive-LM/CLM-v0.1-8B).
This repository provides the browser integration, choice datasets, checkpoint
mapping, and evaluation layer.

## Data, checkpoints, and reproducibility

- `research_data/` contains the selected sanitized Google and cross-site source
  rows, plus training summaries for the supported checkpoints. r128's mixed
  dataset, r132's balanced recovery curriculum, and r134's four-row grouped
  repair are reproducible from the included Google datasets.
- `research_data/MANIFEST.sha256` verifies every included dataset and training
  summary.
- `research_models/MANIFEST.json` records checkpoint aliases, byte sizes,
  hashes, external run names, and matching datasets.
- Compact headline evaluation summaries are tracked in
  `docs/research/evidence/`, including the r134 and r166 results. Raw traces
  remain ignored because they are large and contain transient browser state.
- Model weights, raw browser traces, Chrome profiles, and embedding caches are
  excluded from Git. The artifact policy explains how they are retained and
  shared separately.
- Google and cross-site task manifests preserve train, development, evaluation,
  and final-evaluation splits. Dataset exporters reject held-out task IDs.

A fresh clone can run the offline tests, inspect the selected datasets, rebuild
the training mixtures, and verify the compact result evidence. Live r134/r166
reproduction additionally requires the separately distributed `.pt` checkpoint
files and a Qwen3-8B embedding service. Verify received weights against
`research_models/MANIFEST.json`; the repository intentionally does not download
or silently substitute them.

See [Serving](docs/research/SERVING.md),
[Reproduction](docs/research/REPRODUCE.md),
[Artifacts](docs/research/ARTIFACTS.md), and
[Checkpoints](docs/research/CHECKPOINTS.md) before running a live evaluation or
fine-tuning job.

## Jev and upstream attribution

Jev serves two roles in this work: it is a matched hosted baseline and one source
of successful teacher trajectories. The indexed-action browser loop is based on
the open-source [browser-use/jev-ultrafast](https://github.com/browser-use/jev-ultrafast)
demo and [Browser Harness](https://github.com/browser-use/browser-harness). The
core executor remains small; research-specific state normalization, data
generation, CLM routing, and evaluation live under `experiments/`.

The repository retains the upstream MIT license. CLM and Qwen weights are
external and governed by their respective licenses.
