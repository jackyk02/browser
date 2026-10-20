# r73: verified trajectory increment and GPU-local evaluation

> Historical report from the r73 selection study. Its 16/18 result used an
> exact calendar controller to isolate the general browser policy. The current
> learned-calendar comparison and recommendation are in
> [`../RESULTS.md`](../RESULTS.md).

## Result

The focused trajectory increment improved both offline action selection and live
Google Flights completion. The selected general policy at this stage was:

```text
model string: clm-browser-stable-incremental-r73
head: browser-joint-action-stable-incremental-r73-infonce-lr1e-4/best_head.pt
adapter: --stable-flight-state
```

On the unchanged 103-row, task-disjoint development set, exact action accuracy
increased from 92.23% for r71 to 93.20% for r73. On three GPU-local seeds over
the same six manual development routes, live completion increased from 7/18 to
16/18.

| Policy | Live completion | Decisions | Weighted decision latency | Mean end-to-end |
|---|---:|---:|---:|---:|
| r71 stable policy | 7/18 (38.9%) | 480 | 90.9 ms | 7.26 s |
| r73 incremental policy | **16/18 (88.9%)** | **405** | 91.6 ms | **6.40 s** |
| Jev | **18/18 (100%)** | **346** | 260.2 ms | 8.89 s |

Per-decision latency was essentially unchanged. The end-to-end improvement came
from choosing the next useful action more often and making 15.6% fewer
decisions. Among successful r73 runs, mean end-to-end time was 6.08 seconds.

Jev remained the most reliable policy and used the fewest decisions. In this
fully matched deployment, however, every Jev decision crossed the public network
to the hosted endpoint, while Qwen3-8B and the CLM service were on the browser's
GPU host. Consequently, r73 returned deployed decisions about 2.8x faster and
finished successful tasks about 2.8 seconds sooner on average. These are matched
request/response measurements at the harness boundary, not kernel-only model
compute timings.

This remains a live pilot rather than the sealed final evaluation. Google
Flights changes between trials, and exact text/date controls were used as
described below.

## Data collected

Jev ran 27 training-split trials in fresh incognito browser contexts over nine
routes whose requested date was an actionable calendar element. Twenty passed
the independent end-to-end verifier. Only those twenty successful trajectories
were exported.

Each recorded step contains:

- the browser state;
- the full available candidate-action set;
- the selected discrete action;
- the operation type;
- the target browser element;
- the exact model request, confidence, latency, and execution history.

The export retained 242 Jev-controlled executed decisions:

| Operation | Rows |
|---|---:|
| CLICK | 125 |
| TYPE_TEXT | 40 |
| WAIT | 57 |
| DONE | 20 |

Deterministic calendar-controller decisions were excluded from the Jev export.
The same training-only origin/destination balancing used by r71 expanded the
increment to 282 rows, giving the final r73 dataset 1,559 training rows. The
103-row development file is byte-for-byte identical to r71.

The seven failed collection trials were retained as diagnostics but were not
used for training.

## Hard negatives

The joint-action format already presents every live candidate to InfoNCE. The
new successful traces therefore supply observed hard negatives rather than
invented alternatives. Examples include:

- `TYPE_TEXT Where to?` versus reopening origin, opening Departure, or typing
  into the wrong field;
- `Boston, Massachusetts` versus Boston UK, South Boston, nearby-airport
  toggles, and other close autocomplete choices;
- `WAIT` versus `DONE` while a submitted search has not yet shown flight cards.

This is the requested “correct action versus semantically similar incorrect
actions” setup, grounded in candidate menus that Google Flights actually
exposed.

## Fine-tuning

r73 used the official `CLM/train/finetune_distillation.py` choice path:

- frozen Qwen3-8B encoder;
- CLM scoring head updated from r71;
- hard labels;
- InfoNCE;
- batch size 16, learning rate 1e-4;
- validation-selected checkpoint, best at epoch 4;
- evaluation and final-evaluation tasks excluded from training.

