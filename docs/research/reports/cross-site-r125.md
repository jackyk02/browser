# Cross-site recovery and candidate-status experiment

Date: 2026-10-18

## Result

The focused recovery iteration fixed the remaining Expedia development failure
without reducing the fixed Google/Booking/Expedia decision score. The selected
general checkpoint is `clm-browser-multisite-candidate-status-r125`, paired
with the unchanged learned calendar checkpoint `clm-calendar-multisite-r115`.

The useful change was not simply adding more trajectory rows. A first clean
fine-tune (`r124`) preserved the broad score but still selected the wrong
action on all four curated recovery states. The successful experiment added a
small provider-neutral status vocabulary to each candidate action, then
fine-tuned on the same complete replay dataset. Examples include `already
selected`, `origin field; different value present`, and `destination field;
requested value missing`. Route names and airport codes are not inserted into
candidate text.

## Data collection

The new collector starts Expedia on a real one-way form containing a wrong,
nonempty origin. Setup actions are recorded as controls and excluded from the
teacher trajectory. Only independently verified training routes are eligible.

- 10 collector results were inspected and 9 submitted a verified route/date
  query.
- Four unique tasks contained an actually executed direct `TYPE_TEXT` action
  on the wrong nonempty origin.
- The curated fine-tuning slice keeps exactly those four decisions. It excludes
  teacher `Clear`, `Open`, calendar, destination, and Search actions.
- No development or evaluation task appears in the slice.

The dataset is
`artifacts/multisite-flights/datasets/jev-expedia-direct-recovery-r2/`.
Its four-row source SHA-256 is
`70ed90067d3d0259ae1abd11d87754caaf8a247e98c3a77b8ce1b13de338c6da`.

## Why trajectory weighting alone was insufficient

`r124` used the official frozen-encoder InfoNCE recipe, initialized from
`r120`, with the four direct decisions replayed four times among the full
1,843-row training set.

| Checkpoint | Fixed deployed decisions | Four direct recoveries |
|---|---:|---:|
| `r120` | 110/119 | 0/4 |
| selected `r124` | 110/119 | 0/4 |
| final `r124` epoch | 109/119 | 1/4 |

`r124` did move the logits: on one representative state, probability on the
incorrect already-selected one-way control fell from roughly 75% to 52%.
However, direct origin replacement remained too weak to win. The final epoch
gained only one recovery and lost an Expedia development decision, so `r124`
was rejected.

## Candidate-status representation

CLM embeds browser state and candidate action text independently. Previously,
the action side said only things such as `click tab One-way` or `type text into
textbox Leaving from`. Whether one-way was already selected, whether the field
was empty, and whether its value matched the requested route appeared only on
the state side.

The new representation attaches compact status tags to the corresponding
candidate. It does not add, remove, reorder, or execute browser actions. It
only describes facts already present in the observed DOM and goal. The tags
are deliberately generic so their action embeddings can be reused across
routes and providers.

`r125` was initialized from `r120` and trained with the official frozen
Qwen3-8B encoder, InfoNCE objective, learning rate `5e-5`, hard targets, and
complete Google/Booking/Expedia replay. The selected epoch was 5.

| Fixed representation-v3 set | `r120` before adaptation | `r125` |
|---|---:|---:|
| Google Flights | 96/103 | 96/103 |
| Booking.com | 2/4 | 4/4 |
| Expedia | 4/12 | 10/12 |
| **Combined** | **102/119** | **110/119** |
| Direct wrong-origin recoveries | 0/4 | **4/4** |

The selected `r125` score under representation v3 matches the accepted `r120`
breakdown under representation v2. This isolates adaptation to the new action
descriptions while preserving the previous decision gate.

Frozen checkpoint hashes:

- `r125`: `4139f0da08825006719bcfac134a7f45ece9a86bbe309a60f6f95349bd1f080d`
- `r115`: `7fc27d5f4f39c50636874282a26cc0d5636a22ee3a0782de642e4345e942dac5`

## Live development gate

All successful claims below are independently verified query submissions.
Booking and Expedia did not expose visible flight cards in this environment,
so strict visible-results completion remains unavailable.

