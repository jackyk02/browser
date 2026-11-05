# Filter generalization and r204/r205 extensions

Date: 2026-11-02

## Question

Can the existing Flights and Lodging policies generalize to new filter values
and filter families without indiscriminately adding more fine-tuning data?

The protocol was: freeze fresh development prompts, distinguish model errors
from controls absent in the current Google UI, train only where a learned
failure was observed, and verify the final browser state rather than trusting
the model's `DONE` action.

## Google Hotels and Vacation Rentals

Ten fresh locations and five initially requested amenity families were fixed
before live execution. The first manifest scored 5/10. Trace inspection showed
that all five failures were ontology or availability mismatches, not incorrect
CLM choices:

- Hotels uses `Free breakfast`, not the requested `Breakfast` label;
- `Kitchen` was not exposed on the Hotels surface;
- Vacation Rentals did not expose `Spa`, `Parking`, or `Breakfast` in its
  current filter UI.

Five predeclared, current-UI replacements were then tested: Free breakfast,
Indoor pool, Hot tub, Patio or deck, and Outdoor grill. They passed 5/5. Taken
together with the five available original targets, the supported set passed
10/10 on its first pass across ten fresh locations and nine exact amenity
values.

A full repeat produced 9/10. The sole failure occurred before filter selection:
the calendar remained in a WAIT-only state after the correct dates were
clicked. The unchanged Charleston/Hot tub task passed on exact retry. Therefore
the raw repeated result is 19/20, plus a successful exact retry; every run that
reached amenity selection chose the correct amenity.

Conclusion: there was no evidence-based reason to retrain the lodging filter
head. Adding copies of already-correct states would increase overfitting risk
without addressing the one observed calendar-settling failure.

## Google Flights

Read-only probes established three feasible new control families:

- Airlines: exact per-airline selection;
- Bags: a carry-on counter;
- Times: earliest/latest departure and arrival sliders.

The first airline attempt exposed a representation bug. Google checks every
airline checkbox by default while `Select all airlines` is active, so a checked
KLM box did not mean KLM-only. The adapter was corrected to expose a logical
`KLM only` action and to confirm the live DOM state before allowing the policy
to close the dialog. This is execution plumbing; CLM still chooses which
airline target to apply.

`clm-flights-constraints-r204` adds a small conditional adapter for the new
`flight_constraint_v2` question mode. Its airline curriculum holds test airline
names out from training and retains the earlier nonstop/price rows. The sealed
live evaluation split was not opened.

### Development results

| Slice | Result | Mean end-to-end | Mean decision latency |
|---|---:|---:|---:|
| Original nonstop/price dev set | 6/6 | 7.07 s | 19.4 ms |
| Airline initial single-task runs | 2/2 | 7.39 s | 29.6 ms |
| Airline repeat pass | 2/2 | 6.68 s | 9.9 ms |
| Airline + nonstop + price | 2/2 | 9.33 s | 69.1 ms |
| One carry-on bag, zero-shot | 2/2 | 6.53 s | 50.8 ms |

The airline result is 4/4 across two routes and two fresh passes. Compound
constraints composed without combo-specific training. The bag tasks passed
without bag-specific training, so no bag update was fitted.

### Latest-departure extension

r204 was first evaluated zero-shot on two frozen latest-departure tasks. It
opened the correct Times dialog but repeatedly selected adjacent boundaries
(11 instead of 12 and 17 instead of 18), producing 0/2 strict successes. This
was a learned ranking error rather than an unavailable control or execution
failure.

The r205 curriculum adds adjacent-hour hard negatives while retaining the
stop, price, and airline rows. It contains 3,708 training rows and 1,168
offline-test rows. The live probe hours 12 and 18 appear in neither split. The
full target head improved from 28.8% initialization accuracy to 100% on the
offline test. A rank-16 conditional adapter was selected from validation only;
it also reached 100% on the 1,168-row offline test.

On the exact unchanged live tasks, r205 passed 2/2 and then 2/2 again on a warm
repeat. The first pass averaged 7.62 seconds end to end and 94.1 ms per decision;
the warm repeat averaged 7.18 seconds and 21.7 ms per decision.

r205 also retained 2/2 airline, 2/2 carry-on, and 2/2 compound
airline+nonstop+price tasks. The original six-task nonstop/price regression was
5/6 raw: the sole miss selected the correct $600 boundary and returned only
qualifying results, but Google's filter-button label had not committed when the
strict verifier ran. The unchanged task passed on exact retry. This is reported
as 5/6 raw plus a successful retry, not rewritten as 6/6.

Decision latency includes the GPU-local CLM request/response boundary. The very
low medians in warm runs reflect repeated compact states and server caching;
end-to-end time still includes sequential browser mutations and Google UI
settling.

## What changed

- No change to `jev_ultrafast/`.
- New experiment-layer filter observation/execution in
  `experiments/google_flight_constraints/browser.py`.
- Compact goal/status/candidate relations in `state.py`.
- Exact-airline, carry-on, and departure-time verification in `runner.py`.
- Leakage-checked airline curriculum in `build_extended_dataset.py`.
- Leakage-checked time-boundary curriculum in `build_time_dataset.py`.
- Fresh manifests are stored beside each experiment package; full traces and
  summaries are under `artifacts/`.

## Next bounded experiment

Add one fresh route/date pair for each already-supported filter family and one
mixed prompt containing time plus a second constraint. If those pass, freeze
the r205 protocol and open the constraint evaluation only once. Earliest
departure and arrival-time sliders remain out of scope for the present claim.
