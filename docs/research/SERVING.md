# Serving the fine-tuned models

The browser runner and the CLM model service are separate processes. The runner
sends the current state and candidate actions to a TypeSafe-compatible
`POST /v1/systemone` endpoint. The CLM service asks a Qwen3-8B pooling server to
encode uncached text, then scores candidates with the selected fine-tuned head.

Before serving r212, r206, r205, r204, r203, r196, r194, r166, r160, r134, or r132, check out upstream CLM commit
`bb42c6c5bf914fd449bed2f6ca65be80602cb1f7`, then apply
[`runtime_patches/clm-conditional-adapter.patch`](../../runtime_patches/clm-conditional-adapter.patch)
to the official CLM checkout. It adds the conditional adapter loader and keeps
base and calendar embeddings in separate cache namespaces.

## Endpoint map

| Port | Service | Model aliases |
| --- | --- | --- |
| `8090` | Qwen3-8B pooling/embedding server | `qwen3-8b` |
| `8134` | Experimental long-horizon Flights service | `clm-flights-unified-r212` |
| `8131` | Selected unified Flights service | `clm-flights-unified-r206` |
| `8130` | Experimental time-aware Flights constraints | `clm-flights-constraints-r205` |
| `8129` | Experimental extended Flights constraints | `clm-flights-constraints-r204` |
| `8128` | Selected Flights constraint extension | `clm-flights-constraints-r203` |
| `8125` | Selected lodging filter extension | `clm-flights-lodging-filters-r196` |
| `8122` | Selected Flights-retaining lodging service | `clm-browser-triptype-r166`, `clm-flights-lodging-r194` (`r189` retained for comparison) |
| `8119` | Frozen mixed-ticket reference with calendar and autocomplete adapters | `clm-raw`, `clm-browser-triptype-r166` |
| `8116` | Mixed one-way/round-trip single-checkpoint service | `clm-raw`, `clm-browser-triptype-r160` |
| `8103` | Frozen one-way reference | `clm-raw`, `clm-browser-unified-r134` |
| `8101` | r132 predecessor service | `clm-raw`, `clm-browser-unified-r132` |
| `8094` | Two-checkpoint Google reference | `clm-raw`, `clm-browser-stable-incremental-r73`, `clm-calendar-multitask-v1` |
| `8096` | Historical fully shared Google service | `clm-raw`, `clm-browser-unified-r128` |
| `8097` | Cross-site CLM service | `clm-raw`, `clm-browser-multisite-candidate-status-r125`, `clm-calendar-multisite-r115` |

Only the CLM endpoint is passed to the browser runner. The CLM service calls the
Qwen endpoint internally.

## Use an already-running GPU service from another machine

Forward the recommended Google, two-checkpoint reference, and cross-site CLM
endpoints through SSH. The encoder port does not need to be forwarded unless
you want to inspect it directly.

```bash
ssh -N \
  -i <SSH_KEY> \
  -p <SSH_PORT> root@<GPU_HOST> \
  -L 8134:127.0.0.1:8134 \
  -L 8131:127.0.0.1:8131 \
  -L 8128:127.0.0.1:8128 \
  -L 8125:127.0.0.1:8125 \
  -L 8122:127.0.0.1:8122 \
  -L 8119:127.0.0.1:8119 \
  -L 8116:127.0.0.1:8116 \
  -L 8103:127.0.0.1:8103 \
  -L 8101:127.0.0.1:8101 \
  -L 8094:127.0.0.1:8094 \
  -L 8096:127.0.0.1:8096 \
  -L 8097:127.0.0.1:8097
```

In a second terminal, check the services:

```bash
curl http://127.0.0.1:8134/health
curl http://127.0.0.1:8128/health
curl http://127.0.0.1:8131/health
curl http://127.0.0.1:8125/health
curl http://127.0.0.1:8122/health
curl http://127.0.0.1:8119/health
curl http://127.0.0.1:8116/health
curl http://127.0.0.1:8103/health
curl http://127.0.0.1:8101/health
curl http://127.0.0.1:8094/health
curl http://127.0.0.1:8096/health
curl http://127.0.0.1:8097/health
```

Then run the selected unified Google example from the repository:

```bash
uv run python -m experiments.browser_eval.start_browser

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
  --output artifacts/manual/clm-r206-zurich-london
```

For round-trip and constraint commands using the same r206 endpoint, see
[`REPRODUCE.md`](REPRODUCE.md). r134, r166, and r205 remain available for
historical matched comparisons.

## Start the services on a GPU host

