"""Prompts for the Google lodging transfer experiment."""

from experiments.browser_eval.protocol import DEFAULT_PROMPTS

# Keep the policy prompt matched to Google Flights.  The zero-shot experiment
# changes the observed website and task only; it does not give r166 a
# lodging-specific natural-language policy.
LODGING_PROMPTS = DEFAULT_PROMPTS
