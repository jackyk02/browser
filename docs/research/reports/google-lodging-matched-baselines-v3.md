# Matched Google Lodging model comparison

Date: 2026-11-04

## Protocol

The comparison uses the frozen 12-task
`experiments/google_lodging/generalization_eval_v3.json` manifest: six Google
Hotels tasks and six Google Vacation Rentals tasks, with four plain searches
and eight tasks requiring Pool, Free Wi-Fi, or a 4+ guest rating.

Every policy received the same browser state, executable candidate actions,
45-second task budget, browser setup, exact-location text helper, and strict
verifier. The helper supplied location text only after the policy selected
`TYPE_TEXT` and the location field. All form, autocomplete, calendar, guest,
filter, and completion choices remained learned. Each provider used its native
request representation over the same candidate menu.

`Qwen/Qwen3-8B` was self-hosted on the same RTX 4090 in non-thinking generation
mode and was constrained to return one observed candidate identifier. The
temporary generation service was removed after evaluation, and the original
Qwen pooling service and r196 CLM endpoint were restored and health-checked.

OpenAI Decisions used the current hosted `gpt-6-luna` choice endpoint. The
adapter submitted the same observed candidate actions as typed choices and
executed only a returned candidate. Refusals stopped the run rather than being
silently replaced with a heuristic action.

## Results

| Policy | Strict success | Correct configuration | Total decisions | Mean decision latency | Mean agent loop | Mean end to end |
|---|---:|---:|---:|---:|---:|---:|
| Released base CLM | 9/12 | 9/12 | 223 | 6.6 ms | 19.8 s | 23.5 s |
| Fine-tuned CLM `r196` | **11/12** | **12/12** | 189 | **5.4 ms** | **11.9 s** | **16.8 s** |
| Native Jev, repeated pass | 4/12 | 4/12 | 383 | 264.6 ms | 26.5 s | 29.7 s |
| OpenAI Decisions `gpt-6-luna` | 0/12 | 0/12 | 268 | 343.2 ms | 15.3 s | 18.3 s |
| Self-hosted Qwen3-8B | 0/12 | 0/12 | 241 | 1,171.9 ms | 26.9 s | 29.6 s |

Strict success requires visible result cards in addition to the complete
requested configuration. r196's only strict miss configured every requested
field correctly, but Google did not expose visible Dushanbe Vacation Rentals
cards before verification. Five focused repeats configured that task correctly
5/5 times; visible cards appeared once.

## Verifier correction and full regression

The saved Dushanbe page actually contained `Dushanbe · 1 result` plus a visible
property name. The verifier accepted only plural `results`, so the 11/12 strict
score included a false negative. The generic count expression now accepts both
`1 result` and plural counts, with a dedicated regression test.

The unchanged r196 checkpoint was then rerun live on all twelve tasks. It passed
**12/12 strictly**, with 7.2 ms task-mean decision latency and 17.34 seconds mean
end-to-end time. Because the miss was inspected before the verifier correction,
this is a post-diagnosis regression result rather than a new sealed estimate.
See the [combined regression report](perfect-regression-20261105.md).

## Qwen failure analysis

Qwen3-8B returned syntactically valid, executable actions, but did not maintain
the required workflow state reliably. Its recurring failures were:

- declaring `DONE` after setting only the location or a filter;
- opening a filter before completing location and dates;
- repeatedly reopening `All filters` instead of selecting or closing it;
- selecting `TYPE_TEXT` for a date field rather than opening the calendar; and
- repeating surface-navigation controls on Vacation Rentals.

This is a zero-shot generative-policy result, not evidence that Qwen cannot be
adapted. A site-aware prompt, demonstrations, or fine-tuning could improve it,
but those would be separate experiments.

## OpenAI Decisions failure analysis

The Decisions API authenticated successfully and returned 268 valid scored
decisions, so the 0/12 result was not an endpoint or credential failure. Its
zero-shot policy frequently:

- repeated the broad `Search for places, hotels and more` field after the
  location had already been entered;
- refused the selected `click_target` question after making partial progress;
- tried to type into a check-in field instead of opening the calendar; and
- entered a loop until the 45-action budget on four tasks.

The run used the provider's general-purpose choice interface without
site-specific demonstrations or prompt optimization. It is therefore a valid
zero-shot matched-harness baseline, not a claim that a lodging-specialized
Decisions policy could not perform better.

## Latency interpretation

The accuracy protocol is matched, while the latency column measures deployed
request/response time rather than kernel-only compute. CLM used its warmed
embedding/action cache; Qwen3-8B generated each decision locally on the GPU;
Jev and OpenAI Decisions used hosted endpoints. Decisions averaged 224.9 ms of
reported server processing and about 118.3 ms of client/transport overhead,
for 343.2 ms observed request/response latency. End-to-end means include
failure loops and task timeouts, so they should be read together with success
rate and decision count.

## Excluded attempts

Hosted Qwen3.8-27B and Qwen3-30B-A3B probes were attempted through OpenRouter.
They demonstrated valid browser actions, including one complete Mendoza run,
but the account exhausted its provider credit budget before a complete
12-task pass. Those partial runs are excluded from the table and must not be
reported as model scores.

## Evidence

- Base CLM: `artifacts/google-lodging/base-clm-matched-v3-20261103/`
- Fine-tuned CLM: `artifacts/google-lodging/matched-v3-clm-measured-20261103/`
- Jev repeat: `artifacts/google-lodging/matched-v3-jev-native-warm2-20261103/`
- OpenAI Decisions: `artifacts/google-lodging/openai-decisions-matched-v3-20261104/`
- Qwen3-8B: `artifacts/google-lodging/qwen3-8b-local-matched-v3-20261104/`
