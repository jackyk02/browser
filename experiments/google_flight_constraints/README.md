# Google Flights constraint experiment

This package extends the existing Google Flights workflow with independently
verified result filters. The currently exercised constraints are:

- `nonstop`: select Google's exact nonstop result filter;
- `max_price_usd`: choose the highest live slider value that does not exceed
  the requested maximum;
- `airline`: apply an exact airline-only filter;
- `carry_on_bags`: set the requested carry-on count (currently evaluated at
  one bag);
- `departure_before_hour`: set Google's Latest departure slider to the
  requested hour boundary.

The core `jev_ultrafast/` harness is unchanged. Site-specific observation and
execution live in `browser.py`. CLM still chooses the filter family and target.
The experiment adapter only exposes controls that the generic observer cannot
reliably execute: Stops radios, the Price slider, and a stable airline-only
operation backed by Google's native select-all switch and airline checkbox.

## Checkpoints

- `clm-flights-constraints-r203`: established nonstop and maximum-price policy.
- `clm-flights-constraints-r204`: adds the `flight_constraint_v2` adapter for
  exact airline selection while retaining r203's existing modes.
- `clm-flights-constraints-r205`: replaces only r204's extended-filter adapter
  with a rank-16 update trained on disjoint latest-departure hours. It retains
  airline, bag, nonstop, and price behavior and is served GPU-locally on port
  `8130`.

Use `--flight-form-stage` for the intended learned form policy. Without it, the
unrelated general browser head can enter the passenger menu before the search;
that is not a constraint-policy decision.

## November 2 development evidence

All routes below are development tasks. The sealed six-task evaluation split
in `tasks.json` was not opened.

| Slice | Checkpoint | Result | Mean end-to-end | Mean decision latency |
|---|---|---:|---:|---:|
| Original nonstop/price development set | r204 | 6/6 | 7.07 s | 19.4 ms |
| Exact airline, repeat pass | r204 | 2/2 | 6.68 s | 9.9 ms |
| Airline + nonstop + price | r204 | 2/2 | 9.33 s | 69.1 ms |
| One carry-on bag, no bag-specific training | r204 | 2/2 | 6.53 s | 50.8 ms |
| Latest-departure boundary, fixed held-out hours | r205 | 2/2 | 7.62 s | 94.1 ms |
| Latest-departure boundary, warm repeat | r205 | 2/2 | 7.18 s | 21.7 ms |
| Airline regression | r205 | 2/2 | 7.75 s | 79.8 ms |
| Carry-on regression | r205 | 2/2 | 6.52 s | 54.0 ms |
| Airline + nonstop + price regression | r205 | 2/2 | 9.05 s | 64.2 ms |

The exact-airline slice also passed its initial two single-task runs, so airline
selection was 4/4 across two fresh browser sessions per route. The carry-on
result is a zero-shot transfer of the relation-based filter representation, not
a new bag checkpoint. r204 failed both frozen time tasks by repeatedly choosing
adjacent hours. r205 then passed the same hours, 12 and 18, even though both
were excluded from training and offline test rows.

## Layout

- `tasks.json`: six development tasks and a separate sealed six-task evaluation
  split for nonstop/price;
- `airline_smoke_tasks_v1.json`: two frozen current-UI airline tasks;
- `constraint_combo_smoke_tasks_v1.json`: two airline + nonstop + price tasks;
- `bag_smoke_tasks_v1.json`: two carry-on transfer probes;
- `time_smoke_tasks_v1.json`: two latest-departure probes whose requested hours
  are excluded from the training and offline-test datasets;
- `runner.py`: matched execution, independent verification, metrics, and
  trajectory recording;
- `state.py`: compact constraint state, candidate relations, and question-mode
  routing;
- `browser.py`: experiment-only native-control observation and execution;
- `build_dataset.py`: threshold-disjoint nonstop/price curriculum;
- `build_extended_dataset.py`: airline curriculum with held-out airline names
  and retained nonstop/price rows;
- `build_time_dataset.py`: time-boundary curriculum with adjacent-hour hard
  negatives and explicit live-probe exclusions;
- `export_verified.py`: exports only trajectories whose final browser state
  passed verification.

## Reproduce the original six-task development check

```bash
uv run python -m experiments.google_flight_constraints.runner \
  --model clm \
  --split dev \
  --tasks-path experiments/google_flight_constraints/tasks.json \
  --clm-url http://127.0.0.1:8130 \
  --clm-model clm-flights-constraints-r205 \
  --flight-form-stage \
  --max-seconds 90 --max-actions 55 \
  --output artifacts/eval/flight-constraints-dev-r205
```

The runner refuses to open the evaluation split unless `--allow-eval` is
explicitly provided. Keep it sealed until checkpoint selection and the protocol
are fixed.

Earlier r203 findings are in
[`docs/research/reports/google-flight-constraints-r203.md`](../../docs/research/reports/google-flight-constraints-r203.md).
The November 2 extension is summarized in
[`docs/research/reports/filter-generalization-r204.md`](../../docs/research/reports/filter-generalization-r204.md).
