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
evaluation, while the selected fine-tuned model reached **100% success in the
latest full test suite**. The more interesting answer is what it took to get
there—and why strong per-step accuracy was not enough on its own.

## How the browser loop works

We kept the browser loop deliberately small:

1. Read the current page.
2. List the actions the browser can execute from that page.
3. Ask the model to choose one action and one target.
4. Execute it once.
5. Observe the resulting page and repeat.
6. Verify the final outcome independently.

The action menu contains choices such as `CLICK:17`, `TYPE_TEXT:8`, `WAIT`,
`DONE`, and `BLOCKED`. CLM does not write browser code or invent a selector. It
chooses from actions the browser harness has already found and can execute.
After each action, the next request contains the updated page—even if the URL
did not change.

At every step we record the browser state, all available actions, the selected
action, the operation type, and the target browser element. This turns each
successful browser run into a sequence of training examples.

For text entry, we used the same helper across every model: after the model
chose the correct field, the helper supplied the city or location from the
task. The model still had to choose the field and the matching autocomplete
option.

## Learning from successful browser runs

We collected browser runs from Jev and, in some experiments, Qwen-27B. We used
a run for training only when a separate checker confirmed the final route,
dates, requested filters, and visible results. Failed runs were kept for
debugging but were not treated as correct examples.

We also kept evaluation task IDs out of the normal training export. Some later
results reuse tasks we had already inspected; we label those reruns clearly
rather than presenting them as untouched tests.

We kept Qwen3-8B—the part that turns text into vectors—fixed. We trained the
smaller CLM layers that choose the next action. We later added small learned
updates for very different action lists, such as calendars, autocomplete
menus, and result filters. These updates are stored inside one served model;
they are not a chain of separate language models.

## What released CLM did

On the 18-task Flights evaluation, released CLM selected `BLOCKED` on the first
decision of every task. Its 1.78-second average was therefore failure time, not
fast completion. The same released model did better on Google Hotels and
Vacation Rentals, completing 9 of 12 tasks without lodging-specific
fine-tuning.

This suggested that CLM was not generally incapable of browser use. Its
existing training simply did not line up well with the choices exposed by
Google Flights.

## What fine-tuning had to teach

The first useful models learned the basic form: choose one way, fill the
missing field, select the right city, and search. Their remaining mistakes
were easy to miss in an offline accuracy score:

- choosing a nearby but incorrect city from autocomplete;
- confusing Departure and Return;
- repeatedly moving the calendar after the date was already visible;
- reopening a completed field;
- declaring `DONE` while Google was still loading results; and
- failing to recover after one incorrect action changed the page state.

The calendar was also unusually expensive. A date picker can contain dozens of
dates, each with a route-specific price. We removed prices from the text shown
to the model and represented dates in a stable format. This made the same date
actions reusable across routes. We then precomputed common action,
airport-code, and date vectors.

The selected Flights model, `clm-flights-unified-r206`, combines the general
browser policy with learned behavior for ticket type, autocomplete, calendars,
and result filters. It is served through one endpoint and supports the one-way,
round-trip, nonstop, maximum-price, airline, carry-on, and latest-departure
tasks in our evaluation.

## Live-browser results

### Google Flights

| Model | Success rate | Decision latency | End to end |
| --- | ---: | ---: | ---: |
| Released CLM | 0% (0/18) | 47.4 ms | 1.78 s failure time |
| **Fine-tuned CLM r206** | **100% (18/18)** | **29.9 ms** | **8.47 s** |
| Native Jev | 94.4% (17/18) | 249.6 ms | 11.75 s |
| OpenAI Decisions | 5.6% (1/18) | 347.0 ms | 12.19 s |
| Self-hosted Qwen3-8B | 0% (0/18) | 1,264.2 ms | 31.37 s |

### Google Hotels and Vacation Rentals

| Model | Success rate | Decision latency | End to end |
| --- | ---: | ---: | ---: |
| Released CLM | 75.0% (9/12) | 6.6 ms | 23.5 s |
| **Fine-tuned CLM r196** | **100% (12/12)** | **7.6 ms** | **17.34 s** |
| Native Jev | 33.3% (4/12) | 264.6 ms | 29.7 s |
| OpenAI Decisions | 0% (0/12) | 343.2 ms | 18.3 s |
| Self-hosted Qwen3-8B | 0% (0/12) | 1,171.9 ms | 29.6 s |

The fine-tuned scores come from our latest reruns of the full test sets. These
happened after we inspected earlier failures and fixed three general browser or
checking bugs; the model weights did not change. The other model rows come from
the immediately preceding comparison on the same tasks. We preserve both sets
of results in the linked reports rather than presenting the reruns as a new
untouched test.

CLM and Chrome ran together on an RTX 4090 with a warm cache. Jev and OpenAI
used hosted services. These numbers therefore compare the deployed systems,
not the raw neural-network computation alone.

