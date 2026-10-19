# Qwen-27B per-step hard-negative experiment

## Outcome

The experiment worked as a targeted training intervention, but it did not produce a clear replacement for the current live Flights policy.

- Qwen-27B generated three plausible wrong actions for every unique labeled training state, choosing only from actions the browser could actually execute in that state.
- Training on the resulting focused comparisons improved replay accuracy from **95.45% to 96.73%**. It corrected **20** r73 errors and introduced **0** regressions across 1,559 focused rows.
- Internal validation improved from **97.44% to 98.08%**.
- The unchanged task-disjoint held-out set remained **93.20%**, so the offline improvement did not establish broader generalization.
- Across three attempts on each of six co-located live routes, r73 passed **18/18** and r77 passed **15/18** under the original rapid-polling schedule. All three r77 failures happened after a valid search submission while Google still reported that results were loading. An optional, model-independent WAIT backoff removed those failures in the targeted reruns and produced **6/6 for both models** in a fresh paired pass. r77 is still retained as an experimental checkpoint because task-disjoint accuracy did not improve.
- A conservative 20% r73→r77 weight blend, `clm-browser-qwen-hardneg-blend-r78`, retained **4** of the targeted repairs with **0** replay regressions, kept held-out accuracy at **93.20%**, slightly improved held-out calibration, and passed **6/6** live routes with WAIT backoff.
- The larger task-disjoint checks rejected that promotion. On the first twelve-route set, r73 passed **8/12** and r78 passed **7/12**. On a second twelve-route set, r73 passed **10/12**, r80 passed **9/12**, r79 full later passed **10/12**, and the r82 focused-recovery blend passed **7/12**. r73 remains the current live checkpoint.

## What was generated

For each successful trajectory step, the teacher received:

1. the task goal;
2. a compact browser state and recent history;
3. the ground-truth action;
4. the exact menu of executable candidate actions.

It returned exactly three candidate IDs that were wrong but easy to confuse with the ground truth. The generator rejected the ground-truth ID, unknown IDs, duplicates, and malformed responses. Exact duplicate states reused the same teacher result.

Examples include:

- `Brussels, Belgium` versus Brussels Airport, Charleroi Airport, or Brussels, Wisconsin;
- the origin field versus the nearby destination field;
- `Next month` versus `Previous month`;
- March 31 versus the adjacent March 30 date;
- `Search` versus reopening an already-completed form field;
- `DONE` versus clicking a visible flight result.

The final dataset contains:

| Item | Count |
|---|---:|
| Unique Qwen-labeled states | 1,244 |
| Training rows covered | 1,559 |
| Generated incorrect actions | 3,732 |
| Negatives with the same operation as gold | 56.5% |
| Training tasks | 51 |
| Held-out tasks | 6 |
| Train/held-out task overlap | 0 |
| Unlabeled rows | 0 |

The fixed 103-row held-out file was copied byte-for-byte unchanged (SHA-256 `20fcbbb6ba4943645c84b097cfbf7f02f119b0e1dc7d9b1e3c624b48ca7f67a3`).

## Training ablations

The encoder remained frozen and the experiment changed only the CLM scoring head, following the existing fine-tuning recipe.

Several initially plausible formulations did not help:

- appending all focused rows to the original dataset;
- repeating only r73 errors and low-margin rows;
- InfoNCE and soft cross-entropy variants of those augmented curricula.

Those runs selected their initialization checkpoint, meaning validation did not improve. The successful formulation trained on one focused row per original step: the gold action plus its three Qwen-generated alternatives. It warm-started r73 and used hard targets with soft cross-entropy at a learning rate of `1e-5`. The selected r77 checkpoint came from epoch 1.

This formulation is a better match for the intervention because all four candidates for a state compete directly in one row. In the current CLM trainer, InfoNCE primarily contrasts examples through the batch; it does not express the intended per-state comparison as directly.

## Offline results

| Evaluation | r73 | r77 | Change |
|---|---:|---:|---:|
| Internal validation exact action | 97.44% | 98.08% | +0.64 pp |
| Fixed task-disjoint held-out exact action | 93.20% | 93.20% | 0 pp |
| Qwen-focused replay exact action | 95.45% | 96.73% | +1.28 pp |
| Exact training trajectories on focused replay | 8/51 | 12/51 | +4 tasks |

On the focused replay, the transition counts were:

| r73 result | r77 result | Rows |
|---|---|---:|
| Correct | Correct | 1,488 |
| Wrong | Correct | 20 |
| Wrong | Wrong | 51 |
| Correct | Wrong | 0 |

Seventeen repaired rows were `CLICK` actions and three were `WAIT` actions. The held-out soft cross-entropy worsened from 0.386 to 0.614 even though exact accuracy was unchanged, indicating worse probability calibration on that split.

## Live browser check

