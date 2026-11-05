# Research experiments

The production-sized browser loop lives in `jev_ultrafast/`. Everything in this
directory is research code layered on top of that loop. The experiment adapters
may normalize model inputs, choose a model endpoint, collect traces, or verify an
outcome; browser actions are still executed by the same indexed-action harness.

## Supported experiment paths

| Directory | Purpose | Main entry point |
| --- | --- | --- |
| `browser_eval/` | Google Flights tasks, Jev/CLM comparison, trajectory export, prompt optimization, and offline replay | `python -m experiments.browser_eval.runner` |
| `google_lodging/` | Google Hotels and Vacation Rentals transfer, verified trajectory collection, co-training, search-filter extension, and sealed evaluation | `python -m experiments.google_lodging.runner` |
| `google_flight_constraints/` | Google Flights nonstop, maximum-price, airline, and carry-on extension; verified trajectories, relation-based hard negatives, and sealed evaluation | `python -m experiments.google_flight_constraints.runner` |
| `multisite_flights/` | Booking.com and Expedia collection, co-training, and transfer evaluation | `python -m experiments.multisite_flights.runner` |
| `support_browser/` | Controlled browser transfer test on a local customer-support workflow | `python -m experiments.support_browser.runner` |

`google_lodging/probe_tasks.json` is a non-training Hotels generalization and
cache probe. Its locations are absent from the serialized training rows; it is
also separate from the frozen evaluation manifests.
`google_lodging/extended_probe_tasks.json` adds eight more unseen locations and
longer calendar horizons without opening that sealed split.
`google_lodging/rental_probe_tasks.json` and
`google_lodging/extended_rental_probe_tasks.json` contain ten training-absent
Vacation Rentals locations. Their verifier checks the actually selected UI tab,
not only Google's `ictx` URL parameter.
`google_lodging/filter_probe_tasks.json` adds six held-out guest-rating,
amenity, and property-type tasks across both surfaces. The original sealed
result and broader v2 generalization result are preserved in
`docs/research/reports/`; neither task set was added to training.

## Secondary analyses

| Directory | Status |
| --- | --- |
| `customer_service/` | Small non-browser text-routing control used to check whether CLM fine-tuning works in a simpler setting. |
| `mind2web/` | Offline Mind2Web adapter and co-training probe. Retained as a negative/diagnostic transfer experiment. |

The supported Flights deployment uses one r206 checkpoint with learned
ordinary, calendar, autocomplete, and constraint modes. Older specialist and
ablation scripts remain in `browser_eval/` because their reports depend on
them, but they are not part of the recommended runtime.
See [`docs/research/README.md`](../docs/research/README.md) for the current model
registry, results, and reproduction commands.
