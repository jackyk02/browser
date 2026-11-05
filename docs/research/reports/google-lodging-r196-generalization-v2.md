# r196 lodging generalization evaluation v2

Date: 2026-11-03
Checkpoint: `clm-flights-lodging-filters-r196`
Protocol: freeze runtime and manifest after development; then one raw final attempt per task, with no retries

## Results

| Split | Hotels | Vacation rentals | Overall | Decision latency | Server latency | Mean end-to-end |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Development gate | 3/3 | 3/3 | **6/6** | 12.2 ms | 7.9 ms | 21.45 s |
| Sealed final | **6/6** | **5/6** | **11/12** | 47.3 ms | 42.8 ms | 29.16 s |

The final set was frozen before the development gate ran. It balances the two
surfaces, geographic regions, guest counts, plain searches, 4+ guest rating,
Pool, and Free Wi-Fi. Every location was absent from serialized lodging
training data and previous lodging task manifests when the suite was frozen.

The browser and CLM service were co-located on the GPU host. CLM selected the
location field, autocomplete action, calendar navigation, exact check-in and
check-out dates, guest controls, filters, WAIT, and DONE. The exact-text helper
supplied the requested location only after CLM selected the location field. No
deterministic calendar was used.

## Sealed final tasks

| Surface | Location | Dates | Requirement | Result |
| --- | --- | --- | --- | ---: |
| Hotels | Antwerp, Belgium | Jul 6–10, 2027 | Plain, 2 adults | Pass |
| Hotels | Busan, South Korea | Jul 20–24, 2027 | 4+ rating, 1 adult | Pass |
| Hotels | Dakar, Senegal | Aug 3–7, 2027 | Pool, 3 adults | Pass |
| Hotels | Muscat, Oman | Aug 17–21, 2027 | Free Wi-Fi, 2 adults | Pass |
| Hotels | La Paz, Bolivia | Aug 31–Sep 4, 2027 | Plain, 3 adults | Pass |
| Hotels | Adelaide, Australia | Sep 7–11, 2027 | Free Wi-Fi, 1 adult | Pass |
| Vacation rentals | Seville, Spain | Jul 13–17, 2027 | Plain, 2 adults | Pass |
| Vacation rentals | Accra, Ghana | Jul 27–31, 2027 | 4+ rating, 1 adult | Pass |
| Vacation rentals | Baku, Azerbaijan | Aug 10–14, 2027 | Pool, 3 adults | Fail: wrong autocomplete search suggestion |
| Vacation rentals | Almaty, Kazakhstan | Aug 24–28, 2027 | Free Wi-Fi, 2 adults | Pass |
| Vacation rentals | Arequipa, Peru | Sep 2–6, 2027 | Plain, 3 adults | Pass |
| Vacation rentals | Valparaiso, Chile | Sep 9–13, 2027 | Pool, 1 adult | Pass |

## What changed before the final set opened

Development exposed two generic autocomplete cases. Google can describe a
place as `Capital of ...`, and it can canonicalize a city spelling after a
correct selection. It can also return only named properties for a long full
place query. The runtime now:

- recognizes generic `Capital of ...` geographic suggestions while still
  rejecting similarly named properties;
- normalizes harmless long-city spelling variants without treating short
  different cities as equal; and
- exposes a learned retry action that shortens only the text query when no
  geographic suggestion exists, waits for a changed suggestion list, and then
  asks CLM to select the resulting option.

The core `jev_ultrafast/` harness and r196 weights were unchanged. The six-task
development gate passed 6/6 after these fixes.

## Interpretation

The final 11/12 result is strong evidence of transfer beyond the small original
lodging pilot: all six Hotels tasks passed, as did five of six Vacation Rentals
tasks and every successfully reached calendar/filter sequence. On Baku, the
candidate classifier labeled both `Baku Capital of Azerbaijan` and the search
suggestion `baku azerbaijan continent` as geographic; CLM selected the latter.
The resulting anti-bot page then triggered the generic surface-preservation
guard. It is retained as a failure and was not retried. After the evaluation,
the classifier was tightened generically so city-qualified `... continent` or
`... country` search completions are no longer presented as place entities;
the sealed score remains 11/12. An explicitly post-evaluation regression of the
same Baku task then selected `Baku Capital of Azerbaijan` and passed all
surface, location, date, guest, Pool, and visible-results checks. That rerun
validates the fix but is not added to the frozen score. Two newly composed,
training-absent Vacation Rentals probes also passed: Tbilisi plain and Yerevan
with Pool. Their mean decision latencies were 26.9 ms and 30.2 ms. These 2/2
post-evaluation probes support transfer of the fix beyond Baku but remain
development evidence. A subsequently frozen twelve-task post-fix set is
reported separately in
[`google-lodging-r196-generalization-v3.md`](google-lodging-r196-generalization-v3.md).

Compact evidence:
[`google-lodging-r196-generalization-v2.json`](../evidence/google-lodging-r196-generalization-v2.json)