The Flights evaluation contains six near-date searches, six searches that
require more calendar navigation, and six searches with nonstop or price
filters. The lodging evaluation balances Hotels and Vacation Rentals, plain
searches, guest counts, Pool, Free Wi-Fi, and 4+ guest rating.

![Pareto frontiers for mean decision latency and verified task success on Flights and lodging](media/flights-lodging-pareto.png)

Farther left means faster decisions, and higher means more tasks succeeded.
The dashed line shows the best success rate reached at each latency budget.

## Why some Flights demos take only 3–4 seconds

The 8.47-second Flights average combines tasks that require very different
numbers of browser actions:

| Task type | Success rate | Browser run | Fully checked run |
| --- | ---: | ---: | ---: |
| Near-date one way | **100% (6/6)** | **3.80 s mean** (3.53–3.99) | 5.62 s mean (5.32–6.04) |
| Long-horizon one way | **100% (6/6)** | 8.38 s mean (7.36–11.36) | 10.32 s mean (9.22–12.98) |
| Nonstop/price filters | **100% (6/6)** | 7.55 s mean (5.95–8.69) | 9.47 s mean (7.61–10.74) |

The browser-run column is the model and browser interaction visible in a
recording. The fully checked time also includes browser setup, waiting for
results, and the final independent check. All six near-date browser runs
finished between 3.53 and 3.99 seconds. Calendar movement and extra filter
dialogs pull the overall average upward.

![Distribution of r206 task times](media/r206-flight-time-distribution.svg)

Three apparent model failures in the earlier comparison were actually general
system bugs: one run stopped before results appeared, a price slider reverted
during a page update, and the lodging checker missed the singular text
`1 result`. After those fixes, the same model weights passed the complete test
suites. Because we inspected the failures first, we describe these as rerun
results rather than untouched test results.

## What caching changed

We precomputed vectors for 17,576 three-letter airport codes, 1,826 calendar
dates, and common browser actions. Stable date labels no longer include
changing prices, so they can be reused across routes.

Caching makes repeated action choices very cheap, but it cannot make the whole
browser task instant. Every click can create a new page state that still needs
to be read. Google also controls menu delays, animations, page updates, and
result loading. Across the 18-task Flights regression, CLM took 29.9 ms per
decision, while the complete task averaged 8.47 seconds. Most of that time was
spent moving through the browser and waiting for the page, not scoring actions.

## Hard negatives helped locally, not end to end

We also tested “hard negatives”: wrong actions that look very similar to the
correct choice. Given a real browser state and its correct action, Qwen-27B
generated alternatives such as a nearby airport, an adjacent date, the wrong
calendar direction, or a field that was already complete.

The resulting dataset contained 3,732 generated wrong actions across 1,244
real states. Accuracy on the decisions targeted by this data improved from
95.45% to 96.73%, fixing 20 errors without creating new errors in that focused
test. Accuracy on tasks kept separate from this data stayed at 93.20%, and live
browser success did not improve.

The extra data taught the intended local distinctions, but it did not add
enough new browser situations to improve a complete multi-step run.

## Comparing two training losses

We compared InfoNCE, the contrastive loss used in the main recipe, with standard
cross-entropy. InfoNCE performed better in the main Flights experiment: 85.6%
versus 81.4% accuracy on examples not used for training. Cross-entropy was still
useful for a few small, focused repairs where the model only needed to separate
closely related actions on the same page.

The practical lesson was simple: the best training objective depends on the
kind of examples being compared.

## Why offline accuracy was not enough

A separate customer-support browser experiment made this especially clear.
Fine-tuning raised per-step accuracy on examples not used for training from
20.0% to 65.7%, yet the model completed only 2 of 10 live tasks.

Small mistakes compound in a browser. One wrong click changes the next page and
can move the agent outside the situations it learned from. A model that is
usually right on individual decisions can therefore remain unreliable over a
long sequence. This is why we evaluated every important model in the live
browser instead of promoting it from offline accuracy alone.

## Takeaway

Fine-tuning turned a released model that immediately gave up on Google Flights
into a fast browser policy that handled ticket types, dynamic calendars,
ambiguous autocomplete options, and several result filters. The same approach
also transferred to Google Hotels and Vacation Rentals.

The experiments showed both the promise and the limitation of contrastive
browser policies. Cached action scoring can make the model decision very fast.
Reliable completion still depends on varied training situations, careful live
evaluation, and a browser system that waits for and checks the right evidence.

## Reproducibility and evidence

- [Repository](https://github.com/jatin6/clm-browser-agent-research)
- [Matched baseline report](reports/matched-browser-baselines.md)
- [Latest Flights and lodging test results](reports/perfect-regression-20261105.md)
- [Checkpoint registry](CHECKPOINTS.md)
- [Reproduction guide](REPRODUCE.md)
- [Hard-negative ablation](reports/hard-negative-ablation.md)
- [Customer-support transfer study](reports/customer-support-transfer.md)
- [Official CLM repository](https://github.com/Contrastive-LM/CLM)
- [CLM-v0.1-8B model card](https://huggingface.co/Contrastive-LM/CLM-v0.1-8B)
