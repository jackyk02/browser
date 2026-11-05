# Matched browser-policy baselines

Date: 2026-11-04

These tables compare the same five policy classes on two frozen manifests.
Within each table, every policy received the same task goals, live browser
surface, executable action space, exact-location text control, fresh browser
context, independent verifier, and action/time budget. Providers retain their
native request representation and normal deployment path, so accuracy is
protocol-matched while latency is a deployed-system measurement rather than
kernel-only model compute.

## Google Flights

The 18-task balanced v2 manifest contains six near-date one-way searches, six
long-horizon one-way searches, and six searches with nonstop and/or maximum-
price filters. Every measured pass followed an exact-task primer pass; browser
pages themselves were never reused.

| Policy | Strict success | Correct configuration | Decisions | Decision latency | Agent loop | End to end |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Released base CLM | 0/18 | 0/18 | 18 | 47.4 ms | 0.07 s | 1.78 s failure time |
| Fine-tuned CLM `r206` | 16/18 | **17/18** | 445 | **29.0 ms** | **6.29 s** | **7.94 s** |
| Native base Jev | **17/18** | **17/18** | 387 | 249.6 ms | 10.11 s | 11.75 s |
| OpenAI Decisions `gpt-6-luna` | 1/18 | 1/18 | 379 | 347.0 ms | 10.39 s | 12.19 s |
| Self-hosted Qwen3-8B | 0/18 | 0/18 | 392 | 1,264.2 ms | 29.48 s | 31.37 s |

Base CLM's 1.78-second number is not successful task latency: it selected
`BLOCKED` immediately on every task. See
[`google-flights-balanced-eval-v2.md`](google-flights-balanced-eval-v2.md) for
slice composition, failure analysis, deployment details, and trace paths.

After inspecting the two r206 misses, generic results-settling and native
price-slider commit defects were repaired. The unchanged checkpoint then
passed the complete suite **18/18 strictly**. That later pass is regression
evidence and is intentionally not substituted into this original matched table;
see the [November 5 report](perfect-regression-20261105.md).

## Google Hotels and Vacation Rentals

The lodging manifest contains six Hotels and six Vacation Rentals tasks: four
plain searches and eight searches requiring Pool, Free Wi-Fi, or a 4+ guest
rating.

| Policy | Strict success | Correct configuration | Decisions | Decision latency | Agent loop | End to end |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Released base CLM | 9/12 | 9/12 | 223 | 6.6 ms | 19.8 s | 23.5 s |
| Fine-tuned CLM `r196` | **11/12** | **12/12** | 189 | **5.4 ms** | **11.9 s** | **16.8 s** |
| Native base Jev | 4/12 | 4/12 | 383 | 264.6 ms | 26.5 s | 29.7 s |
| OpenAI Decisions `gpt-6-luna` | 0/12 | 0/12 | 268 | 343.2 ms | 15.3 s | 18.3 s |
| Self-hosted Qwen3-8B | 0/12 | 0/12 | 241 | 1,171.9 ms | 26.9 s | 29.6 s |

r196's sole strict miss had the complete requested configuration, but Google
did not expose visible property cards at verification. See
[`google-lodging-matched-baselines-v3.md`](google-lodging-matched-baselines-v3.md)
for failure analysis, deployment details, and trace paths.

Audit later showed the saved page contained the singular count `1 result`,
which the plural-only verifier rejected. After a generic verifier correction,
the unchanged r196 checkpoint passed a live **12/12 strict** regression. See the
[November 5 report](perfect-regression-20261105.md).

## Interpretation boundary

- **Strict success** additionally requires visible result cards.
- **Correct configuration** requires the requested route/location, dates, and
  filters, even if result cards do not settle before verification.
- **Decision latency** is weighted by the number of actual model decisions.
- **Agent loop** includes sequential model decisions and browser mutations.
- **End to end** additionally includes browser setup and final verification.
- CLM uses a warmed GPU-local encoder/action cache. Qwen performs GPU-local
  autoregressive generation. Jev and OpenAI Decisions are hosted services.

The comparison therefore answers which deployed policy system works best in
the shared harness. It does not claim that cached CLM request latency equals
uncached neural-network compute or that all providers use the same underlying
architecture.
