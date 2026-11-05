# Google lodging transfer: r189

Date: 2026-10-27
Surfaces: Google Hotels and Google Vacation Rentals
Selected development checkpoint: `clm-flights-lodging-r189`
Checkpoint SHA-256: `a7bee3fac32a314ec2f21dad40f74fbae5a1d6a24f9a173d31a79cf99f9e4fc0`

## Outcome

The selected Flights-to-lodging checkpoint completed **6/6** tasks in one
uninterrupted, location-disjoint development run: 3/3 Hotels and 3/3 Vacation
Rentals. The sealed six-task evaluation split remains unopened.

| Surface | Tasks | Verified success | Mean end to end |
| --- | ---: | ---: | ---: |
| Google Hotels | 3 | 3/3 | 10.95 s |
| Google Vacation Rentals | 3 | 3/3 | 13.00 s |
| Combined | 6 | **6/6** | **11.97 s** |

Across 116 decisions, the weighted mean client-observed decision latency was
7.7 ms and the median task-level decision median was 3 ms. These are warm,
co-located GPU-host measurements: the same tasks had already populated the
embedding/action cache. Mean learned-agent time was 7.05 seconds; the remaining
end-to-end time was browser execution and Google result loading.

## What changed after r183

r183 established the state adapter, lodging form mode, learned calendar mode,
and retained Flights regression, but completed 0/6 live tasks. The r189 line
added a location-disjoint lodging autocomplete mode and fixed two execution
problems exposed by live traces:

1. The model receives semantic autocomplete candidates such as geographic
   place entity versus primary query fallback. A rank-4 conditional adapter
   reached 100% on 48 held-out synthetic autocomplete rows; the unadapted r185
   checkpoint scored 25% on the same rows.
2. Exact calendar clicks are rebound to the currently visible date cell before
   execution. This fixed a malformed JavaScript call and avoids stale element
   IDs after Google mutates the calendar.
3. After all learned form choices are correct, the runner observes result
   loading instead of allowing redundant actions to reopen completed controls.
4. Google sometimes redirects a selected geographic entity from Vacation
   Rentals to Hotels. The runner preserves Google's opaque completed-search
   query and changes only the surface parameter. It does not choose or alter
   the location, dates, or guest count.

## Learned decisions and controls

CLM chooses the location field, autocomplete option, calendar opening and month
navigation, both exact dates, confirmation, guest controls, WAIT, and DONE. The
task-text helper supplies the requested location only after CLM selects the
location field. Initial Hotels versus Vacation Rentals selection is an
unscored setup control. The post-form surface repair described above is also a
runner control and is recorded in the trace.

An independent verifier requires the correct Google surface, location, exact
check-in and check-out dates and years, adult count, and visible property
results. A model-issued DONE is never sufficient by itself.

## Model structure

`clm-flights-lodging-r189` is one served checkpoint over the frozen Qwen3-8B
encoder. It retains the r166 Flights modes and contains conditional low-rank
lodging form, calendar, and autocomplete scoring updates. Those modes are
selected from the request question ID and do not require a second network
round-trip or a separate language model.

## Evidence

- Task manifest: `experiments/google_lodging/tasks.json`
- Runner and verifier: `experiments/google_lodging/runner.py`
- State and autocomplete adapter: `experiments/google_lodging/state.py`
- Selected autocomplete data: `research_data/google_lodging/autocomplete-v2/`
- Training summaries: `research_data/training_summaries/google_lodging/r188/`
  and `r189/`
- Matched live run:
  `artifacts/google-lodging/live-dev-r189-gpu-full-preserve-v2/`
- Chronological predecessor report:
  `docs/research/reports/google-lodging-transfer-r183.md`
- Compact matched evidence:
  `docs/research/evidence/google-lodging-r189-dev.json`

The core `jev_ultrafast/` browser harness remains unchanged by the lodging
experiment. The lodging snapshot, semantic requests, controls, and verifier are
isolated under `experiments/google_lodging/`.

## Unseen-Hotels and cache follow-up (2026-10-28)

A stricter probe used six Hotels locations absent from every serialized
training row: Cape Town, Buenos Aires, Seoul, Oaxaca, Auckland, and Ljubljana.
These are not training tasks and are separate from the still-sealed lodging
evaluation split. Dates span November 2026 through April 2027, with one to
three adults.

The first uninterrupted strict-unseen pass completed **6/6** tasks. Across 71
decisions, weighted mean client-observed decision latency was **7.7 ms** and
weighted mean CLM-server processing time was **3.6 ms**. Mean learned-agent
time was 9.64 seconds and mean end-to-end time was 14.04 seconds; browser
startup, Google autocomplete/result settling, and calendar animation dominate
the total rather than CLM scoring.

A query-representation ablation then replaced ambiguous city-only text such as
`Cape Town` with the full task location such as `Cape Town, South Africa`.
This remains an exact-text experiment control after CLM chooses the field; it
does not select an autocomplete option. The full representation stayed 6/6 on
both the strict unseen Hotels probe and the mixed Hotels/Rentals development
set, so it is now the runner default. On the warm selected Hotels run it used
63 decisions, averaged **7.1 ms** client-observed and **2.7 ms** inside the CLM
service, and reduced mean learned-agent/end-to-end time to **7.43/12.17
seconds**.

The cache effect is visible on the two newly introduced locations. Their first
exposure averaged 40.1 ms per decision; after those states populated the cache,
the same two tasks averaged 9.9 ms. After all runs, the shared embedding cache
reported a 93.6% hit rate with no evictions. This is a service-wide counter,
not a per-task hit-rate measurement.

One generic representation bug was corrected during the probe. Google can open
its date picker with default dates already labelled as selected while the UI is
still waiting for the first check-in click. Calendar progress now follows
actions actually executed in the current trajectory, preventing a default
annotation from reversing check-in and check-out. The original mixed
development set remained **6/6** after this change (3 Hotels and 3 Vacation
Rentals).

The probe manifest is `experiments/google_lodging/probe_tasks.json`. Two
verified 1× recordings are under `artifacts/google-lodging/demos/`: a short
Cape Town run and a longer Budapest run exercising repeated month navigation.
