# Unified Google Flights checkpoint: r206

## Result

`clm-flights-unified-r206` is the selected unified Flights checkpoint. It is
one checkpoint file behind one endpoint and covers ordinary one-way searches,
round trips, and the implemented result constraints.

| Evaluation gate | Strict completion | Weighted decision latency | Mean end-to-end time |
| --- | ---: | ---: | ---: |
| Matched one-way, six routes × three fresh contexts | **18/18** | 61.9 ms | 6.76 s |
| Established round-trip pilot | **5/5** | 121.5 ms | 9.22 s |
| Frozen post-training constraint audit | **8/8** | 83.3 ms | 8.71 s |

These are development/regression and frozen post-training audit results. After
r206 was frozen, the repository's remaining sealed slices were opened exactly
once. Across 18 unique tasks, r206 submitted the correct route/date/constraint
configuration on **18/18** and passed strict visible-results verification on
**13/18**. All five strict misses failed only the visible-results check and
were not retried. See the
[sealed evaluation report](google-flights-r206-sealed-evaluation.md).

The browser and CLM service were co-located on the GPU host. All browser choices were learned, including ticket type,
autocomplete option, calendar movement and exact dates, filters, Search, and
WAIT/DONE. As in earlier matched evaluations, the exact-text control supplied
the requested city string only after CLM selected `TYPE_TEXT` and the field.
No deterministic calendar controller was used.

## Why r205 regressed ordinary Flights

The r205 gate reached 15/18 on the matched one-way suite, despite retaining
strong round-trip and constraint behavior. A tensor audit showed that its
calendar and autocomplete adapters were unchanged from r166, but its ordinary
base state/action projections had been changed earlier in the checkpoint
lineage. The one-way regression therefore came from the shared base policy,
not from the added constraint modes overwriting calendar or autocomplete.

## Construction

r206 uses r166 as the exact ordinary Flights base and retains r166's calendar
and autocomplete modes byte-for-byte. It then materializes each effective r205
constraint projection and stores the exact full delta relative to the r166
base:

- `flight_constraint`
- `flight_form`
- `flight_constraint_v2`

This matters because a conditional adapter is defined relative to its own base
projection. Copying its low-rank factors directly onto another base changes
the effective policy. The composition utility instead preserves each source
mode's effective weights to numerical precision (maximum observed tensor
error below `1.5e-8`). It performs no browser-specific action routing and does
not introduce a second model call.

The reproducible builder is
[`compose_unified_flights_checkpoint.py`](../../../experiments/browser_eval/compose_unified_flights_checkpoint.py).

## Comparisons

| Policy | Matched one-way | Round trip | Frozen constraints |
| --- | ---: | ---: | ---: |
| r166 | **18/18** | 4/5 strict, 5/5 correct query | Not in scope |
| r205 | 15/18 | **5/5** | 7/8 |
| **r206** | **18/18** | **5/5** | **8/8** |

r206's one-way mean task time was 6.76 seconds versus 7.86 seconds in the
earlier r166 matched run. Its round-trip mean was 9.22 seconds versus 9.95
seconds for r205 and 10.32 seconds for r166. These live measurements are not
kernel-only benchmarks and can move with browser/cache state, so they support
comparable or better deployed latency rather than an architectural speedup
claim.

## Artifact identity

- Alias: `clm-flights-unified-r206`
- External run: `google-flights-unified-r206`
- Bytes: `308485643`
- SHA-256: `711069dec6a16d915e610b9f32257c7a34bc97b1964f1f3542824be5cf1e7be7`
- Compact evidence:
  [`google-flights-unified-r206.json`](../evidence/google-flights-unified-r206.json)
