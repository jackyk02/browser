# Unified one-way and round-trip policy: r160

Date: 2026-10-23

## Result

`clm-browser-triptype-r160` is one served model alias and one checkpoint file
that handles both one-way and round-trip Google Flights tasks. It retains the
existing learned calendar mode inside that file. Ticket type, fields,
autocomplete choices, calendar actions, exact dates, Search, WAIT, and DONE are
all learned CLM decisions.

Four fresh promotion runs passed independently:

| Task | Ticket type | Decisions | Actions | Mean decision latency | End to end |
| --- | --- | ---: | ---: | ---: | ---: |
| Boston → Miami | One way | 30 | 23 | 135.8 ms | 12.94 s |
| Sacramento → Dallas | One way | 23 | 19 | 114.9 ms | 9.59 s |
| Portland → Chicago | Round trip | 23 | 18 | 136.4 ms | 11.22 s |
| Seattle → San Diego | Round trip | 22 | 16 | 135.8 ms | 9.88 s |

The four-run mean was 130.7 ms per decision and 10.91 seconds end to end. The
Boston task required several calendar advances, so the table is evidence of
completion rather than a controlled latency benchmark.

A complete seven-route one-way development regression on October 24 passed
**7/7**. Across 165 decisions, weighted decision latency was 106.8 ms mean and
92 ms median; mean task time was 9.83 seconds. All dates were selected by the
learned calendar mode. This is development regression evidence rather than an
opened sealed evaluation.

## Problem diagnosed

Earlier attempts could learn One way or Round trip separately, but a single
policy associated ticket type with route-correlated browser states. Identical
initial pages paired with opposite goals exposed the problem: the released
CLM scorer embeds the query and every candidate independently, so changing a
short phrase inside a long goal did not always change the candidate ranking.

The accepted representation keeps the executor's labels unchanged but wraps
each candidate with the same full goal only when the ticket selector or its
menu is the ambiguous decision. Paired counterfactual rows then show the same
page twice, once with a one-way goal and once with a round-trip goal. No code
chooses the ticket type.

r157 learned the initial distinction but reopened the already-correct selector
later in round-trip forms. The broad training corpus contained many verified
round-trip origin rows but only six destination, three calendar-opening, and
four Search rows. r160 adds 38 deduplicated verified continuation rows balanced
by ticket type and capped by form stage. These rows explicitly teach that once
the requested ticket type is visible, the next action should continue the form.

## Training and offline gates

The general head warm-started r157 and used the official frozen-Qwen3-8B choice
fine-tuning recipe: hard targets, SoftCE, batch 64, learning rate 5e-6, seed
160, and validation task-exact selection. The fixed 103-row test split remained
byte-for-byte unchanged.

| Evaluation | r160 |
| --- | ---: |
| Paired one-way/round-trip ticket choices | 59/60 |
| Previously observed ticket-type failures | 8/8 |
| Balanced post-ticket continuation rows | 38/38 |
| Fixed general held-out decisions | 96/103 (93.20%) |
| Learned calendar decisions | 93.98% |

The calendar score is unchanged because the packaged checkpoint retains the
selected calendar adapter. The deployed checkpoint hash is
`3ad46e1a2ca1c46833a5efe83f922952af5f70c90ead1fd4f1b413f8451fb80e`.

## Matched live comparison

On Seattle → San Diego, January 12–16, 2027, both r157 and r160 started from a
controlled One way page and completed the requested round trip. r157 repeatedly
reopened or toggled the ticket selector after route entry. r160 changed it once
and continued.

| Policy | Decisions | Actions | Mean decision latency | Agent time | End to end |
| --- | ---: | ---: | ---: | ---: | ---: |
| r157 | 42 | 33 | 109.3 ms | 12.15 s | 14.01 s |
| **r160** | **22** | **16** | 135.8 ms | **7.89 s** | **9.88 s** |

Per-decision latency was higher in that individual r160 run, but removing the
loop halved the number of sequential decisions and reduced end-to-end time by
29.5%.

## Broader round-trip stress check

Six round-trip cases were initialized to One way outside policy timing and
history. In the October 24 full rerun, four passed every route/date/results
check. Austin → Denver switched to Round trip and submitted the requested dates
but selected Port Austin from Google's autocomplete, so it failed strict origin
verification. The exact JFK–LHR case reached the policy but failed airport
resolution before search. Across the suite, the requested Round trip state was
reached on 5/6 tasks. Weighted decision latency was 132.2 ms mean and 114 ms
median; mean task time, including the two early failures, was 9.30 seconds.

This isolates the remaining weakness: ticket-type selection is working, while
ambiguous and exact-airport autocomplete still needs separate data.

## Controls and scope

- `--start-one-way` creates the deliberately wrong initial state before timing
  and policy history; the trace must still show learned menu and Round trip
  choices.
- The exact-text helper supplies a requested city string only after CLM chooses
  `TYPE_TEXT` and the correct field. CLM selects the autocomplete result.
- No deterministic calendar controller is used. Calendar navigation and both
  dates are learned choices.
- Final success is independently verified from the submitted URL, visible trip
  type, route, dates, and flight cards.

The result is a development promotion, not a sealed final evaluation. r134
retains the strongest historical repeated one-way regression (18/18). r160 was
the first selected shared deployment for both ticket types and passed the later
seven-route one-way regression 7/7. It is now superseded by r166, which retains
r160's general and calendar tensors and adds a conditional autocomplete
adapter; see the [r166 report](google-flights-autocomplete-r166.md).

## Evidence

- Training rows: `research_data/google_trip_type_focus/`
- Training and evaluation summaries: `research_data/training_summaries/r160/`
- October 24 full traces and compact report:
  `artifacts/evaluations/r160-20261024/`
- Verified 1× one-way and round-trip recordings:
  `artifacts/recordings/r160-20261024/`
- Dataset builders:
  `build_trip_type_counterfactuals.py`,
  `build_goal_conditioned_trip_type_dataset.py`, and
  `build_trip_type_progression_focus.py`
- Ignored local checkpoint backup: `artifacts/checkpoints/r160/best_head.pt`
