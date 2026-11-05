# Curated research datasets

This directory contains the compact, shareable training and held-out decision
rows for the selected checkpoints. It deliberately excludes raw screenshots,
browser profiles, embedding caches, failed trajectories, and repeated live-run
traces. Some lodging curricula contain explicit optimization repeats recorded
in their manifests; these are training rows, not duplicated browser traces.

| Directory | Used for | Approximate size |
| --- | --- | ---: |
| `google_r73/` | `clm-browser-stable-incremental-r73` general Google Flights head | 15 MB |
| `google_calendar_multitask_v1/` | Recommended Google learned calendar head | 13 MB |
| derived r128 mix | `clm-browser-unified-r128`; rebuilt from the two Google directories above | not duplicated |
| `google_r132_focus/` | Nineteen Search repairs plus nineteen destination anchors for r132 | < 1 MB |
| `google_r134_focus/` | Four grouped destination/Search repair rows for r134 | < 1 MB |
| `multisite_r125/` | Current Google/Booking/Expedia general head | 17 MB |
| `multisite_calendar_r115/` | Current Booking/Expedia learned calendar head | 14 MB |
| `google_lodging/` | Verified Hotels/Vacation Rentals rows, matched co-training curricula, and lodging modes | 88 MB |
| `google_flight_constraints/` | Nonstop/maximum-price curricula plus six verified Jev development trajectories | < 10 MB |
| `training_summaries/google_calendar/` | Long-horizon calendar r207/r209/r211 trainer records and r212 composition audit | < 100 KB |
| `training_summaries/` | Official trainer arguments and selected offline metrics | < 20 KB |

Each choice row contains the encoded browser state, the complete candidate
action question, the selected ground-truth action, task ID, and provenance.
Training rows derive from successful, independently verified trajectories.
Held-out rows remain task-disjoint according to the corresponding manifest.

The lodging folder keeps the chronological r171-r196 development datasets so
the negative and selected comparisons can be reproduced. Evaluation tasks are
not exported into these training rows; frozen manifests and one-attempt results
live under `experiments/google_lodging/` and `docs/research/evidence/`. The
selected endpoint uses `action-mode-v1`,
`calendar-stage-v3`, `autocomplete-v2`, and r194's synthetic
long-horizon-navigation mode; `verified-v1` and the co-training folders
document their successful-trajectory sources and shared-policy experiments.
The deterministic navigation builder plus official trainer/adapter summaries
for r194 are included under `training_summaries/google_lodging/r194/`. The
r196 `filter-v1` dataset contains requested-filter choices with same-category
hard negatives; its 192-row held-out split and training/adapter summaries are
under `training_summaries/google_lodging/r196/`. Live probe values are excluded
as requested training labels. The
rejected raw exact-date ablation is retained under `r195-rejected/`.

The flight-constraint folder keeps the chronological v1-v3 curricula. v3 is
the selected r202 constraint view retained inside r203: route-dependent slider
steps, requested-option relations, result-error recovery, and
threshold-disjoint offline testing. Its
six serialized `eval` routes were not used for checkpoint selection and were
later opened once with frozen r206. `verified-jev-dev` contains only the six
development trajectories that passed independent route, date, filter, and
visible-result verification; failed runs and screenshots are excluded. r203's
additional `flight_form` adapter reuses the curated form-stage v2 curriculum;
its rank sweep and selection are recorded under
`training_summaries/google_flight_constraints/r203/`.

The long-horizon calendar curricula and exact trainer arguments are summarized
under `training_summaries/google_calendar/`. r211 uses a route-independent
requested-date relation state and was merged into r206 by exact mode
replacement to create r212. The corresponding frozen task manifest remains in
`experiments/browser_eval/calendar_horizon_eval_v1.json`; its evaluation rows
were never added to training.

`training_summaries/r128.json` records the selected unified training run. The
derived r128 training view is intentionally not duplicated in Git: run
`experiments.browser_eval.build_true_unified_multitask` with four general
rehearsal copies as documented in `docs/research/REPRODUCE.md`.

The r132 general training view is likewise derived rather than duplicated. Run
`experiments.browser_eval.build_postcalendar_balanced_curriculum` with
`google_r73/all`, the two files in `google_r132_focus/`, and four copies. The
general and conditional-calendar training summaries are stored as
`training_summaries/r132-general.json` and
`training_summaries/r132-calendar-adapter.json`.

The r134 micro-update starts from r132's general path. Run
`experiments.browser_eval.build_grouped_focus_curriculum` with the r132 base,
`google_r134_focus/focus.jsonl`, eight copies, and seed 133. Repeated copies
retain the same row ID, preventing identical examples from crossing the
trainer's group split. `r134-general.json` records the training run;
`r134-deployed-general-eval.json` scores the exact deployed epoch-1 weights on
the unchanged test; and `r134-calendar-adapter.json` records the retained
calendar adapter.

Absolute workstation and GPU-runtime prefixes were replaced with portable
relative paths or `${CLM_RUNTIME}`. This changes provenance strings only; it does
not change state, candidate, or label content. File hashes for this sanitized
share are recorded in `MANIFEST.sha256`.

These are derived research datasets from public website UI states. They contain
no credentials, cookies, browser profiles, or private customer data. Review the
upstream websites' and model repositories' terms before public redistribution.
