# Fine-Tuning a Contrastive Language Model to Use Google Flights

*Draft for the Contrastive CFT blog/paper collaboration*

Browser agents usually ask a generative language model to read a page, reason
about the task, and emit the next action. That is flexible, but it is also an
expensive way to answer a repeated multiple-choice question:

> Given this browser state and these executable actions, which action should we
> take next?

[Contrastive Language Models](https://contrastive-lm.notion.site/) offer a
different interface. CLM separately embeds the state and candidate actions,
then selects the action with the highest learned compatibility score. Stable
action embeddings can be cached and reused instead of regenerated on every
step. The released CLM-8B model demonstrated this idea across several decision
tasks; we wanted to know whether lightweight fine-tuning could turn it into a
reliable policy for a difficult live website.

Google Flights was a useful stress test. A successful search is not one
classification. It is a sequence of dependent decisions over ticket type,
origin and destination fields, ambiguous autocomplete menus, a dynamic
calendar, Search, result filters, loading states, and termination. One wrong
action can move the browser into a state that never appeared in the successful
training data.

The short answer is encouraging: released CLM failed the initial Flights
evaluation, while the selected fine-tuned checkpoint now passes 18/18 in the
complete post-diagnosis regression. The more interesting answer is what it took
to get there—and why high offline accuracy was never sufficient evidence on
its own.

## The policy boundary

We kept the browser loop deliberately small:

1. Observe the live page through its DOM and accessibility representation.
2. Enumerate only actions the browser can execute from that state.
3. Ask the decision policy to choose one operation and one indexed target.
4. Execute it once.
5. Observe the resulting page and repeat.
6. Verify the final outcome independently.

The action menu contains choices such as `CLICK:17`, `TYPE_TEXT:8`, `WAIT`,
`DONE`, and `BLOCKED`. CLM does not generate CSS selectors, JavaScript, or an
open-ended plan. Each next request contains the newly observed page, whether
the mutation caused a full navigation, opened a menu in place, or merely
changed a field.

At every step we record the browser state, the complete candidate-action menu,
the selected discrete action, the operation type, and the target browser
element. This makes each successful trajectory directly convertible into a
supervised choice example.

One control is worth stating precisely. After the policy chooses `TYPE_TEXT`
and the correct field, an exact-text helper supplies the city or location from
the task. The policy must still choose the field and then select the correct
autocomplete option. This isolates action selection from free-form text
generation and is held constant across the compared policies. Calendar
navigation and exact-date selection are learned; no deterministic calendar is
used in the current results.

## Building success-verified training data

We collected teacher trajectories from Jev and, in selected experiments,
Qwen-27B. A trajectory was eligible for training only if an independent
verifier confirmed the final route, dates, requested filters, and visible
results. Failed runs were retained for diagnosis but were not silently turned
into demonstrations.

The exporters also reject evaluation and final-evaluation task IDs. This does
not make every later result a pristine holdout—we label reused development and
post-diagnosis regressions explicitly—but it prevents direct task leakage from
the ordinary trajectory pipeline.

The Qwen3-8B encoder remained frozen. Fine-tuning changed the CLM projection
weights and, later, small conditional adapters for recognizable action spaces
such as calendars, autocomplete menus, and result filters. These adapters live
inside one served checkpoint. They are not a chain of LLMs: the runtime
recognizes the current action-space format, and CLM still scores and selects
the discrete action.

## Zero-shot CLM failed differently from a generative agent

On the 18-task matched Flights manifest, released CLM selected `BLOCKED` on the
first decision of every task. Its 1.78-second mean was therefore failure time,
not task speed. The same released checkpoint was much stronger on the
structurally similar lodging surface, completing 9/12 Hotels and Vacation
Rentals tasks without lodging-specific fine-tuning.

This contrast mattered. It suggested that CLM was not generically incapable of
browser use; its pretrained state-action geometry simply did not align with
the particular Flights action distribution.

## From trajectories to a complete Flights policy

The first useful checkpoints learned ordinary form progress: choose one way,
fill the missing field, select the right city, and search. Their main failures
were exactly the ones a per-step classifier tends to hide:

- choosing a nearby but incorrect city from autocomplete;
- confusing Departure and Return;
- repeatedly moving the calendar after the date was already visible;
- reopening a completed field;
- declaring `DONE` while Google was still loading results; and
- failing to recover after one incorrect action changed the page state.

Calendar states were also unusually expensive. A raw date picker can contain
dozens of dates plus route-dependent prices. We removed prices from the
model-visible date labels and represented dates in a stable form. This did not
hardcode the date decision: it made the candidate descriptions reusable across
routes. We precomputed common action, airport-code, and date embeddings, so a
warm calendar decision often needed no new action encoding.

The selected `clm-flights-unified-r206` checkpoint eventually combined the
strong ordinary Flights policy with learned modes for ticket type,
autocomplete, calendars, and result constraints. It serves behind one endpoint
and supports one-way, round-trip, nonstop, maximum price, airline, carry-on,
and latest-departure tasks implemented by the evaluation layer.

## Live-browser results

### Current results and evaluated baselines

#### Google Flights

| Policy | Success rate | Decision latency | End to end |
| --- | ---: | ---: | ---: |
| Released CLM | 0% (0/18) | 47.4 ms | 1.78 s failure time |
| **Fine-tuned CLM r206** | **100% (18/18)** | **29.9 ms** | **8.47 s** |
| Native Jev | 94.4% (17/18) | 249.6 ms | 11.75 s |
| OpenAI Decisions | 5.6% (1/18) | 347.0 ms | 12.19 s |
| Self-hosted Qwen3-8B | 0% (0/18) | 1,264.2 ms | 31.37 s |

#### Hotels and Vacation Rentals

| Policy | Success rate | Decision latency | End to end |
| --- | ---: | ---: | ---: |
| Released CLM | 75.0% (9/12) | 6.6 ms | 23.5 s |
| **Fine-tuned CLM r196** | **100% (12/12)** | **7.6 ms** | **17.34 s** |
| Native Jev | 33.3% (4/12) | 264.6 ms | 29.7 s |
| OpenAI Decisions | 0% (0/12) | 343.2 ms | 18.3 s |
| Self-hosted Qwen3-8B | 0% (0/12) | 1,171.9 ms | 29.6 s |

The fine-tuned rows are the current post-diagnosis regressions. The other four
policies come from the immediately preceding matched-provider pass and were not
rerun after the generic fixes. That earlier pass used the same task manifests,
goals, live browser surface, executable actions, exact-text control, browser
context, and verifier family. Its full raw results remain in the
[matched baseline report](reports/matched-browser-baselines.md). CLM and Chrome
were co-located on an RTX 4090 with a warm embedding cache; Jev and OpenAI used
hosted endpoints. These are deployed-system measurements, not pure neural
compute. Decision latency is weighted across every model decision in a suite;
the detailed regression report also preserves the per-task means.

The Flights manifest contains six near-date one-way searches, six long-horizon
searches requiring repeated calendar navigation, and six searches with
nonstop and/or maximum-price filters. The lodging set balances Hotels and
Vacation Rentals, plain searches, guest counts, Pool, Free Wi-Fi, and 4+ guest
rating.

### The 3–4 second fast path

The 8.47-second Flights average combines workloads with very different numbers
of required browser mutations:

| Flights slice | Success rate | Learned agent loop | Verified end to end |
| --- | ---: | ---: | ---: |
| Near-date one way | **100% (6/6)** | **3.80 s mean** (3.53–3.99) | 5.62 s mean (5.32–6.04) |
| Long-horizon one way | **100% (6/6)** | 8.38 s mean (7.36–11.36) | 10.32 s mean (9.22–12.98) |
| Nonstop/price filters | **100% (6/6)** | 7.55 s mean (5.95–8.69) | 9.47 s mean (7.61–10.74) |

The learned agent loop is the model-and-browser portion visible in a recording.
The verified end-to-end boundary additionally includes browser setup, result
settling, and independent verification. All six near-date learned flows finish
in 3.53–3.99 seconds; the 8.47-second overall number is pulled upward by repeated
calendar navigation and additional filter dialogs.

![Distribution of r206 task times](media/r206-flight-time-distribution.svg)

Three apparent fine-tuned CLM failures in that historical pass later turned out
to be generic systems issues: a results-evidence gate ended too early, a React
price slider reverted before its native value committed, and the lodging
verifier accepted `results` but not the grammatically singular `1 result`.
After fixing those defects, the unchanged checkpoints passed 18/18 Flights and
12/12 lodging tasks. Because we inspected the failures before making the fixes,
these are post-diagnosis regressions—not fresh sealed estimates—and we report
both sets of numbers.

## Why caching helps without making the whole task instantaneous

CLM can cache state and action embeddings independently. In our deployment we
precomputed 17,576 three-letter airport codes, 1,826 calendar dates, requested-
date query vectors, and common browser actions. Stable date labels omit prices,
so the same candidate can be reused across routes.

That makes repeated decisions extremely cheap, but a browser task is still
sequential. Every click can create a new page state that must be observed and
sometimes encoded. Google also controls autocomplete latency, calendar
animation, React rerenders, and result loading. In the 18-task post-diagnosis
Flights regression, decision-weighted latency was 29.9 ms (32.9 ms when each
task is weighted equally), while mean end-to-end time was 8.47 seconds. The
remaining wall time was mostly browser work, not CLM scoring.

## Hard negatives: a useful local improvement that did not generalize

For each successful state and ground-truth action, Qwen-27B received the exact
menu of executable alternatives and generated three plausible but incorrect
actions. Examples included the wrong nearby airport, an adjacent date, the
opposite calendar direction, or reopening a completed field.

The resulting dataset covered 1,244 real states and 3,732 synthetic negatives.
Focused replay accuracy improved from 95.45% to 96.73%, correcting 20 errors
with zero focused regressions. Task-disjoint accuracy, however, stayed at
93.20%, and the new head did not improve broader live completion.

This is an important negative result. The hard negatives successfully changed
the intended local decision boundary. They did not supply the variety of new
state transitions needed to improve a long browser trajectory.

## InfoNCE versus cross-entropy

The main Flights ablation favored InfoNCE: 85.6% versus 81.4% held-out accuracy
in the matched experiment. Cross-entropy was still useful for some small,
targeted adapter updates where all confusing candidates competed within the
same row. The practical lesson was not that one loss always wins. The loss has
to match the comparison structure: batch-level contrast for broad representation
learning, or explicit within-state competition for a small surgical repair.

## The offline-to-online gap

A controlled customer-support browser experiment made the compounding problem
especially clear. Fine-tuning raised held-out row-exact accuracy from 20.0% to
65.7% and operation accuracy to 98.6%, yet the selected support checkpoint
completed only 2/10 live held-out tasks. Later datasets improved route choice
or dropdown accuracy while breaking workflow order.

Per-step accuracy is not the same as policy reliability. Errors are correlated,
the state distribution shifts after a mistake, and a 95%-accurate decision
maker can still be brittle over a long sequence. This is why every checkpoint
in this project is evaluated in the browser rather than promoted from replay
accuracy alone.

## What we would do next

The next useful work is less about adding copies of familiar trajectories and
more about expanding the state distribution:

1. Create a new sealed cross-surface evaluation before further tuning.
2. Collect genuinely new successful recovery, autocomplete, and filter states.
3. Co-train Flights and lodging while measuring retention on both, rather than
   assuming similar Google UI implies transfer.
4. Stabilize Booking.com and Expedia execution before interpreting cross-site
   model quality.
5. Compare the current independent state/action embeddings with a
   candidate-conditioned scorer that jointly represents the state and each
   complete action.
6. Keep execution reliability, verifier correctness, and policy accuracy as
   separate reported quantities.

## Takeaway

Fine-tuning did not merely teach CLM to replay one route. It turned a released
checkpoint that immediately blocked on Flights into a fast action policy that
handled one-way and round-trip forms, dynamic calendars, ambiguous
autocomplete, and several result filters. The same approach transferred to
Hotels and Vacation Rentals, where fine-tuned CLM outperformed the compared
hosted decision policies in our matched deployment.

The remaining limitation is equally clear: browser reliability is a property
of the full system and trajectory distribution, not a single offline accuracy
number. Contrastive action selection can make the decision layer very fast.
Making it broadly reliable still requires diverse successful states, honest
end-to-end evaluation, and careful separation of model errors from browser and
verifier failures.

## Reproducibility and evidence

- [Repository](https://github.com/jatin6/clm-browser-agent-research)
- [Matched baseline report](reports/matched-browser-baselines.md)
- [Post-diagnosis 18/18 and 12/12 regression](reports/perfect-regression-20261105.md)
- [Checkpoint registry](CHECKPOINTS.md)
- [Reproduction guide](REPRODUCE.md)
- [Hard-negative ablation](reports/hard-negative-ablation.md)
- [Customer-support transfer study](reports/customer-support-transfer.md)
- [Official CLM repository](https://github.com/Contrastive-LM/CLM)
- [CLM-v0.1-8B model card](https://huggingface.co/Contrastive-LM/CLM-v0.1-8B)
