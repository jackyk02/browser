# Google lodging search filters: r196

Date: 2026-10-28
Surfaces: Google Hotels and Google Vacation Rentals
Checkpoint: `clm-flights-lodging-filters-r196`
Checkpoint SHA-256: `45be7f3ec5ba90d4b5192c3d87b7208f5cd12bb3ae798e95131c38f56320787d`

## Outcome

**Latest development regression (2026-11-03):** with the checkpoint unchanged
and three generic browser-execution races repaired, r196 completed **10/10**
strict tasks across Hotels and Vacation Rentals, including plain searches,
cross-year and multi-month calendars, 1–3 adults, Spa, Free breakfast, Hot tub,
Kitchen, and 4+ guest-rating filters. This was an already-opened development
audit, not the sealed lodging evaluation. See the
[task-by-task post-training audit](google-lodging-r196-posttrain-audit-v2.md).

r196 extends the selected r194 lodging checkpoint with one rank-4 conditional
adapter for search filters. It supports guest rating, amenity, and property-type
constraints while retaining the existing lodging form and learned calendar
policy in one served checkpoint. It is now the **selected current-UI lodging
filter checkpoint**; r194 remains the simpler reference for searches without
filters.

On six held-out live probes, r196 passed **5/6 on the first matched run**. The
sole miss occurred before the filter stage: after the correct check-in click,
Google exposed only `WAIT` candidates until the action budget. The same task
passed on an immediate fresh-browser retry. All three filter categories and
both lodging surfaces therefore have independently verified successful runs,
without relabelling the first-pass result as 6/6. The sealed lodging evaluation
split remains unopened.

A first promotion gate ran the original six tasks three times each from fresh
browser contexts and passed **12/18**, below the 17/18 threshold. Those traces
isolated shared calendar/filter observation failures rather than incorrect
visible filter choices. The historical result remains part of the record.

| Live check | Result |
| --- | ---: |
| First matched pass | **5/6** |
| Failed-task immediate retry | **1/1** |
| Successful first-pass decisions | 76 |
| Weighted client decision latency | 33.9 ms |
| Weighted CLM server latency | 31.4 ms |
| Mean successful learned-agent time | 5.74 s |
| Mean successful end-to-end time | 10.11 s |

| Promotion gate | Result |
| --- | ---: |
| Fresh-browser filter trials | **12/18** |
| Weighted decision latency on successes | 6.3 ms |
| Mean successful learned-agent time | 4.57 s |
| Mean successful end-to-end time | 8.88 s |

The promotion latency is a warm repeated-route measurement; it is evidence
that filter scoring is cheap, not an unseen-task latency estimate.

### Current-UI remediation check

Google changed two probe capabilities after the original gate: the Cape Town
Hotels sheet no longer exposed `Hostel`, and the Savannah Vacation Rentals
`Property type` popover opened with no selectable property-type option. Those
tasks remain in the original evidence and were not silently relabelled.

After tightening generic filter-sheet settling and reducing the internal
scroll step so compact options cannot be skipped, the exact retained code
passed **4/4** tasks whose requested controls were still exposed. The matched
r194 baseline passed **3/4**. That supported-control check motivated a new
manifest frozen before execution, rather than silently changing the original
gate.

### Frozen current-UI promotion

`filter_promotion_tasks_v2.json` fixes six training-absent locations before
results: three Hotels and three Vacation Rentals tasks, with one 4+ rating,
Pool, and Free Wi-Fi request per surface. Property type was excluded before
execution because the current Google UI had removed or emptied that selector.

The three scheduled passes were **16/18 raw** (6/6, 5/6, 5/6). Both misses
happened before a model decision: one Google form never became observable and
one endpoint request failed to connect. Those failures remain reported. Only
those two zero-decision infrastructure slots were replaced; the replacements
both passed, giving **18/18 valid policy trials**. The matched r194 control
passed **5/6**, with its sole failure repeatedly reopening Guest rating instead
of selecting 4.0+. r196 also passed the full ordinary lodging development
regression **6/6**.

| Frozen current-UI check | Result | Client decision | CLM server | Mean agent | Mean end to end |
| --- | ---: | ---: | ---: | ---: | ---: |
| Three scheduled passes, raw | **16/18** | 393.7 ms* | — | 13.31 s* | 16.20 s* |
| Valid policy trials after exact infra replacements | **18/18** | 388.9 ms | 2.38 ms | 13.24 s | 16.15 s |
| Matched r194 control | **5/6** | 365.5 ms* | — | 14.60 s* | 17.27 s* |
| Ordinary lodging regression | **6/6** | 464.4 ms | — | 17.08 s | 19.95 s |

