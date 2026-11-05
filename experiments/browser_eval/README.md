# Google Flights evaluation

This package is the main research layer for comparing Jev and CLM on the same
Browser Harness action space. It keeps task selection, model choice, trace
collection, verification, dataset export, and offline replay outside the small
`jev_ultrafast/` loop.

## Supported runtime

- `runner.py`: runs frozen train/development/evaluation manifests.
- `manual_flight.py`: runs an arbitrary route without admitting it to a split.
- `protocol.py`: converts an observed page into model questions and maps the
  selected answer back to an observed action.
- `stable_flight_state.py`: provider-specific noise removal used by the r73
  joint-action policy.
- `joint_action.py`: scores complete operation-target candidates.
- `calendar_multitask_composite.py`: routes dense calendar states to the learned
  calendar question format; it can use the same checkpoint as the general
  policy.
- `build_true_unified_multitask.py`: builds the balanced one-checkpoint r128
  training view from the included general and calendar datasets.
- `build_postcalendar_balanced_curriculum.py`: builds r132's balanced Search
  repair without changing the held-out set.
- `build_grouped_focus_curriculum.py`: adds r134's four focused repair rows
  while keeping repeated copies in the same train/validation group.
- `compose_unified_flights_checkpoint.py`: creates r206 by retaining r166's
  ordinary/calendar/autocomplete behavior and exactly rebasing r205's learned
  constraint modes onto that base.
- `augment_calendar_long_horizon.py`: creates grouped, task-disjoint
  long-horizon calendar curricula without route-specific labels.
- `replace_checkpoint_mode.py`: creates r212 by exactly replacing only r206's
  learned calendar mode with the selected r211 calendar weights.
- `start_browser.py`: starts the dedicated local Chrome profile.

The recommended Google configuration is `clm-flights-unified-r206`: one served
checkpoint covering one-way, round-trip, and the implemented result
constraints. It requires no deterministic calendar controller and passed
18/18 matched one-way runs, 5/5 strict round trips, and 8/8 frozen constraint
tasks. r134, r166, and r205 remain frozen reference checkpoints.
The experimental `clm-flights-unified-r212` checkpoint keeps every non-calendar
r206 mode unchanged and improves late-date one-way behavior. It scored 6/6
correct route/date and 5/6 strict on a fresh sealed set 298–328 days ahead.
Use it with `--abstract-calendar-stage-state`; r206 remains the broad default
until mixed-ticket and constraint regressions are complete.
The historical r128 configuration used one completely shared projection and
scored 8/18 on the same routes.

## Data pipeline

- `collect_recovery.py`: collects successful training-only recovery trajectories.
- `export_successful.py`: emits audited trajectory and typed-choice JSONL only
  after independent end-to-end verification.
- `build_choice_dataset.py` and `build_stable_joint_dataset.py`: build leakage-
  checked CLM training views.
- `generate_qwen_hard_negatives.py` and
  `build_qwen_hard_negative_curriculum.py`: create and audit semantically similar
  incorrect candidate actions.
- `score_choice_dataset.py`: replays a served checkpoint on recorded states.
- `gepa_optimize.py`: prompt-optimization pilot restricted to train/development.

The remaining scripts are named, one-purpose ablations retained for auditability.
They are not imported by the supported runtime unless explicitly selected.

## Quick run

```bash
uv run python -m experiments.browser_eval.start_browser

uv run python -m experiments.browser_eval.manual_flight \
  --model clm --clm-url http://127.0.0.1:8131 \
  --unified-flight-model clm-flights-unified-r206 \
  --exact-task-text-helper \
  --goal-conditioned-trip-type \
  --autocomplete-match-status \
  --autocomplete-match-mode \
  --origin Zurich --destination London --date 2026-11-14 \
  --output artifacts/manual/clm-zurich-london
```

`--exact-task-text-helper` supplies a city string only after the policy chooses
`TYPE_TEXT` and a target field. The operation, target, autocomplete option,
calendar action, Search, and terminal decisions remain learned.

See [`docs/research/REPRODUCE.md`](../../docs/research/REPRODUCE.md) for the full
reproduction guide and [`docs/research/RESULTS.md`](../../docs/research/RESULTS.md)
for selected results.
