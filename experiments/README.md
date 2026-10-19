# Research experiments

The production-sized browser loop lives in `jev_ultrafast/`. Everything in this
directory is research code layered on top of that loop. The experiment adapters
may normalize model inputs, choose a model endpoint, collect traces, or verify an
outcome; browser actions are still executed by the same indexed-action harness.

## Supported experiment paths

| Directory | Purpose | Main entry point |
| --- | --- | --- |
| `browser_eval/` | Google Flights tasks, Jev/CLM comparison, trajectory export, prompt optimization, and offline replay | `python -m experiments.browser_eval.runner` |
| `multisite_flights/` | Booking.com and Expedia collection, co-training, and transfer evaluation | `python -m experiments.multisite_flights.runner` |
| `support_browser/` | Controlled browser transfer test on a local customer-support workflow | `python -m experiments.support_browser.runner` |

## Secondary analyses

| Directory | Status |
| --- | --- |
| `customer_service/` | Small non-browser text-routing control used to check whether CLM fine-tuning works in a simpler setting. |
| `mind2web/` | Offline Mind2Web adapter and co-training probe. Retained as a negative/diagnostic transfer experiment. |

The supported Google deployment uses one general policy and one learned calendar
policy. Older specialist and ablation scripts remain in `browser_eval/` because
their reports depend on them, but they are not part of the recommended runtime.
See [`docs/research/README.md`](../docs/research/README.md) for the current model
registry, results, and reproduction commands.
