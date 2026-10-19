# Checkpoint registry

Model weights are not committed to this repository. They were trained and served
from the CLM runtime on the GPU host. The aliases below are the names expected by
the experiment runners.

| Alias | Role | Status |
| --- | --- | --- |
| `clm-raw` | Released CLM baseline | Baseline only; often chose `BLOCKED` immediately on Flights |
| `clm-browser-stable-incremental-r73` | Google Flights general policy | Best supported Google general checkpoint |
| `clm-calendar-multitask-v1` | Google Flights calendar policy | Recommended second head for the cached two-head Google runtime |
| `clm-browser-multisite-r112` | First Booking/Expedia co-trained general policy | Superseded by r120/r125 |
| `clm-browser-multisite-r120` | Provider-neutral selected-state policy | Accepted predecessor to r125 |
| `clm-browser-multisite-candidate-status-r125` | Current Google/Booking/Expedia general policy | Best cross-site development checkpoint |
| `clm-calendar-multisite-r115` | Current cross-site calendar policy | Pair with r125 |

Frozen SHA-256 hashes for the selected heads:

- r73: `09ffe10a624d81788341a23ce5087aea21a4ee3daa0e8fa8156af47945d13f88`
- calendar multitask v1: `e2595ebfdf574fe57f4437e62c27ff6841b110bdb8d437586c16e2484bcc38da`
- r125: `4139f0da08825006719bcfac134a7f45ece9a86bbe309a60f6f95349bd1f080d`
- r115: `7fc27d5f4f39c50636874282a26cc0d5636a22ee3a0782de642e4345e942dac5`

See `research_models/MANIFEST.json` for verified local backup locations and byte
sizes. Weight files are distributed separately from the source archive.

Historical aliases in detailed reports are retained for auditability. They are
not recommended deployment configurations.
