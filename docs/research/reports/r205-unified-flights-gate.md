# r205 unified Flights regression gate

Date: 2026-11-02

## What r205 is

`clm-flights-constraints-r205` is one served CLM checkpoint file. It extends
the mixed one-way/round-trip Flights lineage with conditional modes for
nonstop, maximum price, exact airline, one carry-on bag, and latest-departure
selection. It is not a separate model for each control: the server loads one
checkpoint and selects the checkpoint's learned parameter mode from the
observed browser state.

The r205 update itself repaired latest-departure boundary ranking. Its inherited
weights provide ordinary form filling, autocomplete, learned calendar choices,
one-way/round-trip behavior, and the earlier constraint families.

## Question

Can r205 replace the dedicated r134 one-way and r166 mixed-ticket checkpoints
as the single recommended Flights checkpoint?

## Protocol

- One-way: the same six established ordinary-city routes used in the
  contemporary r166 comparison, three fresh browser contexts per route.
- Round trip: the five established r166 routes, one fresh context per route.
- Constraint transfer: the separately frozen eight-task post-training audit.
- The checkpoint chose ticket type, fields, autocomplete options, calendar
  movement, dates, confirmation, Search, WAIT/DONE, and filter controls.
- The exact-text helper supplied the requested city string only after CLM chose
  a text field. Dates remained learned CLM decisions.
- No failed run was rewritten as a success.

## Results

| Slice | r205 strict completion | Weighted decision latency | Mean end-to-end |
| --- | ---: | ---: | ---: |
| Ordinary one-way, 6 routes × 3 | **15/18** | **53.5 ms** | **8.56 s** |
| Ordinary one-way, successful runs only | 15/15 | 68.2 ms | 7.51 s |
| Round trip, 5 routes × 1 | **5/5** | 117.3 ms | 9.95 s |
| Frozen constraint audit | **7/8** | 81.6 ms on successes | 8.37 s on successes |

The matched historical references were:

| Reference | Completion | Weighted decision latency | Mean end-to-end |
| --- | ---: | ---: | ---: |
| r166 ordinary one-way | **18/18** | 59.6 ms | 7.86 s |
| r166 round trip | 4/5 strict; 5/5 correct query | 114.6 ms | 10.32 s |

The decision-latency comparison shows that r205 is not intrinsically slower
than r166. Its one-way weighted mean was slightly lower because many compact
states were warm-cache hits. Its higher all-run task time came from three
long-tail failures, not slower GPU scoring. On round trips, r205 had essentially
the same decision latency as r166 and was about 0.37 seconds faster end to end.

## Failure analysis

All three one-way misses reached the requested route and date. Two Dublin to
Munich runs alternated between calendar confirmation and Search until the
action budget expired. One Stockholm to Madrid run configured the complete
query, submitted it, and stopped before flight cards were visible. The same
Dublin task succeeded on the third pass.

A bounded experiment added a short post-confirmation delay and fresh browser
observation. It did not repair the Dublin loop and was fully reverted. Enabling
trip-type context on every form state also made the policy worse by repeatedly
selecting the origin field; it is not recommended. These negative results show
that the remaining gap is not explained by raw inference speed or a simple UI
sleep. It is a completion/recovery-policy weakness under particular Google UI
states.

## Decision

r205 is the strongest single-checkpoint *coverage* candidate: it handles
ordinary one-way, round trip, and all currently implemented constraint
families. It is not yet the most reliable single recommendation because its
ordinary one-way gate was 15/18 versus r166's 18/18.

Until that recovery gap is repaired on development data and confirmed on a
fresh frozen suite:

- use r134 for the established dedicated one-way path;
- use r166 for mixed one-way/round-trip work;
- use r205 when the additional flight constraints are required or when testing
  the unified-coverage candidate.

The next model update should target post-calendar completion and recovery
states, then rerun this exact gate without altering r134, r166, or r205.
