# r134: restoring the destination boundary without losing calendar accuracy

Date: 2026-10-19

## Outcome

`clm-browser-unified-r134` is the strongest current Google Flights development
checkpoint. It keeps r132's one-checkpoint conditional-calendar architecture,
fixes the observed destination-before-calendar loop, and recovers roughly the
decision latency of the earlier fully shared r128 checkpoint.

Across the complete six-route development suite, with three attempts per
route, r134 completed 18/18 searches:

| Policy | Deployment | Strict | Correct query | Decisions | Decision latency | Task time |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| r128 | One fully shared projection | 8/18 | 12/18 | 395 | 47.5 ms | 7.84 s |
| r73 + calendar | Two checkpoint files | 17/18 | 17/18 | 404 | 53.6 ms | 7.89 s |
| r132 | One file: base + calendar adapter | 17/18 | 17/18 | 428 | 62.1 ms | 8.54 s |
| **r134** | **One file: base + calendar adapter** | **18/18** | **18/18** | 410 | **44.1 ms** | **7.44 s** |

The first three rows are the original fresh promotion. r134 is a subsequent
development regression: Vienna–Hamburg supplied its four repair rows and the
other five routes were reused. The table establishes regression behavior, not
sealed generalization.

On the five routes excluded from the repair, r134 was at least as accurate as
r132 and the r73 reference, while its observed latency returned to the r128
range. The separately counterbalanced easy-calendar test below reaches the same
conclusion. Because caches and Google's rendering vary between live runs, the
latency numbers establish comparable deployed behavior rather than a fixed
kernel-level speedup.

On the five original promotion routes that were not used for the repair, r134
completed all 15 fresh-browser attempts:

| Policy | Strict completion | Correct query | Decisions | Weighted decision latency | Mean task time |
| --- | ---: | ---: | ---: | ---: | ---: |
| r128 fully shared | 7/15 | 10/15 | 345 | **46.2 ms** | 8.22 s |
| r73 + calendar multitask v1 | 14/15 | 14/15 | 349 | 52.6 ms | 8.32 s |
| r132 | **15/15** | **15/15** | 352 | 61.5 ms | 8.68 s |
| **r134** | **15/15** | **15/15** | 358 | 47.2 ms | **7.95 s** |

The five routes were Lisbon–Geneva, Dublin–Munich, Stockholm–Madrid,
Copenhagen–Rome, and Paris–Oslo. Each policy chose its calendar stage and exact
date. No deterministic calendar controller was used.

## Why another update was needed

The original matched promotion showed that r132 and the two-checkpoint
r73+calendar reference both completed 17/18 attempts. Route-level analysis
revealed different failures:

| Calendar difficulty | r73 + calendar | r128 | r132 |
| --- | ---: | ---: | ---: |
| Requested date immediately visible | **3/3** | 1/3 | 2/3 |
| One month advance | **3/3** | **3/3** | **3/3** |
| Four or five month advances | 11/12 | 4/12 | **12/12** |

r134's later development regression completed 3/3, 3/3, and 12/12 in those
same three difficulty buckets. On the twelve multi-month attempts, weighted
decision latency was 44.6 ms and mean task time was 8.51 seconds, versus 50.6
ms and 8.91 seconds for the r73 reference's original attempts.

r132 improved long-calendar reliability, but its failed Vienna–Hamburg attempt
opened Departure after selecting Vienna while `Where to?` was still empty. A
fresh recording reproduced the same loop. The r73 reference chose Hamburg from
the equivalent state and submitted the correct query. The r134 figures were
measured later and show regression behavior rather than a fresh holdout.

## Repair construction

The focused curriculum contains four auditable rows:

- two states where the correct next action is to fill the empty destination,
  contrasted with the observed wrong action `Open Departure`;
- two complete post-calendar states where the correct action is `Search`,
  contrasted with `DONE`.

Each row is repeated eight times with the same row ID. The official choice
trainer splits by row ID, so identical rehearsal copies cannot be divided
between training and validation. The 103-row fixed held-out set is unchanged
and has no task overlap with the focused repair.

The accepted micro-update warm-started the r132 general path and used the
official choice fine-tuning route with a frozen Qwen3-8B encoder, hard targets,
soft cross-entropy, batch 16, learning rate `1e-6`, seed 133, and one epoch.
The exact deployed epoch-1 weights retained 93.20% accuracy on the unchanged
103-row general test. Soft cross-entropy moved from 0.37746 to 0.37799, a change
of 0.00053. The official validation selector retained epoch 0 because
validation exact accuracy tied; the deployed epoch-1 candidate was promoted by
the live development regression below. This selection history is recorded so
the result is not mistaken for a sealed final-evaluation claim.

The calendar mode was not retrained. The same rank-128 conditional adapter
retained 93.98% exact accuracy on its 764-row fixed test, including 100% on
calendar-stage decisions and 93.70% on exact-date choices.

