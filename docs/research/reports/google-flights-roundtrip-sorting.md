# Round-trip and sorting extension

Date: 2026-10-22

This experiment extends the selected one-way Google Flights policy without
modifying `clm-browser-unified-r134`. Every new checkpoint, endpoint, dataset,
and trace was created under a new name.

## Round-trip flights

### Baseline and diagnosis

The first r134 baseline completed 0/3 round-trip tasks. It repeatedly changed
the already-correct ticket control to One way. A ticket-type focus update and a
conservative checkpoint blend produced r136, which completed 3/6 initial live
development routes.

Trace inspection then found two representation bugs and one experiment-helper
bug that obscured model quality:

1. The calendar router understood raw labels such as `Friday, November 20,
   2026` but not the stable cached form `date 2026-11-20 selected departure`.
2. Month visibility recognized `January` but not Google's `January 2027`
   heading, which filtered a visible requested date and caused Next/Previous
   oscillation.
3. The exact city-text helper interpreted Google's temporary `Where else?`
   label as the destination even when the origin autocomplete popup was still
   open.

The fixes normalize equivalent observed labels and preserve the active field;
they do not select a browser action, date, city, or result. CLM still chooses
the operation and browser target. The calendar remains learned.

### r138 data and training

r137, trained broadly on 26 decisions from three successful round-trip
trajectories, was rejected: r136 already scored those rows perfectly offline,
and the extra update weakened the general holdout.

r138 instead used nine mechanically verified form-stage corrections from
failed traces. Each row states that a visibly missing origin or destination
must be filled before opening the calendar and retains the action actually
executed as a hard negative. Twelve grouped rehearsal copies were added to the
existing curriculum. The original 103-row holdout remained byte-for-byte
unchanged (`ba71817c...1261cc`). Training used the official frozen-Qwen3-8B
choice recipe, hard targets, SoftCE, a 1e-5 learning rate, and one selected
epoch.

The general holdout remained 93.20%. The conditional calendar adapter retained
100% calendar-stage accuracy and 93.70% exact-date accuracy on its unchanged
764-row test.

### Matched live result

Six new route/date pairs were run once per model after the shared representation
fixes. The exact city-text helper supplied the literal city only after CLM chose
an editable field. No deterministic calendar controller was used.

| Policy | Verified completion | Mean actions | Mean decision latency | Mean task time |
| --- | ---: | ---: | ---: | ---: |
| r136 | 5/6 | 14.2 | 121.4 ms | 8.25 s |
| **r138** | **6/6** | 14.3 | 123.4 ms | **8.20 s** |

The routes were Lisbon–Brussels, Oslo–Milan, Toronto–Miami,
Warsaw–Stockholm, Los Angeles–Portland, and Prague–Madrid. The only r136
failure was Warsaw–Stockholm; r138 completed it. Toronto–Miami originally
failed for both policies because `January 2027` was not normalized as a visible
month. After the shared parser fix, both completed it, and that corrected run is
the one used in the table.

This is a development pilot, not a sealed final evaluation. The result supports
r138 as the stronger round-trip candidate, while r134 remains the selected
one-way checkpoint.

### Controlled One way start

The matched pilot above inherited Google Flights' default Round trip state. A
follow-up robustness test therefore initialized each fresh browser context to
**One way before policy timing and history began**, then gave r138 a round-trip
goal. This setup action is recorded as an experiment control; the policy still
had to observe the incorrect state, open the ticket menu, select Round trip,
and complete the task.

r138 opened the ticket menu and selected Round trip on **8/8 ordinary-city
routes**. It completed **7/8 on the first valid attempt** with visible matching
results. Montreal–Orlando repaired the ticket type but skipped the empty origin
field and looped on the destination; the same route passed in a fresh-context
retry. Tokyo–Seoul's first attempt ended in a browser `BrokenPipeError`, so that
infrastructure attempt was excluded and its clean retry was counted. Across the
eight counted runs, mean decision latency was 101.4 ms and mean agent time was
8.68 seconds.