| Metric | r71 initialization | r73 selected checkpoint |
|---|---:|---:|
| Internal validation exact action | 94.23% | **97.44%** |
| Fixed held-out exact action | 92.23% | **93.20%** |

Training took 0.64 minutes after reusing the existing embedding cache and
embedding 247 new unique texts.

## Live generalization checks

The three-seed matched set used Nice–Vienna, Valencia–Warsaw, Prague–Athens,
Bordeaux–Milan, Brussels–Edinburgh, and Porto–Copenhagen. r73 passed 5/6, 6/6,
and 5/6 across the three seeds. r71 passed 5/6, 1/6, and 1/6.

A separate first-pass probe used six routes absent from both the new collection
batch and the matched pilot:

| Policy | First-pass completion | Decisions | Mean end-to-end |
|---|---:|---:|---:|
| r71 | 0/6 | 164 | 6.98 s failure time |
| r73 | **5/6** | **120** | **6.53 s** |

r73 correctly completed Geneva–London, Berlin–Lisbon, Helsinki–Paris,
Munich–Madrid, and Oslo–Dublin. Amsterdam–Rome had the correct route, date,
year, and search page but no visible result cards at verification time; an
immediate retry passed in 5.84 seconds. This was result-loading variance rather
than a wrong route action.

The older r63 joint policy completed 4/6 on one contemporaneous matched seed,
at 119.8 ms per decision and 8.80 seconds mean end-to-end. Because live Google
state varies, the three-seed r71/r73 comparison is the more reliable ablation.

The matched Jev control used the same six routes, three seeds, fresh browser
contexts, text helper, exact calendar controller, GPU-hosted Chrome, and verifier
as r71/r73. It passed 6/6 in every seed. Its temporary API credential was deleted
from both the Mac and GPU host immediately after the run.

The earlier collection batch remains a useful separate Jev reference on nine
training routes: 20/27 verified, 93.0 ms per decision and 4.03 seconds mean
end-to-end among successes. Its lower latency reflects a different caller-to-
endpoint network path and should not be mixed with the matched GPU-host result.

## What changed in the policy

The main gain is at the post-origin stage. In a representative Valencia state,
r71 selected Departure after choosing the origin, skipped the destination, and
failed. r73 selected `TYPE_TEXT Where to?`, chose Warsaw, and finished the
search.

The remaining learned-policy weakness is narrower. Brussels–Edinburgh failed
in two r73 seeds because the model still opened Departure after selecting the
origin. It passed in the other seed. More diverse successful post-origin
states, especially ones where the destination field has a small margin over
Departure, are the highest-value next data.

## Experimental controls and unchanged code

The core `jev_ultrafast` browser harness was not modified. Changes are confined
to the experiment and dataset layer.

The policy chose the operation and browser target. After it chose a text field,
the exact task-text helper supplied the route string. The deterministic calendar
controller clicked the requested date. These controls isolate the browser-action
policy; they are not learned CLM capabilities. Success was awarded only by the
independent verifier after matching one-way travel, origin, destination, date,
year, and visible flight results.

## Evidence

- Collected traces: `artifacts/trajectories/jev-r73-visible-calendar/`
- Export summary: `artifacts/datasets/jev-visible-calendar-r73/summary.json`
- Dataset manifest: `artifacts/datasets/clm-joint-action-stable-incremental-r73/fit-all/all/manifest.json`
- Training summary: `artifacts/training/2026-10-10-r73/finetune_summary.json`
- Three-seed results: `artifacts/evaluations/2026-10-10-r73-study/2026-10-10-r73-multiseed/summary.json`
- Matched Jev results: `artifacts/evaluations/2026-10-10-r73-study/2026-10-10-r73-jev-multiseed/summary.json`
- Fresh-route results: `artifacts/evaluations/2026-10-10-r73-study/2026-10-10-r73-fresh-generalization/summary.json`
