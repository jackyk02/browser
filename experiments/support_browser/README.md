# Customer-support browser benchmark

This experiment tests whether a CLM browser policy trained on Google Flights can
transfer to a different interactive UI. It uses the repository's unchanged
`jev_ultrafast.Agent` loop and action protocol against a deterministic local
support portal.

The workflow is:

1. open the assigned ticket from six similar tickets;
2. select a resolution route and priority;
3. type the required internal note;
4. confirm identity verification;
5. apply the resolution and stop.

The independent verifier checks the final route, priority, exact note, identity
checkbox, and completion state. A trial is successful only when every check
passes. Training and development ticket messages are disjoint.

## Data

`tasks.json` contains 15 training tasks and 10 held-out development tasks.
`extra_train_tasks.json` adds 25 training tasks, giving 40 training tasks total
and eight examples for each resolution route. `factorial_train_tasks.json` adds
20 training tickets covering every route-by-priority combination exactly once.
The full training pool therefore has 60 tickets; the ten development tickets
remain unchanged. The inbox rotates targets and decoys across positions so
position and repeated-decoy shortcuts are not useful.

Successful Jev trajectories are exported with the browser state, all candidate
actions, selected discrete action, operation, and target element for each step.
Only trials that pass the end-to-end verifier are eligible for export.

## Run a held-out evaluation

With the experimental CLM tunnel available at `http://127.0.0.1:8083`:

```sh
.venv/bin/python -m experiments.support_browser.runner \
  --model clm \
  --split dev \
  --start-at-ticket \
  --clm-url http://127.0.0.1:8083 \
  --clm-model clm-support-r54-decoy-balanced \
  --max-seconds 12 \
  --max-actions 8 \
  --output artifacts/support-browser/my-support-run
```

Omit `--start-at-ticket` to include inbox ticket identification. Use
`--model jev` for the Jev baseline.

Joint-action checkpoints score each complete browser action (for example,
`select Resolution route → Restore account access`) in one choice instead of
first choosing an operation and then choosing its target. Run those checkpoints
with `--clm-joint-action`; the browser harness and verifier stay unchanged.

To evaluate the confidence-gated research policy, add
`--clm-joint-fallback-jev --clm-joint-fallback-margin 0.3110287285767272`. Adding
`--clm-joint-fallback-on-repeat` also consults Jev when CLM proposes an action
already executed earlier in the task. The fallback wrapper records the reason,
both model latencies, and whether Jev was used in every decision trace. The
margin was selected on training decisions to intercept at least 95% of their
errors; the final evaluation remains sealed.

Pass `--ui-mode staged` to show route, priority, and completion controls in
three sequential stages. Training-only recovery collection can additionally use
`--seed-recovery route` or `--seed-recovery priority`; these start from one
deliberately wrong selection and still require independent end-state success.
Training-only partial-progress collection can use `--seed-progress priority` or
`--seed-progress verified` (and the other listed variants) to expose successful
recoveries where a correct control must be preserved rather than repeated.

The current results and checkpoint decision are documented in
`artifacts/reports/2026-10-10-support-joint-action.md`.
