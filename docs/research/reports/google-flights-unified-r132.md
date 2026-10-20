# Unified r132: retaining the general policy while learning the calendar

> Superseded by r134. The conservative four-row repair retained the same
> conditional-calendar architecture and completed 18/18 development regressions
> on the six-route suite. See the [r134 report](google-flights-unified-r134.md).

Date: 2026-10-19

## Outcome

`clm-browser-unified-r132` matched the accepted two-checkpoint Google Flights
policy on a fresh learned-calendar comparison: both completed 17/18 attempts
and submitted the correct route and date in 17/18 attempts. The earlier fully
shared r128 checkpoint completed 8/18 and submitted 12/18 correct queries on
the identical routes.

| Policy | Strict completion | Correct query | Decisions | Weighted decision latency | Mean task time |
| --- | ---: | ---: | ---: | ---: | ---: |
| r128 fully shared checkpoint | 8/18 | 12/18 | 395 | **47.5 ms** | **7.84 s** |
| r73 + calendar multitask v1 | **17/18** | **17/18** | **404** | 53.6 ms | 7.89 s |
| **Unified r132** | **17/18** | **17/18** | 428 | 62.1 ms | 8.54 s |

Strict completion requires the requested one-way route, date and year, a search
results URL, and visible flight cards. Correct query omits only the visible-card
requirement. All timing is deployed request/response time at the browser
harness boundary with Chrome, the CLM endpoint, and Qwen encoder co-located on
the GPU host.

## What “unified” means

r132 is one served alias and one checkpoint file. It uses the same frozen
Qwen3-8B encoder for every request. Inside the checkpoint, normal browser
requests use the retained general projection path; compact calendar requests
activate a conditional rank-128 low-rank adapter. This is one deployable model
artifact with two scoring modes, rather than one completely shared projection
for every state.

The distinction matters. r128 trained one shared projection on normal actions,
calendar stages, and exact dates. That simpler architecture worked in small
pilots but allowed calendar gradients to overwrite parts of the general policy.
r132 isolates the calendar adjustment while keeping the general path intact.

## Failure-driven repair

The r129 precursor preserved r73 as its general path and added the same learned
calendar adapter. On an initial six-route learned-calendar comparison it
completed 12/18 attempts. Trace inspection showed a repeated boundary error:
after selecting the requested date, the model saw a complete form and a visible
Search button but chose `DONE`.

The first repair rehearsed 19 independently verified Search states from 17
successful tasks. It fixed the observed Search failure and increased correct
query submission to 16/18 on a new six-route comparison, but it occasionally
shifted too far and opened Departure while the destination remained empty.

r132 counterbalanced the 19 Search states with 19 verified states whose correct
action was to fill an empty destination. Each focused row was repeated four
times alongside the complete 1,559-row r73 training corpus. The 103-row fixed
held-out set was copied unchanged and had no task overlap with training.

| Offline measure | Initialization | r132 general path |
| --- | ---: | ---: |
| Focused validation exact accuracy | 93.57% | **95.91%** |
| Fixed held-out exact accuracy | **93.20%** | **93.20%** |
| Fixed held-out soft cross-entropy | 0.386 | **0.377** |

The general update used the official CLM choice fine-tuning path with a frozen
Qwen3-8B encoder, hard targets, soft cross-entropy, batch 16, learning rate
`5e-6`, seed 132, and early stopping. The selected checkpoint was epoch 3.
The calendar adapter retained 93.98% exact accuracy on its fixed 764-row test,
including 100% calendar-stage and 93.70% exact-date accuracy.

## Live protocol

The matched routes were Vienna–Hamburg (2026-11-12), Lisbon–Geneva
(2026-12-17), Dublin–Munich (2027-01-21), Stockholm–Madrid (2027-02-11),
Copenhagen–Rome (2027-03-04), and Paris–Oslo (2027-04-15). Each policy received
three fresh incognito attempts per route. The runs were interleaved where
possible to avoid systematically favoring one endpoint through cache warmth or
Google timing.

CLM chose ticket type, fields, autocomplete options, calendar navigation, exact
date, confirmation, Search, WAIT, and DONE. The exact-text helper supplied the
requested city string only after CLM selected `TYPE_TEXT` and its target field.
No deterministic calendar controller was used. An independent verifier decided
success from the resulting page.

r132's one failure left the destination empty after 40 actions. The result is
reported rather than replaced. The test covers ordinary city routes; the prior
IATA-qualified stress test remains evidence that exact-airport selection needs
separate improvement.

## Reproducibility record

- General source: `research_data/google_r73/all/`
- Focused rows: `research_data/google_r132_focus/`
- Curriculum builder:
  `experiments.browser_eval.build_postcalendar_balanced_curriculum`
- General training summary: `research_data/training_summaries/r132-general.json`
- Adapter summary:
  `research_data/training_summaries/r132-calendar-adapter.json`
- Served alias: `clm-browser-unified-r132`
- External run: `browser-unified-mode-lora-r132`
- Upstream CLM base: `bb42c6c5bf914fd449bed2f6ca65be80602cb1f7`
- Runtime support: `runtime_patches/clm-conditional-adapter.patch`
- Checkpoint size: 81,096,327 bytes
- SHA-256: `4561160d96c1c6b6842024dfde76dc75812850fba4dfa7860e95ff4b5e549ba6`
- Compact promotion evidence:
  `docs/research/evidence/google-flights-r132-promotion.json`
- Local evidence:
  `artifacts/evaluations/2026-10-19-unified-r129-r130-fresh-six-v1/`,
  `artifacts/evaluations/2026-10-19-unified-r132-fresh-six-v1/`, and
  `artifacts/evaluations/2026-10-19-r73-calendar-fresh-six-v1/`

Raw traces remain excluded from Git under the repository artifact policy.
