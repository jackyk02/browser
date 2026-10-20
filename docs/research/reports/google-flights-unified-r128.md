# One-checkpoint Google Flights experiment: r128

> Superseded by r134. On the later fresh six-route promotion set, with three
> attempts per route and learned dates for every policy, r128 completed 8/18
> attempts and submitted 12/18 correct queries. r73 + learned calendar and the
> single-checkpoint conditional-adapter r132 each completed 17/18. r134 later
> completed 18/18 development regressions on the same suite. See the
> [r134 report](google-flights-unified-r134.md).

Date: 2026-10-19

## Result

`clm-browser-unified-r128` is one CLM checkpoint for the complete learned
Google Flights policy. The same state projection, action projection, and
temperature score ordinary browser actions, calendar-stage decisions, and
exact-date candidates. Qwen3-8B remains the shared frozen text encoder.

The architectural objective succeeded, but the promotion criterion did not.
The broader live comparison found r128 slightly faster and simpler to deploy,
but less reliable than r73 + calendar multitask v1. r128 is therefore retained
as the best one-checkpoint ablation rather than the recommended Google policy.

The harness still formats dense calendar states as compact choice questions.
That representation existed in the earlier two-checkpoint runtime; r128 changes
which weights answer the question. There is no learned model router, separate
calendar checkpoint, or deterministic date selection in these runs.

The exact-task text helper remains an evaluation control: after r128 chooses
`TYPE_TEXT` and the correct field, it supplies the requested city text. The
independent verifier checks the resulting trip type, route, date, year, and
visible flight cards.

## Training

r128 starts from the calendar multitask checkpoint and trains one shared head
on three row types:

- 6,236 rehearsed general-action rows, representing 1,559 unique decisions;
- 1,560 calendar-stage rows, balanced across five stage labels;
- 1,560 exact-date rows, balanced across 7-, 31-, and 63-choice sets.

Rehearsal copies retain the same row ID, so the upstream trainer keeps all
copies on the same side of its train/validation split. The derived dataset has
9,356 training rows and no train/test content overlap. Training uses the
official frozen-Qwen choice recipe with hard targets, soft cross-entropy, a
calendar-preservation weight of 2.0, batch size 64, and learning rate `1e-4`.
Epoch 19 was selected by validation accuracy.

| Held-out decision type | r128 exact accuracy |
| --- | ---: |
| General browser action | 92.23% |
| Calendar stage | 100.00% |
| Exact date | 94.38% |
| All rows | 94.35% |

The checkpoint is 75,557,918 bytes with SHA-256
`2924813c1b481c7979ab483ffdc0e2e81ed8e5aea17e14f85992a079fe689e9d`.

## Matched live comparison outside the historical six

The previous two-checkpoint policy and r128 were compared on four unambiguous
route/date pairs previously used for the five-route transfer check: Tallinn to
Naples, Krakow to Dublin, Bilbao to Stockholm, and Marseille to Budapest. The
fifth route, unqualified `Belgrade`, was excluded because Google exposed cities
with that name in Serbia and several US states; both the task and the original
substring verifier were unable to define the intended airport precisely.

These are first-attempt results. Exact repeated states were not warmed by a
prior recording run.

| Policy | Correct route/date submitted | Strict verified completion | Decisions | Mean decision latency | Mean end-to-end |
| --- | ---: | ---: | ---: | ---: | ---: |
| r73 + calendar multitask v1 | 4/4 | 3/4 | 116 | 85.2 ms | 9.42 s |
| **Unified r128** | **4/4** | **3/4** | **93** | 103.2 ms | **8.34 s** |

r128 was about 21% slower per individual decision on this small matched set,
but used 20% fewer decisions and finished about 11% faster end to end. Accuracy
was unchanged. Tallinn submitted the correct query in both systems but did not
show flight cards before the action limit.

Another six-route pilot favored r128 6/6 versus 4/6. That result was useful for
establishing that one checkpoint could run the full workflow, but the larger
tests below did not reproduce an accuracy advantage. The conflicting small-set
outcomes are why the report no longer promotes a policy from a single route set.

## Broader reliability check

The promotion check used 12 previously unused routes and two attempts per route.
Seven tasks used ordinary city names; five requested exact IATA airports. Both
policies used learned calendar selection and the same exact-text helper after
the model selected a field. The final-evaluation split remained sealed.

