# r206 sealed Google Flights evaluation

Date: 2026-11-03
Checkpoint: `clm-flights-unified-r206`
Protocol: one raw attempt per task; no retries or post-opening changes

## Overall result

| Slice | Strict completion | Correct query/configuration | Decision latency | Mean end-to-end |
| --- | ---: | ---: | ---: | ---: |
| Ordinary `eval` | **4/6** | **6/6** | 61.1 ms | 10.76 s |
| Ordinary `final_eval` | **3/6** | **6/6** | 86.2 ms | 11.82 s |
| Constraint `eval` | **6/6** | **6/6** | 70.2 ms | 11.44 s |
| **Combined** | **13/18** | **18/18** | **72.8 ms** | **11.34 s** |

“Correct query/configuration” means that the requested one-way route, date,
year, and any requested filters were applied. “Strict completion” additionally
requires visible flight result cards when verification runs. All five strict
misses submitted the correct route/date query; only the `results` check was
false. They remain raw failures and were not retried.

The browser and model service were co-located on the GPU host. CLM selected
ticket type, fields, autocomplete options, calendar navigation, exact dates,
filters, Search, WAIT, and DONE. The matched exact-text control supplied city
text only after CLM selected a text field. No deterministic calendar was used.

## Ordinary `eval` tasks

| Route | Date | Strict result |
| --- | --- | ---: |
| Basel → Edinburgh | Apr 21, 2027 | Pass |
| Florence → Vienna | Apr 28, 2027 | Pass |
| Bilbao → Brussels | May 5, 2027 | Pass |
| Salzburg → Copenhagen | May 12, 2027 | Fail: correct query, results not visible |
| Turin → Prague | May 19, 2027 | Pass |
| Luxembourg → Milan | May 26, 2027 | Fail: correct query, results not visible |

## Ordinary `final_eval` tasks

| Route | Date | Strict result |
| --- | --- | ---: |
| Bergen → Barcelona | Jun 2, 2027 | Pass |
| Marseille → Warsaw | Jun 9, 2027 | Fail: correct query, results not visible |
| Bologna → Oslo | Jun 16, 2027 | Fail: correct query, results not visible |
| Zagreb → Amsterdam | Jun 23, 2027 | Pass |
| Tallinn → Paris | Jun 30, 2027 | Fail: correct query, results not visible |
| Sofia → Copenhagen | Jul 7, 2027 | Pass |

## Constraint `eval` tasks

| Route | Date | Constraint | Strict result |
| --- | --- | --- | ---: |
| Toulouse → Lisbon | Mar 9, 2027 | Nonstop | Pass |
| Bilbao → Milan | Mar 16, 2027 | Maximum $400 | Pass |
| Marseille → Athens | Apr 13, 2027 | Nonstop + maximum $700 | Pass |
| Naples → Zurich | Apr 20, 2027 | Nonstop | Pass |
| Venice → Berlin | May 11, 2027 | Maximum $500 | Pass |
| Dublin → Oslo | May 18, 2027 | Nonstop + maximum $600 | Pass |

## Interpretation

r206 generalized perfectly on selecting and submitting the requested task:
18/18 correct queries/configurations, including 6/6 previously sealed
constraint combinations. Its strict end-to-end score is lower, 13/18, because
five ordinary searches did not expose visible result cards before the policy
terminated or reloaded. The final result therefore supports the learned
decision policy more strongly than the current result-page settling behavior.

No further tuning should be described as improving this sealed score. Future
result-settling work must use new development tasks and a newly frozen
evaluation manifest.

Compact evidence:
[`google-flights-r206-sealed-evaluation.json`](../evidence/google-flights-r206-sealed-evaluation.json)
