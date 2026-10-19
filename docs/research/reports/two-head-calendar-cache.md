# Two-head CLM Flights system with calendar caching

Date: 2026-10-14

## Architecture

The runtime has exactly two learned CLM checkpoints over one shared frozen Qwen3-8B encoder:

1. `clm-browser-stable-incremental-r73` handles the general browser flow.
2. `clm-calendar-multitask-v1` handles calendar navigation, settle waits, confirmation, and exact-date selection.

The calendar checkpoint is multitask: it scores a compact calendar-stage question and, only when a requested date is visible, an exact-date question. These can require two requests to the same checkpoint; they are not separate heads. The task text helper remains an experiment control that supplies the literal city after r73 selects a text field.

## Offline calendar result

The v1 checkpoint used for the verified recordings achieved:

- calendar stage: 34/34 held-out decisions (100%);
- requested-date-disjoint exact selection: 684/730 (93.7%);
- combined: 718/764 (94.0%).

An experimental v2 recovery update added learned wait/retry states after date clicks. It reached 94.8% combined held-out accuracy and 94.5% exact-date accuracy, but did not fix the long-navigation live loops, so it is not claimed as a live improvement.

## Cache

The deployed cache was prewarmed with:

- 17,576 three-letter airport codes;
- 1,826 individual dates from 2026-01-01 through 2030-12-31;
- 1,826 requested-date query vectors;
- the five fixed calendar-stage actions.

In a fully warm instrumented repeat, all five calendar decisions reported zero encoder input tokens. Client/server timings were:

| Calendar step | Client | CLM server |
|---|---:|---:|
| Next month | 4 ms | 1.0 ms |
| Wait | 5 ms | 1.5 ms |
| Select exact date (stage + exact request) | 9 ms | 2.0 ms |
| Confirm | 3 ms | 0.5 ms |
| Wait | 5 ms | 1.1 ms |

Mean calendar latency in that fully warm trace was 5.2 ms client-side and 1.22 ms in the CLM service. A new compact calendar state still needs Qwen once; repeated route-independent states and the finite exact-date query are cache hits.

## Corrected six-route rerun

The fresh matched rerun used the same two checkpoints for every route. A narrow model-neutral executor fix lets a selected calendar control be rebound by its unique semantic identity when Google's live calendar replaces or moves the DOM node between prediction and click. The model still chooses the operation and target; the executor does not choose a date.

| Route | Route/date submitted | Visible-results verification | Decisions | Mean decision | Agent time | Full measured time |
|---|---:|---:|---:|---:|---:|---:|
| Nice to Vienna | Yes | Pass | 19 | 126 ms | 6.675 s | 8.010 s |
| Porto to Copenhagen | Yes | Pass | 27 | 83 ms | 11.822 s | 13.172 s |
| Prague to Athens | Yes | Pass | 29 | 99 ms | 12.649 s | 14.106 s |
| Valencia to Warsaw | Yes | Pass | 19 | 159 ms | 7.293 s | 8.761 s |
| Zurich to London | Yes | Google error | 23 | 98 ms | 8.732 s | 11.660 s |
| San Francisco to London | Yes | Google error | 24 | 86 ms | 9.620 s | 12.548 s |

The learned browser policy submitted the correct one-way route and exact date on **6/6** routes. The original strict verifier passed **4/6** because it additionally requires visible flight cards. The other two final pages independently showed the correct route/date but Google's page reported `No results returned. Oops, something went wrong. Reload.` They are recorded as Google result-service errors rather than strict passes.

Across all 141 decisions:

- pooled decision latency: **105 ms mean, 74 ms median**;
- calendar decisions: **60 ms mean, 45 ms median**;
- general r73 decisions: **124 ms mean, 85 ms median**;
- mean agent time: **9.47 s**;
- mean full measured time: **11.38 s**.

The longer January routes required four calendar advances and safe carousel settling. Prices were removed from the model-visible calendar state and were not awaited. The remaining non-model delay is browser interaction, calendar animation, autocomplete, and Google result-page loading.

## Videos

- `artifacts/recordings/2026-10-14-two-head/nice-vienna-v2.mp4` — 5.37 s at 1x
- `artifacts/recordings/2026-10-14-two-head/valencia-warsaw-v2.mp4` — 6.33 s at 1x

Both are fresh, independently verified recordings from the same two-head system. They use the exact city-text experiment helper and no deterministic calendar controller or additional specialist checkpoints.

## Evidence

- v1 training: `artifacts/training/2026-10-14-calendar-multitask-v1/finetune_summary.json`
- v2 recovery training: `artifacts/training/2026-10-14-calendar-multitask-v2/finetune_summary.json`
- v2 prewarm: `artifacts/benchmarks/two-head-v2-prewarm.json`
- fresh matched traces: `artifacts/evaluations/2026-10-14-two-head-rerun-final/`
- fresh recordings: `artifacts/recordings/2026-10-14-two-head/`
- instrumented cache trace: `artifacts/evaluations/2026-10-14-two-head-v1-instrumented/nice-vienna/result.json`
