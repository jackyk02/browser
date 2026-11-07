# Flights 18/18 and lodging 12/12 regression

Date: 2026-11-05
Flights checkpoint: `clm-flights-unified-r206`
Lodging checkpoint: `clm-flights-lodging-filters-r196`

## Result

| Suite | Strict success | Mean decision latency | Mean end-to-end |
| --- | ---: | ---: | ---: |
| Flights, near-date one-way | **6/6** | 54.5 ms | 5.62 s |
| Flights, long-horizon one-way | **6/6** | 29.2 ms | 10.32 s |
| Flights, nonstop/price filters | **6/6** | 15.0 ms | 9.47 s |
| **Flights combined** | **18/18** | **32.9 ms** task-mean | **8.47 s** |
| **Hotels + Vacation Rentals** | **12/12** | **7.2 ms** task-mean | **17.34 s** |

For comparison tables elsewhere in the repository, latency is weighted across
all individual decisions: **29.9 ms** for Flights (438 decisions) and **7.6
ms** for lodging (187 decisions). The task-means above give every task equal
weight and are retained to describe the regression suites themselves.

## Flights timing distribution

The combined 8.47-second mean hides three distinct workloads:

| Flights slice | Learned agent loop | Verified end to end | Range, learned / verified |
| --- | ---: | ---: | ---: |
| Near-date one way | **3.80 s** | 5.62 s | 3.53–3.99 / 5.32–6.04 s |
| Long-horizon one way | 8.38 s | 10.32 s | 7.36–11.36 / 9.22–12.98 s |
| Nonstop/price filters | 7.55 s | 9.47 s | 5.95–8.69 / 7.61–10.74 s |

The learned loop is the portion visible in a browser recording. Verified end
to end additionally includes browser setup, result settling, and final
verification. The sanitized per-task values are in
[`google-flights-r206-regression18-timing-distribution-20261105.json`](../evidence/google-flights-r206-regression18-timing-distribution-20261105.json).

![Distribution of r206 task times](../media/r206-flight-time-distribution.svg)

Chrome and CLM were co-located on the RTX 4090 host. The service was warm and
used its normal embedding/action cache. Every task started in a fresh browser
context. CLM chose the ticket/surface, form, autocomplete, calendar movement,
exact date, guest, filter, Search, WAIT, and DONE actions. The standard exact-
text control supplied only the requested city/location string after CLM chose
the text field. No deterministic calendar was used.

The three Flights slices are the frozen balanced-v2 manifest: six dates already
visible or nearly visible, six dates requiring repeated calendar navigation,
and six tasks requiring nonstop, maximum price, or both. The lodging suite is
the frozen v3 manifest: six Hotels and six Vacation Rentals tasks, including
plain searches, Pool, Free Wi-Fi, and 4+ rating.

## What changed

The checkpoints did not change. Three generic browser/evaluation defects were
fixed after the November 3–4 matched pass:

1. The Flights terminal gate now keeps `DONE` unavailable after Search until
   actual flight-card evidence is visible. This repaired a correctly submitted
   Marseille–Warsaw run that previously ended while Google was still loading.
2. The maximum-price executor now commits the native range control on blur and
   lets one React render settle before the next decision can close the dialog.
   This repaired a correctly selected Dublin–Oslo `$600` filter that Google had
   previously reverted during rerender.
3. The lodging verifier now accepts grammatically singular result counts such
   as `Dushanbe · 1 result`. The original page already contained that text and a
   visible property name; the former plural-only regex incorrectly marked it as
   absent.

The two Flights repairs affect execution/termination reliability, not which
route, date, or filter CLM selects. The lodging change is verifier-only. Focused
unit tests cover the singular-result case, and the full lodging test file passes
44/44 tests.

## Interpretation boundary

These are **post-diagnosis regression results**. The earlier failures were
inspected before the generic fixes were made, so 18/18 and 12/12 demonstrate
that the known failure mechanisms are repaired without breaking the full
suites. They are not new untouched-holdout estimates. A fresh, sealed manifest
must be created before making a new generalization claim.

## Evidence

- [Flights near-date summary](../evidence/google-flights-r206-regression18-near-20261105.json)
- [Flights long-horizon summary](../evidence/google-flights-r206-regression18-long-20261105.json)
- [Flights filter summary](../evidence/google-flights-r206-regression18-filters-20261105.json)
- [Lodging summary](../evidence/google-lodging-r196-regression12-20261105.json)
