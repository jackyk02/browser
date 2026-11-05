# Google lodging transfer: r194

Date: 2026-10-28
Surfaces: Google Hotels and Google Vacation Rentals
Selected development checkpoint: `clm-flights-lodging-r194`
Checkpoint SHA-256: `e5150b6232a8bb0a81be8aa44da6924d0b11f74a5518893159784ce08563f358`

## Outcome

r194 extends the accepted r189 lodging checkpoint with a small, isolated
long-horizon calendar-navigation adapter. It completed both Hotels-only probe
sets (**14/14** locations total), completed two Vacation Rentals-only probes
(**10/10** training-absent locations), retained **6/6** on a stricter rerun of
the original mixed Hotels/Vacation Rentals development set, and passed a valid
r166-style Google Flights smoke test. The sealed lodging evaluation set
remains unopened.

| Development check | Strict completion | Decisions | Client decision | CLM server | Agent time | End to end |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Original unseen Hotels, strict surface rerun | **6/6** | 63 | 61.9 ms | 56.2 ms | 8.93 s | 13.46 s |
| Extended unseen Hotels, strict surface rerun | **8/8** | 123 | 58.0 ms | 52.0 ms | 12.98 s | 17.19 s |
| Fresh unseen Vacation Rentals | **4/4** | 69 | 57.2 ms | 50.4 ms | 14.75 s | 19.95 s |
| Vacation Rentals, warm exact repeat | **6/6** | 101 | **12.0 ms** | **6.2 ms** | 12.33 s | 16.82 s |
| Mixed Hotels + Vacation Rentals, strict surface rerun | **6/6** | 68 | 61.5 ms | 57.1 ms | 10.81 s | 15.77 s |

The strict Hotels rows revalidate all fourteen locations after the visible-tab
verifier was introduced. The warm Vacation Rentals row repeats the same tasks
after their states and actions populated the cache. The fresh Vacation Rentals row contains four first-run locations
absent from serialized lodging training rows and all earlier task manifests;
its roughly 57 ms decision time is the better rental estimate for a new route.
The remaining wall time comes mainly from sequential month navigation, browser
settling, and Google result loading. The final service-wide embedding-cache
snapshot was 92.33% hits, 579 entries, and zero evictions; the matched
fresh-versus-warm rows are the stronger causal cache comparison.

## Vacation Rentals verifier correction

Google sometimes retained `ictx=3` in the URL after an autocomplete suggestion
silently changed the selected UI back to Hotels. The initial rental probe
therefore produced optimistic surface checks and was discarded. The accepted
verifier requires the actual Hotels/Vacation Rentals navigation control to
expose `aria-current=true`. If Google offers only a hotel/resort suggestion,
the runner preserves its opaque `ts` form state and explicitly restores a
Vacation Rentals query. This is a surface execution repair, not a learned
location/date/guest decision.

Under that stricter verifier, r194 passed all **10/10** rental-only probe
locations. The second four-location set was run only after the verifier was
fixed and passed 4/4 on its first run. The original mixed set was also rerun
from fresh browser contexts and remained 6/6.

## What the extended probe exposed

The eight additional Hotels locations are absent from every serialized
training row and use later dates than the first probe. r189 completed 5/8 on
the initial pass:

- **Tallinn:** a Google Search suggestion ending in a flag emoji was
  incorrectly classified as a Travel place entity. The action left Hotels and
  reached Google's anti-bot page. The generic normalizer now treats flag-query
  suggestions as search completions and falls back to the primary lodging
  query.
- **Bergen and Valletta:** the retained Flights navigation mode oscillated
  between `Next` and `Previous` on long-horizon August calendars. A rank-4
  lodging-only adapter (99,328 parameters) learned the direction relation from
  synthetic states that excluded the observed 2027 failures. It repaired both
  held-out live routes.
- **Osaka:** after those repairs, the retained exact-date scorer preferred June
  22 over the requested June 23. A full exact-date fine-tune was rejected: it
  reached only 5.2% on a year-disjoint test set, below its 12.5% position
  baseline. This is a useful limitation of independently embedded, nearly
  identical date strings.