Both policies used the same co-located GPU/browser setup, normalized Flights state, exact task-text helper, deterministic date controller, warmed embedding cache, fresh browser tabs, and independent page verification.

| Policy | First-pass success | Decisions | Mean decision latency | Mean end-to-end |
|---|---:|---:|---:|---:|
| r73 | 6/6 | 122 | 114.6 ms | 7.38 s |
| r77 | 5/6 | 149 | 102.9 ms | 7.81 s |

r77's Prague–Athens failure repeatedly chose `WAIT` after submitting the search and exhausted the action limit. A fresh retry passed in 6.69 seconds. Two more attempts exposed the same behavior on Bordeaux–Milan and Porto–Copenhagen. Across the resulting 18 attempts per model, r73 passed 18/18 and r77 passed 15/18. The failed states continued to say `flight results: not yet visible`, so declaring `DONE` would have been an incorrect training target.

The actual systems problem was that the harness waited only 100 ms for each `WAIT`, then immediately called the model again and counted the result against the 40-action budget. A faster polling loop could therefore fail sooner during a slow Google transition. I added an optional experiment-layer delay: a 200 ms base delay that doubles for consecutive waits and caps at two seconds. It does not change the browser harness, model inputs, selected action, or decision-latency metric.

The three previously failing r77 routes then passed 3/3. A fresh paired six-route pass gave:

| Policy | Success | Decisions | Mean decision latency | Mean end-to-end |
|---|---:|---:|---:|---:|
| r73 + WAIT backoff | 6/6 | 111 | 62.9 ms | 5.62 s |
| r77 + WAIT backoff | 6/6 | 111 | 52.7 ms | 5.71 s |

These latency values reflect a very warm cache and should not be compared directly with a cold deployment. The useful finding is behavioral: bounded backoff prevented redundant model calls and action-budget exhaustion while preserving independent success verification.

## Conservative checkpoint blend

Because r77 improved targeted decisions but worsened held-out soft cross-entropy, I evaluated linear weight blends between r73 and r77. Exact held-out accuracy remained 93.20% at every interpolation value, but held-out soft cross-entropy was best around 20% r77:

| Checkpoint | Held-out exact action | Held-out soft CE | Focused replay exact action | Repairs vs r73 | Regressions vs r73 |
|---|---:|---:|---:|---:|---:|
| r73 | 93.20% | 0.386 | 95.45% | — | — |
| r78, 20% r77 | 93.20% | **0.380** | 95.70% | 4 | 0 |
| r77 | 93.20% | 0.614 | **96.73%** | 20 | 0 |

r78 passed all six live routes with WAIT backoff. Its weighted decision latency was 149.9 ms and mean end-to-end time was 7.65 seconds in that run. Those timing numbers came after restarting the endpoint and are not directly comparable with the very warm r73/r77 pass; all three checkpoints use the same inference architecture.

## Fresh task-disjoint validation

The six-route check was too small to promote r78, so I created twelve new route/date combinations that appeared in neither the 51 training tasks, the six fixed training holdouts, nor the 76-task benchmark manifest. Model order alternated by route. Both policies used the same co-located endpoint, fresh browser context, deterministic date controller, exact task-text helper, verifier, limits, and 200 ms WAIT backoff.

| Policy | Success | Weighted decision latency | Mean end-to-end | Mean successful task time |
|---|---:|---:|---:|---:|
| r73 | **8/12** | 81.4 ms | 14.85 s | 7.49 s |
| r78 | 7/12 | **79.8 ms** | **14.79 s** | 7.62 s |

The failures exposed three concrete gaps shared by both heads:

- opening the calendar before both route fields were filled, followed by repeated `WAIT` on an incomplete form;
- selecting `Oslob, Philippines` instead of `Oslo, Norway` from a semantically similar autocomplete menu;
- declaring `DONE` while a correctly submitted result page still said `flight results: not yet visible`.

This larger check rejected the proposed r78 promotion. It improved the intended offline hard-negative rows but did not improve fresh end-to-end completion.

## Observed-failure recovery experiment

I converted only mechanically verifiable mistakes from the failed traces into a new recovery curriculum. A failed trajectory was never treated as a successful demonstration. Each of 29 unique rows contains:

1. the exact live browser state and executable action menu;
2. one correction that follows directly from visible form state, such as filling the first missing route field or waiting after a submitted search;
3. the exact wrong action the model executed as the hard negative.

The set contains 12 missing-destination states, six missing-origin states, eight mismatched-destination states, two submitted-results loading states, and one Oslo-versus-Oslob autocomplete state. The six source tasks were then marked as consumed by training. The original 103-row held-out file remained byte-for-byte unchanged.

Two official frozen-encoder, head-only fine-tunes were tested:

- **r79 mixed recovery:** added six copies of the 29 recovery rows to the 1,559-row r73 training set.
- **r81 focused recovery:** trained only on the 29 focused comparisons, then evaluated weight blends back into r73.

