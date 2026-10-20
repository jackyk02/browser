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
[reproduction guide](docs/research/REPRODUCE.md), and
[serving guide](docs/research/SERVING.md), and
[checkpoint registry](docs/research/CHECKPOINTS.md) contain the concise record
of the experiments.

## Main findings

### Google Flights

Released/raw CLM did not complete the initial six-route pilot. Fine-tuning made
the same architecture useful as a browser policy. In the clearest matched
development study:

| Policy | Verified completion | Mean decision latency | Mean task time |
| --- | ---: | ---: | ---: |
| Earlier fine-tuned CLM, r71 | 7/18 | 90.9 ms | 7.26 s |
| **Fine-tuned CLM, r73** | **16/18** | **91.6 ms** | **6.40 s** |
| Jev baseline | **18/18** | 260.2 ms | 8.89 s |

These are deployed harness-boundary measurements. CLM and the browser were
co-located on the GPU host, while Jev used its hosted endpoint, so this is a
system comparison rather than a kernel-only model benchmark.

Dense calendar states were the largest recurring latency and accuracy problem.
The current Google setup uses two learned CLM heads over the same encoder:

- `clm-browser-stable-incremental-r73` handles ticket type, route fields,
  autocomplete, Search, WAIT, and DONE;
- `clm-calendar-multitask-v1` handles calendar navigation, exact date choice,
  confirmation, and calendar waits.

Prices are removed from date labels before scoring. Stable date candidates can
therefore reuse cached embeddings across routes without replacing the learned
calendar decision with a deterministic controller.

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

For a live run, start a browser and point the runner at a CLM service containing
the checkpoint aliases listed above:

```bash
uv run python -m experiments.browser_eval.start_browser

uv run python -m experiments.browser_eval.manual_flight \
  --model clm \
  --clm-url http://127.0.0.1:8094 \
  --clm-model clm-browser-stable-incremental-r73 \
  --stable-flight-state \
  --clm-calendar-multitask-model clm-calendar-multitask-v1 \
  --exact-task-text-helper \
  --origin Zurich --destination London --date 2026-11-14 \
  --output artifacts/manual/clm-zurich-london
```

The service and fine-tuning implementation come from the official
[`Contrastive-LM/CLM`](https://github.com/Contrastive-LM/CLM) project. The
released starting checkpoint and recipe are documented on the
[`CLM-v0.1-8B` model card](https://huggingface.co/Contrastive-LM/CLM-v0.1-8B).
This repository provides the browser integration, choice datasets, checkpoint
mapping, and evaluation layer.

## Data, checkpoints, and reproducibility

- `research_data/` contains the selected sanitized Google and cross-site
  train/test rows used by the four supported checkpoints.
- `research_data/MANIFEST.sha256` verifies every included dataset and training
  summary.
- `research_models/MANIFEST.json` records checkpoint aliases, byte sizes,
  hashes, external run names, and matching datasets.
- Model weights, raw browser traces, Chrome profiles, and embedding caches are
  excluded from Git. The artifact policy explains how they are retained and
  shared separately.
- Google and cross-site task manifests preserve train, development, evaluation,
  and final-evaluation splits. Dataset exporters reject held-out task IDs.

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