## Cache-friendly exact-date representation

For the accepted run, observed date candidates are labelled by their relation
to the requested date: `exact requested date` or `other date`. Prices and raw
date strings are omitted from the candidate text. These two candidate
embeddings are reusable across every location and date, while the requested
date remains in the state. CLM still scores the menu and selects the observed
browser action; the executor is not given a target. This is structured
experiment preprocessing, however, and should not be described as CLM learning
arbitrary date equality from raw strings.

Month direction, calendar opening, confirmation, location field, autocomplete,
guest count, WAIT, and DONE remain learned CLM decisions. The exact-location
text helper is unchanged: it supplies task text only after CLM chooses the
location field.

## Post-selection latency follow-up

The first lodging recordings used a full screenshot after every agent step,
whereas the fast Flights demo used Chrome's continuous background screencast.
The accepted recorder now uses that same continuous mechanism. The location
executor also stops waiting as soon as Google has committed the selected place
and the form is stable; it no longer waits for unrelated property cards before
opening the calendar. Ambiguous hotel/resort suggestions retain a longer guard
because Google may switch a Vacation Rentals page back to Hotels after the
click.

This systems-only change did not alter r194's weights or candidate choices. In
a live regression, Cape Town and Buenos Aires remained 2/2 and their learned
action sequences completed in 2.27 and 2.78 seconds. A recorded Cape Town run
completed its six learned actions in 2.17 seconds and reached a verified final
frame at 3.88 seconds. A nearby-date Savannah Vacation Rentals run completed
seven actions in 3.15 seconds and reached a verified final frame at 5.56
seconds. The harder long-horizon Savannah and surface-repair Tulum routes also
remained correct at 7.73 and 12.08 seconds of agent execution.

## Rejected UI-animation latency ablation

A reversible experiment disabled Google transitions and advertised
`prefers-reduced-motion`. Sedona and Sorrento remained correct and their agent
times fell from 10.03 to 9.28 seconds and 12.51 to 10.29 seconds. Hoi An,
however, repeatedly reopened Check-in without exposing the calendar in two full
attempts; a bounded reproduction did expose it, confirming timing-sensitive
instability rather than a deterministic policy error. The option was removed.
Google's calendar transitions are therefore treated as functional settling,
not presentation-only latency, in the accepted runtime.

## Finite-date calendar settling follow-up

A later accepted systems pass changed only how the executor waits after a
model-selected `Next` or `Previous` calendar action. Instead of waiting for the
entire Google page mutation stream—including volatile prices and property
cards—it waits until the visible finite date-cell signature changes and stays
stable. Prices are excluded from the signature. CLM still chooses every
calendar direction and exact date; this is an effect-based action settle, not
a deterministic calendar controller.

The same three long-horizon Hotels routes were run with warm caches under the
legacy and finite-date settle paths. Both passed 3/3 with identical learned
actions:

| Calendar settle | Strict completion | Weighted decision latency | Mean agent | Mean end to end |
| --- | ---: | ---: | ---: | ---: |
| Legacy broad page mutation | **3/3** | 5.1 ms | 10.79 s | 15.05 s |
| **Finite visible date set** | **3/3** | **4.9 ms** | **9.38 s** | **13.18 s** |

That is a 13.1% reduction in learned-agent time and a 12.4% reduction end to
end. A full warm six-route Hotels regression passed **6/6**, with 4.3 ms
weighted decision latency, 7.78 seconds mean agent time, and 11.97 seconds mean
end to end. The cache-warm decision number should not be read as fresh Qwen
encoding latency.

The selected Savannah and Sorrento Vacation Rentals probes also passed with
the finite-date settle. The previously documented timing-sensitive Hoi An
route still exposed a current-UI calendar-opening failure in one diagnostic
run, so this follow-up is accepted as a Hotels latency improvement rather than
a new perfect Rental promotion. The r196 Savannah + Pool filter smoke also
passed in 5.60 seconds of learned-agent time, confirming that the retained
filter-capable calendar path was not regressed.

## Model structure

