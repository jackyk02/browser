# r212 long-horizon Google Flights evaluation

Date: 2026-11-03
Checkpoint: `clm-flights-unified-r212`
Protocol: one raw attempt per sealed task; no retries or post-opening changes

## Result

| Split | Strict completion | Correct route/date | Weighted decision latency | Mean end-to-end |
| --- | ---: | ---: | ---: | ---: |
| Development | **5/6** | **6/6** | 57.2 ms | 14.31 s |
| Sealed evaluation | **5/6** | **6/6** | **51.5 ms** | **14.03 s** |

The evaluation stresses dates 298--328 days after the run date. All six sealed
runs selected the requested route and exact date. Five exposed independently
verified flight cards. Leeds to Porto reached the correct search URL and all
route/date checks passed, but Google did not expose result cards before the
60-action harness budget, so it remains a strict failure.

## What changed

r206's first post-release result-evidence experiment exposed a real calendar
generalization failure: on dates many months beyond the visible window, its
calendar policy could weakly confuse Next and Previous. A first long-horizon
curriculum fixed that direction at the beginning of the calendar, but live
traces showed that date-edge bucketing could later contradict a visible date.

r212 uses a learned calendar mode trained on a smaller route-independent state:

- requested date is before, inside, or after the observed date grid;
- requested date is selected or unselected;
- the most recent calendar action.

This is state preprocessing, not a deterministic controller. CLM still chooses
Next, Previous, WAIT, the exact date, confirmation, Search, and DONE. The exact
city-text control supplies literal city text only after CLM selects a field.

The selected r211 calendar target was trained with the official frozen-Qwen
choice recipe. Its task-disjoint test accuracy was 100% for `calendar_stage`
and 94.38% for exact-date `click_target`. r212 losslessly replaces only r206's
calendar mode with r211 (maximum reconstructed tensor error `2.98e-8`) and
retains the general, autocomplete, form, and constraint modes unchanged.

## Cache and latency

Across the six sealed runs, the 133 learned calendar decisions averaged
**6.8 ms client-side** and **2.3 ms server-side**, with a **5 ms median**.
128/133 calendar decisions required zero new encoder tokens. The remaining 133
general decisions averaged 96.3 ms (91 ms median). Across all 266 decisions,
the weighted mean was 51.5 ms and the median was 6 ms.

The 14-second task time is dominated by the stress set's eight or nine
sequential month advances, browser animation, and Google result loading—not by
the cached calendar scorer. Ordinary nearer-date routes remain shorter.

## Sealed tasks

| Route | Date | Strict result |
| --- | --- | ---: |
| Edinburgh → Lyon | Aug 28, 2027 | Pass |
| Florence → Brussels | Sep 4, 2027 | Pass |
| Genoa → Copenhagen | Sep 11, 2027 | Pass |
| Innsbruck → Barcelona | Sep 18, 2027 | Pass |
| Leeds → Porto | Sep 25, 2027 | Fail: correct query, result cards absent |
| Luxembourg → Valencia | Sep 27, 2027 | Pass |

The manifest was audited before opening the evaluation split. One development
date and one still-unopened evaluation date were moved inside Google's live
selectable horizon; the final evaluation date was therefore fixed before its
first and only run.

Compact evidence:
[`google-flights-r212-calendar-generalization.json`](../evidence/google-flights-r212-calendar-generalization.json)
