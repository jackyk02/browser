# Shareable project summary

This file contains copy-ready versions for different audiences. The figures
below come from the matched November 4 evaluation and the post-diagnosis
November 5 regression. The latter is labeled explicitly so it is not mistaken
for a fresh sealed result.

## Short version for Azalea

I explored whether CLM can be fine-tuned into a fast browser decision policy
for real Google travel workflows. I reproduced the Browser Use/Jev harness,
built a trajectory pipeline that records the live browser state, full action
menu, selected action, operation, and target element at every step, and exported
training rows only from independently verified successful Jev and Qwen runs.
The Qwen3-8B encoder stayed frozen; I fine-tuned the CLM scoring weights and
small conditional adapters for calendars, autocomplete, and filters.

The current fine-tuned checkpoints pass **18/18 Flights tasks** and **12/12
Hotels/Vacation Rentals tasks**, for a 100% success rate on both complete
regression suites. Fine-tuned CLM averaged 29.9 ms per Flights decision and
7.6 ms per lodging decision in those runs. In the earlier matched latency pass,
the corresponding CLM/Jev figures were 29.0/249.6 ms for Flights and
5.4/264.6 ms for lodging. These are deployed-system measurements with CLM and
Chrome co-located on an RTX 4090 and a warm embedding cache. The 100% results
used the unchanged checkpoints after three generic executor/verifier repairs.

The most useful research result was not just the top-line score. Qwen-27B hard
negatives improved the exact decisions they targeted but did not improve
task-disjoint or end-to-end performance, and a customer-support transfer task
showed that large offline accuracy gains can still fail to compound through a
long browser workflow. The work therefore isolates both the promise of cached
contrastive action selection and the remaining gap between per-step accuracy
and reliable browser completion.

Code and evidence: <https://github.com/jatin6/clm-browser-agent-research>

## Short Discord update

I fine-tuned CLM-8B as the decision policy in a live browser harness for Google
Flights, Hotels, and Vacation Rentals. The current checkpoints pass **18/18
Flights tasks and 12/12 lodging tasks** in post-diagnosis regression. The
pipeline collects successful Jev and Qwen trajectories and records the browser
state, every executable action, the chosen action, operation, and target at
each step. Fine-tuned CLM averaged 29.9 ms per Flights decision and 7.6 ms per
lodging decision in the current regression. I also tested caching,
InfoNCE versus cross-entropy, Qwen-27B hard negatives, recovery data, unified
checkpoints, and cross-site transfer. Repo: <https://github.com/jatin6/clm-browser-agent-research>

## One-sentence version

I built and evaluated a success-verified fine-tuning pipeline that turns CLM-8B
into a cached browser-action policy, moving Google Flights from 0/18 zero-shot
to **18/18 in the current regression**, then extending the approach to Hotels
and Vacation Rentals, where the current model passes **12/12**.

## Numbers worth quoting

### Google Flights

| Policy | Success rate | Decision latency | End to end |
| --- | ---: | ---: | ---: |
| Released CLM | 0% (0/18) | 47.4 ms | 1.78 s failure time |
| **Fine-tuned CLM r206** | **100% (18/18)** | **29.9 ms** | **8.47 s** |
| Native Jev | 94.4% (17/18) | 249.6 ms | 11.75 s |
| OpenAI Decisions | 5.6% (1/18) | 347.0 ms | 12.19 s |
| Self-hosted Qwen3-8B | 0% (0/18) | 1,264.2 ms | 31.37 s |

### Google Hotels and Vacation Rentals

| Policy | Success rate | Decision latency | End to end |
| --- | ---: | ---: | ---: |
| Released CLM | 75.0% (9/12) | 6.6 ms | 23.5 s |
| **Fine-tuned CLM r196** | **100% (12/12)** | **7.6 ms** | **17.34 s** |
| Native Jev | 33.3% (4/12) | 264.6 ms | 29.7 s |
| OpenAI Decisions | 0% (0/12) | 343.2 ms | 18.3 s |
| Self-hosted Qwen3-8B | 0% (0/12) | 1,171.9 ms | 29.6 s |

### Flights latency by task type

| Task type | Success rate | Learned agent loop | Verified end to end |
| --- | ---: | ---: | ---: |
| Near-date one way | **100% (6/6)** | **3.80 s** | 5.62 s |
| Long-horizon one way | **100% (6/6)** | 8.38 s | 10.32 s |
| Nonstop/price filters | **100% (6/6)** | 7.55 s | 9.47 s |

The 8.47-second aggregate is the mean of all eighteen verified end-to-end
times. The common near-date browser flow itself averaged 3.80 seconds and every
near-date run fell between 3.53 and 3.99 seconds.

![Distribution of r206 task times](media/r206-flight-time-distribution.svg)

The perfect regressions followed failure inspection and generic repairs, so
they should be described as post-diagnosis regression evidence rather than
sealed generalization. The other policy rows are from the immediately preceding
matched-provider pass and were not rerun after those fixes.

Decision latency in these comparison tables is weighted across every model
decision. The detailed regression report additionally gives equal weight to
each task, yielding 32.9 ms for Flights and 7.2 ms for lodging.

## Important caveat in plain English

The CLM latency numbers include the normal warm embedding cache and local
request/response path on the GPU host. The Jev numbers include a hosted API
call. This is a fair comparison of the two deployed systems in the shared
harness, but it is not a claim that CLM's neural computation alone is 8–50×
faster than Jev's neural computation.
