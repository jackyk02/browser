# Google Flights constraints: r202

## Outcome

r202 extends the retained r196 Flights/lodging checkpoint with one conditional
`flight_constraint` adapter for nonstop-only and maximum-price requests. The
general state/action heads are byte-identical to r196; ordinary Flights and
lodging requests continue to use the unchanged base and existing modes.

| Development policy | Strict completion | Weighted decision latency | Mean task time |
| --- | ---: | ---: | ---: |
| Released r196, same constraint harness | 0/6 | 54.4 ms | 9.13 s* |
| **r202** | **5/6** | **107.6 ms** | **8.39 s*** |
| Jev | **6/6** | 235.2 ms | 10.59 s |

`*` The all-task means include failed runs and therefore are not completion-time
comparisons. On the five routes completed by both r202 and Jev, r202 averaged
106.9 ms per decision and 9.34 seconds end to end, versus 237.0 ms and 10.41
seconds for Jev.

The one r202 failure occurred before the constraint adapter was invoked: the
retained r196 form policy opened passenger controls instead of filling the
Warsaw/Stockholm route. r202 completed every task that reached the result
filters (5/5). Jev completed all six.

These are development results. The separate six-route `eval` split in
`experiments/google_flight_constraints/tasks.json` remains sealed.

## What was learned

The policy handles three observed stages:

1. choose the requested filter among semantically similar filter buttons;
2. select `Nonstop only` or the best valid route-specific price step;
3. close the dialog, recover from an observed Google result error with Reload,
   and stop only after independent verification.

Google's maximum-price slider uses a route-dependent step. A $500 request can,
for example, expose $30 increments. The compact request marks $480 as the
highest selectable value that does not exceed $500, while retaining nearby
lower and over-budget options as hard negatives. The executor applies only the
action CLM selected.

The v3 curriculum contains 486 unique states (1,944 weighted training rows)
and a 528-row offline test. Training price goals are
`{300, 500, 700, 900, 1100}`; test goals are
`{400, 600, 800, 1000}`. The live evaluation routes and dates do not appear in
either split.

Using the official frozen-Qwen choice fine-tuning recipe, the initialized r196
head scored 30.68% on v3's test and the full trained head scored 100%. A
validation-selected rank-16 adapter retained 100% on all 528 test rows; ranks
4 and 8 scored 98.48%. Rank selection used validation, not test.

## Trajectories and controls

Matched Jev collection produced six independently verified successes and 122
recorded decisions. Every decision records the compact browser state, complete
candidate set, selected discrete action, operation type, target element,
confidence, and latency. Only verified successes were exported to
`research_data/google_flight_constraints/verified-jev-dev/`.

The core `jev_ultrafast/` harness is unchanged. The constraint experiment adds
an experiment-layer observer because Google's Stops/Price popovers sit under an
`aria-hidden` ancestor and are absent from the frozen core snapshot. It exposes
the native Stops radio controls and the Price slider's live min/max/step as
discrete observed actions. The standard exact-city text helper is retained
after the policy chooses a field; calendar, filter, price, Reload, and DONE
choices remain learned.

## Artifacts

- Tasks and runner: `experiments/google_flight_constraints/`
- Selected curriculum: `research_data/google_flight_constraints/constraint-v3/`
- Verified Jev trajectories: `research_data/google_flight_constraints/verified-jev-dev/`
- Official training summaries:
  `research_data/training_summaries/google_flight_constraints/r202/`
- Matched result summaries:
  `docs/research/evidence/google-flight-constraints-{r196,r202,jev}-dev6.json`
