# Reproduction guide

## Local setup

```bash
uv sync --dev
cp .env.example .env
uv run browser-harness --doctor
```

`TYPESAFE_API_KEY` is required for Jev. CLM experiments require a compatible
SystemOne endpoint that serves the model aliases in [`CHECKPOINTS.md`](CHECKPOINTS.md).
The model weights and Qwen3-8B encoder are external to this repository.

Install and run that service from the official
[`Contrastive-LM/CLM`](https://github.com/Contrastive-LM/CLM) repository. The
released starting checkpoint and fine-tuning recipe are documented in the
[`CLM-v0.1-8B` model card](https://huggingface.co/Contrastive-LM/CLM-v0.1-8B).
This repository supplies the browser integration, datasets, checkpoint aliases,
and evaluation code; the official CLM project supplies `clm-serve` and
`train/finetune_distillation.py`.

r212, r206, r205, r204, r203, r196, r194, r166, r160, r134, and r132 checkpoints contain a conditional adapter field that is not
supported by the released CLM runtime. The checked-in patch was produced against upstream
CLM commit `bb42c6c5bf914fd449bed2f6ca65be80602cb1f7`. Check out that revision,
then apply the exact small loader/routing patch from the root of the official
CLM checkout:

```bash
git apply /path/to/clm-browser-agent-research/runtime_patches/clm-conditional-adapter.patch
```

The patch only adds conditional projection loading, question-to-mode routing,
mode-separated cache namespaces, and the documented embedding batch flag. r73,
r128, raw CLM, and ordinary checkpoints continue to use the base path.

The expected endpoint aliases and exact service commands are in
[`SERVING.md`](SERVING.md). The selected unified r206 service uses port `8131`,
the experimental long-horizon r212 service uses port `8134`,
the mixed-ticket r166 reference uses port `8119`, the latest time-aware
constraint reference uses `8130`, the earlier r203
constraint reference uses `8128`, and the selected lodging r194 service uses
`8122`. The r160 predecessor
uses `8116`, the one-way r134 service uses `8103`, r132 uses `8101`, the
two-checkpoint Google reference uses `8094`, historical r128 uses `8096`, and
Booking/Expedia uses `8097`.

Start the dedicated browser once:

```bash
uv run python -m experiments.browser_eval.start_browser
```

## Google Flights: selected unified policy

One way:

```bash
uv run python -m experiments.browser_eval.manual_flight \
  --model clm \
  --clm-url http://127.0.0.1:8131 \
  --unified-flight-model clm-flights-unified-r206 \
  --exact-task-text-helper \
  --goal-conditioned-trip-type \
  --autocomplete-match-status \
  --autocomplete-match-mode \
  --results-evidence-gate \
  --origin Zurich --destination London --date 2026-11-14 \
  --output artifacts/manual/r206-zurich-london
```

Round trip from a controlled One way start:

```bash
uv run python -m experiments.browser_eval.manual_roundtrip \
  --clm-url http://127.0.0.1:8131 \
  --unified-flight-model clm-flights-unified-r206 \
  --goal-conditioned-trip-type \
  --autocomplete-match-mode \
  --start-one-way \
  --origin Seattle --destination "San Diego" \
  --departure 2027-01-12 --return-date 2027-01-16 \
  --output artifacts/manual/r206-roundtrip-seattle-san-diego.json
```

The same alias is used by the constraint runner. r206 is one checkpoint and
one endpoint; the observed UI/request format activates a learned conditional
mode inside that artifact. No deterministic calendar controller is used.

## Google Flights: long-horizon calendar candidate

Run the frozen long-horizon manifest against r212 with:

```bash
uv run python -m experiments.browser_eval.runner \
  --model clm \
  --split dev \
  --tasks-path experiments/browser_eval/calendar_horizon_eval_v1.json \
  --clm-url http://127.0.0.1:8134 \
  --unified-flight-model clm-flights-unified-r212 \
  --exact-task-text-helper \
  --goal-conditioned-trip-type \
  --autocomplete-match-status \
  --autocomplete-match-mode \
  --abstract-calendar-stage-state \
  --output artifacts/eval/r212-calendar-horizon-dev
```

The sealed split has already been opened and must not be rerun as a fresh
evaluation. Its one-attempt result was 6/6 correct route/date and 5/6 strict.
Use the development split for reproduction and read the
[r212 report](reports/google-flights-r212-calendar-generalization.md) for the
sealed evidence. r212 is a one-way calendar candidate; r206 remains the broad
default for round-trip and constraint work.

## Google Flights: Jev

```bash
uv run --env-file .env python -m experiments.browser_eval.manual_flight \
  --model jev \
  --origin Zurich --destination London --date 2026-11-14 \
  --output artifacts/manual/jev-zurich-london
```

## Google Flights: frozen one-way reference

```bash
uv run python -m experiments.browser_eval.manual_flight \
  --model clm \
  --clm-url http://127.0.0.1:8103 \
  --unified-flight-model clm-browser-unified-r134 \
  --preemptive-calendar \
  --exact-task-text-helper \
  --origin Zurich --destination London --date 2026-11-14 \
  --output artifacts/manual/r134-zurich-london
```

The exact-text helper is an evaluation control. It supplies the requested city
only after CLM chooses `TYPE_TEXT` and the correct field. r134 is one checkpoint
with a retained general path and a conditional low-rank calendar adapter. The
compact calendar request format determines the scoring mode; CLM still chooses
the calendar action and exact date.

## Google Flights: frozen round-trip and mixed-ticket reference

Round trip from a controlled One way start:

```bash
uv run python -m experiments.browser_eval.manual_roundtrip \
  --clm-url http://127.0.0.1:8119 \
  --unified-flight-model clm-browser-triptype-r166 \
  --goal-conditioned-trip-type --autocomplete-match-mode --start-one-way \
  --origin Seattle --destination "San Diego" \
  --departure 2027-01-12 --return-date 2027-01-16 \
  --output artifacts/manual/r166-roundtrip-seattle-san-diego.json
```

`--goal-conditioned-trip-type` does not choose the action. On the initial
selector and open ticket menu, it presents each unchanged candidate together
with the full goal so the same CLM weights can distinguish otherwise identical
one-way and round-trip browser states. `--autocomplete-match-mode` describes
each visible location option by its relation to the typed query; the r166
autocomplete adapter still scores and selects the discrete action.

## Google Flights: controlled round-trip start

This historical command deliberately initializes a fresh page to One way outside policy timing and
history. The learned r138 policy must switch it to Round trip and complete the
route and both dates:

```bash
uv run python -m experiments.browser_eval.manual_roundtrip \
  --clm-url http://127.0.0.1:8109 \
  --unified-flight-model clm-browser-roundtrip-r138 \
  --start-one-way \
  --origin Austin --destination Denver \
  --departure 2026-11-06 --return-date 2026-11-10 \
  --output artifacts/manual/r138-roundtrip-from-oneway.json
```

`--start-one-way` is an evaluation setup control, not a task action: it finishes
before the timer and policy history begin. The trace must contain the learned
ticket-menu and Round trip selections to pass.

## Google Flights: two-checkpoint reference

Replace the r134 configuration with:

```bash
--clm-url http://127.0.0.1:8094 \
--clm-model clm-browser-stable-incremental-r73 \
--stable-flight-state \
--clm-calendar-multitask-model clm-calendar-multitask-v1 \
--preemptive-calendar
```

## Google Flights: historical fully shared r128

```bash
uv run python -m experiments.browser_eval.manual_flight \
  --model clm \
  --clm-url http://127.0.0.1:8096 \
  --unified-flight-model clm-browser-unified-r128 \
  --exact-task-text-helper \
  --origin Zurich --destination London --date 2026-11-14 \
  --output artifacts/manual/r128-zurich-london
```

The same r128 projection weights choose general actions, calendar stages, and
exact dates. It scored 8/18 on the fresh promotion set versus 17/18 for both
r132 and the two-checkpoint reference.

## Google Flights: extended result filters

The r205 checkpoint supports the established nonstop and maximum-price filters,
plus exact airline, one carry-on bag, and a latest-departure boundary. Run the
two fixed time-boundary development probes with:

```bash
uv run python -m experiments.google_flight_constraints.runner \
  --model clm \
  --split dev \
  --tasks-path experiments/google_flight_constraints/time_smoke_tasks_v1.json \
  --clm-url http://127.0.0.1:8130 \
  --clm-model clm-flights-constraints-r205 \
  --flight-form-stage \
  --max-seconds 90 --max-actions 55 \
  --output artifacts/eval/flight-time-smoke-r205
```

The requested live hours, 12 and 18, are excluded from both serialized
training and offline-test rows. r204 failed these unchanged probes 0/2 by
choosing adjacent hours; r205 passed 2/2 and then 2/2 on a warm repeat. The
constraint evaluation was not used in r205 selection and was later opened once
with frozen r206. Dataset construction, live
regressions, and the one strict UI-label retry are documented in the
[`r204/r205 report`](reports/filter-generalization-r204.md).

## Matched Google task manifest

```bash
uv run python -m experiments.browser_eval.runner \
  --model clm --split dev \
  --clm-url http://127.0.0.1:8103 \
  --unified-flight-model clm-browser-unified-r134 \
  --preemptive-calendar \
  --exact-task-text-helper \
  --output artifacts/evaluations/google-dev-r134
```

Evaluation splits require explicit `--allow-eval`; final evaluation additionally
requires `--allow-final-eval`.

## Booking/Expedia transfer

```bash
uv run python -m experiments.multisite_flights.runner \
  --model clm --split dev --site expedia \
  --clm-url http://127.0.0.1:8097 \
  --clm-model clm-browser-multisite-candidate-status-r125 \
  --clm-calendar-model clm-calendar-multisite-r115 \
  --viewport-width 1440 --stop-after-query-submitted \
  --output artifacts/multisite-flights/evaluations/r125-r115-expedia-dev
```

Use `--booking-prefill-route` for the matched Booking protocol. Fully unprefilled
Booking is a harder diagnostic and is not yet reliable.

## Google Hotels and Vacation Rentals

Run the six-task, location-disjoint development set against the selected
lodging checkpoint:

```bash
uv run python -m experiments.google_lodging.runner \
  --split dev \
  --clm-url http://127.0.0.1:8122 \
  --clm-model clm-flights-lodging-r194 \
  --max-seconds 75 --max-actions 55 \
  --output artifacts/google-lodging/live-dev-r194
```

The runner selects Hotels versus Vacation Rentals as unscored setup, then CLM
chooses location-field, autocomplete, calendar, exact-date, guest, wait, and
completion actions. The exact-text helper supplies only the requested location
after CLM selects the location field. It uses the full geographic label by
default because that representation was both faster and less ambiguous than a
city-only query on the matched development and unseen-Hotels probes. The
independent verifier requires the
actually selected surface tab, location, both exact dates and years, adults,
and visible results. For Vacation Rentals, URL `ictx=3` alone is not accepted:
the visible navigation control must expose `aria-current=true`. The sealed
lodging evaluation split requires `--allow-eval` and should remain closed until
the checkpoint and protocol are frozen.

For r194, calendar direction remains a learned lodging-specific choice. Exact
date candidates use the generic relation labels `exact requested date` and
`other date`, which are computed from the requested date and observed calendar
cells. CLM still chooses the indexed browser action; treat the relation label
as structured evaluation preprocessing rather than raw date-string reasoning.

Run the non-training Hotels generalization/cache probe without opening the
sealed evaluation split:

```bash
uv run python -m experiments.google_lodging.runner \
  --tasks-path experiments/google_lodging/probe_tasks.json \
  --split probe \
  --clm-url http://127.0.0.1:8122 \
  --clm-model clm-flights-lodging-r194 \
  --max-seconds 60 --max-actions 45 \
  --output artifacts/google-lodging/probe-r194
```

Run the later eight-location probe, which includes long-horizon calendars:

```bash
uv run python -m experiments.google_lodging.runner \
  --tasks-path experiments/google_lodging/extended_probe_tasks.json \
  --split probe \
  --clm-url http://127.0.0.1:8122 \
  --clm-model clm-flights-lodging-r194 \
  --max-seconds 60 --max-actions 45 \
  --output artifacts/google-lodging/probe-r194-extended
```

Run the two Vacation Rentals-only probes without opening the sealed split:

```bash
uv run python -m experiments.google_lodging.runner \
  --tasks-path experiments/google_lodging/rental_probe_tasks.json \
  --split probe --surface vacation_rentals \
  --clm-url http://127.0.0.1:8122 \
  --clm-model clm-flights-lodging-r194 \
  --max-seconds 75 --max-actions 45 \
  --output artifacts/google-lodging/rental-probe-r194

uv run python -m experiments.google_lodging.runner \
  --tasks-path experiments/google_lodging/extended_rental_probe_tasks.json \
  --split probe --surface vacation_rentals \
  --clm-url http://127.0.0.1:8122 \
  --clm-model clm-flights-lodging-r194 \
  --max-seconds 75 --max-actions 45 \
  --output artifacts/google-lodging/rental-probe-r194-extended
```

Run the frozen current-UI filter promotion manifest against r196:

```bash
uv run python -m experiments.google_lodging.runner \
  --tasks-path experiments/google_lodging/filter_promotion_tasks_v2.json \
  --split probe \
  --clm-url http://127.0.0.1:8125 \
  --clm-model clm-flights-lodging-filters-r196 \
  --max-seconds 75 --max-actions 30 \
  --output artifacts/google-lodging/filter-promotion-v2-r196
```

The six frozen tasks cover guest rating, Pool, and Free Wi-Fi on both surfaces.
Property type was excluded before execution because Google's current UI had
removed or emptied that selector. The filter target values were excluded as
requested labels from the synthetic training rows. CLM chooses the category,
scroll, and exact option; the runner only exposes visible semantically valid
controls and rebinds the chosen option if React replaces its DOM node.

## Data and offline evaluation

Export only verified successful trajectories:

```bash
uv run python -m experiments.browser_eval.export_successful \
  --input artifacts/trajectories/jev-train \
  --output artifacts/datasets/jev-train
```

Build cross-site choice rows:

```bash
uv run python -m experiments.multisite_flights.build_cotrain_dataset --help
```

The actual CLM fine-tuning step follows the upstream frozen-Qwen encoder recipe.
This repository builds and audits the choice datasets; it does not vendor the
CLM training repository or model weights.

Sanitized copies of the selected JSONL train/test sets and their original
fine-tuning summaries are in `research_data/`. Convert JSONL to the Parquet
format expected by the upstream trainer with:

```bash
uv run python -m experiments.browser_eval.jsonl_choice_to_parquet \
  --source research_data/google_r73 \
  --output artifacts/parquet/google-r73
```

Build r128's one-checkpoint dataset from the two included source datasets:

```bash
uv run python -m experiments.browser_eval.build_true_unified_multitask \
  --general research_data/google_r73/all \
  --calendar research_data/google_calendar_multitask_v1/all \
  --output artifacts/datasets/google-unified-r128 \
  --without-policy-tags \
  --general-copies 4

uv run python -m experiments.browser_eval.jsonl_choice_to_parquet \
  --source artifacts/datasets/google-unified-r128 \
  --output artifacts/parquet/google-unified-r128
```

In the official CLM checkout, r128 used `train/finetune_distillation.py` with
the calendar multitask checkpoint as `--init-ckpt`, frozen `Qwen/Qwen3-8B`
embeddings, `--loss softce --targets hard`, `--preserve-questions
calendar_stage,click_target --preserve-weight 2.0`, batch 64, learning rate
`1e-4`, and seed 1234. The complete selected arguments and offline metrics are
recorded in `research_data/training_summaries/r128.json`.

Build the balanced r132 general-policy curriculum:

```bash
uv run python -m experiments.browser_eval.build_postcalendar_balanced_curriculum \
  --base research_data/google_r73/all \
  --search-rows research_data/google_r132_focus/search.jsonl \
  --destination-rows research_data/google_r132_focus/destination.jsonl \
  --copies 4 \
  --output artifacts/datasets/google-r132-general

uv run python -m experiments.browser_eval.jsonl_choice_to_parquet \
  --source artifacts/datasets/google-r132-general \
  --output artifacts/parquet/google-r132-general
```

The selected r132 general path warm-started r73 and used the official choice
trainer with hard targets, soft cross-entropy, batch 16, learning rate `5e-6`,
seed 132, and validation-accuracy checkpoint selection. The conditional
rank-128 calendar adapter stores an approximation of calendar multitask v1's
weight delta inside the same checkpoint while leaving the general path
unchanged for ordinary requests. Exact arguments and offline metrics are in
`research_data/training_summaries/r132-general.json` and
`r132-calendar-adapter.json`.

Build r134's grouped four-row repair on top of the r132 general dataset:

```bash
uv run python -m experiments.browser_eval.build_grouped_focus_curriculum \
  --base artifacts/datasets/google-r132-general/all \
  --focus-rows research_data/google_r134_focus/focus.jsonl \
  --copies 8 \
  --output artifacts/datasets/google-r134-general

uv run python -m experiments.browser_eval.jsonl_choice_to_parquet \
  --source artifacts/datasets/google-r134-general \
  --output artifacts/parquet/google-r134-general
```

The accepted micro-update warm-started r132 and used the official choice
trainer with hard targets, soft cross-entropy, batch 16, learning rate `1e-6`,
seed 133, and one epoch. The official selector retained epoch 0 because exact
validation accuracy tied, so the deployed epoch-1 candidate was separately
scored and then promoted through live regression. Its exact offline evaluation
is in `research_data/training_summaries/r134-deployed-general-eval.json`.

## Verification

```bash
uv run ruff check .
uv run pytest
node --check jev_ultrafast/static/app.js
node --check jev_ultrafast/snapshot.js
uv build
```

Live browser tests use provider websites and can change or encounter anti-bot
pages. Offline tests make no paid API calls.

## Google Flights constraints: r203

Build the selected threshold-disjoint curriculum:

```bash
uv run python -m experiments.google_flight_constraints.build_dataset \
  --output research_data/google_flight_constraints/constraint-v3
```

Run the sealed-by-default development manifest against a co-located service:

```bash
uv run python -m experiments.google_flight_constraints.runner \
  --model clm \
  --split dev \
  --clm-url http://127.0.0.1:8128 \
  --clm-model clm-flights-constraints-r203 \
  --flight-form-stage \
  --max-seconds 60 --max-actions 45 \
  --output artifacts/eval/flight-constraints-r203-dev6
```

The runner refuses `--split eval` unless `--allow-eval` is explicitly supplied.
Do not use that flag during checkpoint selection. The official trainer used
the arguments recorded in
`research_data/training_summaries/google_flight_constraints/r202/finetune_summary.json`;
the constraint-adapter sweep is in the adjacent r202 `adapter_summary.json`.
r203 preserves those weights and adds the validation-selected form adapter
recorded in
`research_data/training_summaries/google_flight_constraints/r203/adapter_summary.json`.

Export only independently verified teacher trajectories:

```bash
uv run python -m experiments.google_flight_constraints.export_verified \
  --source artifacts/eval/flight-constraints-jev-dev6 \
  --output artifacts/eval/flight-constraints-jev-dev6/verified-trajectories.jsonl
```
