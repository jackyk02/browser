# Google Flights balanced reporting evaluation v2

Date: 2026-11-03
Selected CLM checkpoint: `clm-flights-unified-r206`
Additional policies: released `clm-raw`, native `jev-latest`, self-hosted
`Qwen/Qwen3-8B`, and OpenAI Decisions `gpt-6-luna`

## Why a v2 suite was needed

The historical sealed 18-task suite remains immutable evidence, but all twelve
of its ordinary routes use dates several calendar pages in the future. It is a
useful long-horizon stress test and a poor representation of the common fast
path where the requested date is already visible.

The balanced v2 reporting suite therefore contains three complete,
predeclared slices rather than selecting individual favorable runs:

- six near-date plain one-way searches;
- six long-horizon plain one-way searches;
- six one-way searches with nonstop, maximum-price, or combined filters.

The exact task composition is frozen in
[`balanced_eval_v2.json`](../../../experiments/browser_eval/balanced_eval_v2.json).
This suite does not erase or retroactively change the original sealed result.

## Matched result

| Policy | Strict completion | Correct configuration | Decisions | Decision latency | Learned loop | Verified E2E |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Released base CLM | 0/18 | 0/18 | 18 | 47.4 ms | 0.07 s | 1.78 s failure time |
| Fine-tuned CLM `r206` | 16/18 | **17/18** | 445 | **29.0 ms** | **6.29 s** | **7.94 s** |
| Native base Jev | **17/18** | **17/18** | 387 | 249.6 ms | 10.11 s | 11.75 s |
| OpenAI Decisions `gpt-6-luna` | 1/18 | 1/18 | 379 | 347.0 ms | 10.39 s | 12.19 s |
| Self-hosted Qwen3-8B | 0/18 | 0/18 | 392 | 1,264.2 ms | 29.48 s | 31.37 s |

## Post-diagnosis regression

With the checkpoint unchanged, two generic runtime defects were repaired: the
terminal gate now waits for visible flight-card evidence after Search, and the
native maximum-price range control is committed before its dialog can close.
The complete balanced suite then passed **18/18 strictly**: 6/6 near-date, 6/6
long-horizon, and 6/6 filtered tasks. Task-mean decision latency was 32.9 ms and
mean end-to-end time was 8.47 seconds.

This November 5 pass is regression evidence, not a replacement for the matched
baseline table above: the two earlier failures were known before the runtime
fixes were developed. Full protocol and evidence are in the
[18/18 regression report](perfect-regression-20261105.md).

All providers used the same task goals, fresh incognito browser context,
browser executor, exact-city-text control, verifier, action/time budgets, and
timing boundary. Each provider received the live harness actions through its
native request representation. In particular, Jev and OpenAI Decisions used
the harness's operation/target questions, Qwen selected one complete observed
candidate identifier, and r206 retained its trained compact request modes.
Browser and provider calls originated from the GPU host.

The measured pass followed one exact-task primer pass. The primer warms model
embeddings and repeated request states; it does not reuse browser pages, since
every measured task still starts in a fresh context.

Released CLM's short task time is failure time, not speed on a completed task:
it selected `BLOCKED` on its first decision in all 18 measured trials. Qwen and
Decisions produced executable actions rather than failing at transport or
parsing. Qwen frequently lost workflow state, selected an incorrect visible
calendar date, or looped on location controls. Decisions completed one
near-date route but generally stalled or refused on calendar target selection;
on several filtered tasks it selected `TYPE_TEXT` for Departure, which the
city-only text control correctly rejected instead of inventing a date.

The accuracy protocol is matched, while latency is a deployed-system metric.
r206 and Qwen ran on the same RTX 4090 host as Chrome; r206 used its warmed
embedding/action cache, while Qwen generated every action. Jev and Decisions
used hosted endpoints. Decisions averaged 214.0 ms of reported server work
inside its 347.0 ms observed request/response latency. The r206/Jev pass was
recorded on November 3 and the three added baselines on November 4, so this is
not a same-minute counterbalanced latency study.

## Slice interpretation

On the six near-date tasks, warm r206 passed 6/6. Its learned loop averaged
**3.91 seconds** and ranged from **3.32 to 4.68 seconds**; verified E2E averaged
**5.54 seconds**. Jev also passed 6/6, averaging 6.32 seconds for the learned
loop and 7.91 seconds verified E2E.

On the six filter tasks, r206 and native Jev each passed 5/6, but failed
different tasks. Jev failed Marseille to Athens with nonstop and a maximum
$700 price: it applied nonstop, then oscillated between adjacent price options
and blocked. r206 completed that task; its own miss was Dublin to Oslo with the
combined filter configuration.

The longer aggregate is expected: the long-horizon slice requires several
sequential `Next` calendar transitions, and the filter slice adds result-page
dialogs. Caching makes each repeated decision cheap but cannot remove browser
mutations that must happen in order.

## Evidence

- CLM near-date measured: `artifacts/eval/near-date-latency-v1-clm-measured/`
- Jev near-date measured: `artifacts/eval/near-date-latency-v1-jev-measured/`
- CLM long-horizon measured: `artifacts/eval/r206-blog18-exact-warm2-ordinary-final-20261103/`
- Jev long-horizon measured: `artifacts/eval/jev-blog18-matched-ordinary-final-20261103/`
- CLM filters measured: `artifacts/eval/r206-blog18-exact-warm2-constraints-20261103/`
- Native Jev filters measured: `artifacts/eval/jev-native-balanced-filters6-20261103/`
- Released CLM measured:
  - `artifacts/eval/base-clm-balanced-near-measured-20261104/`
  - `artifacts/eval/base-clm-balanced-long-measured-20261104/`
  - `artifacts/eval/base-clm-balanced-filters-measured-20261104/`
- OpenAI Decisions measured:
  - `artifacts/eval/openai-decisions-balanced-near-measured-20261104/`
  - `artifacts/eval/openai-decisions-balanced-long-measured-20261104/`
  - `artifacts/eval/openai-decisions-balanced-filters-measured-20261104/`
- Qwen3-8B measured:
  - `artifacts/eval/qwen3-8b-balanced-near-measured-20261104/`
  - `artifacts/eval/qwen3-8b-balanced-long-measured-20261104/`
  - `artifacts/eval/qwen3-8b-balanced-filters-measured-20261104/`

## Advanced constraint error analysis

A separate eight-task advanced slice covers exact airlines, a carry-on bag,
departure-time boundaries, and combinations. Warm r206 passed **8/8**; native
base Jev passed **6/8**. The two paired CLM-only successes were:

- Berlin to Vienna, depart before 23:00: Jev submitted the route without
  applying the requested time filter.
- Madrid to Lisbon, nonstop and depart before noon: Jev repeatedly selected
  the already-chosen nonstop option until it exhausted the model-call budget.

Evidence:

- r206: `artifacts/eval/r206-vs-jev-advanced8-clm-20261103/`
- native Jev: `artifacts/eval/jev-native-advanced8-20261103/`
