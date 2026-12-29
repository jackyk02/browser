# CLM Travel

**One checkpoint chooses browser actions across Google Flights, Hotels and
Vacation Rentals.** At each step, the browser lists the actions available on
the page. A contrastive language model (CLM) ranks those choices, the browser
executes one, and the process repeats until we can verify the results.

## Headline results

CLM Travel V4 completed **30/30 searches** on our development regression
suite, up from 9/30 with released CLM. V4 averaged **27.7 ms per decision**
and **9.47 s per verified search**. The earlier pair of specialist models
also completed 30/30, averaging 23.2 ms per decision and 12.02 s per search.

We used the first scorable attempt for each task. Of 48 V4 attempts, 16 hit
a Google results error and two hit a traffic check. We retried only those
interruptions. Earlier runs informed training and browser fixes, so these
scores measure repeat performance on familiar tasks.

[All 11 systems](docs/research/BLOG_DRAFT.md#all-30-travel-tasks) ·
[Scoring and timing](docs/research/RESULTS.md#clm-travel-v4) ·
[All 30 prompts and 48 attempts](docs/research/evidence/travel-v4-regression.json)

### Google Flights

| Model | Success rate | Mean decision latency | Mean attempt time |
| --- | ---: | ---: | ---: |
| **CLM Travel V4** | **100% (18/18)** | **29.1 ms** | **8.26 s** |
| Flights specialist r206 | 100% (18/18) | 29.9 ms | 8.47 s |
| Released CLM | 0% (0/18) | 47.4 ms | 1.78 s |
| Jev | 94.4% (17/18) | 249.6 ms | 11.75 s |
| Baseten Elephant-1 | 94.4% (17/18) | 491.7 ms | 15.12 s |
| Qwen3-8B | 0% (0/18) | 1,264.2 ms | 31.37 s |
| Qwen3.8-27B | 88.9% (16/18) | 1,150.1 ms | 25.85 s |
| Qwen4-35B-A3B (FP8) | 77.8% (14/18) | 247.4 ms | 9.46 s |
| OpenAI Decisions | 72.2% (13/18) | 174.4 ms | 10.14 s |
| Gemini Decision 1 | 55.6% (10/18) | 224.0 ms | 8.81 s |
| Gemini Decision 2 | 55.6% (10/18) | 154.1 ms | 5.91 s |

### Google Hotels and Vacation Rentals

| Model | Success rate | Mean decision latency | Mean attempt time |
| --- | ---: | ---: | ---: |
| **CLM Travel V4** | **100% (12/12)** | **24.5 ms** | **11.28 s** |
| Lodging specialist r196 | 100% (12/12) | 7.6 ms | 17.34 s |
| Released CLM | 75% (9/12) | 6.6 ms | 23.48 s |
| Jev | 33.3% (4/12) | 264.6 ms | 29.66 s |
| Baseten Elephant-1 | 66.7% (8/12) | 416.9 ms | 17.54 s |
| Qwen3-8B | 0% (0/12) | 1,171.9 ms | 29.61 s |
| Qwen3.8-27B | 75% (9/12) | 1,107.2 ms | 32.50 s |
| Qwen4-35B-A3B (FP8) | 83.3% (10/12) | 251.6 ms | 15.31 s |
| OpenAI Decisions | 50% (6/12) | 166.1 ms | 14.07 s |
| Gemini Decision 1 | 91.7% (11/12) | 195.5 ms | 13.94 s |
| Gemini Decision 2 | 41.7% (5/12) | 160.8 ms | 9.22 s |

Decision latency measures the time to choose one browser action. Some choices
require two model calls. Search time includes the browser and final checks.
The tables compare separate runs with differences in prompts, browser code
and service setup. Both Gemini models received the same calendar hint.

![Verified task success and mean decision latency for Flights and lodging](docs/research/media/flights-lodging-pareto.png)

Higher means more tasks passed. Farther left means faster decisions.
The dashed line marks the best success rate available at each latency budget.

![Combined results for all 30 travel tasks](docs/research/media/travel-pareto-combined.png)

### Where the time goes

A nearby date can be visible as soon as the calendar opens. Later dates and
result filters require more browser updates between decisions. Each dot below
represents a complete search, including the final verification.

| V4 search type | Verified | Mean decision | Mean end to end |
| --- | ---: | ---: | ---: |
| Near-date one way | 6/6 | 30.8 ms | 4.04 s |
| Long-horizon one way | 6/6 | 22.5 ms | 10.64 s |
| Nonstop or price filters | 6/6 | 34.8 ms | 10.09 s |
| Hotels | 6/6 | 24.6 ms | 10.61 s |
| Vacation rentals | 6/6 | 24.4 ms | 11.95 s |

![V4 time to verified results across 30 searches](docs/research/media/v4-time-distribution.svg)

## How the system works

```text
natural-language goal
        +
live DOM/accessibility state
        |
        v
browser harness -> finite executable action menu
        |                     |
        |                     v
        |              cached action embeddings
        |                     |
        +--> CLM state/action scoring
                              |
                              v
                 operation + indexed target
                              |
                              v
                    browser execution
                              |
                              v
                  independent verification
```

At every executed step the trajectory collector records:

- the browser state;
- every available candidate action;
- the selected discrete action;
- the operation type; and
- the target browser element.

The model never emits selectors or executable code. It chooses from actions
that the harness can actually perform, such as `CLICK:17`, `TYPE_TEXT:8`,
`WAIT`, or `DONE`. After the mutation, the next request contains the newly
observed page—even when the URL did not change.

## What is learned, and what is controlled

V4 uses a frozen Qwen3-8B encoder to turn each browser state and candidate
action into vectors. A single pair of learned projections scores actions
across all three sites. The browser changes the menu to match the screen.
The same weights handle the search form, autocomplete, calendar and filters.

The harness supplies the literal city or location after the model chooses
a field to type in. For lodging, it labels which visible dates match the
request. CLM chooses among the offered actions. A separate verifier checks
the resulting page for the requested settings and matching results.
The search stops before booking.

## Checkpoints

| Checkpoint | Role |
| --- | --- |
| **`clm-travel-shared-v4`** | Default for Google travel searches. One set of weights for Flights, Hotels and Vacation Rentals. |
| `clm-flights-unified-r206` | Earlier Flights specialist. Its separate round-trip test passed 5/5. |
| `clm-flights-lodging-filters-r196` | Earlier lodging specialist for Hotels and Vacation Rentals. |
| `clm-flights-unified-r212` | Experimental long-horizon calendar variant. |

The 30-task V4 suite covers 18 **one-way** flights and 12 stays.
Round-trip results belong to separate experiments.
See the [checkpoint registry](docs/research/CHECKPOINTS.md) for the model history.

## What the experiments taught us

1. **Zero-shot behavior was domain-dependent.** Released CLM blocked
   immediately on all 18 matched Flights tasks, but completed 9/12 lodging
   tasks before fine-tuning.
2. **From demonstrations to a shared policy.** Verified Jev and Qwen runs
   helped train the specialists. We then trained one policy to imitate their
   choices and added examples of partially filled forms and date menus.
   The first shared model scored 26/30. V4 reached 30/30 after both training
   and browser changes.
3. **Offline accuracy did not reliably predict completion.** Small errors
   compound across autocomplete, calendars, filters, Search, and loading
   states. The customer-support transfer experiment improved held-out row-exact
   accuracy from 20.0% to 65.7%, yet completed only 2/10 live tasks.
4. **Hard negatives helped the decisions they targeted, not broad transfer.**
   Qwen-27B generated 3,732 plausible wrong actions over 1,244 real states.
   Focused replay accuracy rose from 95.45% to 96.73% with no focused
   regressions, while task-disjoint accuracy stayed at 93.20% and live
   completion did not improve.
5. **Caching changes the latency profile.** Prices are removed from calendar
   labels, and stable airport, date, and common-action embeddings are reused.
   Repeated decisions can return in a few milliseconds, but every browser
   mutation still creates a new state that may require encoding.
6. **The browser can hide the right choice.** A price slider could reset
   after a page update, and switching to Vacation Rentals could leave the
   old Hotels input in view. The runner now reads the current slider value
   and refreshes the form after switching tabs.

The [research results](docs/research/RESULTS.md) contain the full checkpoint
lineage, ablations, and failure analyses.

## Repository map

```text
browser/
├── jev_ultrafast/             # Small DOM -> indexed actions -> execution loop
├── experiments/
│   ├── browser_eval/          # Google Flights collection, training and evaluation
│   ├── google_flight_constraints/
│   ├── google_lodging/        # Hotels and Vacation Rentals
│   ├── multisite_flights/     # Booking.com / Expedia transfer experiments
│   ├── support_browser/       # Controlled cross-domain browser experiment
│   └── customer_service/      # Non-browser routing control
├── research_data/             # Sanitized selected datasets and training summaries
├── research_models/           # Checkpoint manifest; no model weights
├── runtime_patches/           # Small adapter-aware CLM runtime patch
├── docs/research/             # Results, evidence, reports and reproduction guides
└── tests/
```

Raw browser traces, recordings, profiles, model weights, credentials, and
embedding caches are intentionally excluded from Git.

## Quick start

```bash
uv sync --dev
cp .env.example .env
uv run browser-harness --doctor
uv run pytest
```

Jev requires `TYPESAFE_API_KEY`. CLM runs require an upstream-compatible CLM
service with the model aliases above. The official
[`Contrastive-LM/CLM`](https://github.com/Contrastive-LM/CLM) project supplies
the server and fine-tuning script; this repository supplies the browser
integration, datasets, adapters, and evaluation code.

The example below uses the default V4 policy.

```bash
uv run python -m experiments.browser_eval.manual_flight \
  --model clm \
  --clm-url http://127.0.0.1:8131 \
  --origin Zurich --destination London --date 2027-06-14 \
  --output artifacts/manual/v4-zurich-london
```

See the [reproduction guide](docs/research/REPRODUCE.md) for round trips,
constraints, lodging, trajectory export, data conversion, and exact training
arguments. See the [serving guide](docs/research/SERVING.md) for model aliases,
ports, the runtime patch, and health checks.

## Research boundaries

- The [historical matched comparison](docs/research/reports/matched-browser-baselines.md)
  uses a common browser setup. The broader tables above include later runs.
- Calendar training covered dates in 2026–2030, including those in this suite.
- Cache-warm, co-located CLM latency is not a pure model-compute comparison
  against a hosted API.
- Google UI behavior changes over time; every result report records its task
  manifest, date, verifier, and checkpoint.
- Booking.com and Expedia co-training improved offline transfer but did not yet
  produce a defensible live cross-site result because the provider surfaces
  were unstable or challenged the experiment browser.

## Project write-ups

- [Blog-post draft](docs/research/BLOG_DRAFT.md)
- [Research guide](docs/research/README.md)
- [Results](docs/research/RESULTS.md)
- [Reproduction](docs/research/REPRODUCE.md)
- [Checkpoint registry](docs/research/CHECKPOINTS.md)
- [Artifact policy](docs/research/ARTIFACTS.md)

## Attribution

The browser protocol and indexed action executor are based on
[`browser-use/jev-ultrafast`](https://github.com/browser-use/jev-ultrafast).
The model, serving stack, and fine-tuning recipe come from
[`Contrastive-LM/CLM`](https://github.com/Contrastive-LM/CLM) and the
[`CLM-v0.1-8B` model card](https://huggingface.co/Contrastive-LM/CLM-v0.1-8B).
The original harness remains deliberately small; site-specific normalization,
training, routing, and evaluation live under `experiments/`.
