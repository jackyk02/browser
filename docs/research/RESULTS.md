# Results at a glance

## Google Flights

The clearest matched study compared r71, r73, and Jev on six development routes
with three seeds each. Browser and CLM inference were co-located on the GPU host;
Jev used its hosted API.

| Policy | Verified completion | Mean decision latency | Mean task time |
| --- | ---: | ---: | ---: |
| r71 fine-tuned CLM | 7/18 | 90.9 ms | 7.26 s |
| r73 fine-tuned CLM | **16/18** | 91.6 ms | **6.40 s** |
| Jev | **18/18** | 260.2 ms | 8.89 s |

This latency comparison measures deployed request/response time at the harness
boundary. It is not kernel-only GPU time, and the deployment paths differ: CLM
was local to the browser host while Jev crossed the public network. The result
shows that fine-tuning changed both task accuracy and action efficiency; it does
not establish a universal speed advantage.

The later two-head calendar runtime separates the general browser policy from a
learned calendar policy. Removing volatile prices from date labels and
precomputing stable date candidates reduced repeated calendar scoring while
preserving learned date choice.

## Cross-site transfer

| Experiment | Result |
| --- | --- |
| Google-only r73 on Booking development | 0/2 verified query submissions |
| Co-trained r112 + r115 on matched Booking development | 2/2 |
| Current r125 + r115 on Booking development | 2/2; 2.64 s and 2.85 s |
| Current r125 + r115 on Expedia development | 2/2; 7.81 s and 6.85 s |
| Once-opened Booking/Expedia evaluation set | 2/4 planned; 2/3 tasks reaching the model |

Booking's matched development protocol prefilled the route through public URL
parameters; date and Search remained model-controlled. Expedia used the full
form. The sealed Expedia failures were one incorrect default date and one
anti-bot block before any model decision.

## Training ablations

- Verified successful Jev and Qwen trajectories supply browser state, all
  candidate actions, selected action, operation, and target element.
- InfoNCE beat cross-entropy for the main Flights ablation: 85.6% versus 81.4%
  held-out exact decision accuracy.
- Qwen-27B generated 3,732 plausible incorrect actions across 1,244 real states.
  Focused accuracy improved from 95.45% to 96.73%, but task-disjoint accuracy
  stayed at 93.20% and end-to-end completion did not reliably improve.
- Candidate-status tags were more effective for Expedia recovery. They attach
  provider-neutral facts such as `already selected` or `different value present`
  to existing candidate actions. r125 fixed 4/4 curated wrong-origin decisions
  while preserving the accepted 110/119 fixed cross-site decision score.

## Transfer controls

The local customer-support browser task showed that fine-tuning had signal but
also exposed catastrophic forgetting and weak binding between unseen ticket text
and similar action choices. The best support-only checkpoint improved held-out
row-exact accuracy from 20.0% to 65.7%, but completed only 2/10 live tasks. This
is retained as a negative result rather than presented as successful transfer.

Detailed evidence:

- [Google r73 trajectory increment](reports/google-flights-r73.md)
- [Hard-negative ablation](reports/hard-negative-ablation.md)
- [Two-head calendar cache](reports/two-head-calendar-cache.md)
- [Customer-support transfer](reports/customer-support-transfer.md)
- [Booking/Expedia co-training](reports/multisite-cotrain.md)
- [Cross-site r125 recovery](reports/cross-site-r125.md)