Install the official [`Contrastive-LM/CLM`](https://github.com/Contrastive-LM/CLM)
runtime under `/root/clm-runtime`, place the fine-tuned heads at the checkpoint
paths below, and start Qwen first.

```bash
cd /root/clm-runtime

.venv/bin/vllm serve Qwen/Qwen3-8B \
  --served-model-name qwen3-8b \
  --runner pooling \
  --enforce-eager \
  --max-model-len 8192 \
  --gpu-memory-utilization 0.85 \
  --max-num-seqs 8 \
  --host 127.0.0.1 \
  --port 8090
```

In another GPU-host shell, serve the selected unified r206 policy:

```bash
cd /root/clm-runtime

OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 \
.venv/bin/clm-serve \
  --host 127.0.0.1 \
  --port 8131 \
  --emb-url http://127.0.0.1:8090/v1/embeddings \
  --emb-model qwen3-8b \
  --max-tokens 8192 \
  --embed-batch 96 \
  --ckpt cache/clm/CLM_v0.1-8B.pt \
  --model clm-flights-unified-r206=runs/google-flights-unified-r206/best_head.pt \
  --device cpu \
  --action-cache 512MiB \
  --no-ui
```

The r206 artifact can be reproduced from r166 and r205 with
`experiments/browser_eval/compose_unified_flights_checkpoint.py`; see the r206
report for the exact retained and rebased modes.

For the experimental long-horizon r212 policy, use the same service command
with port `8134` and:

```bash
--model clm-flights-unified-r212=runs/google-flights-unified-r212/best_head.pt
```

r212 was built by replacing only r206's calendar mode with r211 using
`experiments/browser_eval/replace_checkpoint_mode.py`. The runner must also use
`--abstract-calendar-stage-state`; the flag supplies the route-independent
before/visible/after calendar representation on which r211 was trained. CLM
still selects navigation and exact-date actions.

For the frozen one-way r134 reference:

```bash
cd /root/clm-runtime

OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 \
.venv/bin/clm-serve \
  --host 127.0.0.1 \
  --port 8103 \
  --emb-url http://127.0.0.1:8090/v1/embeddings \
  --emb-model qwen3-8b \
  --max-tokens 8192 \
  --embed-batch 96 \
  --ckpt cache/clm/CLM_v0.1-8B.pt \
  --model clm-browser-unified-r134=runs/browser-unified-mode-lora-r134/best_head.pt \
  --device cpu \
  --action-cache 512MiB \
  --no-ui
```

Serve the frozen mixed one-way/round-trip r166 reference on port `8119` with
the same runtime patch:

```bash
cd /root/clm-runtime

OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 \
.venv/bin/clm-serve \
  --host 127.0.0.1 \
  --port 8119 \
  --emb-url http://127.0.0.1:8090/v1/embeddings \
  --emb-model qwen3-8b \
  --max-tokens 8192 \
  --embed-batch 96 \
  --ckpt cache/clm/CLM_v0.1-8B.pt \
  --model clm-browser-triptype-r166=runs/browser-unified-autocomplete-r166/best_head.pt \
  --device cpu \
  --action-cache 512MiB \
  --no-ui
```

r160 can still be served from
`runs/browser-unified-mode-lora-r160/best_head.pt` for predecessor
comparisons. r166 is the frozen mixed-ticket reference used as r206's base.

Serve the selected lodging checkpoint on port `8122`:

```bash
cd /root/clm-runtime

OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 \
.venv/bin/clm-serve \
  --host 127.0.0.1 \
  --port 8122 \
  --emb-url http://127.0.0.1:8090/v1/embeddings \
  --emb-model qwen3-8b \
  --max-tokens 8192 \
  --embed-batch 96 \
  --ckpt cache/clm/CLM_v0.1-8B.pt \
  --model clm-browser-triptype-r166=runs/browser-unified-autocomplete-r166/best_head.pt \
  --model clm-flights-lodging-r189=runs/google-flights-lodging-r189/best_head.pt \
  --model clm-flights-lodging-r194=runs/google-flights-lodging-r194/best_head.pt \
  --device cpu \
  --action-cache 512MiB \
  --no-ui
```

Serve the selected r196 filter extension on a separate port so the simpler
r194 no-filter baseline remains available for matched comparisons:

```bash
cd /root/clm-runtime

OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 \
.venv/bin/clm-serve \
  --host 127.0.0.1 \
  --port 8125 \
  --emb-url http://127.0.0.1:8090/v1/embeddings \
  --emb-model qwen3-8b \
  --max-tokens 8192 \
  --embed-batch 96 \
  --ckpt cache/clm/CLM_v0.1-8B.pt \
  --model clm-flights-lodging-filters-r196=runs/google-flights-lodging-filters-r196-final/best_head.pt \
  --device cpu \
  --action-cache 512MiB \
  --no-ui
```

Serve the two-checkpoint Google reference on port `8094`:

```bash
cd /root/clm-runtime

.venv/bin/clm-serve \
  --host 127.0.0.1 \
  --port 8094 \
  --emb-url http://127.0.0.1:8090/v1/embeddings \
  --emb-model qwen3-8b \
  --max-tokens 8192 \
  --embed-batch 96 \
  --ckpt cache/clm/CLM_v0.1-8B.pt \
  --model clm-browser-stable-incremental-r73=runs/browser-joint-action-stable-incremental-r73-infonce-lr1e-4/best_head.pt \
  --model clm-calendar-multitask-v1=runs/browser-choice-calendar-multitask-v1-exactinit/best_head.pt \
  --device cpu \
  --action-cache 512MiB \
  --no-ui
```

In a third shell, serve the Booking/Expedia heads:

```bash
cd /root/clm-runtime

.venv/bin/clm-serve \
  --host 127.0.0.1 \
  --port 8097 \
  --emb-url http://127.0.0.1:8090/v1/embeddings \
  --emb-model qwen3-8b \
  --max-tokens 8192 \
  --embed-batch 96 \
  --ckpt cache/clm/CLM_v0.1-8B.pt \
  --model clm-browser-multisite-candidate-status-r125=runs/browser-multisite-candidate-status-r125-infonce-lr5e-5/best_head.pt \
  --model clm-calendar-multisite-r115=runs/browser-calendar-multisite-r115-preserve/best_head.pt \
  --device cpu \
  --action-cache 256MiB \
  --no-ui
```

The Qwen encoder occupies the GPU. The small CLM projection heads and action
embedding caches are served on CPU in this tested configuration.

## Run co-located on the GPU host

Co-location removes the SSH request/response path from the measured decision
latency. From the browser repository on that host, run r134:

```bash
cd /root/browser-agent-research

.venv/bin/python -m experiments.browser_eval.manual_flight \
  --model clm \
  --clm-url http://127.0.0.1:8103 \
  --unified-flight-model clm-browser-unified-r134 \
  --preemptive-calendar \
  --exact-task-text-helper \
  --origin Nice --destination Vienna --date 2026-12-02 \
  --max-seconds 60 --max-actions 40 \
  --output artifacts/manual/nice-vienna
```

For Booking or Expedia, use `experiments.multisite_flights.runner`, port `8097`,
general model `clm-browser-multisite-candidate-status-r125`, and calendar model
`clm-calendar-multisite-r115`. The full command is in
[`REPRODUCE.md`](REPRODUCE.md).

Serve the r203 Flights-constraint checkpoint alongside the shared Qwen pooling
service:

```bash
cd /root/clm-runtime

.venv/bin/clm-serve \
  --host 127.0.0.1 \
  --port 8128 \
  --emb-url http://127.0.0.1:8090/v1/embeddings \
  --emb-model qwen3-8b \
  --max-tokens 8192 \
  --embed-batch 96 \
  --ckpt cache/clm/CLM_v0.1-8B.pt \
  --model clm-flights-constraints-r203=runs/google-flights-constraints-r203/best_head.pt \
  --device cpu \
  --action-cache 512MiB \
  --no-ui
```

r203 is one checkpoint file. Its ordinary path, constraint adapter, and every
pre-existing mode are copied exactly from r202. Requests whose question ID is
`flight_constraint` use r202's rank-16 constraint adapter; compact pre-filter
form requests use the added rank-64 `flight_form` adapter. Start the runner
with `--flight-form-stage` to enable that routing.

For the experimental airline/carry-on extension, use the same command with
port `8129` and:

```bash
--model clm-flights-constraints-r204=runs/google-flights-constraints-r204/best_head.pt
```

r204 retains r203's existing modes and adds `flight_constraint_v2`. Its frozen
hash and development evidence are in [`CHECKPOINTS.md`](CHECKPOINTS.md) and
[`reports/filter-generalization-r204.md`](reports/filter-generalization-r204.md).

r205 uses the same command on port `8130` with:

```bash
--model clm-flights-constraints-r205=runs/google-flights-constraints-r205/best_head.pt
```

It replaces only r204's `flight_constraint_v2` adapter with the selected
rank-16 airline/bag/time-compatible update; all other checkpoint modes are
inherited from r204.

## Checkpoint integrity

The source repository does not contain the weights. Verify separately supplied
files against [`CHECKPOINTS.md`](CHECKPOINTS.md) or
`research_models/MANIFEST.json` before serving them.
