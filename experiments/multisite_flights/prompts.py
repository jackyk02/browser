"""Prompt shared by expert collection and CLM evaluation."""

from experiments.browser_eval.protocol import DEFAULT_PROMPTS

MULTISITE_PROMPTS = {
    **DEFAULT_PROMPTS,
    "next_action": DEFAULT_PROMPTS["next_action"] + """
If the requested date is already shown in an expanded date field and the picker offers no
Done, Apply, or confirmation control, click the expanded date field again to close the picker
before clicking Search. Do not reselect a date already shown in the field.""",
}
