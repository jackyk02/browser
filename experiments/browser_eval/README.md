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
  calendar checkpoint.
- `start_browser.py`: starts the dedicated local Chrome profile.

The recommended Google configuration is one general CLM policy
(`clm-browser-stable-incremental-r73`) plus one learned calendar policy
(`clm-calendar-multitask-v1`). No deterministic calendar controller is required.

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
  --model clm --clm-url http://127.0.0.1:8094 \
  --clm-model clm-browser-stable-incremental-r73 \
  --stable-flight-state \
  --clm-calendar-multitask-model clm-calendar-multitask-v1 \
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
