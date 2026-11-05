# Google Flights constraint extension r203

## Question

Can one CLM checkpoint reliably complete one-way Google Flights searches that
also request nonstop-only, a maximum price, or both—without slowing down the
already learned form and calendar flow?

## What changed

r203 starts from r202. Its ordinary scoring head, constraint adapter, and all
existing conditional modes are preserved byte-for-byte. One validation-selected
rank-64 adapter named `flight_form` is added for compact pre-filter form states.
This addresses r202's only established development miss, which occurred before
the Stops or Price controls were reached.

The runner also bounds the live price action set to the slider endpoints and
the requested threshold's two nearest steps on either side. This is state
preprocessing, not an answer rule: CLM still chooses among the observed price
actions. A typical price question falls from 31 to 7 candidates.

The core `jev_ultrafast/` harness was not changed.

## Established six-route development result

All policies used the same live Google UI and strict verifier. A pass required
the requested one-way route, date and year, every requested filter, and visible
qualifying result cards.

| Policy | Strict completion | Weighted decision latency | Mean task time |
| --- | ---: | ---: | ---: |
| Released r196 | 0/6 | 54.4 ms | 9.13 s* |
| r202 | 5/6 | 107.6 ms | 8.39 s* |
| **r203** | **6/6** | **81.2 ms** | **8.36 s** |
| Jev | 6/6 | 235.2 ms | 10.59 s |

`*` Failed runs are included, so these all-task means are not pure completion
times. On the five routes completed by both r202 and r203, r203 reduced weighted
decision latency from 106.9 to 83.7 ms (21.7%) and mean task time from 9.34 to
7.76 seconds (16.9%).

## Fresh development probes

Six additional route/date combinations were checked against existing task
manifests before use. They are development probes, not the sealed final split.

- r202: 4/6 strict, 75.5 ms weighted decision latency, 11.61 seconds across
  successful tasks.
- r203: **5/6 strict**, 69.0 ms weighted decision latency, 10.23 seconds across
  successful tasks.
- r203 configured the requested route, date, nonstop state, and price state on
  **6/6**. Glasgow–Berlin at a $450 cap exposed no qualifying cards, so the
  strict visible-results verifier correctly rejected it.

Across the established and fresh probes, r203 therefore passed 11/12 strictly
and configured the requested search on 12/12. The final evaluation split was
not opened.

## Cache-warm systems result

A repeat of the established six routes with the same state/action cache warm
passed 6/6 at 18.9 ms weighted decision latency and 6.55 seconds mean end to
end. This measures the benefit of reusable candidate/state embeddings in the
deployed system; it is not an unseen-task accuracy result. The first r203 pass
above is the more conservative latency number.

Price selection remained the most expensive learned stage. Bounding its action
set from 31 to 7 reduced the cold-trace stage mean from 226.7 to 152.8 ms. Form
and constraint decisions are sequential, and Google rendering/result loading
remain outside CLM inference, so end-to-end time does not fall in direct
proportion to decision latency.

## Controls and limitations

- CLM chose each discrete browser action, autocomplete option, calendar move,
  exact date, Stops choice, and Price choice.
- After CLM selected `TYPE_TEXT` and the correct field, the same exact-text
  helper used elsewhere in this repository supplied the task's city text.
- The verifier, not a model `DONE` response, determined success.
- The added form adapter was selected on grouped validation data and scored
  100% on its 24-row held-out test. This small offline set is diagnostic, not a
  claim of general browser reliability.
- The six-route final constraint evaluation remains sealed.

## Recordings

![Porto to Geneva, nonstop only](../media/r203-porto-geneva-nonstop.jpg)

**Porto → Geneva, nonstop only.** Strict pass; 4.12 seconds of agent time.

![Bristol to Amsterdam, price and nonstop](../media/r203-bristol-amsterdam-both.jpg)

**Bristol → Amsterdam, nonstop and at most $500.** Strict pass; CLM selected
$480 from the live $30-step slider and then nonstop; 5.53 seconds of agent time.

Raw recordings are retained outside Git.

Both videos are 1× CDP screencasts from GPU-local runs. The capture stream is
observational and was never supplied to the policy.

## Artifacts

- Established run: `docs/research/evidence/google-flight-constraints-r203-dev6.json`
- Warm repeat: `docs/research/evidence/google-flight-constraints-r203-dev6-warm.json`
- Fresh probes: `docs/research/evidence/google-flight-constraints-r203-fresh6.json`
- Adapter selection: `research_data/training_summaries/google_flight_constraints/r203/adapter_summary.json`
- Checkpoint hash: `08ff8d6dc301798fcbf47b8906a44876d56e4b5042913e629f19a2719a506ea8`
