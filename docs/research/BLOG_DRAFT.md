# Fine-Tuning CLM for Google Travel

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
step. We wanted to see whether fine-tuning could help CLM-8B complete a whole
task on a live website.

We tested it on travel searches across Google Flights, Hotels, and Vacation
Rentals. To complete a search, the agent had to choose the right locations and
dates, apply any requested filters, and reach a page with matching results.
Each action changed what the agent saw next, so one wrong click could send it
down a path it had never seen in training.

Base CLM completed 9 of 30 travel searches. We fine-tuned the model and
improved how the browser observes and verifies each search. **CLM Travel V4
completed all 30 searches with one set of weights**, averaging 27.7 ms per
decision. We used these tasks during development, so the result measures
how reliably the system can repeat familiar workflows.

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

We collected browser runs from Jev and, in some experiments, Qwen-27B. We kept
a run for training only after a separate checker confirmed the requested route
or location, dates, any requested filters, and visible results. We kept failed
runs for debugging.

We also kept evaluation task IDs out of the normal training export. Some later
results reuse tasks we had already inspected; we label those reruns clearly
rather than presenting them as untouched tests.

We kept Qwen3-8B, the part that turns text into vectors, fixed. First we
trained two specialists, one for Flights and one for lodging. Both learned
how to rank the actions offered by the browser, including similar options
in autocomplete menus, calendars and filters.

## What released CLM did

On the 18 Flights tasks, released CLM chose `BLOCKED` on its first decision
every time. Its 1.78-second average measures how quickly those attempts ended.
The same model completed 9 of 12 lodging tasks before fine-tuning. That gave
us two different starting points. Flights needed to learn the basic search
flow, while lodging already worked on some live searches.

## What fine-tuning had to teach

### Flights

The first useful models learned to fill in the route, choose a departure date,
and search. The harder choices were often between two plausible actions, like
selecting the right airport for a city, opening Departure or Return, or
staying on the current calendar month when the date was already visible.
The Flights specialist, r206, handles one-way and round-trip searches
along with constraints such as nonstop, maximum price, airline, carry-on, and
latest departure time.

### Hotels and Vacation Rentals

We built the lodging model on top of the Flights work. The harness starts on
the requested Google surface, and CLM chooses the location suggestion, both
dates, the guest count, and any requested filters. Some skills transferred,
like selecting from a calendar. Others needed more training. On stays booked
months ahead, the reused Flights policy sometimes alternated between calendar
directions. We trained a small lodging-specific update to choose which way to
move based on the visible dates.

For r196, we added training examples where several filter choices looked
similar. On live pages, CLM had to pick the precise amenity or rating from
the menu. The lodging harness also had to handle a surprise. A location
suggestion could switch a Vacation Rentals search back to Hotels. The final
check now reads the selected tab on the page so a correctly configured
search also has to be on the requested surface.

## One model for all three workflows

We trained a shared model to imitate the specialists. Its first version
completed 26 of the 30 searches. Sometimes it clicked Search while fields
were still empty. We added examples of partially filled forms and trained
it to pick a date among nearby choices. We also fixed how the browser reads
a changing price slider and waits for the Vacation Rentals tab to open.

V4 uses the same scoring weights throughout a trip. The two specialists
were faster per decision on average, but V4 reached verified results sooner
in these runs.

## Live-browser results

### Google Flights

| Model | Success rate | Mean decision latency | Mean attempt time |
| --- | ---: | ---: | ---: |
| **CLM Travel V4** | **100% (18/18)** | **29.1 ms** | **8.26 s** |
| Flights specialist r206 | 100% (18/18) | 29.9 ms | 8.47 s |
| Released CLM | 0% (0/18) | 47.4 ms | 1.78 s |
| Jev | 94.4% (17/18) | 249.6 ms | 11.75 s |
| Baseten Elephant-1 | 94.4% (17/18) | 491.7 ms | 15.12 s |
| Qwen3-8B | 0% (0/18) | 1,264.2 ms | 31.37 s |
| Qwen3.8-27B | 88.9% (16/18) | 1,150.1 ms | 25.85 s |
| Qwen4-35B-A3B (FP8) | 77.8% (14/18) | 247.4 ms | 9.46 s |
| OpenAI Decisions | 72.2% (13/18) | 174.4 ms | 10.14 s |
| Gemini Decision 1 | 55.6% (10/18) | 224.0 ms | 8.81 s |
| Gemini Decision 2 | 55.6% (10/18) | 154.1 ms | 5.91 s |

### Google Hotels and Vacation Rentals

| Model | Success rate | Mean decision latency | Mean attempt time |
| --- | ---: | ---: | ---: |
| **CLM Travel V4** | **100% (12/12)** | **24.5 ms** | **11.28 s** |
| Lodging specialist r196 | 100% (12/12) | 7.6 ms | 17.34 s |
| Released CLM | 75% (9/12) | 6.6 ms | 23.48 s |
| Jev | 33.3% (4/12) | 264.6 ms | 29.66 s |
| Baseten Elephant-1 | 66.7% (8/12) | 416.9 ms | 17.54 s |
| Qwen3-8B | 0% (0/12) | 1,171.9 ms | 29.61 s |
| Qwen3.8-27B | 75% (9/12) | 1,107.2 ms | 32.50 s |
| Qwen4-35B-A3B (FP8) | 83.3% (10/12) | 251.6 ms | 15.31 s |
| OpenAI Decisions | 50% (6/12) | 166.1 ms | 14.07 s |
| Gemini Decision 1 | 91.7% (11/12) | 195.5 ms | 13.94 s |
| Gemini Decision 2 | 41.7% (5/12) | 160.8 ms | 9.22 s |

### All 30 travel tasks

