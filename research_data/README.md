# Curated research datasets

This directory contains the compact, shareable training and held-out decision
rows for the selected checkpoints. It deliberately excludes raw screenshots,
browser profiles, embedding caches, failed trajectories, and repeated live-run
traces.

| Directory | Used for | Approximate size |
| --- | --- | ---: |
| `google_r73/` | `clm-browser-stable-incremental-r73` general Google Flights head | 15 MB |
| `google_calendar_multitask_v1/` | Recommended Google learned calendar head | 13 MB |
| derived r128 mix | `clm-browser-unified-r128`; rebuilt from the two Google directories above | not duplicated |
| `google_r132_focus/` | Nineteen Search repairs plus nineteen destination anchors for r132 | < 1 MB |
| `google_r134_focus/` | Four grouped destination/Search repair rows for r134 | < 1 MB |
| `multisite_r125/` | Current Google/Booking/Expedia general head | 17 MB |
| `multisite_calendar_r115/` | Current Booking/Expedia learned calendar head | 14 MB |
| `training_summaries/` | Official trainer arguments and selected offline metrics | < 20 KB |

Each choice row contains the encoded browser state, the complete candidate
action question, the selected ground-truth action, task ID, and provenance.
Training rows derive from successful, independently verified trajectories.
Held-out rows remain task-disjoint according to the corresponding manifest.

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
