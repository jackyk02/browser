# Checkpoint registry

Model weights are not committed to this repository. They were trained and served
from the CLM runtime on the GPU host. The aliases below are the names expected by
the experiment runners.

**CLM Travel V4** is the default for Google travel searches. The benchmark
used the alias `clm-travel-shared-v4`. A service can also expose `clm-travel`.
The checkpoint hash identifies the weights independently of the service name.

V4 uses the same state and action projections throughout a search. Earlier
specialists used conditional adapters for particular menus.

| Alias | Role | Status |
| --- | --- | --- |
| `clm-travel-shared-v4` | Google Flights, Hotels and Vacation Rentals | **Default** · [30/30 regression](RESULTS.md#clm-travel-v4) · 27.7 ms per decision |
| `clm-flights-unified-r212` | r206 with exact replacement of only the learned calendar mode | **Experimental long-horizon candidate**: 6/6 correct route/date and 5/6 strict on a fresh sealed set 298–328 days ahead; broad mixed-ticket and constraint regression still pending |
| `clm-calendar-horizon-r211` | Route-independent long-horizon calendar mode used by r212 | Component checkpoint: 100% task-disjoint `calendar_stage` accuracy and 94.38% exact-date accuracy; not a standalone browser policy |
| `clm-flights-unified-r206` | Flights specialist: r166 ordinary base plus exactly rebased r205 constraint modes | **Historical Flights baseline**: 18/18 matched one-way, 5/5 strict round trip, and 8/8 promotion constraint audit; after generic results-settling and price-slider commit repairs, 18/18 strict on the balanced regression suite |
| `clm-flights-constraints-r205` | r204 plus latest-departure boundary adapter update | Experimental single-checkpoint coverage candidate: 15/18 ordinary one-way, 5/5 strict round trip, and 7/8 frozen constraint audit; decision speed was comparable to r166, but ordinary one-way recovery is not yet reliable enough to replace r166 |
| `clm-flights-constraints-r204` | r203 plus exact-airline `flight_constraint_v2` adapter | Frozen extended-constraint reference: retained 6/6 on the original nonstop/price development set, 4/4 exact-airline trials, 2/2 airline+nonstop+price combinations, and 2/2 carry-on transfer probes |
| `clm-flights-constraints-r203` | r202 plus compact Flights form-stage adapter | Frozen constraint development reference: 6/6 established development routes; 5/6 strict and 6/6 correct configuration on six fresh probes |
| `clm-flights-constraints-r202` | r196 plus nonstop/maximum-price constraint adapter | Constraint-policy predecessor: 5/6 strict live development, 5/5 after reaching result filters, and 100% on the 528-row threshold-disjoint offline test |
| `clm-flights-lodging-filters-r196` | r194 lodging policy plus guest-rating/amenity filter adapter | **Historical lodging baseline**: 12/12 strict on the full post-diagnosis Hotels/Vacation Rentals regression; the original frozen pass remains 11/12 because its singular-result verifier false negative is preserved historically |
| `clm-flights-lodging-r194` | Flights-retaining Google Hotels/Vacation Rentals policy | Frozen no-filter reference; 14/14 across two unseen-Hotels probes, 10/10 across two training-absent Vacation Rentals probes under visible-tab verification, retained 6/6 strict mixed development, and passed a Flights smoke test |
| `clm-flights-lodging-r189` | Flights-retaining lodging predecessor | First 6/6 mixed Hotels/Rentals checkpoint; long-horizon navigation failures motivated r194 |
| `clm-raw` | Released CLM baseline | Baseline only; often chose `BLOCKED` immediately on Flights |
| `clm-browser-unified-r134` | Final dedicated one-way Google Flights reference | Frozen reference; 18/18 on its original six-route development regression, with lower decision latency than r166 in the later matched one-way rerun |
| `clm-browser-triptype-r166` | Mixed one-way/round-trip Google Flights reference with autocomplete repair | Supplies r206's ordinary base; 18/18 on the matched one-way rerun, 5/5 new one-way routes, and 4/5 strict round trips with 5/5 correct submitted queries |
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

- CLM Travel V4 (`travel.pt`): `2908262839341cf67a3d9fd0c1b09e0d4176bfb98c93bb56c3d7bfee522e669c`
- Unified Flights r212 experimental candidate: `2d5baba74020c52fe4e4504ada54ec223b85aaee555379e3f53b8ead1acdb157`
- Long-horizon calendar r211 component: `46977ac5ecaaab0fb721a77b06aef88efc7f25a7c839de6d90d76236a8d4521b`
- Unified Flights r206: `711069dec6a16d915e610b9f32257c7a34bc97b1964f1f3542824be5cf1e7be7`
- Flights constraints r205 experimental extension: `d5c3611d6f905664306b90bf0f3151a1f21339fe7fb499c5cd971a9407c0493c`
- Flights constraints r204 experimental extension: `d92ade0a2aae8d900f41ee911d34a376aff7ea12615873f23f337be03892ba13`
- Flights constraints r203: `08ff8d6dc301798fcbf47b8906a44876d56e4b5042913e629f19a2719a506ea8`
- Flights constraints r202 predecessor: `b0cc7ea9bcdc983284ea22eccd1f529f3acd4d27fc549144cd245645eb23bf5f`
- lodging filters r196: `45be7f3ec5ba90d4b5192c3d87b7208f5cd12bb3ae798e95131c38f56320787d`
- lodging r194: `e5150b6232a8bb0a81be8aa44da6924d0b11f74a5518893159784ce08563f358`
- lodging r189: `a7bee3fac32a314ec2f21dad40f74fbae5a1d6a24f9a173d31a79cf99f9e4fc0`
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
