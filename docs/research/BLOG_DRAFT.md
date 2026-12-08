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

We started with Flights, where the released model completed none of the tasks.
It completed nine of twelve lodging tasks. After fine-tuning and fixes to how
we run and verify tasks, the selected models reached **100% success on both
November regression suites**. The live runs showed where caching saved time and how
small mistakes could add up over a whole search.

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

We kept Qwen3-8B, the part that turns text into vectors, fixed and trained the
smaller CLM layers that choose the next action. We added small learned
updates for calendars, autocomplete menus, and filters. Each of the two
checkpoints we evaluated, one for Flights and one for lodging, contains its
own learned updates and uses the same frozen encoder.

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
The selected Flights checkpoint, r206, handles one-way and round-trip searches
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

## Live-browser results

### Google Flights

| Model | Success rate | Mean decision latency | Mean attempt time |
| --- | ---: | ---: | ---: |
| Released CLM | 0% (0/18) | 47.4 ms | 1.78 s failure time |
| **Fine-tuned CLM r206** | **100% (18/18)** | **29.9 ms** | **8.47 s** |
| Native Jev | 94.4% (17/18) | 249.6 ms | 11.75 s |
| OpenAI Decisions | 5.6% (1/18) | 347.0 ms | 12.19 s |
| Self-hosted Qwen3-8B | 0% (0/18) | 1,264.2 ms | 31.37 s |
| Baseten Elephant-1 | 94.4% (17/18) | 491.7 ms | 15.12 s |
| Qwen3.8-27B | 88.9% (16/18) | 1,150.1 ms | 25.85 s |
| Qwen4-35B-A3B (FP8) | 77.8% (14/18) | 247.41 ms | 9.46 s |
| Ripple 65B | 0% (0/18) | 2,774.2 ms | 33.22 s |

### Google Hotels and Vacation Rentals

| Model | Success rate | Mean decision latency | Mean attempt time |
| --- | ---: | ---: | ---: |
| Released CLM | 75.0% (9/12) | 6.6 ms | 23.5 s |
| **Fine-tuned CLM r196** | **100% (12/12)** | **7.6 ms** | **17.34 s** |
| Native Jev | 33.3% (4/12) | 264.6 ms | 29.7 s |
| OpenAI Decisions | 0% (0/12) | 343.2 ms | 18.3 s |
| Self-hosted Qwen3-8B | 0% (0/12) | 1,171.9 ms | 29.6 s |
| Baseten Elephant-1 | 50% (6/12) | 385.5 ms | 15.97 s |
| Qwen3.8-27B | 58.3% (7/12) | 1,090.1 ms | 30.32 s |
| Qwen4-35B-A3B (FP8) | 16.7% (2/12)† | 246.00 ms | 15.31 s |
| Ripple 65B | 0% (0/12) | 3,272.3 ms | 24.84 s |

### All 30 travel tasks

| Model | Success rate | Mean decision latency | Mean attempt time |
| --- | ---: | ---: | ---: |
| Released CLM | 30% (9/30) | 9.6 ms | 10.47 s |
| **Fine-tuned CLM r206 / r196** | **100% (30/30)** | **23.2 ms** | **12.02 s** |
| Native Jev | 70% (21/30) | 257.1 ms | 18.93 s |
| OpenAI Decisions | 3.3% (1/30) | 345.0 ms | 14.63 s |
| Self-hosted Qwen3-8B | 0% (0/30) | 1,229.1 ms | 30.66 s |
| Baseten Elephant-1 | 76.7% (23/30) | 463.6 ms | 15.46 s |
| Qwen3.8-27B | 76.7% (23/30) | 1,130.7 ms | 27.64 s |
| Qwen4-35B-A3B (FP8) | 53.3% (16/30)† | 247.30 ms | 11.80 s |
| Ripple 65B | 0% (0/30) | 2,901.5 ms | 29.87 s |

Each task counts once toward success and mean attempt time. Each measured
decision counts once toward mean latency. Attempt times include failures.

The Flights suite includes near-date searches, longer calendar navigation, and
nonstop or price filters. The lodging suite has six Hotels and six Vacation
Rentals searches, with varying dates and guest counts, plus plain searches
and requests for Pool, Free Wi-Fi, or a rating of 4 or higher. All 12 lodging
locations were held out of training.