| Protocol | Result | End-to-end times |
|---|---:|---:|
| Booking route-prefilled; date and Search learned | 2/2 | 2.64 s, 2.85 s |
| Expedia full form; route, date, and Search learned | 2/2 | 7.81 s, 6.85 s |

The previously failing Expedia Atlanta-to-Dallas route now submitted the
correct origin, destination, one-way setting, and December 15, 2026 date.
Phoenix-to-Seattle also remained successful.

The stronger fully unprefilled Booking diagnostic remains unsolved. `r125`
opened the outer destination button but repeated it after Booking exposed the
inner arrival combobox. A training-only Jev pilot reached the destination and
date states but submitted Booking's `Anywhere/Explore` path, so it failed
independent verification and was excluded from training.

## Sealed evaluation

After the development gate passed, the four sealed routes were opened once.
They were not used for training, checkpoint selection, or retries.

| Site | Route | Result |
|---|---|---|
| Booking | Denver to Boston, Dec 22 2026 | verified query submitted |
| Booking | Los Angeles to Portland, Feb 3 2027 | verified query submitted |
| Expedia | Denver to Boston, Dec 22 2026 | failed: submitted provider default Nov 1 date |
| Expedia | Los Angeles to Portland, Feb 3 2027 | externally blocked before decision by anti-bot page |

The planned score is **2/4 verified query submissions**. Among the three tasks
that reached the model, the score is **2/3**. The anti-bot trial had zero model
decisions and is reported separately rather than silently removed from the
planned denominator.

The Expedia behavioral failure selected Search before opening the date picker,
then submitted the provider's November 1 default. It is diagnostic evidence
only; the sealed state must not become training data.

## Controls and limits

- `r125` controls operation and target selection outside dense calendars.
- `r115` is a learned CLM calendar head; no deterministic date controller was
  used.
- After the policy chooses `TYPE_TEXT` and a route field, the established exact
  task-text helper supplies the requested city. This remains an experiment
  control and is not attributed to CLM.
- Query success is determined by the provider result URL and route/date checks,
  not by the model choosing `DONE`.
- The Booking matched protocol pre-fills origin and destination through public
  URL parameters. Its date and Search decisions remain learned. Fully
  unprefilled Booking is reported as a separate, harder diagnostic.
- Offline server latency after a preceding model sweep benefits from the shared
  state/action cache and is not a fresh-request latency benchmark. Live
  end-to-end times above include model calls, browser actions, and provider UI
  waits.

## Evidence

- curated rows: `artifacts/multisite-flights/datasets/jev-expedia-direct-recovery-r2/`
- full r125 dataset: `artifacts/multisite-flights/datasets/cotrain-r8-candidate-status/`
- r124 training: `artifacts/training/2026-10-18-r124/`
- r125 training: `artifacts/training/2026-10-18-r125/`
- direct-recovery comparison:
  `artifacts/multisite-flights/evaluations/2026-10-18-r120-r125-direct-recovery-status-v3.json`
- fixed 119-row comparison:
  `artifacts/multisite-flights/evaluations/2026-10-18-r120-r125-fixed119-status-v3.json`
- Expedia development runs:
  `artifacts/multisite-flights/evaluations/2026-10-18-r125-r115-expedia-dev-atl/`
  and `2026-10-18-r125-r115-expedia-dev-phx/`
- Booking matched development:
  `artifacts/multisite-flights/evaluations/2026-10-18-r125-r115-booking-prefilled-dev/`
- sealed Booking:
  `artifacts/multisite-flights/evaluations/2026-10-18-sealed-r125-r115-booking/`
- sealed Expedia:
  `artifacts/multisite-flights/evaluations/2026-10-18-sealed-r125-r115-expedia/`

## Decision

Keep `r125 + r115` as the strongest cross-site development pair, but do not
claim general end-to-end reliability. The experiment establishes real
Google-to-Booking/Expedia transfer and fixes the known Expedia wrong-origin
failure. It also exposes two remaining limits: fully unprefilled Booking needs
a verified teacher for the inner field, and Expedia still occasionally submits
before replacing a provider-default date.

Do not tune on the sealed failures. The next dataset should use new training
routes or a local provider-faithful fixture to teach incomplete-form ordering,
then validate on a newly declared task-disjoint split.
