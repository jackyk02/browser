# Checkpoint registry

Model weights are not committed to this repository. They were trained and served
from the CLM runtime on the GPU host. The aliases below are the names expected by
the experiment runners.

| Alias | Role | Status |
| --- | --- | --- |
| `clm-raw` | Released CLM baseline | Baseline only; often chose `BLOCKED` immediately on Flights |
| `clm-browser-unified-r134` | Complete Google Flights policy | Recommended single-checkpoint, two-mode policy; 18/18 on the six-route development regression |
| `clm-browser-unified-r132` | Complete Google Flights policy | Predecessor; 17/18 on the fresh learned-calendar promotion set |
| `clm-browser-unified-r128` | Fully shared Google Flights policy | Historical one-head ablation; 8/18 on the same promotion set |
| `clm-browser-stable-incremental-r73` | Google Flights general policy | Two-checkpoint reference when paired with calendar multitask v1; 17/18 on the promotion set |
| `clm-calendar-multitask-v1` | Google Flights calendar policy | Learned calendar checkpoint paired with r73 and compressed into r132/r134 calendar mode |
| `clm-browser-multisite-r112` | First Booking/Expedia co-trained general policy | Superseded by r120/r125 |
| `clm-browser-multisite-r120` | Provider-neutral selected-state policy | Accepted predecessor to r125 |
| `clm-browser-multisite-candidate-status-r125` | Current Google/Booking/Expedia general policy | Best cross-site development checkpoint |
| `clm-calendar-multisite-r115` | Current cross-site calendar policy | Pair with r125 |

Frozen SHA-256 hashes for the selected heads:

- r134: `4aa1e1a78f20a673aba87c6b2592563f7c8a1650582397f0adec30836cf57ae4`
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