A separate exact-airport JFK–LHR stress case repaired the ticket type but failed
at origin autocomplete. It is reported separately because exact IATA selection
is already outside the ordinary-city claim.

The Montreal failure produced two mechanically verified corrections: with
Round trip selected and origin empty, fill origin rather than destination. A
separate r142 micro-update added 16 rehearsal copies to r138's 2,091-row
curriculum while preserving the 103-row holdout byte-for-byte. It was rejected:
validation accuracy fell from 91.00% to 90.05% after one epoch, and the final
weights corrected only one of the two focus states. A blend sweep preserved the
93.20% fixed-holdout accuracy through alpha 0.75 but still corrected only one
focus state.

A later Austin–Denver recording reproduced the same post-toggle origin skip,
expanding the evidence to four verified corrections across two routes. The r143
follow-up still corrected only 2/4 focus states. Blends through alpha 0.5 kept
the 93.20% fixed holdout, while stronger blends reduced it to 90.29% without
fixing additional focus states. r143 was therefore rejected as well, and r138
remained the selected round-trip checkpoint for this historical experiment. It
was later superseded by r166 and unified r206. A separate Nashville–Boston 1×
recording starts visibly in One way and shows r138 selecting Round trip and
finishing successfully in 5.53 seconds of agent time.

## Sorting results by price

An isolated post-search task started from a real results URL and asked the
policy to sort from lowest to highest price.

- r138 failed the baseline by choosing ticket and ranking-help controls.
- Pairwise hard negatives improved offline scores but did not transfer live;
  that r139 attempt was rejected.
- Full-candidate correction rows taught r140 to open the observed
  `Sorted by top flights` menu.
- Once the menu exposed `Top flights` and `Price`, r140 repeated the parent
  control instead of choosing the Price radio option.
- A follow-up two-stage r141 update learned only one of the two focus states
  and reduced the general holdout under stronger blends, so it was rejected.

Sorting is therefore a partial result: the learned policy now reaches the sort
menu, but no checkpoint is promoted as end-to-end reliable. The next useful
dataset should contain verified successful sort trajectories across multiple
results pages, with both full candidate menus represented: open the sort menu,
then select Price, then verify the changed sort label.

## Later mixed-ticket promotion

The follow-up r160 experiment replaced separate one-way and round-trip general
heads with one goal-conditioned general policy while retaining the learned
calendar mode in the same checkpoint file. It corrected the later-form ticket
selector loop, retained the 93.20% fixed general holdout, and completed matched
one-way and round-trip tasks. See the
[r160 report](google-flights-triptype-r160.md) for the dataset, matched r157
comparison, and broader stress result. Sorting was deliberately paused until
this mixed-ticket policy was stable.

## Artifacts

- r138 checkpoint: `clm-browser-roundtrip-r138`
- r138 checkpoint SHA-256:
  `d702572d3f115d2b6ba7ccf11b33f0a1c9f5f00dc7d77b0b81a44e60d6aa2328`
- Matched traces:
  `artifacts/evaluations/2026-10-22-roundtrip-matched-r136/` and
  `artifacts/evaluations/2026-10-22-roundtrip-matched-r138/`
- Controlled One way-start traces and summary:
  `artifacts/evaluations/2026-10-23-roundtrip-from-oneway-r138/`
- Training rows:
  `research_data/google_roundtrip_r138_form_focus/`
- Rejected post-toggle correction rows and training metadata:
  `research_data/google_roundtrip_r142_posttoggle_focus/` and
  `research_data/training_summaries/r142-posttoggle-rejected/`
- Expanded two-route post-toggle corrections:
  `research_data/google_roundtrip_r143_posttoggle_focus/` and
  `research_data/training_summaries/r143-posttoggle-rejected/`
- Controlled-start demo:
  `artifacts/recordings/2026-10-23-roundtrip-from-oneway/nashville-boston.mp4`
- Sorting correction ablations:
  `research_data/google_sort_r139_focus/`,
  `research_data/google_sort_r140_full_focus/`, and
  `research_data/google_sort_r141_menu_focus/`