The ordinary-city tasks were Reykjavik–Oslo, Prague–Athens, Tokyo–Seoul,
Auckland–Sydney, Buenos Aires–Lima, Cape Town–Johannesburg, and Glasgow–Paris.
The exact-airport tasks were AUS–PDX, IAD–LHR, MAN–BCN, FRA–FCO, and SCL–MEX.
Dates ranged from November 2026 through June 2027 and were fixed before either
policy ran.

| Policy | Strict completion | Correct query | Decisions | Weighted decision latency | Mean end-to-end |
| --- | ---: | ---: | ---: | ---: | ---: |
| **r73 + calendar multitask v1** | **13/24** | **13/24** | 581 | 67.2 ms | 8.85 s |
| Unified r128 | 11/24 | 12/24 | 583 | **62.6 ms** | **8.71 s** |

“Correct query” requires the submitted one-way route, requested date, and year.
“Strict completion” additionally requires visible flight result cards.

r128 completed 9/14 ordinary-city attempts, versus 11/14 for the previous pair.
Both policies completed 2/10 exact-airport attempts. The unified policy was
about 6.7% faster per decision and 1.5% faster end to end, but did not meet the
reliability bar for replacing the two-checkpoint runtime.

## Six-route protocol decomposition

The original r73 milestone reported 16/18 on six selected routes with a
deterministic exact-calendar controller. That study isolated the general action
policy; it did not test learned date selection. A contemporaneous rerun on the
same six route pairs separated the general-policy and learned-calendar effects:

The rerun used Nice–Vienna (2026-12-02), Valencia–Warsaw (2026-12-03),
Prague–Athens (2027-01-20), Bordeaux–Milan (2026-12-11),
Brussels–Edinburgh (2027-01-05), and Porto–Copenhagen (2027-01-08).

| Policy and calendar protocol | Strict completion | Correct query | Decisions | Weighted decision latency | Mean end-to-end |
| --- | ---: | ---: | ---: | ---: | ---: |
| **r73 + exact calendar control** | **14/18** | **17/18** | 370 | 34.4 ms | **6.76 s** |
| r128 + exact calendar control | 11/18 | 15/18 | 374 | **28.8 ms** | 6.87 s |
| Unified r128 learned calendar | 9/18 | 11/18 | 378 | 39.6 ms | 7.22 s |

The first two rows use the same exact-calendar control and therefore compare the
general policies. The third row measures the intended one-checkpoint system.
The gap shows that r128 lost some general-policy reliability during joint
training and that its learned calendar path added further end-to-end failures.

## Demonstrations

Two independently verified recordings exercise different calendar paths:

- Krakow to Dublin on 2026-11-23: requested date immediately visible; 16
  decisions; 3.90 seconds agent time; 5.45 seconds including setup/cleanup.
- Bilbao to Stockholm on 2027-03-17: four month advances before exact-date
  selection; 23 decisions; 6.60 seconds agent time; 8.39 seconds including
  setup/cleanup.

Both traces contain only the `clm-browser-unified-r128` model alias for all
learned decisions. Videos preserve original 1x timing and are retained under
`artifacts/recordings/2026-10-19-unified-r128-matched/`; recordings and raw
traces are intentionally ignored by Git.

The documented manifest-runner command was also smoke-tested on the held-out
Berlin to Prague development task. It passed strict verification in one run
with 18 decisions, 100.7 ms mean decision latency, and 6.72 seconds measured
end-to-end time.

## Remaining failures and decision

The broader diagnostics found four recurring limitations:

- unqualified city names can select a semantically wrong autocomplete result,
  such as New Glasgow, Canada for `Glasgow`;
- IATA-qualified requests often select the broader city instead of the requested
  airport, such as Barcelona instead of BCN;
- some expanded autocomplete fields repeat `TYPE_TEXT` instead of selecting a
  visible matching option;
- the terminal policy can declare completion after submitting the correct
  route/date but before flight cards become visible.

r128 remains the cleanest fully shared-head ablation, but it is not the selected
policy. The successor r132 retains the general path and stores calendar behavior
as a conditional adapter inside one checkpoint; it matches r73 + calendar at
17/18 on the later promotion set. Exact-airport autocomplete remains outside
that promotion claim.