`clm-flights-lodging-r194` is one served checkpoint over the frozen Qwen3-8B
encoder. It preserves r189's r166 Flights base plus lodging form, calendar, and
autocomplete modes, and adds one rank-4 mode for
`lodging_calendar_navigation`. Conditional modes are adapters inside the same
checkpoint, not separately served language models.

## Demonstrations

![Seoul Hotels with one learned month advance](../media/r194-hotel-seoul-calendar-settle-fast.jpg)

**Seoul Hotels, January 13–16, 2027, three adults.** Verified 1× GPU-host run;
CLM selected the location, opened the calendar, advanced one month, selected
both exact dates, and corrected the guest count. The learned agent completed
in 6.16 seconds; the verified result frame appears at 7.73 seconds.

![Cape Town Hotels](../media/r194-hotel-cape-town-fast.jpg)

**Cape Town, November 18–21, 2026.** Verified 1× run; six learned decisions;
2.17 seconds of agent execution, 4.7 ms mean decision latency, and a verified
final frame at 3.88 seconds.

![Buenos Aires Hotels](../media/r194-hotel-buenos-aires.jpg)

**Buenos Aires, December 9–13, 2026.** Verified 1× run with one calendar
advance and a one-adult correction; ten learned decisions; 7.49 seconds of
agent execution and 5.8 ms mean decision latency.

![Savannah Vacation Rentals, nearby date](../media/r194-rental-savannah-near-date-fast.jpg)

**Savannah Vacation Rentals, November 10–14, 2026.** Verified 1× short-path
run with an immediately visible date. Seven learned browser actions completed
in 3.15 seconds; the independently verified result appeared at 5.56 seconds.

![Savannah Vacation Rentals](../media/r194-rental-savannah.jpg)

**Savannah Vacation Rentals, May 12–16, 2027.** Verified 1× run. CLM chose the
location field, rental-compatible autocomplete option, six calendar advances,
both exact dates, and confirmation. This older observation-screenshot recording
is retained as long-horizon evidence; use the matched tables and follow-up above
for latency.

![Tulum Vacation Rentals](../media/r194-rental-tulum.jpg)

**Tulum Vacation Rentals, June 16–20, 2027, three adults.** Verified 1× run.
Google initially offered a resort query, so the generic surface repair retained
the completed form and restored the visibly selected Vacation Rentals tab.
CLM still chose the form, calendar, dates, and guest correction.

Raw demonstration recordings are retained outside Git; the representative
final frames above remain in the report.

## Evidence

- Extended probe manifest: `experiments/google_lodging/extended_probe_tasks.json`
- Earlier extended 8/8 summary, before the visible-tab verifier correction:
  `docs/research/evidence/google-lodging-r194-extended8.json`
- Earlier mixed 6/6 summary, before the visible-tab verifier correction:
  `docs/research/evidence/google-lodging-r194-mixed6.json`
- Strict rental 10/10 and mixed rerun: `docs/research/evidence/google-lodging-r194-rentals10.json`
- Rental manifests: `experiments/google_lodging/rental_probe_tasks.json` and
  `experiments/google_lodging/extended_rental_probe_tasks.json`
- Navigation curriculum: `experiments/google_lodging/build_navigation_dataset.py`
- Calendar routing and exact-date relation: `experiments/google_lodging/calendar.py`
- Finite-date settle, full Hotels regression:
  `docs/research/evidence/google-lodging-r194-calendar-settle-hotels6.json`
- Counterbalanced long-horizon comparison:
  `docs/research/evidence/google-lodging-r194-calendar-settle-legacy3.json` and
  `docs/research/evidence/google-lodging-r194-calendar-settle-fast3.json`
- Representative Vacation Rentals checks:
  `docs/research/evidence/google-lodging-r194-calendar-settle-savannah.json` and
  `docs/research/evidence/google-lodging-r194-calendar-settle-sorrento.json`
- Filter-capable Rental smoke:
  `docs/research/evidence/google-lodging-r196-calendar-settle-filter-smoke.json`
- Predecessor: `docs/research/reports/google-lodging-transfer-r189.md`

The core `jev_ultrafast/` package remains unchanged. All lodging-specific
normalization, routing, controls, and verification remain under
`experiments/google_lodging/`.