The mixed r79 head retained 93.20% fixed held-out exact accuracy and repaired 12/29 recovery rows, up from 2/29 for r73 in the offline evaluator. A conservative 75% blend, r80, repaired 8/29 with the same held-out exact accuracy and slightly better held-out soft CE. On a second set of twelve unseen route/date tasks, however, r73 passed 10/12 and r80 passed 9/12. The full r79 head later covered all twelve and also passed 10/12; it did not fix the shared Hamburg or Oslo failures.

The focused run produced a 30% blend, r82, that raised fixed held-out exact accuracy from 93.20% to 94.17% and repaired 10/29 rows in the offline sweep. The deployed endpoint scored 11/29 because one near-boundary row flipped under the service's inference precision. This did not translate live: r82 passed 7/12 on the same task-disjoint regression set, versus r73's earlier 10/12.

| Checkpoint | Fixed held-out exact | Recovery replay | Task-disjoint live |
|---|---:|---:|---:|
| r73 reference | 93.20% | 2/29 offline | **10/12** |
| r79 full mixed recovery | 93.20% | **12/29** offline | **10/12** |
| r80, 75% mixed-recovery blend | 93.20% | 8/29 offline | 9/12 |
| r82, 30% focused-recovery blend | **94.17%** | 10/29 offline; 11/29 deployed | 7/12 |

The live runs also show why isolated route outcomes must be repeated: r73 passed Seville–Vienna and Lyon–Copenhagen in the twelve-route pass, then failed both during a later six-route replicate, while r79 passed both. That replicate favored r79 4/6 versus r73 2/6, but the route flips show page timing and UI variance rather than a stable policy win. Aggregate task-disjoint completion therefore remains the promotion criterion.

## Decision

- Keep `clm-browser-stable-incremental-r73` as the current Flights checkpoint.
- Keep `clm-browser-qwen-hardneg-focused-r77` as an experimental ablation that demonstrates the value of executable, per-state hard negatives.
- Do not promote r78, r79, r80, or r82. They improve selected offline decisions, but none beats r73 on the larger task-disjoint live check.
- Use the optional `--wait-backoff-ms 200` experiment control for live evaluations so a loading page cannot consume the action budget through rapid polling. Apply it identically to every decision provider.
- Do not add more copies of these same 29 states. Focused training moved their logits substantially and even improved the fixed held-out set, yet r82 regressed live. More repetition would optimize the replay rather than browser generalization.
- Collect genuinely new successful autocomplete and recovery trajectories across many prefixes and page transitions. The Oslo/Oslob state needs varied examples, not more copies of one menu.
- In parallel, test a candidate-conditioned scorer that compares the complete action jointly with the goal, state, and history. The current independent state/action embedding geometry remains the most plausible ceiling after targeted data repeatedly improved replay more than live completion.

## Artifacts

- Generator: `experiments/browser_eval/generate_qwen_hard_negatives.py`
- Curriculum builder: `experiments/browser_eval/build_qwen_hard_negative_curriculum.py`
- Full dataset: `artifacts/datasets/qwen27b-action-hardneg-r74/`
- r77 training summary: `artifacts/training/2026-10-11-r77-qwen-hardneg/`
- Live evaluation: `artifacts/evaluations/2026-10-11-r73-vs-r77-live/`
- Repeated live comparison: `artifacts/evaluations/2026-10-11-r73-vs-r77-multiseed-valid/`
- Paired WAIT-backoff check: `artifacts/evaluations/2026-10-11-r73-vs-r77-backoff-paired/`
- r78 blend sweeps: `artifacts/training/2026-10-11-r78-blend/`
- r78 live check: `artifacts/evaluations/2026-10-11-r78-backoff-live/`
- Fresh r73/r78 validation: `artifacts/evaluations/2026-10-11-r73-vs-r78-fresh-validation/`
- Observed-failure curriculum builder: `experiments/browser_eval/build_observed_failure_curriculum.py`
- Mixed recovery dataset: `artifacts/datasets/clm-observed-failure-hardneg-r79/`
- Focused recovery dataset: `artifacts/datasets/clm-observed-failure-focused-r81/`
- Mixed/focused recovery training evidence: `artifacts/training/2026-10-11-r79-observed-failure/`, `artifacts/training/2026-10-11-r81-focused-recovery/`, and `artifacts/training/2026-10-11-r82-focused-recovery-blend/`
- Fresh r73/r80 validation: `artifacts/evaluations/2026-10-11-r73-vs-r80-fresh-validation/`
- r79 targeted replicate and twelve-route coverage: `artifacts/evaluations/2026-10-11-r73-vs-r79full-targeted-replicate/`
- r82 task-disjoint live check: `artifacts/evaluations/2026-10-11-r82-task-disjoint-live/`