In the earlier matched comparison, r206 passed 16/18 and r196 passed 11/12.
For Flights, we fixed a run ending while Google was still loading and a price
slider that reverted when the dialog closed. For lodging, r196 had set every
requested field and filter correctly, but our checker missed a page that said
`1 result`. After fixing those three issues, the same weights passed both
full suites. The fine-tuned rows show those November reruns. The released CLM,
Jev, OpenAI Decisions, and Qwen3-8B rows show the preceding November comparison.

The timings include the model request path. For the November comparison, CLM
ran with Chrome on an RTX 4090 with a warm cache, and Jev and OpenAI used hosted
services.

![Pareto frontiers for mean decision latency and verified task success on Flights and lodging](media/flights-lodging-pareto.png)

![Combined latency and verified task success across all 30 travel tasks](media/travel-pareto-combined.png)

The dashed line shows the November frontier.
The open diamonds show later baseline runs, including Qwen4-35B-A3B.
These runs reused the task suites with six near-term flight dates moved forward.
Google traffic checks affected four Elephant-1 lodging attempts and two Qwen3.8-27B lodging attempts.

† Google blocked 10 of Qwen4’s 12 lodging attempts. It passed both unblocked lodging attempts. Those blocks count as failures in the lodging and combined tables and charts.

Qwen4 ran zero-shot using the released FP8 checkpoint, with thinking disabled and the model and browser on the same GPU host.

We also reran Qwen4 with two variations on each Flights prompt. It passed 14/18 with the original wording, 9/18 with a paraphrase, and 11/18 after we added an irrelevant detail. The task requirements and success checks stayed the same.

[Qwen4 prompts and per-attempt results](evidence/qwen4-travel-20261208.json)

## How long a search takes

The browser run measures the model and browser interaction visible in a
recording. The fully checked time also includes browser setup, result settling,
and the final check.

### Flights timing

Longer calendars and extra filter dialogs add steps. The six near-date
searches took 3.53–3.99 seconds in the browser.

| Task type | Success rate | Browser run | Fully checked run |
| --- | ---: | ---: | ---: |
| Near-date one way | **100% (6/6)** | **3.80 s mean** (3.53–3.99) | 5.62 s mean (5.32–6.04) |
| Long-horizon one way | **100% (6/6)** | 8.38 s mean (7.36–11.36) | 10.32 s mean (9.22–12.98) |
| Nonstop/price filters | **100% (6/6)** | 7.55 s mean (5.95–8.69) | 9.47 s mean (7.61–10.74) |

![Distribution of r206 task times](media/r206-flight-time-distribution.svg)

### Lodging timing

On the lodging regression, Hotels averaged 10.67 seconds in the browser and
15.59 seconds fully checked. Vacation Rentals averaged 14.72 and 19.09 seconds
respectively. The Savannah pool-filter demo above is a shorter example. Its
browser run took 4.40 seconds, and the verified result appears about six
seconds into the clip.

## What caching changed

For Flights we precomputed vectors for 17,576 three-letter airport codes,
1,826 calendar dates, and common actions. Removing changing prices from the
date labels let us reuse them across routes. In lodging, the harness labeled
visible options `exact requested date` or `other date`. Those labels stayed
the same across searches, and CLM still chose an action from the menu.

The lodging runs made the remaining cost easy to see. A model decision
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

The same approach worked across Google Flights, Hotels, and Vacation Rentals.
Flights needed training on routes, ticket types, and result filters. Lodging
reused parts of that work and added what stays require, including check-in and
checkout, guest counts, and amenities. Across both, fast decisions helped.
Reliable searches also needed examples of tricky states and a browser that
waited for and checked the right result.

## Reproducibility and evidence

- [Repository](https://github.com/jatin6/clm-browser-agent-research)
- [Matched baseline report](reports/matched-browser-baselines.md)
- [November Flights and lodging regression results](reports/perfect-regression-20261105.md)
- [Later travel baseline task list and per-task results](evidence/travel-later-baselines-202612.json)
- [How the lodging model was adapted from Flights](reports/google-lodging-transfer-r194.md)
- [Lodging filter training and evaluation](reports/google-lodging-filters-r196.md)
- [Two 1× flight demos from the earlier r134 checkpoint](reports/google-flights-unified-r134.md#verified-videos)
- [Checkpoint registry](CHECKPOINTS.md)
- [Reproduction guide](REPRODUCE.md)
- [Hard-negative ablation](reports/hard-negative-ablation.md)
- [Customer-support transfer study](reports/customer-support-transfer.md)
- [Official CLM repository](https://github.com/Contrastive-LM/CLM)
- [CLM-v0.1-8B model card](https://huggingface.co/Contrastive-LM/CLM-v0.1-8B)
