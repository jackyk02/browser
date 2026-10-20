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
- `start_browser.py`: starts the dedicated local Chrome profile.

The recommended Google configuration is `clm-browser-unified-r134`: one served
checkpoint with a retained general path and a conditional low-rank calendar
adapter. It requires no deterministic calendar controller and completed 18/18
development regressions on the six-route suite after repairing r132's missing-
destination failure. The original fresh promotion was 17/18 for both r132 and
the two-checkpoint r73 + calendar reference.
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
  --model clm --clm-url http://127.0.0.1:8103 \
  --unified-flight-model clm-browser-unified-r134 \
  --preemptive-calendar \
  --exact-task-text-helper \
  --origin Zurich --destination London --date 2026-11-14 \
  --output artifacts/manual/clm-zurich-london
```

`--exact-task-text-helper` supplies a city string only after the policy chooses
`TYPE_TEXT` and a target field. The operation, target, autocomplete option,
calendar action, Search, and terminal decisions remain learned.

See [`docs/research/REPRODUCE.md`](../../docs/research/REPRODUCE.md) for the full
reproduction guide and [`docs/research/RESULTS.md`](../../docs/research/RESULTS.md)
for selected results.
