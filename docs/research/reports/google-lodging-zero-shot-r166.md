# Google lodging zero-shot transfer: r166

Date: 2026-10-27
Checkpoint: `clm-browser-triptype-r166` (weights unchanged)
Surfaces: Google Hotels and Google Vacation Rentals

## Result

r166 completed **0/6** development tasks: 0/3 Hotels and 0/3 Vacation Rentals.
The sealed six-task evaluation split was not opened.

This is a clean representation-boundary result rather than six unrelated
failures. On every development task, the first selected action was
`TYPE_TEXT` on **Check-out**, with 90.0–97.3% probability. The correct first
step was to replace the wrong default location; `TYPE_TEXT` on the location
field received only 0.01–0.19% probability. The exact-text helper correctly
refused to invent a date value, so no incorrect action was executed.

| Surface | Tasks | Completed | Repeated first failure |
|---|---:|---:|---|
| Hotels | 3 | 0 | Typed into Check-out instead of correcting location |
| Vacation Rentals | 3 | 0 | Typed into Check-out instead of correcting location |
| **Total** | **6** | **0** | **6/6 same boundary** |

Across the six first decisions, the selected wrong action averaged 94.0%
probability, while the location action averaged 0.086%. On the first full pass,
first-decision CLM server processing averaged 65.8 ms (58.6 ms median). An
exact repeated pass then hit the embedding/answer cache at 0.8–1.3 ms server
time. Client-observed time through the SSH tunnel was much noisier, so this
pilot should be read as an accuracy/transfer result rather than a replacement
for the matched latency benchmark.

## What was controlled

- The checkpoint weights and r166 request modes were unchanged.
- Each trial used a fresh browser context.
- Surface selection (Hotels versus Vacation Rentals) was setup, not a scored
  task action.
- Google's default location, dates, and guest count were retained. The policy
  had to notice and correct them.
- Sponsored and property listing cards were removed from the action candidates,
  while their presence remained available to the independent result verifier.
- The location helper could only provide task text after the policy selected
  the location field. It refused Check-in and Check-out.
- Calendar choices were reserved for r166's learned calendar modes; no
  deterministic date controller was used.

## Interpretation

The Google surfaces are visually and structurally related, but r166 has learned
Flights-specific field semantics. The lodging textboxes expose both `CLICK`
and `TYPE_TEXT`; the label **Check-out** appears sufficiently destination-like
to the Flights policy that it confidently selects it as a text target. Because
failure happens before autocomplete, calendars, guests, or completion, this
pilot does not yet measure transfer at those later stages.

The next useful experiment is small and targeted: collect successful lodging
trajectories that cover the first field, autocomplete, both dates, guest count,
and completion; co-train those rows with the retained Flights curriculum; then
compare (a) the co-trained checkpoint on both lodging and the frozen Flights
regression and (b) a lodging-only checkpoint on the same lodging development
tasks. Only after choosing between those approaches should the sealed lodging
evaluation set be opened.

## Evidence

- Task manifest: `experiments/google_lodging/tasks.json`
- Runner: `experiments/google_lodging/runner.py`
- State adapter: `experiments/google_lodging/state.py`
- Raw development artifacts: `artifacts/google-lodging/zero-shot-r166-dev-final/`
