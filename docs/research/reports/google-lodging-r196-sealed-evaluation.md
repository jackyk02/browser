# r196 sealed Google Lodging evaluation

Date: 2026-11-03
Checkpoint: `clm-flights-lodging-filters-r196`
Protocol: one raw attempt per task; no retries or post-opening changes

## Overall result

| Slice | Strict completion | Decision latency | Server latency | Mean end-to-end |
| --- | ---: | ---: | ---: | ---: |
| Hotels | **3/3** | 56.9 ms | 52.1 ms | 15.76 s |
| Vacation rentals | **2/3** | 50.0 ms | 46.1 ms | 11.57 s |
| **Combined** | **5/6** | **53.2 ms** | **48.8 ms** | **13.67 s** |

The browser and model service were co-located on the GPU host. CLM selected
the location field, autocomplete choice, calendar navigation, exact check-in
and check-out dates, guest controls, Search, WAIT, and DONE. The matched
exact-text control supplied the requested location only after CLM selected the
location field. No deterministic calendar was used.

## Tasks

| Surface | Location | Dates | Adults | Strict result |
| --- | --- | --- | ---: | ---: |
| Hotels | Kyoto, Japan | Jan 5–9, 2027 | 2 | Pass |
| Hotels | Edinburgh, United Kingdom | Feb 23–27, 2027 | 1 | Pass |
| Hotels | Miami, Florida | Mar 30–Apr 3, 2027 | 3 | Pass |
| Vacation rentals | Vancouver, Canada | Jan 8–12, 2027 | 2 | Pass |
| Vacation rentals | Prague, Czechia | Mar 5–9, 2027 | 1 | Fail: autocomplete entity not recognized |
| Vacation rentals | New Orleans, Louisiana | Apr 6–10, 2027 | 3 | Pass |

## Interpretation

r196 completed all three unseen hotel tasks and two of three unseen vacation-
rental tasks. The Prague miss occurred before the calendar: Google described
the geographic suggestion as `Prague Capital of the Czech Republic`, while the
generic autocomplete adapter did not recognize that descriptor as a place
entity for the requested text `Prague, Czechia`. The learned policy had already
selected the correct location field and typed the requested text.

This remains the frozen score for this manifest. The Prague task was not
retried. Any broader autocomplete fix must be developed on new locations and
reported on a newly frozen evaluation manifest rather than used to revise this
5/6 result.

Compact evidence:
[`google-lodging-r196-sealed-evaluation.json`](../evidence/google-lodging-r196-sealed-evaluation.json)
