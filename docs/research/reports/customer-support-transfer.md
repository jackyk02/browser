# Cross-domain CLM browser experiment — 2026-10-04

## Decision

Keep `clm-browser-dynamic-dest-r43` as the flight checkpoint. Keep
`clm-support-r54-decoy-balanced` as an experimental support checkpoint, not as a
general replacement. Reject `clm-unified-support-r55-preserve`: it partially
recovered flight behavior but reduced real support completion.

The experiment establishes that fine-tuning changes CLM in the intended
direction, but the current independent state/action embedding architecture does
not yet bind similar unseen ticket choices and dropdown values reliably enough
for end-to-end use.

## What was built

A deterministic customer-support portal was added under
`experiments/support_browser/`. It uses the unchanged Browser Use/Jev agent loop
and the same discrete action protocol as the flight experiments. A task requires
the agent to open an assigned ticket, choose a resolution route and priority,
enter an exact internal note, verify identity, submit, and stop.

The benchmark has 40 training tasks and 10 held-out development tasks. The
training set is balanced across five routes. Ticket messages are disjoint across
the splits. Target positions are balanced, and decoys rotate over the full
training pool, which prevents the two shortcuts found during development:
memorizing one target position and memorizing a small repeated decoy set.

Jev completed all 40 training tasks. The exported training set contains 280
unique executed decisions. Each decision records the browser state, every
candidate action, the selected action, operation type, and target element. A
stage-balanced training view contains 1,120 rows; repeated copies retain one row
ID so the official recipe cannot split identical copies between training and
validation. Ten held-out Jev trajectories provide 70 development decisions.

## End-to-end browser results

The controlled table starts with the assigned ticket already open. This isolates
resolution routing, priority, note entry, identity verification, submission, and
termination from arbitrary ticket-ID matching.

| Policy | Held-out success | Mean decision latency | Mean end-to-end time |
| --- | ---: | ---: | ---: |
| Jev | 10/10 | 133 ms | 1.06 s |
| Raw CLM | 0/10 | 745 ms | 0.87 s* |
| Flight checkpoint r43 | 0/10 | 802 ms | 3.49 s |
| Support checkpoint r54 | 2/10 | 1,174 ms | 8.92 s |
| Mixed checkpoint r55 | 1/10 | 1,566 ms | 9.63 s |

`*` Raw CLM blocked immediately, so its short end-to-end time is failure time,
not successful completion time.

On the full six-ticket inbox, Jev passed 10/10 at 125 ms per decision and 1.17 s
end to end. Raw CLM and r43 passed 0/10. The inbox experiment also revealed that
exact matching of unseen ticket identities is substantially harder for CLM than
the already-open-ticket workflow.

## Offline held-out results

On the fixed 70-decision support development set, r54 improved average question
accuracy from 40.8% at its r43 initialization to 80.8%. Row-exact accuracy rose
from 20.0% to 65.7%; operation accuracy rose from 41.4% to 98.6%. Click-target
accuracy reached 70.0%, select-target accuracy 25.0%, and type-target accuracy
100%.

The mixed r55 checkpoint reached 83.8% average question accuracy and 70.0%
row-exact accuracy on support. Its select-target accuracy improved to 45.0%, but
only 1/10 held-out trajectories was exact and its live completion fell to 1/10.
This mismatch is why checkpoint selection must include real end-to-end runs.

## Flight retention

| Checkpoint | Flight question accuracy | Flight row-exact accuracy |
| --- | ---: | ---: |
| r43 flight checkpoint | 95.8% | 93.2% |
| r54 support-only continuation | 72.6% | 55.6% |
| r55 mixed preservation | 81.9% | 74.4% |

Support-only training caused clear catastrophic forgetting. The r55 run mixed
all 1,900 retained flight rows with 1,120 verified, stage-balanced support rows
and initialized from r54. It restored part of the lost flight accuracy, but not
enough to replace r43, and it weakened live support performance.

## Fine-tuning protocol

Both r54 and r55 used the installed official
`CLM/train/finetune_distillation.py` choice-training path. The Qwen3-8B encoder
was frozen and served as the embedding model; only the CLM projection head was
trained. Training used hard labels with `softce`, a held-out validation split,
early stopping, and the r43/r54 head as the corresponding initialization.

r54 selected epoch 10 after 2.98 minutes. r55 used a conservative `5e-6`
learning rate, selected epoch 4, and stopped at epoch 8 after 2.5 minutes. No
held-out support task was used as a training example, and the final evaluation
split remains unopened.

## Interpretation and next step

The support data is useful: r54 moved live completion from 0/10 to 2/10 and more
than doubled held-out decision accuracy. The remaining errors are concentrated
in choosing among semantically similar tickets and dropdown options. More copies
of the same successful trajectories would mainly reinforce the present biases.

