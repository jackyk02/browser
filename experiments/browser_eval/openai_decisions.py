"""OpenAI Decisions API adapter for the frozen browser choice protocol."""

from __future__ import annotations

import json
import time

import httpx

from .protocol import ModelConfig, _validate_choice, build_request

CLIENT = httpx.Client(http2=True, timeout=60)


def _text(value: object) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def decisions_request(request: dict) -> dict:
    """Translate the existing state/questions without changing its candidate set."""
    questions = []
    for name, question in request["questions"].items():
        if len(question["criteria"]) == 1:
            # Decisions requires at least two choices. A singleton has no
            # uncertainty, so resolve it locally without asking the provider.
            continue
        questions.append({
            "type": "choice",
            "name": name,
            "instructions": _text(question["instructions"]),
            "choices": [
                {"value": str(value), "description": _text(description)}
                for value, description in question["criteria"].items()
            ],
        })
    return {
        "model": request["model"],
        "input": json.dumps(request["state"], ensure_ascii=False, sort_keys=True),
        "questions": questions,
    }


def _post_decision(config: ModelConfig, body: dict) -> dict:
    headers = {"Authorization": f"Bearer {config.api_key}"}
    for attempt in range(3):
        try:
            response = CLIENT.post(config.endpoint, json=body, headers=headers)
        except httpx.HTTPError:
            raise RuntimeError("OpenAI Decisions connection failed; no action executed.") from None
        if response.status_code in {429, 503, 529} and attempt < 2:
            time.sleep(0.5 * 2**attempt)
            continue
        if response.is_error:
            detail = ""
            try:
                detail = str(response.json().get("error", {}).get("message", ""))
            except (TypeError, ValueError):
                pass
            suffix = f": {detail}" if detail else ""
            raise RuntimeError(
                f"OpenAI Decisions returned HTTP {response.status_code}{suffix}; no action executed."
            )
        payload = response.json()
        processing_ms = response.headers.get("openai-processing-ms")
        payload["_transport"] = {
            "server_latency_ms": float(processing_ms) if processing_ms is not None else None,
            "request_id": response.headers.get("x-request-id"),
        }
        return payload
    raise RuntimeError("OpenAI Decisions unavailable")


def _answers(payload: dict, question_names: set[str]) -> dict:
    answers = {}
    for answer in payload.get("answers", []):
        name = answer.get("name")
        if name not in question_names:
            continue
        if answer.get("type") == "refusal":
            answers[name] = {"type": "refusal"}
            continue
        probabilities = {
            str(item["value"]): item["probability"]
            for item in answer.get("probabilities", [])
        }
        answers[name] = {
            "choice": str(answer["choice"]),
            "confidence": answer["confidence"],
            "probabilities": probabilities,
        }
    missing = question_names - set(answers)
    if missing:
        raise ValueError(f"OpenAI Decisions omitted questions {sorted(missing)}; no action executed.")
    return answers


def _required_answer(answers: dict, name: str) -> dict:
    answer = answers[name]
    if answer.get("type") == "refusal":
        raise ValueError(f"OpenAI Decisions refused selected question {name!r}; no action executed.")
    return answer


def _singleton_answers(request: dict) -> dict:
    answers = {}
    for name, question in request["questions"].items():
        if len(question["criteria"]) != 1:
            continue
        choice = str(next(iter(question["criteria"])))
        answers[name] = {
            "choice": choice,
            "confidence": 1.0,
            "probabilities": {choice: 1.0},
        }
    return answers


def make_openai_decisions_chooser(config: ModelConfig, prompts: dict[str, str]):
    """Return a chooser with the same contract as Jev and CLM."""

    def choose(state, goal, history):
        request, targets, controls, operations = build_request(
            state, goal, history, config.name, prompts
        )
        api_request = decisions_request(request)
        started = time.perf_counter()
        result = _post_decision(config, api_request)
        latency_ms = round((time.perf_counter() - started) * 1000)
        asked_names = {question["name"] for question in api_request["questions"]}
        answers = _answers(result, asked_names)
        answers.update(_singleton_answers(request))
        operation_answer = _validate_choice(
            _required_answer(answers, "operation"), operations
        )
        operation = operation_answer["choice"]
        target = None
        target_answer = None
        probabilities = {}
        if operation in targets:
            question_id = operation.lower() + "_target"
            target_answer = _validate_choice(
                _required_answer(answers, question_id), targets[operation]
            )
            target = target_answer["choice"]
            choice = targets[operation][target]["id"]
            probabilities = {
                action["id"]: target_answer["probabilities"][index]
                for index, action in targets[operation].items()
            }
        else:
            choice = controls[operation]["id"] if operation in controls else operation
            probabilities[choice] = operation_answer["probabilities"][operation]
        transport = result.get("_transport", {})
        server_latency_ms = transport.get("server_latency_ms")
        return {
            "choice": choice,
            "operation": operation,
            "target": target,
            "confidence": operation_answer["confidence"],
            "probabilities": probabilities,
            "operation_probabilities": operation_answer["probabilities"],
            "target_probabilities": target_answer["probabilities"] if target_answer else {},
            "target_confidence": target_answer["confidence"] if target_answer else None,
            "raw_answers": answers,
            "model": result["model"],
            "usage": result.get("usage", {}),
            "latency_ms": latency_ms,
            "server_latency_ms": server_latency_ms,
            "transport_overhead_ms": (
                max(0, latency_ms - server_latency_ms)
                if server_latency_ms is not None else None
            ),
            "provider_request_id": transport.get("request_id"),
            "request": request,
            "provider_request": api_request,
        }

    return choose
