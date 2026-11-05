# Frozen generalization audit v1

Date: 2026-11-02

## Why this audit exists

Earlier development regressions showed that the selected CLM checkpoints could
complete their intended workflows. This audit asks the stricter question: what
happens on route, location, date, and constraint combinations fixed only after
training was complete, with no retries, repairs, or checkpoint changes?

At the time of this audit, the sealed evaluation splits remained unopened.
The Flights slices were later opened exactly once with frozen r206 and are
reported in `google-flights-r206-sealed-evaluation.md`; lodging remains sealed.
These post-training probes were not a replacement for that final evaluation.

## Frozen protocol

- Flights manifest: `posttrain_audit_tasks_v1.json`, SHA-256
  `14e547ff9598b4404f61c68992e34b4eaeac7a98adc483cb72490b411eccabea`.
- Lodging manifest: `posttrain_audit_tasks_v1.json`, SHA-256
  `151fbdd8ba30f6827e8abc3cd03600628288c85db67300b5825a8c9fe771f1b3`.
- Flights used unchanged `clm-flights-constraints-r205`.
- Ordinary lodging used unchanged `clm-flights-lodging-r194`.
- Filtered lodging used unchanged `clm-flights-lodging-filters-r196`.
- Every task was run once. Failures were not retried. No model or harness change
  was made between freezing a manifest and executing it.

## Raw results

| Slice | Raw completion | Successful-run mean task time | Successful-run weighted decision latency |
| --- | ---: | ---: | ---: |
| Flights constraints, r205 | **7/8** | 8.37 s | 81.6 ms |
| Ordinary Hotels/Rentals, r194 | **3/4** | 20.32 s | 70.5 ms |
| Filtered Hotels/Rentals, r196 | **5/6** | 16.46 s | 48.4 ms |
| **Combined** | **15/18** | — | — |

The Flights audit included two exact-airline values, carry-on, a price value
not used in the earlier live checks, an hour that had never been a training
target, and new compound constraints. Seven passed. The Reykjavík–Helsinki
task filled the correct route and date but repeatedly resubmitted the query
while results failed to settle, exhausting 55 actions before reaching the
nonstop filter.

The lodging audit used ten locations absent from every earlier lodging
manifest. Three of four ordinary tasks and five of six filtered tasks passed.
Riga repeatedly selected the checkout date until the model-call budget was
exhausted. Koh Samui selected a named resort rather than a geographic entity,
then later entered a WAIT loop in the filter stage.

## Africa probe and false-positive discovery

A separate prompt requested Hotels in `Africa` from November 4–10, 2026. The
old verifier reported success, but the trace showed that CLM selected
`Africa Town Plaza`. This is not a correct continent-level search. The result
is therefore semantically **0/1**, regardless of the stored historical
`success=true` field.

Two independent defects were exposed:

1. the learned autocomplete policy selected a similarly named property rather
   than a geographic entity;
2. the verifier accepted a substring match between `Africa` and
   `Africa Town Plaza`.

The experiment layer now classifies autocomplete values as geographic entity,
safe generic query, vacation-rental query, likely named property, or unrelated.
Property-only option sets are rejected instead of forcing a click, and the
verifier applies the same semantic check. Unit tests cover both the candidate
filter and the historical false positive.

On an unchanged follow-up task after this safety repair, Google offered
`Africa resorts`; the existing r194 weights selected that safe generic query
and completed the requested dates and guest count in 9.82 seconds. A normal
Hanoi city smoke test also remained successful. This shows that the corrected
representation can expose a valid broad query without retraining, but one
follow-up is not sufficient to claim general continent-level support.

## What the evidence supports

- **Route and value transfer:** strong within the Google Flights constraint
  workflow. r205 passed 7/8 new route/date/constraint combinations and handled
  new compositions.
- **Location transfer:** meaningful but incomplete within Google lodging. Eight
  of ten frozen lodging tasks passed across ten previously unused locations.
- **Workflow transfer:** demonstrated from Flights to structurally related
  Google Hotels and Vacation Rentals, but not to arbitrary websites.
- **Interface robustness:** incomplete. Repeated-date, results-settling, and
  autocomplete-entity failures still compound over long trajectories.
- **Prompt robustness:** not established. Evaluation goals are generated from
  structured fields using a fixed template; arbitrary paraphrases have not
  been systematically tested.
- **Broad geographic entities:** one corrected Africa smoke run passed after
  property candidates were separated from safe queries. Broader support is not
  established.

## What is learned and what is controlled

CLM chooses the scored operation and candidate: field, autocomplete option,
calendar movement, exact date, guest adjustment, filter, WAIT, and DONE. The
runner supplies a structured task, selects Hotels versus Vacation Rentals as
unscored setup, and provides exact location text only after CLM chooses the
location field. Browser adapters expose executable native controls; the
independent verifier decides success.

Consequently, the result is a specialized Google Travel policy, not a general
natural-language web agent. The exact-text helper does not choose autocomplete,
but the fixed task template and structured state are real experimental controls
and should be stated in any blog post.

## Highest-value next experiment

1. Add verified autocomplete hard negatives pairing a geographic request with
   similarly named hotels, resorts, landmarks, and query completions.
2. Add continent, country, state, region, and city entity types, holding entire
   entity names and types out by split.
3. Run a prompt-paraphrase matrix only after a small intent parser maps free
   text to the existing structured task schema; keep the browser policy input
   otherwise identical.
4. Freeze a v2 manifest and run it once. Do not open the sealed evaluation set
   until the entity-aware policy and verifier are fixed.

## Evidence locations

- `artifacts/eval/flight-r205-posttrain-audit-v1-20261102/`
- `artifacts/google-lodging/posttrain-audit-v1-r194-20261102/`
- `artifacts/google-lodging/posttrain-audit-v1-r196-20261102/`
- `artifacts/google-lodging/manual-africa-2026-11-04-r194/`
