# r196 post-fix lodging evaluation v3

Date: 2026-11-03
Checkpoint: `clm-flights-lodging-filters-r196`
Protocol: one raw attempt per task; no retries or changes after opening

## Result

| Slice | Strict completion | Correct configuration | Decision latency | Server latency | Mean end-to-end |
| --- | ---: | ---: | ---: | ---: | ---: |
| Hotels | **6/6** | **6/6** | 36.2 ms | 32.3 ms | 22.02 s |
| Vacation Rentals | **5/6** | **6/6** | 41.7 ms | 37.9 ms | 28.33 s |
| **Combined** | **11/12** | **12/12** | **39.1 ms** | **35.3 ms** | **25.18 s** |

This set was frozen after the generic city-qualified autocomplete fix and
before any task was opened. All twelve locations were absent from serialized
lodging training data and earlier lodging task manifests at freeze time. It
balances Hotels and Vacation Rentals, 1–3 adults, plain searches, 4+ rating,
Pool, and Free Wi-Fi over dates two to nine months ahead.

CLM selected every scored form stage, autocomplete option, calendar movement,
exact date, guest control, filter, WAIT, and DONE action. The exact-text helper
supplied the requested location only after CLM selected the location field. No
deterministic calendar was used. Browser execution and the model service were
co-located on the GPU host. The service used its normal persistent embedding
cache and was already warm; the latency figures are deployed warm-service
measurements, not cold-start timings.

## Tasks

| Surface | Location | Dates | Requirement | Strict result |
| --- | --- | --- | --- | ---: |
| Hotels | Mendoza, Argentina | Feb 2–6, 2027 | Plain, 2 adults | Pass |
| Hotels | Windhoek, Namibia | Mar 2–6, 2027 | Pool, 1 adult | Pass |
| Hotels | Kochi, India | Apr 6–10, 2027 | Free Wi-Fi, 3 adults | Pass |
| Hotels | Christchurch, New Zealand | May 4–8, 2027 | 4+ rating, 2 adults | Pass |
| Hotels | Bratislava, Slovakia | Jun 1–5, 2027 | Plain, 1 adult | Pass |
| Hotels | Nairobi, Kenya | Jul 6–10, 2027 | Pool, 3 adults | Pass |
| Vacation Rentals | Montevideo, Uruguay | Feb 16–20, 2027 | Plain, 1 adult | Pass |
| Vacation Rentals | Cebu, Philippines | Mar 16–20, 2027 | Pool, 2 adults | Pass |
| Vacation Rentals | Puebla, Mexico | Apr 20–24, 2027 | 4+ rating, 3 adults | Pass |
| Vacation Rentals | Rabat, Morocco | May 18–22, 2027 | Free Wi-Fi, 1 adult | Pass |
| Vacation Rentals | Da Nang, Vietnam | Jun 15–19, 2027 | Plain, 2 adults | Pass |
| Vacation Rentals | Dushanbe, Tajikistan | Jul 20–24, 2027 | Pool, 3 adults | Fail: correct configuration, result cards absent |

## Interpretation

The post-fix result reproduces the previous broader set's 11/12 strict score on
an entirely new manifest while improving the more policy-specific measure to
12/12 correct configuration. The earlier Baku failure mode did not recur:
capital, city, hotel-query, resort-query, and rental-query suggestions were all
handled successfully across the new locations.

The remaining strict miss is not an observed wrong model choice. Dushanbe
reached the requested Vacation Rentals surface with exact dates, three adults,
and Pool selected, but Google did not expose visible property cards before the
runner's completion boundary. It remains a strict failure and was not retried.

Compact evidence:
[`google-lodging-r196-generalization-v3.json`](../evidence/google-lodging-r196-generalization-v3.json)

## November 5 verifier correction

Audit of the saved Dushanbe page found `Dushanbe · 1 result` and a visible
property name. The verifier's count regex accepted plural `results` but not the
grammatically singular `1 result`; the reported missing-card failure was
therefore a verifier false negative, not a policy or Google-loading failure.

After correcting that generic expression and adding a regression test, the
unchanged r196 checkpoint passed a live rerun of the complete manifest at
**12/12 strict**. This is post-diagnosis regression evidence. It does not alter
the historical one-pass record above or constitute a new sealed result. See the
[combined regression report](perfect-regression-20261105.md).
