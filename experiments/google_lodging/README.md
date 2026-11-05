# Google Hotels and Vacation Rentals transfer

This package tests transfer from the selected Google Flights policy to the two
structurally related Google lodging surfaces.

## Experimental controls

- `tasks.json` declares 8 training, 6 development, and 6 sealed evaluation
  tasks. Locations are disjoint across splits.
- `probe_tasks.json` contains six additional Hotels-only cities absent from
  training, development, sealed evaluation, and the autocomplete curriculum.
  These are reusable generalization/cache diagnostics, not training data.
- `extended_probe_tasks.json` adds eight more training-absent Hotels locations
  and later dates to stress longer calendar navigation. It is also excluded
  from training and sealed evaluation.
- `rental_probe_tasks.json` contains six Vacation Rentals-only locations absent
  from every serialized lodging training row and all other declared task/probe
  manifests. It measures surface transfer separately from the Hotels probes.
- `extended_rental_probe_tasks.json` adds four more training-absent rental
  locations after the visible-tab verifier was tightened. It is a fresh
  generalization check, not training data.
- `filter_probe_tasks.json` contains six held-out filter tasks spanning guest
  rating, amenity, and property type on both lodging surfaces. Its requested
  values are excluded as labels from the filter training set.
- `filter_promotion_tasks_v2.json` is the frozen current-UI promotion manifest:
  six training-absent locations balanced across Hotels/Vacation Rentals and
  the 4+ rating, Pool, and Free Wi-Fi controls still exposed on both surfaces.
- Every run uses a fresh browser context. Surface selection is setup, not a
  scored model action.
- The model chooses every scored form, autocomplete, calendar, guest, WAIT,
  and DONE action. There is no deterministic calendar controller.
- Exact observed date cells are tagged with the cacheable relation
  `exact requested date` or `other date`; CLM selects the indexed cell. This is
  structured preprocessing, not raw date-string equality.
- An exact-text helper supplies only the requested location after the model
  chooses the location field.
- The calendar snapshot makes the task's two dates observable when Google
  keeps them off-screen. It does not choose either date.
- The verifier, not model `DONE`, determines success from location, both exact
  dates and years, guest count, surface, and visible property results.
- The sealed `eval` split requires an explicit `--allow-eval` flag and remained
  unopened during model selection.

## Data and training entry points

| Module | Purpose |
|---|---|
| `collect.py` | Collect train/dev trajectories with the verified expert. |
| `export_verified.py` | Export only independently verified successful trajectories. |
| `build_cotrain_dataset.py` | Build matched lodging-only and Flights+lodging curricula. |
| `build_action_mode_dataset.py` | Build the lodging form/guest/completion mode. |
| `build_calendar_dataset.py` | Build lodging calendar stages, including wrong-date hard negatives. |
| `build_navigation_dataset.py` | Build the direction curriculum for long-horizon lodging calendars. |
| `build_exact_date_dataset.py` | Reproduce the rejected raw-date equality ablation. |
| `build_filter_dataset.py` | Build requested-filter choices with same-category hard negatives. |
| `runner.py` | Run matched live Hotels/Vacation Rentals evaluation. |

The official frozen-Qwen CLM trainer is used on the resulting typed-choice
datasets. Conditional low-rank adapters preserve the shared Flights base while
giving lodging form and lodging calendar requests distinct learned modes in
one checkpoint.

## Current result

See the selected
[`r194 report`](../../docs/research/reports/google-lodging-transfer-r194.md)
and the chronological
[`zero-shot r166`](../../docs/research/reports/google-lodging-zero-shot-r166.md),
[`r189`](../../docs/research/reports/google-lodging-transfer-r189.md), and
[`r183`](../../docs/research/reports/google-lodging-transfer-r183.md) reports.
The short version: `clm-flights-lodging-r194` completed both Hotels-only probe
sets (**14/14** locations total), completed both Vacation Rentals-only probes
(**10/10** training-absent locations), and retained **6/6** on the original
mixed Hotels/Vacation Rentals development set under the stricter visible-tab
verifier. The sealed final evaluation has not been opened.

The selected runner settles a learned calendar navigation action on the stable
visible finite date set, excluding volatile prices and unrelated listing-card
mutations. A warm six-route Hotels regression remained 6/6. Use
`--legacy-calendar-settle` only to reproduce the broader page-mutation wait in
the latency ablation; it is not the recommended runtime.

Example development run:

```bash
uv run python -m experiments.google_lodging.runner \
  --split dev \
  --clm-url http://127.0.0.1:8122 \
  --clm-model clm-flights-lodging-r194 \
  --output artifacts/google-lodging/live-dev-r194
```

## Selected filter extension

`clm-flights-lodging-filters-r196` retains r194 and adds one rank-4
`lodging_filter` adapter inside the same served checkpoint. After generic UI
settling and stale-node repairs, the frozen current-UI gate passed **18/18
valid policy trials** and the ordinary six-task lodging regression passed
**6/6**. The three scheduled passes were 16/18 raw because one Google form
failed to initialize and one model request failed before any decision; those
two zero-decision infrastructure trials are preserved in the evidence and
were replaced exactly once. The matched r194 control passed 5/6.
With the checkpoint unchanged, the later already-opened audit passed **10/10
strict** across plain and filtered Hotels/Vacation Rentals tasks after generic
calendar/form/filter execution-race fixes. r196 is therefore the current
development default; r194 remains the no-filter ablation.

The original six-task sealed evaluation was then opened once and scored
**5/6** (Hotels 3/3, Vacation Rentals 2/3). After generic place-entity and
query-retry fixes were developed on different locations, a broader second
manifest was frozen. Its development gate passed 6/6 and its final split
passed **11/12** (Hotels 6/6, Vacation Rentals 5/6). The one final failure
selected `baku azerbaijan continent` instead of the real geographic option;
the resulting anti-bot page then triggered the surface-preservation guard. See the
[r196 report](../../docs/research/reports/google-lodging-filters-r196.md) and
[task-by-task audit](../../docs/research/reports/google-lodging-r196-posttrain-audit-v2.md),
[original sealed evaluation](../../docs/research/reports/google-lodging-r196-sealed-evaluation.md),
and [broader generalization evaluation](../../docs/research/reports/google-lodging-r196-generalization-v2.md).
The generic classifier was tightened after that score froze; an explicitly
post-evaluation Baku regression and 2/2 fresh training-absent rental probes
passed, but the sealed score remains 11/12. The fresh probes are declared in
`posteval_autocomplete_probe_v1.json`.

The post-fix runtime was then frozen with a second twelve-task final manifest,
`generalization_eval_v3.json`. On one raw attempt per task, r196 configured
**12/12** correctly and passed **11/12** strictly. Hotels passed 6/6 and
Vacation Rentals 5/6; Dushanbe had every requested setting applied but no
visible property cards. See the
[v3 report](../../docs/research/reports/google-lodging-r196-generalization-v3.md).
Audit later found that the saved page contained the singular label `1 result`,
which the plural-only verifier rejected. After correcting that generic regex,
the unchanged checkpoint passed the complete live regression **12/12 strict**.
See the
[November 5 regression report](../../docs/research/reports/perfect-regression-20261105.md).

```bash
uv run python -m experiments.google_lodging.runner \
  --tasks-path experiments/google_lodging/filter_promotion_tasks_v2.json \
  --split probe \
  --clm-url http://127.0.0.1:8125 \
  --clm-model clm-flights-lodging-filters-r196 \
  --output artifacts/google-lodging/filter-promotion-v2-r196
```
