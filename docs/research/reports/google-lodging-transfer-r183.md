# Google lodging transfer and co-training: r166 to r183

Date: 2026-10-27
Surfaces: Google Hotels and Google Vacation Rentals
Final development checkpoint: `clm-flights-lodging-r183`
Checkpoint SHA-256: `1838f4fe0a3b1acc220b27f05f408e75d71897afb9e17a024f423ec4624c1912`

## Outcome

The experiment completed the planned data, separate-training, co-training, and
matched development-evaluation loop. It produced clear positive transfer at
the decision level, but not yet reliable live task completion.

| Policy | Lodging held-out decision accuracy | Flights fixed-dev accuracy | Live lodging dev |
|---|---:|---:|---:|
| Unchanged Flights r166 | 24.07% overall / 16.67% general action | 93.20% | 0/6 |
| Lodging-only r171 | 42.59% overall / 37.50% general action | 93.20%* | 0/6 |
| Flights+lodging r172 | 50.00% overall / 47.92% general action | 93.20% | 0/6 |
| Focused co-trained r173 | 55.56% overall / 52.08% general action | not used as final gate | 0/6 |
| Modular co-trained r183 | 72.92% lodging action; 100% lodging calendar stage | **93.20%** | **0/6** |

`*` r171's fixed Flights score reflects the retained base/adapters used for the
comparison; r171 itself is intended as the separate lodging-policy condition.

The final evaluation split was not opened. Offline task-exact accuracy was
also 0 because at least one decision remained wrong in every multi-step task;
this is consistent with the 0/6 live outcome and is not hidden by the stronger
per-step numbers.

## What was built

1. A 20-task manifest with location-disjoint train (8), development (6), and
   sealed evaluation (6) splits across Hotels and Vacation Rentals.
2. A compact state adapter that retains lodging form, autocomplete, calendar,
   and guest controls while removing global navigation, sponsored cards, and
   volatile listing candidates.
3. An independent verifier requiring the correct surface, location, check-in,
   check-out, exact clicked years, guest count, and visible results.
4. A verified trajectory collector. All 8 training and all 6 development
   teacher tasks passed before export.
5. Matched lodging-only and Flights+lodging training curricula using the
   official CLM frozen-Qwen3-8B fine-tuning recipe.
6. Learned conditional modes for lodging general actions and lodging calendar
   stages, while retaining the proven Flights exact-date and autocomplete
   modes in one deployable checkpoint.

## Data

The verified non-calendar export contains 69 training rows and 54 development
rows. It records the browser state, candidate actions, selected discrete
action, operation, and target element at every executed step. Only successful,
independently verified teacher trajectories were eligible.

The selected lodging action mode uses 61 unique training decisions (repeated
for optimization only) and 48 location-disjoint development decisions. The
calendar-stage data has six grounded states per task: check-in, check-out,
confirmation, wrong preselected dates, wrong check-out, and settling after a
date click. The latter three are counterfactual hard negatives derived from
the finite date grid of each verified trajectory.

## Learned calendar result

The original Flights calendar stage did not transfer cleanly because lodging
uses check-in/check-out defaults and a different confirmation flow. A first
lodging mode reached 100% on the simple 18-row development set but failed live
when Google exposed `Done` early or reopened with unrelated dates selected.
After matching the live candidate menu and adding wrong-date/settling hard
negatives, the selected mode reached 100% on 36 location/date-disjoint
development states.

This improvement was visible live: on the Nashville route r183 selected the
exact requested check-in and check-out dates and confirmed them. The remaining
failure was location/results completion, not the two date choices.

## Why live completion is still 0/6

Per-step gains do not compound into an end-to-end pass yet. The remaining
traces show three recurring problems:

- location/autocomplete choices sometimes use a generic query that the
  independent verifier cannot confirm as the requested place;
- the policy may stop or wait after a date click while Google's calendar is
  transitioning, before the next stable form state appears;
- guest-count and final results states remain underrepresented, so a run can
  set both dates correctly and still terminate before the requested adult
  count or visible results are established.

Fresh browser contexts also intermittently ended around off-screen date clicks.
Those events are recorded as failures rather than retried away. The current
result therefore should be described as improved transfer, not successful
lodging automation.

## Latency

Across the six r183 live development attempts, 46 decisions had 500 ms mean
and 441 ms median client-observed latency through the Mac-to-GPU SSH path. The
CLM service reported 72 ms mean and 64 ms median processing time. Mean live
end-to-end attempt time was 9.24 seconds, including Google rendering, browser
execution, tunnel transport, and failures. Since completion is 0/6, this is a
failure-time diagnostic rather than successful task latency.

## Reproducibility and evidence

- Task manifest: `experiments/google_lodging/tasks.json`
- State and request adapters: `experiments/google_lodging/state.py`,
  `experiments/google_lodging/calendar.py`
- Verified datasets: `research_data/google_lodging/`
- Training summaries: `research_data/training_summaries/google_lodging/`
- Zero-shot artifacts: `artifacts/google-lodging/zero-shot-r166-dev-final/`
- Final live development artifacts: `artifacts/google-lodging/live-dev-r183-full/`
- Flights regression: `artifacts/google-lodging/offline/r183-flights-fixed-dev.summary.json`

The core `jev_ultrafast/` browser harness was not modified. Lodging visibility,
state compaction, request routing, helpers, and verification remain isolated in
`experiments/google_lodging/`.
