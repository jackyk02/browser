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

## Which checkpoint should I use?

There are two final Google Flights checkpoints because they answer different
research questions:

| Checkpoint | Use it for | Why it is retained |
| --- | --- | --- |
| **`clm-browser-unified-r134`** | **One-way flight searches** | Final one-way checkpoint: 18/18 in its original development regression, with the simpler base-plus-calendar design |
| **`clm-browser-triptype-r166`** | **Round-trip searches, or experiments that mix both ticket types** | Learns the ticket-type choice and both dates; produced 5/5 correct round-trip queries (4/5 strict completion) and also retains one-way support |

Choose by task: **r134 for One way; r166 for Round trip or a mixed-ticket
evaluation**. This is a scope distinction rather than an overall ranking. In
the contemporary one-way rerun, r134 was modestly faster per decision than r166
(51.9 ms versus 59.6 ms) and had nearly identical mean task time (7.80 versus
7.86 seconds), while r166 was more accurate on that changed UI (18/18 versus
13/18). Both sets of numbers remain in the results so the tradeoff is visible.

Both aliases refer to one served checkpoint file, rather than a chain of LLMs.
Each file contains the main CLM scoring weights plus small conditional
**adapters**. An adapter is a lightweight learned adjustment used for a
particular kind of state. r134 uses one for calendars; r166 retains that
calendar behavior and adds one for location autocomplete. The harness decides
which request format matches the visible UI, while CLM still chooses the
discrete action. No rule chooses the ticket type, airport option, calendar
movement, or date.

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

For mixed ticket types, **r166** is the selected checkpoint. It keeps r160's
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
development/regression results; the final evaluation remains sealed.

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

For a one-way search, start a browser and use r134:

```bash
uv run python -m experiments.browser_eval.start_browser

uv run python -m experiments.browser_eval.manual_flight \
  --model clm \
  --clm-url http://127.0.0.1:8103 \
  --unified-flight-model clm-browser-unified-r134 \
  --preemptive-calendar \
  --exact-task-text-helper \
  --origin Zurich --destination London --date 2026-11-14 \
  --output artifacts/manual/clm-r134-zurich-london
```

For a round trip, use `experiments.browser_eval.manual_roundtrip` with the r166
endpoint (`8119`), alias `clm-browser-triptype-r166`,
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