For context, r73's general test was also 93.20%, and its separate calendar
checkpoint scored 93.98%. r128 scored 94.35% on its combined 867-row mixed
test, yet completed only 8/18 live attempts. The mixed r128 test is not directly
comparable to the separate tests; the contrast shows why per-decision accuracy
must be paired with full browser trajectories.

## Rejected repair

The first repair candidate used four epochs at `3e-6`. It fixed
Vienna–Hamburg, but selected Oslob, Philippines instead of Oslo, Norway on a
Paris–Oslo regression. r73 and r132 both selected Oslo correctly in matched
reruns. That candidate was rejected rather than hidden behind a successful
retry. The one-epoch r134 candidate passed both routes before broader testing.

## New easy-calendar comparison

The immediately-visible-date case was still the weakest r132 stage. A new
Brussels–Frankfurt task for November 10, 2026 was run three times per policy.
Policy order rotated on each attempt to counterbalance cache warmth and Google
timing.

| Policy | Strict completion | Decisions | Weighted decision latency | Mean task time |
| --- | ---: | ---: | ---: | ---: |
| r73 + calendar | **3/3** | 50 | 39.0 ms | **4.97 s** |
| r132 | 1/3 | 98 | 33.7 ms | 8.04 s |
| **r134** | **3/3** | 57 | **32.1 ms** | 5.00 s |

r132's low decision latency is misleading here: two runs rapidly repeated the
wrong destination/calendar sequence until the 40-action limit. Completion and
action count must therefore be interpreted alongside per-decision latency.

## Verified videos

[![Berlin to Prague with the date immediately visible](../media/r134-berlin-prague-visible-date.jpg)](../media/r134-berlin-prague-visible-date.mp4)

**Berlin → Prague, November 5, 2026:** zero month advances, 17 decisions, 13
executed actions, 5.63 seconds of browser execution, and 7.30 seconds end to
end. This first request used previously unseen route-specific state text, so its
136 ms mean decision latency includes cold Qwen encoding.

[![Paris to Oslo with five month advances](../media/r134-paris-oslo-multi-month.jpg)](../media/r134-paris-oslo-multi-month.mp4)

**Paris → Oslo, April 15, 2027:** five learned `Next` actions, 27 decisions, 23
executed actions, 6.83 seconds of browser execution, and 8.87 seconds end to
end. Its repeated state and candidate embeddings were warm, producing 9.6 ms
mean decision latency in this recording. The video illustrates cache behavior;
the matched tables above are the policy comparison.

Both videos are rendered at 1× from raw CDP screencast frames. Independent
verification required one-way travel, the requested origin, destination, date
and year, a search results URL, and visible flight cards.

## Controls and interpretation

CLM chose ticket type, route fields, autocomplete options, calendar navigation,
exact date, confirmation, Search, WAIT, and DONE. The exact task-text helper
supplied a city string only after CLM selected `TYPE_TEXT` and the target field.
The same helper was used for every compared policy.

Decision latency is deployed request/response time at the browser harness
boundary. Chrome, CLM, and the Qwen encoder were co-located on the GPU host.
Repeated states and candidates can return from the CLM cache in a few
milliseconds; unseen state text still requires Qwen encoding. End-to-end time
also includes browser actions and Google rendering.

“Strict completion” is live task accuracy: the verifier must observe the
requested route, date, year, search URL, and visible results. “Correct query”
separates a correct submission from a result page that did not finish loading.
Offline exact accuracy measures individual recorded decisions. It is useful for
regression checks, but it cannot substitute for live completion because errors
compound across a trajectory.

r134 is a development promotion. The five-route regression reuses previously
opened development routes, and Vienna–Hamburg was consumed by the repair. The
final evaluation must remain sealed until the architecture and policy are
frozen.

## Reproducibility record

- r132 source curriculum: `research_data/google_r73/` plus
  `research_data/google_r132_focus/`
- r134 focused rows: `research_data/google_r134_focus/focus.jsonl`
- grouped curriculum builder:
  `experiments.browser_eval.build_grouped_focus_curriculum`
- general training summary: `research_data/training_summaries/r134-general.json`
- deployed general evaluation:
  `research_data/training_summaries/r134-deployed-general-eval.json`
- calendar adapter summary:
  `research_data/training_summaries/r134-calendar-adapter.json`
- served alias: `clm-browser-unified-r134`
- external run: `browser-unified-mode-lora-r134`
- checkpoint size: 81,096,263 bytes
- SHA-256: `4aa1e1a78f20a673aba87c6b2592563f7c8a1650582397f0adec30836cf57ae4`
- compact evidence: `docs/research/evidence/google-flights-r134-results.json`

Raw browser traces remain excluded from Git under the repository artifact
policy.
