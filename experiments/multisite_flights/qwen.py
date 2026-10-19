"""Constrained Qwen teacher over the multisite joint-action request."""

from __future__ import annotations

import json
import re
import time

from experiments.browser_eval.joint_action import joint_request
from experiments.browser_eval.protocol import build_request
from experiments.browser_eval.qwen_teacher import (
    SYSTEM_PROMPT,
    QwenTeacherConfig,
    _content_text,
    _post_chat,
)

from .prompts import MULTISITE_PROMPTS
from .state import normalize_travel_body


def make_qwen_site_chooser(config: QwenTeacherConfig, task: dict):
    """Choose one exact candidate from the training representation."""
    site = task["site"]

    def choose(state, goal, history):
        request, targets, controls, operations = build_request(
            state, goal, history, config.model, MULTISITE_PROMPTS,
        )
        body, actions = joint_request(request, config.model)
        record_body = normalize_travel_body(body, site, retain_indices=True)
        body = normalize_travel_body(body, site)
        actions = {
            label: action
            for label, action in actions.items()
            if label in body["questions"]["action"]["criteria"]
        }
        labels = list(actions)
        schema = {
            "type": "object",
            "properties": {
                "candidate_id": {"type": "string", "enum": labels},
                "reason": {"type": "string", "minLength": 1, "maxLength": 800},
            },
            "required": ["candidate_id", "reason"],
            "additionalProperties": False,
        }
        problem = {
            "goal": goal,
            "current_browser_state": body["state"],
            "candidate_actions": [
                {"candidate_id": label, "description": description}
                for label, description in body["questions"]["action"]["criteria"].items()
            ],
            "required_output": {
                "candidate_id": "one exact candidate_id",
                "reason": "brief rationale",
            },
        }
        payload = {
            "model": config.model,
            "temperature": 0,
            "max_tokens": config.max_tokens,
            "reasoning": {"effort": config.reasoning_effort, "exclude": True},
            "provider": {"require_parameters": True},
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "browser_action",
                    "strict": True,
                    "schema": schema,
                },
            },
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": json.dumps(problem, ensure_ascii=False)},
            ],
        }
        started = time.perf_counter()
        result, _ = _post_chat(config, payload)
        try:
            content = _content_text(result["choices"][0]["message"]["content"])
            try:
                output = json.loads(content)
            except json.JSONDecodeError:
                # Some OpenRouter Qwen providers occasionally truncate only
                # the free-form rationale while still emitting a complete,
                # schema-valid candidate id. Recover only that exact enum;
                # never infer or execute an unlisted action.
                selected = re.search(
                    r'"candidate_id"\s*:\s*"([^"]+)"', content,
                )
                if selected is None or selected.group(1) not in actions:
                    raise
                output = {
                    "candidate_id": selected.group(1),
                    "reason": "Provider rationale was truncated after a valid candidate id.",
                }
            if set(output) != {"candidate_id", "reason"}:
                raise ValueError("unexpected output keys")
            label = str(output["candidate_id"])
            operation, target = actions[label]
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid constrained Qwen response: {exc}") from None

        if target is not None:
            choice = targets[operation][target]["id"]
        else:
            choice = controls[operation]["id"] if operation in controls else operation
        latency_ms = round((time.perf_counter() - started) * 1000)
        return {
            "choice": choice,
            "operation": operation,
            "target": target,
            "confidence": 1.0,
            "probabilities": {
                (
                    targets[candidate_operation][candidate_target]["id"]
                    if candidate_target is not None
                    else controls[candidate_operation]["id"]
                    if candidate_operation in controls
                    else candidate_operation
                ): float(candidate_label == label)
                for candidate_label, (
                    candidate_operation,
                    candidate_target,
                ) in actions.items()
            },
            "operation_probabilities": {
                candidate_operation: float(candidate_operation == operation)
                for candidate_operation in operations
            },
            "target_probabilities": {
                candidate_target: float(candidate_target == target)
                for candidate_operation, candidate_target in actions.values()
                if candidate_operation == operation and candidate_target is not None
            },
            "target_confidence": 1.0 if target is not None else None,
            "raw_answers": output,
            "teacher_reason": output["reason"],
            "model": config.model,
            "provider_model": result.get("model"),
            "usage": result.get("usage", {}),
            "latency_ms": latency_ms,
            "server_latency_ms": None,
            "transport_overhead_ms": None,
            "request": record_body,
            "model_request": body,
            "joint_action_label": label,
            "multisite_travel_state": True,
        }

    return choose