\*Successes only. Client decision latency includes the Mac-to-GPU SSH path;
the 2.38 ms r196 server figure is a warm-cache measurement. End-to-end time
includes fresh Chrome setup, Google rendering, the bounded two-second location
settle, calendar/filter UI work, and result verification.

End-to-end time includes Chrome setup, Google rendering, filter-sheet
animation, and results settling. The decision latency is the matched deployed
request/response boundary with browser and CLM co-located on the GPU host.

## What is learned

The filter adapter receives the goal, current browser state, and currently
valid candidate actions. CLM selects the exact requested option among similar
alternatives—for example `Pool` rather than `Indoor pool`, or `4+` rather than
`3.5+`. When the target is deeper in Google's filter sheet, the candidate menu
contains a generic `Scroll filter options down` action; CLM chooses whether to
use it, then scores the newly visible options on the next step.

The harness performs three structural jobs that are not learned claims:

- it exposes Google's visible filter controls despite inconsistent
  `aria-hidden` and visibility metadata;
- it restricts a filter-stage request to semantically valid visible controls;
- immediately before execution, it rebinds the selected semantic option after
  React replaces the DOM node.

No rule chooses the requested rating, amenity, or property type. The existing
exact-text helper still supplies the requested city only after CLM chooses the
location field, as in the r194 experiments.

## Promotion diagnosis and repairs

The gate also reran the ordinary six-task lodging development set with r196 and
reached 4/6. The accepted r194 baseline reproduced the Seattle failure on the
same current UI, and an immediate r196 Orlando retry passed. This means the
run does not establish a filter-weight regression; it exposes current shared
calendar-state fragility. Three generic execution checks were tightened:

- a closed but still mounted calendar is no longer treated as open;
- a React-replaced date node must be topmost before its click counts;
- `Open Check-in` settles only after a genuinely visible grid appears.

The final retained runtime also fixes two concrete races found in the new
traces: it lets Google's asynchronous location-results refresh finish before
opening the calendar, and it rebinds only an already model-selected ISO date
when React replaces that exact node between scoring and execution. A compact
calendar state containing one requested date now stays in the learned
exact-date router instead of falling back to the general form scorer.

These are executor and representation repairs, not deterministic decisions.
CLM still selects calendar direction, exact check-in/check-out cells, guest
controls, filter controls, WAIT, and completion. The sealed lodging evaluation
split remains unopened.

## Training

The synthetic filter curriculum contains 1,152 training rows derived from 192
unique choice states and a 192-row held-out test. Each row places the requested
option beside same-category hard negatives. The live probe targets `4+`,
`Pool`, `Apartment`, and `Hostel` were excluded as requested training labels.

Training followed the official CLM fine-tuning path: frozen Qwen3-8B encoder,
r194 initialization, choice scoring with hard targets, and validation-only
checkpoint selection. The r194 initialization scored 2.60% on the held-out
filter rows; the trained head scored 100%. A rank sweep showed that the
smallest tested rank, 4 (99,328 adapter parameters), preserved 100% validation
and test accuracy, so the larger adapters were rejected.

## Evidence

- Compact live evidence:
  `docs/research/evidence/google-lodging-filters-r196.json`
- Promotion gate:
  `docs/research/evidence/google-lodging-filters-r196-promotion.json`
- Current-UI supported-control remediation:
  `docs/research/evidence/google-lodging-filters-r196-supported-current-ui.json`
- Frozen current-UI promotion:
  `docs/research/evidence/google-lodging-filters-r196-promotion-v2.json`
- Filter task manifest:
  `experiments/google_lodging/filter_probe_tasks.json`
- Frozen current-UI manifest:
  `experiments/google_lodging/filter_promotion_tasks_v2.json`
- Dataset builder:
  `experiments/google_lodging/build_filter_dataset.py`
- Dataset and training metadata:
  `research_data/training_summaries/google_lodging/r196/`

The core `jev_ultrafast/` package remains unchanged. Filter representation,
routing, execution support, and verification are isolated under
`experiments/google_lodging/`.

## Demonstration

![Savannah Vacation Rentals with Pool filter](../media/r196-rental-savannah-pool.jpg)

**Savannah Vacation Rentals, November 10–14, 2026, Pool.** Verified 1× run.
CLM selected the location flow, both learned dates, Amenities, the exact Pool
option, and Close dialog. Thirteen decisions took 4.40 seconds of agent
execution with 17.6 ms mean decision latency; the independently verified final
frame appears at 6.07 seconds. Raw recordings are retained outside Git.
