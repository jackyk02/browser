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
`train/finetune.py`.

The expected endpoint aliases and exact service commands are in
[`SERVING.md`](SERVING.md). Google commands below use port `8094`; cross-site
Booking/Expedia commands use port `8097`.

Start the dedicated browser once:

```bash
uv run python -m experiments.browser_eval.start_browser
```

## Google Flights: Jev

```bash
uv run --env-file .env python -m experiments.browser_eval.manual_flight \
  --model jev \
  --origin Zurich --destination London --date 2026-11-14 \
  --output artifacts/manual/jev-zurich-london
```

## Google Flights: current two-head CLM

```bash
uv run python -m experiments.browser_eval.manual_flight \
  --model clm \
  --clm-url http://127.0.0.1:8094 \
  --clm-model clm-browser-stable-incremental-r73 \
  --stable-flight-state \
  --clm-calendar-multitask-model clm-calendar-multitask-v1 \
  --exact-task-text-helper \
  --origin Zurich --destination London --date 2026-11-14 \
  --output artifacts/manual/clm-zurich-london
```

The exact-text helper is an evaluation control. It supplies the requested city
only after CLM chooses `TYPE_TEXT` and the correct field. Calendar actions are
chosen by the learned calendar checkpoint.

## Matched Google task manifest

```bash
uv run python -m experiments.browser_eval.runner \
  --model clm --split dev \
  --clm-url http://127.0.0.1:8094 \
  --clm-model clm-browser-stable-incremental-r73 \
  --stable-flight-state --exact-task-text-helper \
  --output artifacts/evaluations/google-dev-r73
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
