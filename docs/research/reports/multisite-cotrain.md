# Booking.com and Expedia co-training pilot

Date: 2026-10-14

> **Live update (2026-10-16):** after fixing the provider-neutral calendar
> handoff and animation settling, the co-trained pair independently submitted
> both Booking development queries (2/2), while the Google-only control
> submitted neither (0/2). See `2026-10-16-multisite-live-development.md`.

## Outcome

Co-training produced a real offline transfer gain without reducing Google Flights decision accuracy. It did **not** yet produce a defensible cross-site live-completion result: Expedia blocks the experiment browser before the agent can act, while Booking's animated, duplicated calendar accessibility tree still causes unstable live execution.

The new checkpoints are experiment candidates, not replacements for the accepted Google Flights pair:

- general browser candidate: `clm-browser-multisite-r112`;
- calendar candidate: `clm-calendar-multisite-r115`;
- accepted Google Flights deployment remains `clm-browser-stable-incremental-r73` + `clm-calendar-multitask-v1`.

The sealed Booking/Expedia `eval` tasks were not opened.

## Data

The matched task file contains six train, two development, and two sealed evaluation routes per provider. Jev produced:

- 11/12 verified train query submissions: six Booking and five Expedia;
- 4/4 verified development query submissions;
- 0 strict visible-result completions because the providers blocked or replaced the result page after submission.

For training, a row was accepted only up to the first independently verified result URL containing the requested one-way route and date. Post-submit challenge loops were discarded. Booking's unreliable live autocomplete required a public URL that prefilled only origin and destination; the date and Search action remained agent-controlled. Expedia trajectories covered the full form.

The general co-training set retained all 1,559 Google Flights rehearsal rows and added 188 weighted cross-site rows per copy: 52 Booking and 136 Expedia rows after excluding dense calendars. The separate calendar set retained all 10,925 original Google calendar rows and added 294 provider calendar-stage rows per copy, for 12,101 total training rows at fourfold cross-site weight.

## General browser head

Matched deployed replay on 119 task-disjoint development decisions:

| Provider | r73 correct | r112 correct | Change |
|---|---:|---:|---:|
| Google Flights | 96/103 (93.20%) | 96/103 (93.20%) | no regression |
| Booking.com | 2/4 (50.00%) | 4/4 (100.00%) | +50.00 points |
| Expedia | 0/12 (0.00%) | 7/12 (58.33%) | +58.33 points |
| **Combined** | **98/119 (82.35%)** | **107/119 (89.92%)** | **+7.57 points** |

`r112` was initialized from `r73` and trained with the official choice fine-tuning path, a frozen Qwen3-8B encoder, hard-label InfoNCE, an 8,192-token limit, and the complete Google rehearsal set.

## Calendar head

The provider adapter maps semantically identical controls into the existing compact calendar vocabulary: `Next month` to `Next`, ISO-labelled days to full dates, and duplicated Booking gridcell/checkbox pairs to one executable day. It removes no task-relevant choice.

The final preservation-aware update, `r115`, was initialized from `clm-calendar-multitask-v1`. It used the same 8,192-token encoder configuration and distilled the accepted head's exact-date behavior while learning cross-site stages.

| Calendar test | Initial v1 | r115 |
|---|---:|---:|
| Combined fixed holdout | 727/774 (93.93%) | 730/774 (94.32%) |
| Calendar-stage question | 97.73% | 100.00% |
| Exact-date target question | 93.70% | 93.97% |
| Cross-site development stages | 9/10 (90.00%) | 10/10 (100.00%) |
| Cross-site exact tasks | 3/4 | 4/4 |

An ordinary update without preservation improved stage choice but reduced exact-date accuracy. That checkpoint was rejected; `r115` is the preservation-aware result.

## Live findings

- The original two-head Flights policy did not submit either Booking development query and could not start Expedia because the page was already an anti-bot challenge.
- The co-trained general head correctly learned the stored Booking and Expedia form states.
- Live Booking remained unstable around month animation. Booking exposes every date twice and temporarily replaces the date grid; without a settled grid, the policy can oscillate between adjacent months.
- Expedia could not be evaluated live after training because the established local browser profile was challenged before the first decision. This is an environment limitation, not evidence of model success or failure.
- Therefore the honest live result is **no verified CLM cross-site completion yet**. The offline result demonstrates learned transfer, while live execution remains the next gate.

## Next experiment

Collect fresh successful trajectories through a browser environment that can reach both providers' result pages, then rerun the same task-disjoint development set with a stable provider-neutral calendar representation. Promote `r112`/`r115` only if they preserve the Google Flights pilot and independently submit Booking and Expedia queries. Keep the four final evaluation routes sealed until then.

## Evidence

- tasks: `experiments/multisite_flights/tasks.json`
- trajectory/export code: `experiments/multisite_flights/runner.py`, `export_submitted.py`
- co-training builders: `build_cotrain_dataset.py`, `build_calendar_cotrain_dataset.py`
- general dataset: `artifacts/multisite-flights/datasets/cotrain-r1/all/`
- calendar dataset: `artifacts/multisite-flights/datasets/calendar-cotrain-r1/all/`
- deployed replays: `artifacts/multisite-flights/evaluations/r73-combined-dev.summary.json`, `r112-combined-dev.summary.json`
- focused calendar replays: `calendar-v1-multisite-dev.summary.json`, `calendar-r115-multisite-dev.summary.json`
- training summaries: `artifacts/multisite-flights/training/r112/`, `artifacts/multisite-flights/training/r115/`
- verification: 136 targeted tests passed.
