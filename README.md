# Fine-tuning CLM for browser decisions

This repository studies a narrow question: **can a contrastive language model
learn to choose browser actions quickly enough to drive real, multi-step web
tasks?**

The main environments are Google Flights, Google Hotels, and Google Vacation
Rentals. A shared browser harness converts the live page into a compact state
and a finite menu of executable actions. CLM scores that menu; the harness
executes the selected action and observes the next page.

The project includes the complete research loop: verified trajectory
collection, success-only dataset export, CLM fine-tuning over a frozen
Qwen3-8B encoder, live browser evaluation, independent verification, caching,
and comparisons with Jev, Baseten Elephant-1, Qwen, OpenAI Decisions, and Gemini.

## Headline results

Fine-tuned CLM passed all 18 Flights searches and all 12 lodging searches
in the regression suite. See the [combined results](docs/research/BLOG_DRAFT.md#all-30-travel-tasks)
for all ten models.

### Google Flights

| Model | Success rate | Mean decision latency | Mean attempt time |
| --- | ---: | ---: | ---: |
| **Fine-tuned CLM r206** | **100% (18/18)** | **29.9 ms** | **8.47 s** |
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
| **Fine-tuned CLM r196** | **100% (12/12)** | **7.6 ms** | **17.34 s** |
| Released CLM | 75% (9/12) | 6.6 ms | 23.48 s |
| Jev | 33.3% (4/12) | 264.6 ms | 29.66 s |
| Baseten Elephant-1 | 66.7% (8/12) | 416.9 ms | 17.54 s |
| Qwen3-8B | 0% (0/12) | 1,171.9 ms | 29.61 s |
| Qwen3.8-27B | 75% (9/12) | 1,107.2 ms | 32.50 s |
| Qwen4-35B-A3B (FP8) | 83.3% (10/12) | 251.6 ms | 15.31 s |
| OpenAI Decisions | 50% (6/12) | 166.1 ms | 14.07 s |
| Gemini Decision 1 | 91.7% (11/12) | 195.5 ms | 13.94 s |
| Gemini Decision 2 | 41.7% (5/12) | 160.8 ms | 9.22 s |

The fine-tuned CLM scores come from reruns after we fixed three issues in browser
execution and verification. The weights stayed the same. The tables combine
separate runs. Both Gemini models received the same calendar hint.

Mean decision latency counts each model request once. Mean attempt time
includes the browser work and verification, including failed attempts.

![Verified task success and mean decision latency for Flights and lodging](docs/research/media/flights-lodging-pareto.png)

Higher means more tasks passed. Farther left means faster decisions.
The dashed line marks the best success rate available at each latency budget.

![Combined results for all 30 travel tasks](docs/research/media/travel-pareto-combined.png)

### Why the Flights average is 8.47 seconds

The aggregate combines three very different workloads. Simple near-date
one-way searches are the 3–4 second path visible in the demos; long calendar
traversals and result filters require more sequential browser mutations.

| Flights slice | Success rate | Learned agent loop | Verified end to end |
| --- | ---: | ---: | ---: |
| Near-date one way | **100% (6/6)** | **3.80 s mean** (3.53–3.99) | 5.62 s mean (5.32–6.04) |
| Long-horizon one way | **100% (6/6)** | 8.38 s mean (7.36–11.36) | 10.32 s mean (9.22–12.98) |
| Nonstop/price filters | **100% (6/6)** | 7.55 s mean (5.95–8.69) | 9.47 s mean (7.61–10.74) |

“Learned agent loop” is the model-and-browser interaction seen in a demo.
“Verified end to end” additionally includes browser setup, result settling,
and independent final verification. Averaging all 18 verified totals produces
8.47 seconds; it does not mean a normal near-date search takes 8.47 seconds.

![Distribution of r206 task times](docs/research/media/r206-flight-time-distribution.svg)

Read the [matched comparison](docs/research/reports/matched-browser-baselines.md)
and the [post-diagnosis regression](docs/research/reports/perfect-regression-20261105.md)
for the exact protocols and evidence.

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

The policies are fine-tuned CLM scoring heads over a frozen Qwen3-8B encoder.
The selected checkpoints store a general policy plus small conditional adapters
for recognizable action spaces such as calendars, autocomplete menus, or
result filters. An adapter is a learned scoring update inside the same served
checkpoint, not a second language model or another network request.

CLM chooses the operation, field, autocomplete option, ticket type, calendar
movement, exact date, filter, Search, WAIT, and DONE actions. One explicit
evaluation control remains: after CLM chooses `TYPE_TEXT` and the correct
field, an exact-text helper supplies the city or location from the task. CLM
still chooses the matching autocomplete result. No deterministic calendar is
used in the current evaluations.

Success is determined independently from the final page. Choosing `DONE` is
never enough by itself.

## Current checkpoints

| Alias | Use |
| --- | --- |
| **`clm-flights-unified-r206`** | Current one-way, round-trip, and implemented Flights-constraint policy |
| **`clm-flights-lodging-filters-r196`** | Current Hotels and Vacation Rentals policy, including Pool, Free Wi-Fi, and 4+ rating |
| `clm-flights-unified-r212` | Experimental long-horizon calendar candidate |

`r206` passed its promotion gates at 18/18 matched one-way, 5/5 strict
round-trip, and 8/8 frozen constraint tasks. `r196` is the selected lodging
checkpoint. Earlier checkpoints are kept as frozen ablations and are listed in
the [checkpoint registry](docs/research/CHECKPOINTS.md).

Model weights are distributed separately; hashes and expected aliases are
recorded in the registry and `research_models/MANIFEST.json`.

## What the experiments taught us

1. **Zero-shot behavior was domain-dependent.** Released CLM blocked
   immediately on all 18 matched Flights tasks, but completed 9/12 lodging
   tasks before fine-tuning.
2. **Verified successful trajectories were enough to teach the browser flow.**
   Training data came from successful Jev and Qwen teacher runs, and evaluation
   task IDs were rejected by the exporters.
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
6. **System bugs can look like model failures.** Result settling, a React
   range-control commit, and a singular `1 result` verifier case accounted for
   the final three regression misses. The historical one-pass scores remain in
   the reports rather than being silently rewritten.

The [research results](docs/research/RESULTS.md) contain the full checkpoint
lineage, ablations, and failure analyses.

## Repository map

```text
clm-browser-agent-research/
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

Example Flights run:

```bash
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
  --output artifacts/manual/r206-zurich-london
```

See the [reproduction guide](docs/research/REPRODUCE.md) for round trips,
constraints, lodging, trajectory export, data conversion, and exact training
arguments. See the [serving guide](docs/research/SERVING.md) for model aliases,
ports, the runtime patch, and health checks.

## Research boundaries

- The 18/18 and 12/12 results are post-diagnosis regressions, not untouched
  final estimates.
- The matched first-pass tables are stronger comparative evidence and are kept
  separate from later fixes.
- Cache-warm, co-located CLM latency is not a pure model-compute comparison
  against a hosted API.
- Google UI behavior changes over time; every result report records its task
  manifest, date, verifier, and checkpoint.
- Booking.com and Expedia co-training improved offline transfer but did not yet
  produce a defensible live cross-site result because the provider surfaces
  were unstable or challenged the experiment browser.

## Project write-ups

- [Shareable project summary](docs/research/PROJECT_SUMMARY.md)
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