| Model | Success rate | Mean decision latency | Mean attempt time |
| --- | ---: | ---: | ---: |
| **CLM Travel V4** | **100% (30/30)** | **27.7 ms** | **9.47 s** |
| Specialists r206 / r196 | 100% (30/30) | 23.2 ms | 12.02 s |
| Released CLM | 30% (9/30) | 9.7 ms | 10.46 s |
| Jev | 70% (21/30) | 257.1 ms | 18.92 s |
| Baseten Elephant-1 | 83.3% (25/30) | 465.6 ms | 16.09 s |
| Qwen3-8B | 0% (0/30) | 1,229.1 ms | 30.67 s |
| Qwen3.8-27B | 83.3% (25/30) | 1,134.5 ms | 28.51 s |
| Qwen4-35B-A3B (FP8) | 80% (24/30) | 248.7 ms | 11.80 s |
| OpenAI Decisions | 63.3% (19/30) | 171.4 ms | 11.71 s |
| Gemini Decision 1 | 70% (21/30) | 213.4 ms | 10.86 s |
| Gemini Decision 2 | 50% (15/30) | 156.1 ms | 7.23 s |

We tested 18 one-way flights, six Hotels searches and six Vacation Rentals
searches. Some tasks required filters such as nonstop, a price cap, a pool,
free Wi-Fi or a minimum rating. The reported times cover the systems as
tested. Prompts, search dates and browser code varied across runs.

For V4, 23 searches passed on the first attempt. We retried Google errors
and traffic checks, keeping the first scorable attempt for each of the other
seven. The [attempt records](evidence/travel-v4-regression.json) cover all
48 attempts. The [scoring notes](RESULTS.md#clm-travel-v4) explain the
price limit rule and how we timed decisions.

Both Gemini models received the same hint to advance the calendar when a
partially visible month hides the requested date. They tied on Flights at
10/18. On lodging, Gemini Decision 1 completed 11/12 and Decision 2 completed 5/12.

![Verified task success and mean decision latency for Flights and lodging](media/flights-lodging-pareto.png)

![Combined results for all 30 travel tasks](media/travel-pareto-combined.png)

Higher means more tasks passed. Farther left means faster decisions.
The dashed line marks the best success rate available at each latency budget.

We also reran Qwen4 with two variations on each Flights prompt. It passed 14/18 with the original wording, 9/18 with a paraphrase, and 11/18 after we added an irrelevant detail. The task requirements and success checks stayed the same.

[Qwen4 scored searches](evidence/qwen4-travel-scored.csv) ·
[Earlier Qwen4 prompt tests and interrupted runs](evidence/qwen4-travel-20261208.json)

## How long a search takes

On the Reykjavík to Copenhagen search, the date was already visible when
the calendar opened. Choosing 15 actions took 714 ms in total. The full
search took 3.89 seconds, including browser work and verification.
Longer calendar journeys and extra filters add more steps.

| V4 search type | Verified | Mean decision | Mean end to end |
| --- | ---: | ---: | ---: |
| Near-date one way | 6/6 | 30.8 ms | 4.04 s |
| Long-horizon one way | 6/6 | 22.5 ms | 10.64 s |
| Nonstop or price filters | 6/6 | 34.8 ms | 10.09 s |
| Hotels | 6/6 | 24.6 ms | 10.61 s |
| Vacation rentals | 6/6 | 24.4 ms | 11.95 s |

![V4 search times, including verification](media/v4-time-distribution.svg)

## What caching changed

For Flights we precomputed vectors for 17,576 three-letter airport codes,
1,826 calendar dates, and common actions. Removing changing prices from the
date labels let us reuse them across routes. In lodging, the harness labeled
visible options `exact requested date` or `other date`. Those labels stayed
the same across searches, and CLM still chose an action from the menu.

The earlier r196 lodging runs show where the time went. A model decision
averaged 7.6 ms with a warm cache, and the complete search averaged 17.34
seconds. The browser still had to move through calendars, open filters, and
wait for results. In a separate Hotels timing test, we shortened each calendar
wait by watching for the new date grid to settle. The same three searches used
the same actions and went from 15.05 to 13.18 seconds end to end.

## Hard negatives helped locally, not end to end

On Flights, we tested “hard negatives,” wrong actions that look very similar
to the correct choice. Given a real browser state and its correct action, Qwen-27B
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

V4 used the same weights across Google Flights, Hotels, and Vacation Rentals.
Flights needed training on routes, ticket types, and result filters. Lodging
reused parts of that work and added what stays require, including check-in and
checkout, guest counts, and amenities. Across both, fast decisions helped.
Reliable searches also needed examples of tricky states and a browser that
waited for and checked the right result.

## Reproducibility and evidence

- [Repository](https://github.com/jackyk02/browser)
- [Matched baseline report](reports/matched-browser-baselines.md)
- [Flights and lodging regression results](reports/perfect-regression-20261105.md)
- [Earlier baseline runs and task list](evidence/travel-later-baselines-202612.json)
- [How the lodging model was adapted from Flights](reports/google-lodging-transfer-r194.md)
- [Lodging filter training and evaluation](reports/google-lodging-filters-r196.md)
- [Two 1× flight demos from the earlier r134 checkpoint](reports/google-flights-unified-r134.md#verified-videos)
- [Checkpoint registry](CHECKPOINTS.md)
- [Reproduction guide](REPRODUCE.md)
- [Hard-negative ablation](reports/hard-negative-ablation.md)
- [Customer-support transfer study](reports/customer-support-transfer.md)
- [Official CLM repository](https://github.com/Contrastive-LM/CLM)
- [CLM-v0.1-8B model card](https://huggingface.co/Contrastive-LM/CLM-v0.1-8B)
