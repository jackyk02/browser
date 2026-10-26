# Checkpoint registry

Model weights are not committed to this repository. They were trained and served
from the CLM runtime on the GPU host. The aliases below are the names expected by
the experiment runners.

Use `clm-browser-unified-r134` for one-way searches. Use
`clm-browser-triptype-r166` for round trips or evaluations that mix both ticket
types. “Single checkpoint” means one saved and served model artifact;
conditional adapters inside that artifact are small learned scoring updates,
not separately served LLMs.

| Alias | Role | Status |
| --- | --- | --- |
| `clm-raw` | Released CLM baseline | Baseline only; often chose `BLOCKED` immediately on Flights |
| `clm-browser-unified-r134` | Final one-way Google Flights policy | Selected for one-way searches; 18/18 on its original six-route development regression, with lower decision latency than r166 in the later matched one-way rerun |
| `clm-browser-triptype-r166` | Mixed one-way/round-trip Google Flights policy with autocomplete repair | Current recommendation when both ticket types are required; 18/18 on the current matched one-way rerun, 5/5 new one-way routes, and 4/5 strict round trips with 5/5 correct submitted queries |
| `clm-browser-triptype-r160` | Mixed one-way/round-trip Google Flights policy | Predecessor to r166; one checkpoint file with the learned calendar mode; its remaining autocomplete failures motivated r166 |
| `clm-browser-roundtrip-r138` | Experimental round-trip Google Flights policy | Historical split-deployment experiment: 6/6 matched pilot and 7/8 first-pass ordinary routes when initialized to One way; superseded by the mixed-ticket line |
| `clm-browser-unified-r132` | Complete Google Flights policy | Predecessor; 17/18 on the fresh learned-calendar promotion set |
| `clm-browser-unified-r128` | Fully shared Google Flights policy | Historical one-head ablation; 8/18 on the same promotion set |
| `clm-browser-stable-incremental-r73` | Google Flights general policy | Two-checkpoint reference when paired with calendar multitask v1; 17/18 on the promotion set |
| `clm-calendar-multitask-v1` | Google Flights calendar policy | Learned calendar checkpoint paired with r73 and compressed into r132/r134 calendar mode |
| `clm-browser-multisite-r112` | First Booking/Expedia co-trained general policy | Superseded by r120/r125 |
| `clm-browser-multisite-r120` | Provider-neutral selected-state policy | Accepted predecessor to r125 |
| `clm-browser-multisite-candidate-status-r125` | Current Google/Booking/Expedia general policy | Best cross-site development checkpoint |
| `clm-calendar-multisite-r115` | Current cross-site calendar policy | Pair with r125 |

Frozen SHA-256 hashes for the selected heads:

- mixed-ticket r166: `cb217bf036177e91e0e76e7ebc6b23ca3c2988b961d3df40e175f662b3a9fbf7`
- mixed-ticket r160: `3ad46e1a2ca1c46833a5efe83f922952af5f70c90ead1fd4f1b413f8451fb80e`
- r134: `4aa1e1a78f20a673aba87c6b2592563f7c8a1650582397f0adec30836cf57ae4`
- round-trip r138: `d702572d3f115d2b6ba7ccf11b33f0a1c9f5f00dc7d77b0b81a44e60d6aa2328`
- r132: `4561160d96c1c6b6842024dfde76dc75812850fba4dfa7860e95ff4b5e549ba6`
- r128: `2924813c1b481c7979ab483ffdc0e2e81ed8e5aea17e14f85992a079fe689e9d`
- r73: `09ffe10a624d81788341a23ce5087aea21a4ee3daa0e8fa8156af47945d13f88`
- calendar multitask v1: `e2595ebfdf574fe57f4437e62c27ff6841b110bdb8d437586c16e2484bcc38da`
- r125: `4139f0da08825006719bcfac134a7f45ece9a86bbe309a60f6f95349bd1f080d`
- r115: `7fc27d5f4f39c50636874282a26cc0d5636a22ee3a0782de642e4345e942dac5`

See `research_models/MANIFEST.json` for verified local backup locations and byte
sizes. Weight files are distributed separately from the source archive.

Historical aliases in detailed reports are retained for auditability. They are
not recommended deployment configurations.
