# Mixed-ticket autocomplete repair: r166

Date: 2026-10-24

## Result

`clm-browser-triptype-r166` retains r160's general and learned-calendar weights
exactly and adds one rank-16 autocomplete adapter inside the same checkpoint.
It is selected only when a location autocomplete menu is open. The adapter
scores a compact relation between the typed query and each visible option:
first exact match, later duplicate exact match, longer prefix, or different.
The preprocessing describes the candidates; CLM still chooses the action.

On the same six routes used for the contemporary r134/r160 comparison, with
three fresh-browser attempts per route, r166 passed 18/18:

| Policy | Strict completion | Correct route/date query | Mean decision latency | Mean end to end |
| --- | ---: | ---: | ---: | ---: |
| r134, contemporary rerun | 13/18 | 13/18 | 51.9 ms | 7.80 s |
| r160 | 15/18 | 15/18 | 57.8 ms | 7.98 s |
| **r166** | **18/18** | **18/18** | **59.6 ms** | **7.86 s** |

r166 also passed 5/5 newly composed route/date tasks absent from the frozen
task manifest.

## Direct round-trip evaluation

Five distinct round-trip routes were run directly against the r166 endpoint.
Every page was initialized to One way before policy timing, so each trace had
to contain learned choices for opening the ticket selector, choosing Round
trip, filling both route fields, selecting both dates, and searching.

| Route | Departure | Return | Correct query | Strict success |
| --- | --- | --- | ---: | ---: |
| Seattle → San Diego | 2027-01-12 | 2027-01-16 | yes | yes |
| Los Angeles → Las Vegas | 2026-11-10 | 2026-11-14 | yes | yes |
| Zurich → London | 2026-12-08 | 2026-12-13 | yes | no |
| Madrid → Lisbon | 2027-02-03 | 2027-02-07 | yes | yes |
| Krakow → Dublin | 2027-04-06 | 2027-04-10 | yes | yes |

Across the five unique routes, r166 produced the correct submitted round-trip
query on **5/5** and passed strict verification on **4/5**. It made 114
decisions at 114.6 ms weighted mean decision latency; mean end-to-end time was
10.32 seconds. Zurich–London passed the trip-type, origin, destination,
departure, return, URL, and search-page checks, but visible flight cards were
absent when verification ran. Repeating it produced the same correct query and
the same missing-results outcome. This is therefore retained as a strict
failure and a final WAIT/DONE weakness, rather than counted as success.

## Why the first repair was rejected

r160 chose `Oslofjord, Norway` instead of `Oslo, Norway` on all three current
Paris–Oslo attempts. A first adapter candidate fixed Oslo but chose the second
of three duplicate `Barcelona, Spain` entries on a novel route. Google did not
commit that duplicate option, causing a repeated destination loop. That
candidate was rejected.

r166 makes duplicate position explicit in a provider-neutral candidate
relation. It selected the first executable Barcelona match and retained the
Oslo repair. On the exact saved states, Barcelona changed from the second match
to the first and Oslo changed from the longer-prefix option to the first exact
match.

## Training and controls

- Source: 144 verified training autocomplete decisions from r160's existing
  success-only curriculum.
- Held-out autocomplete rows: 12 from task-disjoint routes; r166 scored 12/12.
- The held-out labels all occupy the first option position, so the offline score
  is only a gate. The 18 live matched runs and five new routes are the stronger
  evidence.
- General state head, general action head, base logit scale, calendar adapter,
  and calendar scale are tensor-for-tensor identical to r160.
- The exact city-text helper still supplies the requested string only after CLM
  selects `TYPE_TEXT` and the field. Autocomplete selection remains learned.
- No deterministic calendar controller is used.

The checkpoint contains one base CLM policy plus conditional low-rank calendar
and autocomplete adapters. It is one served model alias and one model request
per browser decision, rather than a chain of separately served models.

## Evidence

- Checkpoint alias: `clm-browser-triptype-r166`
- Checkpoint SHA-256:
  `cb217bf036177e91e0e76e7ebc6b23ca3c2988b961d3df40e175f662b3a9fbf7`
- Local ignored backup: `artifacts/checkpoints/r166/best_head.pt`
- Training summaries: `research_data/training_summaries/r166/`
- [Matched one-way summary](../evidence/google-flights-r166-matched-oneway.json)
- [Newly composed one-way summary](../evidence/google-flights-r166-novel-oneway.json)
- [Round-trip pilot summary](../evidence/google-flights-r166-roundtrip-pilot.json)

The linked JSON files are compact, tracked copies of the ignored live artifact
summaries. Raw browser traces remain outside Git under `artifacts/`.
