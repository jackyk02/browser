"""Question-conditioned text representation for one shared CLM policy head."""

from __future__ import annotations

import copy


def tag_policy_request(body: dict) -> dict:
    """Give one shared projection head an explicit policy-mode feature.

    The option keys remain unchanged, so this transform cannot choose or alter
    an executable browser action.  It only prefixes the model-visible state and
    candidate text with the request's single question id.
    """
    result = copy.deepcopy(body)
    questions = result.get("questions", {})
    if len(questions) != 1:
        raise ValueError("A tagged unified-policy request must contain one question")
    question_id, question = next(iter(questions.items()))
    state = result.get("state")
    if isinstance(state, dict):
        result["state"] = {"policy_mode": question_id, **state}
    else:
        result["state"] = {"policy_mode": question_id, "payload": state}
    criteria = question.get("criteria")
    if not isinstance(criteria, dict) or not criteria:
        raise ValueError("A tagged unified-policy question requires choice criteria")
    question["criteria"] = {
        key: f"policy mode {question_id}: {value}"
        for key, value in criteria.items()
    }
    return result
