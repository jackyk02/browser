# Results at a glance

## Google Flights

### Current result

`clm-browser-unified-r134` is the recommended Google Flights development
checkpoint. It is one checkpoint file containing a retained general scoring
path and a small conditional calendar adapter. The browser harness selects the
request format from the observed UI state; CLM still chooses every operation,
target element, calendar movement, exact date, Search, WAIT, and DONE.

The principal learned-calendar suite uses six route/date pairs with three
fresh-browser attempts per route. All policies received the same browser state
and candidate actions and used the same exact-text helper after selecting a
field. No deterministic calendar controller was used.

| Policy | Deployment | Strict completion | Correct query | Decisions | Decision latency | Task time |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| r128 | One fully shared projection | 8/18 | 12/18 | 395 | 47.5 ms | 7.84 s |
| r73 + calendar | Two checkpoint files | 17/18 | 17/18 | 404 | 53.6 ms | 7.89 s |
| r132 | One file: base + calendar adapter | 17/18 | 17/18 | 428 | 62.1 ms | 8.54 s |
| **r134** | **One file: base + calendar adapter** | **18/18** | **18/18** | 410 | **44.1 ms** | **7.44 s** |

“Correct query” means the requested one-way route, date, and year were submitted.
“Strict completion” additionally requires a results URL and visible flight
cards. “Decision latency” is weighted request/response time at the browser
harness boundary. Chrome, CLM, and Qwen3-8B were co-located on the GPU host.
Task time additionally includes browser actions and Google rendering.

The first three rows are the original fresh promotion. r134 is a later
**development regression** on the same suite: Vienna–Hamburg supplied its four
repair rows, and the other five routes were reused unchanged. Its 18/18 shows
that the repair fixed the observed failure without breaking this suite; it is
not a sealed-holdout result.

### Cleaner comparison excluding the repair route

Removing Vienna–Hamburg leaves five unchanged routes and fifteen attempts:

| Policy | Strict completion | Correct query | Decisions | Decision latency | Task time |
| --- | ---: | ---: | ---: | ---: | ---: |
| r128 | 7/15 | 10/15 | 345 | 46.2 ms | 8.22 s |
| r73 + calendar | 14/15 | 14/15 | 349 | 52.6 ms | 8.32 s |
| r132 | 15/15 | 15/15 | 352 | 61.5 ms | 8.68 s |
| **r134** | **15/15** | **15/15** | 358 | 47.2 ms | **7.95 s** |

On this regression, r134 retained r132's completion while returning to roughly
the latency of r128. Live cache warmth and Google timing vary, so this supports
comparable deployed speed rather than a kernel-level speed claim.

### Calendar difficulty

“Date visible” means the requested date was already on screen. “One Next” means
one calendar advance. “Multiple Next” means four or five advances per attempt.

| Policy | Date visible | One Next | Multiple Next | Multi-Next decision latency | Multi-Next task time |
| --- | ---: | ---: | ---: | ---: | ---: |
| r73 + calendar | 3/3 | 3/3 | 11/12 | 50.6 ms | 8.91 s |
| r128 | 1/3 | 3/3 | 4/12 | 46.7 ms | 8.51 s |
| r132 | 2/3 | 3/3 | 12/12 | 60.5 ms | 9.28 s |
| **r134 later regression** | **3/3** | **3/3** | **12/12** | **44.6 ms** | **8.51 s** |

A separate, previously unused immediately-visible-date route,
Brussels–Frankfurt on November 10, 2026, was run three times per policy in
rotated order. r73 passed 3/3 in 4.97 seconds, r132 passed 1/3 in 8.04 seconds,
and r134 passed 3/3 in 5.00 seconds. r132's low 33.7 ms decision latency on that
test was misleading: two runs quickly repeated wrong actions until the action
limit. Completion and action count must be read alongside latency.

### Offline decision accuracy

| Policy | General decision test | Calendar decision test | Note |
| --- | ---: | ---: | --- |
| r73 + calendar | 93.20% | 93.98% | Separate checkpoint files |
| r128 | 94.35% combined | 94.35% combined | One mixed 867-row test |
| r132 | 93.20% | 93.98% | One file with conditional adapter |
| **r134** | **93.20%** | **93.98%** | Exact deployed weights re-evaluated |

The exact deployed r134 calendar adapter scored 100% on calendar-stage choices
and 93.70% on exact-date targets within its 764-row test. r128's combined test
is not identical to the separate general and calendar tests, so these columns
are diagnostic rather than a direct ranking. Its 94.35% offline score alongside
8/18 live completion demonstrates how one wrong decision can compound over a
trajectory.

### What changed from r128 to r134

- **r128** forced general browser and calendar behavior through one completely
  shared projection. Small pilots looked promising, but calendar training
  weakened some field, autocomplete, and Search choices.
- **r132** retained the strong general path and stored calendar behavior in a
  conditional rank-128 adapter inside the same checkpoint file. It solved the
  long-calendar regression but failed one destination-before-calendar state.
- **r134** used four counterbalanced repair rows: two where the empty destination
  must be filled before opening Departure and two where a completed form must be
  searched rather than marked DONE. A stronger first repair regressed Oslo
  autocomplete and was rejected. The accepted one-epoch update retained 93.20%
  general test accuracy and the unchanged 93.98% calendar test accuracy.

