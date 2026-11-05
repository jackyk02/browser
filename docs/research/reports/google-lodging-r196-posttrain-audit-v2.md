# r196 Google lodging post-training audit

Date: 2026-11-03
Checkpoint: `clm-flights-lodging-filters-r196`
Status: **10/10 strict development completion**; sealed lodging evaluation still unopened

## What the ten tasks are

This is an already-opened regression suite, deliberately covering both Google
lodging surfaces, dates that are immediately visible and dates that require
calendar navigation, different adult counts, and three kinds of amenity/rating
workflows.

| Surface | Location | Dates | Adults | Extra condition | Result |
| --- | --- | --- | ---: | --- | ---: |
| Hotels | Riga, Latvia | Dec 29, 2026–Jan 2, 2027 | 2 | Cross-year calendar | Pass |
| Hotels | Hanoi, Vietnam | Jan 11–15, 2027 | 1 | Plain search | Pass |
| Vacation Rentals | Santa Fe, New Mexico | Jan 18–22, 2027 | 2 | Plain search | Pass |
| Vacation Rentals | Split, Croatia | Feb 1–5, 2027 | 3 | Plain search | Pass |
| Hotels | Porto, Portugal | Feb 8–12, 2027 | 2 | Spa | Pass |
| Hotels | Lima, Peru | Feb 15–19, 2027 | 1 | Free breakfast | Pass |
| Hotels | Córdoba, Argentina | Feb 22–26, 2027 | 2 | 4+ guest rating | Pass |
| Vacation Rentals | Lake Tahoe, California | Mar 1–5, 2027 | 2 | Hot tub | Pass |
| Vacation Rentals | Koh Samui, Thailand | Mar 8–12, 2027 | 3 | Kitchen | Pass |
| Vacation Rentals | Punta Cana, Dominican Republic | Mar 15–19, 2027 | 1 | 4+ guest rating | Pass |

Every pass required the independently observed surface, location, exact
check-in and check-out dates and years, adult count, requested filter state,
and visible results. Merely choosing `DONE` did not count.

## Matched result

| Completion | Decisions | Weighted client decision | Weighted CLM server | Mean agent | Mean end to end |
| ---: | ---: | ---: | ---: | ---: | ---: |
| **10/10** | 119 | **5.0 ms** | **1.8 ms** | 13.74 s | 17.71 s |

The decision figures are warm repeated-task numbers: these ten tasks had
already been opened for diagnosis, so cached requests are common. They verify
that the co-located cache path and policy did not regress; they are not an
unseen-task latency estimate. End-to-end time still includes fresh Chrome,
Google rendering, autocomplete, calendar transitions, filter-sheet work, and
the final verifier.

## What changed—and what did not

The checkpoint did **not** change. Trace inspection showed that the failed
development runs already selected the correct location, exact dates, and exact
filters. The failures were at the browser execution boundary:

- a requested date existed in Google's virtualized calendar DOM before it was
  actually on screen, so the runner offered an unclickable candidate;
- Google sometimes replaced the whole lodging form shortly after location
  selection, deleting a correct calendar click;
- React reparents the filter dialog after a selection, making the observed
  `Close dialog` node stale.

The experiment-layer runner now exposes a requested date only when it is
actually topmost and clickable, requires the post-location form to remain
stable briefly before the next learned action, and semantically rebinds the
exact model-selected date or close control immediately before a real pointer
event. These changes recover execution of an action CLM already selected; they
do not choose a date, location, or filter for the model. The core
`jev_ultrafast/` package remains unchanged.

## Interpretation and next gate

This closes the known development regressions and gives a clean 10/10 matched
run. It does not establish unseen lodging generalization because the audit
manifest was used during diagnosis. The correct next step is to freeze the
runtime and checkpoint, then open the existing six-task lodging evaluation
split exactly once with no retries or post-opening tuning.

Compact evidence:
[`google-lodging-r196-posttrain-audit-v2.json`](../evidence/google-lodging-r196-posttrain-audit-v2.json)
