# Curated research datasets

This directory contains the compact, shareable training and held-out decision
rows for the selected checkpoints. It deliberately excludes raw screenshots,
browser profiles, embedding caches, failed trajectories, and repeated live-run
traces.

| Directory | Used for | Approximate size |
| --- | --- | ---: |
| `google_r73/` | `clm-browser-stable-incremental-r73` general Google Flights head | 15 MB |
| `google_calendar_multitask_v1/` | Recommended Google learned calendar head | 13 MB |
| `multisite_r125/` | Current Google/Booking/Expedia general head | 17 MB |
| `multisite_calendar_r115/` | Current Booking/Expedia learned calendar head | 14 MB |
| `training_summaries/` | Official trainer arguments and selected offline metrics | < 20 KB |

Each choice row contains the encoded browser state, the complete candidate
action question, the selected ground-truth action, task ID, and provenance.
Training rows derive from successful, independently verified trajectories.
Held-out rows remain task-disjoint according to the corresponding manifest.

Absolute workstation and GPU-runtime prefixes were replaced with portable
relative paths or `${CLM_RUNTIME}`. This changes provenance strings only; it does
not change state, candidate, or label content. File hashes for this sanitized
share are recorded in `MANIFEST.sha256`.

These are derived research datasets from public website UI states. They contain
no credentials, cookies, browser profiles, or private customer data. Review the
upstream websites' and model repositories' terms before public redistribution.