This means r134 is one deployable checkpoint file with two parameter modes. It
is more compact than the r73 + calendar pair, but it is not the same as r128's
single projection being used unchanged for every request.

### Verified demonstrations

[![Berlin to Prague with the date immediately visible](media/r134-berlin-prague-visible-date.jpg)](media/r134-berlin-prague-visible-date.mp4)

**Berlin → Prague, November 5, 2026:** the requested date was immediately
visible. The browser portion took 5.63 seconds and the complete run took 7.30
seconds. [Open the 1× MP4](media/r134-berlin-prague-visible-date.mp4).

[![Paris to Oslo with five calendar advances](media/r134-paris-oslo-multi-month.jpg)](media/r134-paris-oslo-multi-month.mp4)

**Paris → Oslo, April 15, 2027:** CLM chose five `Next` actions before the exact
date. The browser portion took 6.83 seconds and the complete run took 8.87
seconds. [Open the 1× MP4](media/r134-paris-oslo-multi-month.mp4).

Both recordings use learned calendar choices and the same r134 checkpoint. The
first includes cold route-specific Qwen encoding; the second had warm repeated
embeddings. Use the matched tables above for policy-level latency comparisons.

### Historical controller-isolation study

Before the learned calendar was stable, an earlier study used an exact calendar
controller to isolate only the general browser policy. It compared r71, r73,
and hosted Jev on six development routes with three attempts each:

| Policy | Verified completion | Mean decision latency | Mean task time |
| --- | ---: | ---: | ---: |
| r71 fine-tuned CLM | 7/18 | 90.9 ms | 7.26 s |
| r73 fine-tuned CLM | 16/18 | 91.6 ms | 6.40 s |
| Jev | 18/18 | 260.2 ms | 8.89 s |

CLM and the browser were co-located on the GPU host while Jev crossed the public
network, so this was a deployed system comparison rather than a pure model-
compute benchmark. These controller-isolated numbers are historical and are not
mixed with the learned-calendar result above.

### Remaining Google weakness

A separate 12-route stress test mixed seven ordinary-city tasks with five
IATA-qualified exact-airport tasks. r73 + calendar completed 13/24 attempts and
r128 completed 11/24; both completed only 2/10 exact-airport attempts. Exact
airport disambiguation therefore remains outside the r134 development claim.

The [full r134 report](reports/google-flights-unified-r134.md) contains the
repair construction, route-level interpretation, checkpoint hash, and compact
evidence paths. The [r132 report](reports/google-flights-unified-r132.md) and
[r128 report](reports/google-flights-unified-r128.md) preserve the predecessor
ablations.

## Cross-site transfer

| Experiment | Result |
| --- | --- |
| Google-only r73 on Booking development | 0/2 verified query submissions |
| Co-trained r112 + r115 on matched Booking development | 2/2 |
| Current r125 + r115 on Booking development | 2/2; 2.64 s and 2.85 s |
| Current r125 + r115 on Expedia development | 2/2; 7.81 s and 6.85 s |
| Once-opened Booking/Expedia evaluation set | 2/4 planned; 2/3 tasks reaching the model |

Booking's matched development protocol prefilled the route through public URL
parameters; date and Search remained model-controlled. Expedia used the full
form. The sealed Expedia failures were one incorrect default date and one
anti-bot block before any model decision.

## Training ablations

- Verified successful Jev and Qwen trajectories supply browser state, all
  candidate actions, selected action, operation, and target element.
- InfoNCE beat cross-entropy for the main Flights ablation: 85.6% versus 81.4%
  held-out exact decision accuracy.
- Qwen-27B generated 3,732 plausible incorrect actions across 1,244 real states.
  Focused accuracy improved from 95.45% to 96.73%, but task-disjoint accuracy
  stayed at 93.20% and end-to-end completion did not reliably improve.
- Candidate-status tags were more effective for Expedia recovery. They attach
  provider-neutral facts such as `already selected` or `different value present`
  to existing candidate actions. r125 fixed 4/4 curated wrong-origin decisions
  while preserving the accepted 110/119 fixed cross-site decision score.

## Transfer controls

The local customer-support browser task showed that fine-tuning had signal but
also exposed catastrophic forgetting and weak binding between unseen ticket text
and similar action choices. The best support-only checkpoint improved held-out
row-exact accuracy from 20.0% to 65.7%, but completed only 2/10 live tasks. This
is retained as a negative result rather than presented as successful transfer.

Detailed evidence:

- [Google r73 trajectory increment](reports/google-flights-r73.md)
- [Hard-negative ablation](reports/hard-negative-ablation.md)
- [Two-head calendar cache](reports/two-head-calendar-cache.md)
- [Selected single-checkpoint Google Flights policy](reports/google-flights-unified-r134.md)
- [r132 predecessor and conditional-adapter ablation](reports/google-flights-unified-r132.md)
- [Historical fully shared r128 ablation](reports/google-flights-unified-r128.md)
- [Customer-support transfer](reports/customer-support-transfer.md)
- [Booking/Expedia co-training](reports/multisite-cotrain.md)
- [Cross-site r125 recovery](reports/cross-site-r125.md)
