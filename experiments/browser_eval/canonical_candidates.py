"""Stable action-side text for cacheable airport and date specialists."""

from __future__ import annotations

import re

IATA_RE = re.compile(r"\(([A-Z]{3})\)")
INDEX_RE = re.compile(r"^\[\d+(?::\d+)?\]\s*")


def airport_codes(value: str) -> tuple[str, ...]:
    """Return unique IATA-looking codes in their observed order."""
    return tuple(dict.fromkeys(IATA_RE.findall(value or "")))


def canonical_airport_codes(value: str) -> tuple[str, ...]:
    if not value.startswith("airport: "):
        return ()
    return tuple(part.strip() for part in value.removeprefix("airport: ").split("|") if part.strip())


def canonical_airport_candidate(candidate: object) -> str | None:
    """Represent an observed airport option without DOM index or mutable metadata.

    The live element index remains the choice key used by the executor.  It is
    deliberately excluded from the text sent through the action encoder so the
    same airport can reuse one projected vector across pages and runs.
    """
    if isinstance(candidate, dict):
        if candidate.get("role") != "option":
            return None
        element = str(candidate.get("element", ""))
    else:
        element = str(candidate)
    codes = airport_codes(element)
    if not codes:
        return None
    return "airport: " + " | ".join(codes)


def canonical_airport_request(request: dict, model: str) -> dict | None:
    """Build a compact airport-code choice whose actions have stable cache keys."""
    question = request.get("questions", {}).get("click_target")
    if not question:
        return None
    instructions = question.get("instructions", {})
    goal = instructions.get("goal", "") if isinstance(instructions, dict) else ""
    requested = set(airport_codes(goal))
    if not requested:
        return None

    criteria = {}
    visible_requested = set()
    for label, candidate in question.get("criteria", {}).items():
        canonical = canonical_airport_candidate(candidate)
        if canonical is None:
            continue
        criteria[str(label)] = canonical
        element = candidate.get("element", "") if isinstance(candidate, dict) else str(candidate)
        visible_requested.update(requested & set(airport_codes(element)))
    if len(visible_requested) != 1 or not criteria:
        return None
    requested_code = next(iter(visible_requested))
    return {
        "model": model,
        "state": {"requested_airport": requested_code},
        "questions": {
            "click_target": {
                "type": "choice",
                "criteria": criteria,
                "instructions": (
                    "Choose the visible airport whose IATA code exactly equals "
                    "requested_airport."
                ),
            }
        },
    }