The next useful data should contain genuinely new contrastive states: multiple
unseen tickets with near-matching subjects, every route paired against its
closest confusing route, and recovery after a wrong dropdown choice. Collect
those from Jev or Qwen, keep the current ten development tasks sealed, retrain
one support head, and require both higher select-target accuracy and at least
5/10 live held-out completion before attempting another unified checkpoint.

The core browser harness was not changed for this experiment.

## Staged UI and recovery follow-up

The original form exposed route and priority together as one nine-candidate
`SELECT` question. To test whether this candidate structure caused the failures,
an optional staged UI was added in the experiment layer. It presents route,
priority, and completion sequentially. The task meaning, model prompt, verifier,
and core harness remain unchanged.

Three new training collections were made with Jev:

| Collection | Verified trajectories | Decision rows |
| --- | ---: | ---: |
| Normal staged workflow | 40/40 | 240 |
| Wrong-priority recovery | 40/40 | 240 |
| Wrong-route recovery | 36/40 | 252 |

Only the 116 successful trajectories were exported. The four failed recovery
runs were excluded. The r56 dataset contains 732 unique decisions and 1,032 rows
after weighting 76 route-selection states and 36 wrong-route recovery states.
Identical weighted rows keep one row ID. A separate set of ten unseen tickets
provides 60 fixed staged development decisions.

### Staged held-out browser results

| Policy | Success | Mean decision latency | Mean end-to-end time |
| --- | ---: | ---: | ---: |
| Jev | 10/10 | 133 ms | 1.20 s |
| Raw CLM | 0/10 | 647 ms | 0.76 s* |
| Flight checkpoint r43 | 0/10 | 726 ms | 6.35 s |
| Support checkpoint r54 | 2/10 | 800 ms | 5.73 s |
| Staged recovery r56 | 0/10 | 743 ms | 5.85 s |
| Preserved staged r57 | 2/10 | 765 ms | 5.11 s |
| r54/r56 blend, alpha 0.2 | 2/10 | 761 ms | 5.01 s |
| Factorial staged r58 | 2/10 | 716 ms | 5.05 s |

`*` Raw CLM blocked immediately.

r56 improved the intended subproblem. On fixed staged decisions,
select-target accuracy rose from 30% to 55%. During the live run it selected the
correct route on 6/10 tickets, compared with 2/10 for r54. It nevertheless
regressed operation order, often skipping the internal note or looping through
priority correction, and completed 0/10.

r57 anchored r54's initial operation and text-target outputs while learning from
the same new data. It retained 91.7% operation accuracy and reached 45%
select-target accuracy offline, but live completion stayed at 2/10. A bounded
seven-point interpolation sweep selected an r54/r56 blend at alpha 0.2 with
96.7% operation accuracy, 35% select-target accuracy, and 75% row-exact accuracy.
Its live completion also stayed at 2/10.

These results reject the hypothesis that separating the controls or adding the
current recovery states is sufficient. They also demonstrate that the new data
has signal: route selection improved materially before workflow interference
removed the end-to-end gain.

### Factorial data follow-up

The original data correlated fraud with urgent priority and concentrated other
routes on normal or high priority. A new set of 20 training tickets therefore
covered every route-by-priority combination exactly once. Jev produced 20/20
successful normal trajectories and 18/20 successful wrong-route recovery
trajectories. The r58 training view contains 246 unique decisions and 548 rows
after route-focused weighting; the development set remained unchanged.

r58 used moderate output preservation and selected epoch 2 by validation
row-exact accuracy. Offline, select-target accuracy improved from 30% to 45%,
operation accuracy remained 91.7%, and row-exact accuracy improved from 68.3%
to 73.3%. Live completion nevertheless stayed at 2/10. On a five-ticket probe
drawn from r58's own training tasks it completed 0/5 and continued selecting
fraud/urgent, so this is not merely held-out overfitting. The head did not fit
the relational route/priority task while preserving its workflow policy.

### Recommendation

Stop adding copies or tuning against these ten development tickets. r54 remains
the simplest support checkpoint with the best observed completion, tied at
2/10. r56 is a useful diagnostic checkpoint because it selected the correct
route on 6/10 but broke workflow order; it is not a deployable policy. Reject
r57, r58, and the checkpoint blend as replacements.

The next experiment should change the representation rather than add more of
the same trajectory format. The most direct option is a stronger joint scorer
or cross-attention model that can compare the current ticket message, requested
priority, and each candidate action together. Qwen-27B can supply or validate
those joint action labels. Keep the existing development set sealed, create a
new validation split for architecture selection, and only reopen this held-out
set after that policy is fixed.
