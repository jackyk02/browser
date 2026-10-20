# CLM browser-agent research

Read `README.md` and `docs/research/README.md` before editing.

## Core browser harness

Keep `jev_ultrafast/` small: page -> indexed elements -> operation + target -> execution.

- The input is one natural-language goal. Do not add site-specific plans or hardcoded field values.
- TypeSafe chooses an operation and operation-specific target heads in one request. Consume only the selected operation's target.
- Targets must map to observed elements and supported operations. Never let the model emit selectors or executable code.
- TYPE_TEXT invokes the text LLM. Cache a stale retry's value only while its entire helper input is identical.
- Never retry a browser mutation. Log execution before observing its result.
- Screenshots are optional; the model does not consume them. Keep demonstration footage at its original speed.
- Keep credentials server-side and .env ignored. Tests must not call paid APIs.
- Verify actual final outcomes independently. A DONE choice is not proof of success.
- Keep examples, README claims, raw evidence, and model-call counts consistent.

## Research layer

- Keep site-specific state normalization, dataset construction, model routing,
  and evaluation under `experiments/`; do not move it into the core executor.
- Export training rows only from independently verified successful trajectories.
- Reject evaluation and final-evaluation task IDs from training exports.
- Treat `docs/research/RESULTS.md`, task manifests, sanitized datasets, and
  checkpoint hashes as the reproducible record. Do not improve a stated result
  without trace or report evidence.
- Keep model weights, raw traces, browser profiles, recordings, and embedding
  caches out of Git.
- Do not commit or push unless the user requests it.

Checks: uv run ruff check ., uv run pytest, node --check jev_ultrafast/static/app.js, uv build.
