# Serving the fine-tuned models

The browser runner and the CLM model service are separate processes. The runner
sends the current state and candidate actions to a TypeSafe-compatible
`POST /v1/systemone` endpoint. The CLM service asks a Qwen3-8B pooling server to
encode uncached text, then scores candidates with the selected fine-tuned head.

## Endpoint map

| Port | Service | Model aliases |
| --- | --- | --- |
| `8090` | Qwen3-8B pooling/embedding server | `qwen3-8b` |
| `8094` | Google Flights CLM service | `clm-raw`, `clm-browser-stable-incremental-r73`, `clm-calendar-multitask-v1` |
| `8097` | Cross-site CLM service | `clm-raw`, `clm-browser-multisite-candidate-status-r125`, `clm-calendar-multisite-r115` |

Only the CLM endpoint is passed to the browser runner. The CLM service calls the
Qwen endpoint internally.

## Use an already-running GPU service from another machine

Forward both CLM endpoints through SSH. The encoder port does not need to be
forwarded unless you want to inspect it directly.

```bash
ssh -N \
  -i <SSH_KEY> \
  -p <SSH_PORT> root@<GPU_HOST> \
  -L 8094:127.0.0.1:8094 \
  -L 8097:127.0.0.1:8097
```

In a second terminal, check the services:

```bash
curl http://127.0.0.1:8094/health
curl http://127.0.0.1:8097/health
```

Then run the Google example from the repository:

```bash
uv run python -m experiments.browser_eval.start_browser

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

In a second GPU-host shell, serve the Google heads:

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
latency. From the browser repository on that host:

```bash
cd /root/browser-agent-research

.venv/bin/python -m experiments.browser_eval.manual_flight \
  --model clm \
  --clm-url http://127.0.0.1:8094 \
  --clm-model clm-browser-stable-incremental-r73 \
  --stable-flight-state \
  --clm-calendar-multitask-model clm-calendar-multitask-v1 \
  --exact-task-text-helper \
  --origin Nice --destination Vienna --date 2026-12-02 \
  --max-seconds 60 --max-actions 40 \
  --output artifacts/manual/nice-vienna
```

For Booking or Expedia, use `experiments.multisite_flights.runner`, port `8097`,
general model `clm-browser-multisite-candidate-status-r125`, and calendar model
`clm-calendar-multisite-r115`. The full command is in
[`REPRODUCE.md`](REPRODUCE.md).

## Checkpoint integrity

The source repository does not contain the weights. Verify separately supplied
files against [`CHECKPOINTS.md`](CHECKPOINTS.md) or
`research_models/MANIFEST.json` before serving them.
