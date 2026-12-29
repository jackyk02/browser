# Results at a glance

## CLM Travel V4

One shared scoring model completed all 30 searches in the travel regression.
The earlier specialists matched its success rate and made faster decisions
overall. V4 finished the searches sooner on average.

| System | Flights | Hotels and rentals | Mean decision | Mean end to end |
| --- | ---: | ---: | ---: | ---: |
| **CLM Travel V4** | **18/18** | **12/12** | **27.7 ms** | **9.47 s** |
| Specialists r206 and r196 | 18/18 | 12/12 | 23.2 ms | 12.02 s |
| Released CLM | 0/18 | 9/12 | 9.7 ms | 10.46 s |

[Full comparison](BLOG_DRAFT.md#all-30-travel-tasks) ·
[Task prompts and all attempts](evidence/travel-v4-regression.json) ·
[Qwen4 scored rows](evidence/qwen4-travel-scored.csv)

### What counted

- **Coverage.** Six near-date, six later and six filtered one-way flights,
  plus six hotel and six vacation rental searches. Each required a matching
  results page. No booking or round trip was part of this regression.
- **Attempts.** On the first pass, 23 searches succeeded and seven were
  interrupted. We retried interruptions until we had one scorable attempt
  per task. Across 48 attempts, Google returned 16 results errors and two
  traffic checks, all on Flights. No scored failure was retried.
- **Price limits.** When the requested cap was missing, the verifier allowed
  a stricter cap up to $100 lower and checked visible fares. Marseille to
  Athens offered $600 and $800 around the requested $700. V4 selected $600.
  Requiring slider equality would give 29/30.
- **Timing.** Each scored search contributes once to mean search time.
  We divide total decision time by the number of decisions, including waits
  and cached responses. Some calendar decisions involve two calls. The
  request count includes 160 menus with only one option.

| V4 suite | Scored tasks | Browser decisions | Model calls | Mean decision | Mean search |
| --- | ---: | ---: | ---: | ---: | ---: |
| Flights | 18 | 391 | 409 | 29.1 ms | 8.26 s |
| Hotels and vacation rentals | 12 | 165 | 190 | 24.5 ms | 11.28 s |
| **Combined** | **30** | **556** | **599** | **27.7 ms** | **9.47 s** |

### What changed

The first shared model completed 26/30. We trained V4 with additional
partially filled forms and calendar choices. The browser now reads the price
slider after the page settles and refreshes the input after switching to
Vacation Rentals. For stays, the menu identifies exact date matches.
These numbers measure the combined system. The suite guided development,
and the dates fall within the 2026–2030 calendar training range.

The [earlier matched comparison](reports/matched-browser-baselines.md)
and [specialist regression](reports/perfect-regression-20261105.md)
preserve the original protocols. The larger comparison draws on separate
runs with different prompts, timing conditions and browser revisions.

## Earlier experiments

### Frozen post-training audit

After checkpoint selection, 18 new route/location/date tasks were fixed and
run once without retries or model/harness changes. The selected policies passed
**15/18 raw**: Flights constraints r205 passed 7/8, ordinary lodging r194
passed 3/4, and filtered lodging r196 passed 5/6. The failures were a Flights
results-settling loop, a repeated lodging checkout-date action, and a
Vacation Rentals location/filter loop.

The later r206 Flights composition was then evaluated on the already-frozen
eight-task Flights slice and passed **8/8**. Because this slice was used as a
promotion gate after r205's failure was known, it is regression evidence, not
a newly sealed final result.

A separate broad-location probe exposed a false positive: a request for
`Africa` selected `Africa Town Plaza`, which the old substring verifier
accepted. It is now classified honestly as a semantic failure. Candidate
filtering and verification were tightened to reject similarly named properties;
an unchanged follow-up selected the safe `Africa resorts` query and completed
successfully, while a normal Hanoi regression also remained successful. This
single repaired smoke run is not evidence that broad-region search is solved.
At the time of this audit the sealed splits remained unopened. The Flights
slices were later opened once with frozen r206; the original lodging split was
later opened once with frozen r196, followed by a separately frozen broader
lodging generalization set. See the
[frozen generalization audit](reports/frozen-generalization-audit-v1.md).

## Google Flights

### Flights specialist r206

The earlier Flights specialist `clm-flights-unified-r206` covered one-way,
round-trip and filtered searches. It is one checkpoint behind one endpoint. r134 and
r166 remain frozen one-way and mixed-ticket references, while r205 remains the
constraint-source reference. The
browser harness selects the request format from the observed UI state; CLM
still chooses every operation, target element, ticket type, autocomplete
option, calendar movement, exact date, Search, WAIT, and DONE.

After r206 was frozen, all 18 remaining sealed Flights tasks were opened once.
It configured the requested route/date/filter on **18/18** and passed strict
visible-results verification on **13/18**. Each strict miss had the correct
query but no visible flight cards at verification; there were no retries. See
the [r206 sealed report](reports/google-flights-r206-sealed-evaluation.md).

A separate late-date experiment exposed weak r206 calendar direction on dates
many months beyond the visible window. Experimental
`clm-flights-unified-r212` replaces only the learned calendar mode. On a fresh
sealed stress set 298–328 days ahead, it submitted the correct route and exact
date on **6/6** and passed strictly on **5/6**. Calendar decisions averaged
6.8 ms client-side (5 ms median), and 128/133 required zero new encoder tokens.
The one strict miss again had the correct query but no visible result cards.
No deterministic calendar was used. See the
[r212 report](reports/google-flights-r212-calendar-generalization.md).

The principal learned-calendar suite uses six route/date pairs with three
fresh-browser attempts per route. All policies received the same browser state
and candidate actions and used the same exact-text helper after selecting a
field. No deterministic calendar controller was used.

| Policy | Deployment | Strict completion | Correct query | Decisions | Decision latency | Task time |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| r128 | One fully shared projection | 8/18 | 12/18 | 395 | 47.5 ms | 7.84 s |
| r73 + calendar | Two checkpoint files | 17/18 | 17/18 | 404 | 53.6 ms | 7.89 s |
| r132 | One file: base + calendar adapter | 17/18 | 17/18 | 428 | 62.1 ms | 8.54 s |
| **r134** | **One file: base + calendar adapter** | **18/18** | **18/18** | 410 | **44.1 ms** | **7.44 s** |

“Correct query” means the requested one-way route, date, and year were submitted.
“Strict completion” additionally requires a results URL and visible flight
cards. “Decision latency” is weighted request/response time at the browser
harness boundary. Chrome, CLM, and Qwen3-8B were co-located on the GPU host.
Task time additionally includes browser actions and Google rendering.

The table above records the original learned-calendar promotion and later r134
regression. A separate contemporary rerun on the current Google UI compared
r134, r160, and r166 over the same six one-way routes with three fresh-browser
attempts per route:

| Policy | Strict completion | Correct query | Decisions | Decision latency | Task time |
| --- | ---: | ---: | ---: | ---: | ---: |
| r134, contemporary rerun | 13/18 | 13/18 | — | 51.9 ms | 7.80 s |
| r160 | 15/18 | 15/18 | 387 | 57.8 ms | 7.98 s |
| **r166** | **18/18** | **18/18** | **393** | 59.6 ms | **7.86 s** |

r166 also passed 5/5 newly composed one-way route/date tasks absent from the
frozen task manifest. The compact autocomplete repair fixed current
location-menu failures without changing r160's general or calendar weights.

The selected r206 checkpoint later repeated this matched one-way suite at
**18/18**, with 61.9 ms weighted decision latency and 6.76 seconds mean task
time. It uses r166's ordinary base and calendar/autocomplete modes exactly.

The direct round-trip pilot used five distinct routes and initialized every
page to One way before policy timing. r166 switched to Round trip, filled the
route, and selected both learned dates correctly on 5/5 routes. Four runs
passed strict verification with visible flight cards. Zurich–London submitted
the correct round-trip query twice but ended without visible result cards, so
the unique-route strict score remains 4/5.

| Round-trip metric | r166 |
| --- | ---: |
| Correct submitted query | **5/5** |
| Strict completion | **4/5** |
| Decisions | 114 |
| Weighted decision latency | 114.6 ms |
| Mean end-to-end time | 10.32 s |

See the [r166 report](reports/google-flights-autocomplete-r166.md). The
[r160 report](reports/google-flights-triptype-r160.md) preserves the training
lineage and predecessor results.

The first three rows are the original fresh promotion. r134 is a later
**development regression** on the same suite: Vienna–Hamburg supplied its four
repair rows, and the other five routes were reused unchanged. Its 18/18 shows
that the repair fixed the observed failure without breaking this suite; it is
not a sealed-holdout result.

### Nonstop and maximum-price constraints

The r203 extension keeps r202's constraint policy and adds a compact
form-stage adapter for tasks such as “nonstop only and at most $500.” All four
policies below used the same live Google UI, verifier, and six established
development tasks.

| Policy | Strict completion | Completed after reaching filters | Weighted decision latency | Mean task time |
| --- | ---: | ---: | ---: | ---: |
| Released r196 | 0/6 | 0/6 | 54.4 ms | 9.13 s* |
| r202 | 5/6 | 5/5 | 107.6 ms | 8.39 s* |
| **r203** | **6/6** | **6/6** | **81.2 ms** | **8.36 s** |
| Jev | **6/6** | **6/6** | 235.2 ms | 10.59 s |

`*` Failed runs are included, so the all-task mean is not a completion-time
comparison. On the five routes completed by both r202 and r203, decision
latency fell from 106.9 to 83.7 ms and task time from 9.34 to 7.76 seconds.

r202's miss happened before the constraint adapter was called. r203 adds a
validation-selected rank-64 form adapter while preserving r202's base,
constraint, and existing mode weights byte-for-byte. On six new route/date
probes, r203 passed 5/6 strictly and configured all requested fields and
filters on 6/6; the sole strict miss produced no qualifying cards under a low
$450 cap. A warm repeat of the established six routes passed 6/6 at 18.9 ms
weighted decision latency and 6.55 seconds per task. This is a cache-warm
systems measurement, not an unseen-task claim. The final constraint split was
still sealed at this selection stage and was later opened once with frozen
r206. See the
[r203 report](reports/google-flight-constraints-r203.md).

### Extended constraints: airline, carry-on, and latest departure

r204 extended the r203 line with exact-airline selection and transferred
zero-shot to Google's carry-on counter. r205 then replaced only that extended
filter adapter after r204 chose adjacent hours on both frozen
latest-departure probes. The requested live hours, 12 and 18, were excluded
from both serialized training and offline-test rows.

| Development slice | Policy | Strict completion | Mean decision latency | Mean task time |
| --- | --- | ---: | ---: | ---: |
| Latest departure, first pass | r205 | **2/2** | 94.1 ms | 7.62 s |
| Latest departure, warm repeat | r205 | **2/2** | 21.7 ms | 7.18 s |
| Exact airline regression | r205 | **2/2** | 79.8 ms | 7.75 s |
| One carry-on regression | r205 | **2/2** | 54.0 ms | 6.52 s |
| Airline + nonstop + price | r205 | **2/2** | 64.2 ms | 9.05 s |

On the original six-task nonstop/price development regression, r205 passed 5/6
raw. The failed run selected the correct $600 boundary and returned only
qualifying results, but Google's active-filter label had not committed when the
strict verifier ran; the unchanged exact retry passed. This is reported as 5/6
plus a successful retry, not rewritten as 6/6. The sealed constraint evaluation
was still unopened at this selection stage and was later opened once with
frozen r206. See the
[r204/r205 extension report](reports/filter-generalization-r204.md).

### From r205 to the unified r206 checkpoint

A later regression gate ran the unchanged r205 checkpoint on the established
ordinary one-way and round-trip suites. r205 passed **15/18** one-way trials
with 53.5 ms weighted decision latency and 8.56 seconds mean end-to-end time.
It passed **5/5** round trips with 117.3 ms weighted decision latency and 9.95
seconds mean end-to-end time. The round-trip result matched or slightly
improved the earlier r166 result, but the one-way result remained below r166's
18/18 contemporary regression.

All three one-way misses reached the requested route and date; the failures
were post-calendar Search/settling loops or missing visible result cards. A
short settle/re-observation experiment did not fix the route-specific loop and
was reverted. r205 therefore did not replace r166. See the
[r205 unified Flights gate](reports/r205-unified-flights-gate.md).

A checkpoint-structure audit found that r205's calendar and autocomplete modes
were unchanged, but its ordinary base projections differed from r166. r206
therefore restores the exact r166 base and materializes each effective r205
constraint mode as a full delta relative to that base. This preserves the
learned behavior of both sources inside one served artifact.

| Promotion gate | r166 | r205 | **r206** |
| --- | ---: | ---: | ---: |
| Matched one-way | **18/18** | 15/18 | **18/18** |
| Round trip | 4/5 strict, 5/5 query | **5/5** | **5/5** |
| Frozen constraint slice | Not in scope | 7/8 | **8/8** |

r206's weighted decision latency and mean task time were 61.9 ms / 6.76 s for
one way, 121.5 ms / 9.22 s for round trip, and 83.3 ms / 8.71 s for the frozen
constraint slice. It is now the selected unified Flights checkpoint. See the
[r206 report](reports/google-flights-unified-r206.md).

After this selection was frozen, all 18 remaining sealed tasks were run once:
six ordinary `eval`, six separately guarded ordinary `final_eval`, and six
constraint `eval` tasks. r206 produced the correct query/configuration on
**18/18** and passed strict visible-results verification on **13/18**. The
slice scores were 4/6, 3/6, and 6/6 respectively. Each of the five raw misses
failed only the visible-results check after submitting the correct route and
date; none was retried. Weighted decision latency was 72.8 ms and mean
end-to-end time was 11.34 seconds. See the
[sealed evaluation report](reports/google-flights-r206-sealed-evaluation.md).

### Cleaner comparison excluding the repair route

Removing Vienna–Hamburg leaves five unchanged routes and fifteen attempts:

| Policy | Strict completion | Correct query | Decisions | Decision latency | Task time |
| --- | ---: | ---: | ---: | ---: | ---: |
| r128 | 7/15 | 10/15 | 345 | 46.2 ms | 8.22 s |
| r73 + calendar | 14/15 | 14/15 | 349 | 52.6 ms | 8.32 s |
| r132 | 15/15 | 15/15 | 352 | 61.5 ms | 8.68 s |
| **r134** | **15/15** | **15/15** | 358 | 47.2 ms | **7.95 s** |

On this regression, r134 retained r132's completion while returning to roughly
the latency of r128. Live cache warmth and Google timing vary, so this supports
comparable deployed speed rather than a kernel-level speed claim.

### Calendar difficulty

“Date visible” means the requested date was already on screen. “One Next” means
one calendar advance. “Multiple Next” means four or five advances per attempt.

| Policy | Date visible | One Next | Multiple Next | Multi-Next decision latency | Multi-Next task time |
| --- | ---: | ---: | ---: | ---: | ---: |
| r73 + calendar | 3/3 | 3/3 | 11/12 | 50.6 ms | 8.91 s |
| r128 | 1/3 | 3/3 | 4/12 | 46.7 ms | 8.51 s |
| r132 | 2/3 | 3/3 | 12/12 | 60.5 ms | 9.28 s |
| **r134 later regression** | **3/3** | **3/3** | **12/12** | **44.6 ms** | **8.51 s** |

A separate, previously unused immediately-visible-date route,
Brussels–Frankfurt on November 10, 2026, was run three times per policy in
rotated order. r73 passed 3/3 in 4.97 seconds, r132 passed 1/3 in 8.04 seconds,
and r134 passed 3/3 in 5.00 seconds. r132's low 33.7 ms decision latency on that
test was misleading: two runs quickly repeated wrong actions until the action
limit. Completion and action count must be read alongside latency.

### Offline decision accuracy

| Policy | General decision test | Calendar decision test | Note |
| --- | ---: | ---: | --- |
| r73 + calendar | 93.20% | 93.98% | Separate checkpoint files |
| r128 | 94.35% combined | 94.35% combined | One mixed 867-row test |
| r132 | 93.20% | 93.98% | One file with conditional adapter |
| **r134** | **93.20%** | **93.98%** | Exact deployed weights re-evaluated |

The exact deployed r134 calendar adapter scored 100% on calendar-stage choices
and 93.70% on exact-date targets within its 764-row test. r128's combined test
is not identical to the separate general and calendar tests, so these columns
are diagnostic rather than a direct ranking. Its 94.35% offline score alongside
8/18 live completion demonstrates how one wrong decision can compound over a
trajectory.

### What changed from r128 to r134

- **r128** forced general browser and calendar behavior through one completely
  shared projection. Small pilots looked promising, but calendar training
  weakened some field, autocomplete, and Search choices.
- **r132** retained the strong general path and stored calendar behavior in a
  conditional rank-128 adapter inside the same checkpoint file. It solved the
  long-calendar regression but failed one destination-before-calendar state.
- **r134** used four counterbalanced repair rows: two where the empty destination
  must be filled before opening Departure and two where a completed form must be
  searched rather than marked DONE. A stronger first repair regressed Oslo
  autocomplete and was rejected. The accepted one-epoch update retained 93.20%
  general test accuracy and the unchanged 93.98% calendar test accuracy.

This means r134 is one deployable checkpoint file with two parameter modes. It
is more compact than the r73 + calendar pair, but it is not the same as r128's
single projection being used unchanged for every request.

### Verified demonstrations

[![Berlin to Prague with the date immediately visible](media/r134-berlin-prague-visible-date.jpg)](media/r134-berlin-prague-visible-date.mp4)

**Berlin → Prague, November 5, 2026:** the requested date was immediately
visible. The browser portion took 5.63 seconds and the complete run took 7.30
seconds. [Open the 1× MP4](media/r134-berlin-prague-visible-date.mp4).

[![Paris to Oslo with five calendar advances](media/r134-paris-oslo-multi-month.jpg)](media/r134-paris-oslo-multi-month.mp4)

**Paris → Oslo, April 15, 2027:** CLM chose five `Next` actions before the exact
date. The browser portion took 6.83 seconds and the complete run took 8.87
seconds. [Open the 1× MP4](media/r134-paris-oslo-multi-month.mp4).

Both recordings use learned calendar choices and the same r134 checkpoint. The
first includes cold route-specific Qwen encoding; the second had warm repeated
embeddings. Use the matched tables above for policy-level latency comparisons.

### Historical controller-isolation study

Before the learned calendar was stable, an earlier study used an exact calendar
controller to isolate only the general browser policy. It compared r71, r73,
and hosted Jev on six development routes with three attempts each:

| Policy | Verified completion | Mean decision latency | Mean task time |
| --- | ---: | ---: | ---: |
| r71 fine-tuned CLM | 7/18 | 90.9 ms | 7.26 s |
| r73 fine-tuned CLM | 16/18 | 91.6 ms | 6.40 s |
| Jev | 18/18 | 260.2 ms | 8.89 s |

CLM and the browser were co-located on the GPU host while Jev crossed the public
network, so this was a deployed system comparison rather than a pure model-
compute benchmark. These controller-isolated numbers are historical and are not
mixed with the learned-calendar result above.

### Remaining Google weakness

A separate 12-route stress test mixed seven ordinary-city tasks with five
IATA-qualified exact-airport tasks. r73 + calendar completed 13/24 attempts and
r128 completed 11/24; both completed only 2/10 exact-airport attempts. Exact
airport disambiguation therefore remains outside the r134 development claim.

### Round-trip extension

The original r134 checkpoint remains unchanged. A separate round-trip
candidate, r138, completed 6/6 routes in a matched development pilot versus
5/6 for its r136 predecessor, with nearly identical mean task time (8.20 versus
8.25 seconds). In a follow-up that deliberately initialized fresh pages to One
way, r138 learned to switch back to Round trip on 8/8 ordinary routes and
completed 7/8 strictly on the first valid attempt. A two-row post-toggle
micro-update reduced offline validation accuracy and was rejected, leaving r138
unchanged. The experiment also fixed representation handling for cached
selected-date labels and year-qualified month headings. An initial price-sort
extension learned to open the sort menu but did not reliably choose the Price
option, so no sorting checkpoint was promoted. See the
[round-trip and sorting report](reports/google-flights-roundtrip-sorting.md).

A later mixed-ticket experiment produced `clm-browser-triptype-r160`, which
superseded the split r134/r138 deployment when both task types were needed. It
scored 59/60 paired ticket choices, 8/8 observed ticket failures, 38/38
post-ticket continuation rows, and retained 96/103 (93.20%) on the fixed
general holdout. In a six-case controlled-start stress run, five cases reached
CLM: all five changed One way to Round trip and four passed strictly. The
remaining run selected Port Austin instead of Austin; the sixth case failed
during pre-policy browser setup. Ambiguous-city and exact-airport autocomplete
therefore remained outside r160's mixed-ticket claim. r166 subsequently added
a conditional autocomplete adapter without changing r160's general or calendar
tensors. Its current five-route round-trip pilot achieved 5/5 correct queries
and 4/5 strict completions; the remaining miss was final results visibility,
rather than ticket, route, or date selection.

The [full r134 report](reports/google-flights-unified-r134.md) contains the
repair construction, route-level interpretation, checkpoint hash, and compact
evidence paths. The [r132 report](reports/google-flights-unified-r132.md) and
[r128 report](reports/google-flights-unified-r128.md) preserve the predecessor
ablations.

## Google Hotels and Vacation Rentals

The earlier lodging checkpoint `clm-flights-lodging-r194` retained the Flights policy. It completed both Hotels-only probe sets
(**14/14** locations total), completed **10/10** training-absent Vacation
Rentals probe locations under a visible-tab verifier, retained **6/6** on the
mixed Hotels/Vacation Rentals development set, and passed a valid r166-style
Flights smoke test. The sealed lodging set was still unopened at this stage.

| Surface | Strict completion | Mean end to end |
| --- | ---: | ---: |
| Google Hotels | 3/3 | 10.95 s |
| Google Vacation Rentals | 3/3 | 13.00 s |
| **Combined** | **6/6** | **11.97 s** |

The verifier required the visibly selected surface (`aria-current=true`),
location, both exact dates and years, adult count, and visible property
results. CLM chose all scored form, autocomplete, calendar, date, guest, WAIT,
and DONE actions. Initial surface selection, exact location text after the
model chose its field, read-only result settling, and a query-preserving
Vacation Rentals surface repair were recorded experiment controls.

The original r189 matched run was warm and co-located: 116 decisions had a 7.7 ms weighted
mean and 3 ms median task-level median because earlier trials had populated the
embedding/action cache. Mean learned-agent time was 7.05 seconds; Google
rendering and result loading account for the remainder. See the
[r189 lodging report](reports/google-lodging-transfer-r189.md) for that
milestone's model lineage, controls, and evidence paths.

### Hotels generalization follow-up

On a stricter six-task Hotels probe whose locations are absent from every
serialized training row, r189 completed **6/6**. The selected full-location
query representation also stayed 6/6 on the original mixed development set.
On its warm unseen-Hotels run, 63 decisions averaged **7.1 ms** client-observed
and **2.7 ms** inside the CLM service; mean learned-agent and end-to-end time
were **7.43 seconds** and **12.17 seconds**. Google/browser settling dominates
the cached model work. The post-run embedding-cache hit rate was 93.6%. The
original 3-Hotels + 3-Vacation-Rentals development set remained 6/6 after the
calendar-stage robustness fix. The sealed evaluation split remains unopened.

### Selected r194 follow-up

An eight-location extension exposed three new failure types in r189: a flag
emoji search suggestion misclassified as a place entity, `Next`/`Previous`
oscillation on long-horizon calendars, and one adjacent-date error. r194 adds a
rank-4 lodging navigation adapter and fixes the generic suggestion
classification. Date candidates are represented by a cacheable equality
relation (`exact requested date` or `other date`); CLM still selects the
observed action, but this is structured preprocessing rather than learned raw
date-string equality.

| r194 development check | Strict completion | Client decision | CLM server | Mean agent | Mean end to end |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original unseen Hotels, strict surface rerun | **6/6** | 61.9 ms | 56.2 ms | 8.93 s | 13.46 s |
| Extended unseen Hotels, strict surface rerun | **8/8** | 58.0 ms | 52.0 ms | 12.98 s | 17.19 s |
| Fresh unseen Vacation Rentals | **4/4** | 57.2 ms | 50.4 ms | 14.75 s | 19.95 s |
| Vacation Rentals, warm exact repeat | **6/6** | **12.0 ms** | **6.2 ms** | 12.33 s | 16.82 s |
| Mixed Hotels + Vacation Rentals, strict rerun | **6/6** | 61.5 ms | 57.1 ms | 10.81 s | 15.77 s |

The strict Hotels rows revalidate all fourteen locations under the selected-tab
check. The warm rental row repeats tasks after their states and actions
populated the cache. The fresh rental row is a first run over four new
locations and is the better estimate for an unseen rental task. A raw exact-date fine-tune was rejected
after scoring only 5.2% on a year-disjoint test.

A later effect-based settle waits for the visible finite date-cell signature
after CLM chooses calendar navigation, instead of waiting for every page
mutation and price paint. The full warm Hotels regression remained **6/6** at
7.78 seconds mean agent time. On three cache-matched long-horizon routes, both
paths passed 3/3; mean agent time fell from 10.79 to 9.38 seconds and end-to-end
time from 15.05 to 13.18 seconds. The selected Savannah and Sorrento Rental
probes also passed, while the known timing-sensitive Hoi An route still failed
to open its calendar in one diagnostic run.

![Seoul Hotels finite-date settle](media/r194-hotel-seoul-calendar-settle-fast.jpg)

The verified 1× Seoul demo includes one learned month advance, exact dates,
and a guest-count correction; agent execution took 6.16 seconds.

An earlier URL-only rental surface check was found to be insufficient: Google
could preserve `ictx=3` while visibly switching back to Hotels. That probe was
discarded. The accepted rental result verifies the selected navigation tab and
uses a generic query-preserving surface repair when Google offers only a
hotel/resort autocomplete option. See the
[r194 report](reports/google-lodging-transfer-r194.md) for the full failure
analysis, controls, and verified 1× demos.

### Search-filter extension

The `clm-flights-lodging-filters-r196` checkpoint retains r194 and
adds one rank-4 filter adapter for guest rating, amenity, and property type. Its
synthetic training rows pair a requested option with same-category hard
negatives; the held-out live target values were excluded as requested labels.

| r196 filter check | Strict completion | Client decision | CLM server | Mean agent | Mean end to end |
| --- | ---: | ---: | ---: | ---: | ---: |
| Six-task first pass | **5/6** | 33.9 ms* | 31.4 ms* | 5.74 s* | 10.11 s* |
| Failed task, immediate retry | **1/1** | 14.4 ms | 10.7 ms | 2.83 s | 8.32 s |

\*Latency and time means use the five successful first-pass runs. The sole
first-pass miss clicked the correct check-in date, then Google's transient
calendar exposed only `WAIT` until the action budget; no filter had yet been
attempted. All three filter categories passed on both surfaces across the
first pass plus retry. This is reported as 5/6 first-pass—not promoted to 6/6.
See the [r196 report](reports/google-lodging-filters-r196.md).

A later three-pass promotion gate reached **12/18**, below the 17/18 acceptance
threshold. The 12 successes had a warm weighted decision latency of 6.3 ms and
4.57 seconds mean agent time. All six failures were action-budget stalls after
browser-state transitions, rather than an observed wrong filter selection.
Representative tasks passed after narrow visibility/freshness fixes, but a
subsequent pass still reached only 4/6. That original gate remains a recorded
negative result.

A post-gate retained-code check then passed **4/4** controls still present in
the current Google UI. Weighted deployed decision latency was 3.57 ms, agent
time averaged 4.17 seconds, and end-to-end time averaged 8.81 seconds. The
matched r194 baseline passed 3/4. `Hostel` and Vacation Rentals `Apartment`
were not counted in this supported-control check because Google no longer
exposed those selectable options; the original failed-gate evidence remains
unchanged. An ordinary Barcelona smoke also passed with two learned month
navigations and exact dates.

A new six-task current-UI manifest was then frozen before execution. Across
three scheduled passes r196 achieved **16/18 raw**: the two misses were a Google
form initialization failure and a model connection failure, both with zero
policy decisions. Preserving those raw failures and replacing only those two
infrastructure-invalid slots produced **18/18 valid policy trials**. The
matched r194 control passed **5/6**, and r196 passed the ordinary lodging
development regression **6/6**.

| Frozen current-UI check | Strict completion | Client decision | CLM server | Mean agent | Mean end to end |
| --- | ---: | ---: | ---: | ---: | ---: |
| r196, three scheduled passes (raw) | **16/18** | 393.7 ms* | — | 13.31 s* | 16.20 s* |
| r196, valid policy trials | **18/18** | 388.9 ms | 2.38 ms | 13.24 s | 16.15 s |
| r194 matched control | **5/6** | 365.5 ms* | — | 14.60 s* | 17.27 s* |
| r196 ordinary lodging regression | **6/6** | 464.4 ms | — | 17.08 s | 19.95 s |

\*Successes only. The client number includes the SSH path to the GPU; the r196
server number is a warm-cache measurement. The new gate promoted r196 as the
selected **filter-capable** lodging checkpoint while retaining r194 as the
simpler no-filter reference.

The later already-opened post-training audit broadened the matched regression
to ten named tasks across both surfaces, plain and cross-year/multi-month
calendars, 1–3 adults, and Spa, Free breakfast, Hot tub, Kitchen, and 4+
rating. The checkpoint was unchanged; generic browser-execution fixes removed
off-screen date candidates, waited for the post-location form to stabilize,
and rebound the exact action CLM had selected after React replacements.

| Post-training development audit | Strict completion | Client decision | CLM server | Mean agent | Mean end to end |
| --- | ---: | ---: | ---: | ---: | ---: |
| r196, already-opened ten-task audit | **10/10** | **5.0 ms** | **1.8 ms** | 13.74 s | 17.71 s |

The latency is a warm repeated-task/cache-path measurement, not an unseen-task
latency estimate. The task-by-task list and controls are in the
[post-training audit](reports/google-lodging-r196-posttrain-audit-v2.md).

The original six-task sealed set was subsequently opened once with frozen
r196. It passed **5/6** overall: Hotels 3/3 and Vacation Rentals 2/3. The miss
was an unseen `Capital of ...` geographic descriptor in Google's autocomplete
menu; it was not retried.

Generic place-entity recognition and query-retry fixes were developed on other
locations before a broader second manifest was frozen. Its six-task
development gate passed 6/6. Its fresh twelve-task final split passed
**11/12**: Hotels 6/6 and Vacation Rentals 5/6. The only failure occurred when
the autocomplete candidate classifier labeled both `Baku Capital of
Azerbaijan` and the search suggestion `baku azerbaijan continent` as geographic.
CLM selected the latter; the resulting anti-bot page then triggered the surface
guard. The task was not retried and remains a strict failure.
After the score was frozen, a generic classifier fix removed city-qualified
`... continent` and `... country` search completions from the geographic entity
set. An explicitly post-evaluation Baku rerun passed all checks; it is recorded
as regression evidence and is not added to the 11/12 result. Two freshly
composed, training-absent Vacation Rentals probes also passed: Tbilisi plain
and Yerevan with Pool. Their mean decision latencies were 26.9 ms and 30.2 ms.
These 2/2 results support transfer of the generic fix but remain development
evidence.

| Frozen lodging evaluation | Hotels | Vacation rentals | Overall | Decision latency | Mean end to end |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original sealed set | **3/3** | **2/3** | **5/6** | 53.2 ms | 13.67 s |
| Broader generalization v2 | **6/6** | **5/6** | **11/12** | 47.3 ms | 29.16 s |
| Post-fix generalization v3 | **6/6** | **5/6** | **11/12** | **39.1 ms** | **25.18 s** |
| Post-diagnosis v3 regression | **6/6** | **6/6** | **12/12** | **7.2 ms** task-mean | **17.34 s** |

The broader set intentionally uses longer calendar horizons, more guest counts,
plain searches, rating, Pool, and Free Wi-Fi across training-absent locations.
See the [original sealed report](reports/google-lodging-r196-sealed-evaluation.md)
and [broader generalization report](reports/google-lodging-r196-generalization-v2.md).

The post-fix v3 set was frozen after the candidate-classification repair and
uses twelve additional training-absent locations. r196 configured all required
surface, location, exact-date, guest, and filter fields on **12/12**. Audit of
the Dushanbe miss found `Dushanbe · 1 result` plus a visible property name; the
plural-only count regex had produced a verifier false negative. With that
generic expression corrected, the unchanged checkpoint passed a live **12/12
strict** regression. This later pass is regression evidence, not a fresh
sealed estimate. See the
[post-fix evaluation](reports/google-lodging-r196-generalization-v3.md).
The v3 service was co-located and already warm; its 39.1 ms decision figure
includes normal persistent-cache reuse and is not a cold-start measurement.

![Savannah Vacation Rentals with Pool filter](media/r196-rental-savannah-pool.jpg)

The verified 1× Savannah Vacation Rentals demo applies a Pool amenity after
the learned location and date flow. The learned agent completed in 4.40
seconds; the verified final video frame appears at 6.07 seconds.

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
- [Selected single-checkpoint Google Flights policy](reports/google-flights-unified-r134.md)
- [r132 predecessor and conditional-adapter ablation](reports/google-flights-unified-r132.md)
- [Historical fully shared r128 ablation](reports/google-flights-unified-r128.md)
- [Round-trip and price-sorting extension](reports/google-flights-roundtrip-sorting.md)
- [Mixed one-way/round-trip r160](reports/google-flights-triptype-r160.md)
- [Mixed-ticket autocomplete repair r166](reports/google-flights-autocomplete-r166.md)
- [Flights specialist r206](reports/google-flights-unified-r206.md)
- [r206 sealed 18-task evaluation](reports/google-flights-r206-sealed-evaluation.md)
- [r212 long-horizon calendar generalization](reports/google-flights-r212-calendar-generalization.md)
- [Flights result-evidence gate](reports/google-flights-results-evidence-gate.md)
- [Nonstop and maximum-price constraint extension r203](reports/google-flight-constraints-r203.md)
- [Airline, carry-on, and latest-departure extensions r204/r205](reports/filter-generalization-r204.md)
- [Frozen cross-workflow generalization audit](reports/frozen-generalization-audit-v1.md)
- [Constraint-policy predecessor r202](reports/google-flight-constraints-r202.md)
- [Customer-support transfer](reports/customer-support-transfer.md)
- [Booking/Expedia co-training](reports/multisite-cotrain.md)
- [Cross-site r125 recovery](reports/cross-site-r125.md)
- [r196 original sealed lodging evaluation](reports/google-lodging-r196-sealed-evaluation.md)
- [r196 broader lodging generalization evaluation](reports/google-lodging-r196-generalization-v2.md)
- [r196 post-fix lodging generalization evaluation](reports/google-lodging-r196-generalization-v3.md)
