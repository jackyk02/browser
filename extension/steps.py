"""What the flight and hotel searches share: checking input and picking a safe choice."""

from __future__ import annotations

from datetime import date
from urllib.parse import urlparse

MAX_ACTIONS = 60
MAX_REPEATS = 5  # of one click, apart from paging through the calendar
MAX_CORRECTIONS = 20  # rejected choices in one decision
MAX_SETTLE = 12  # consecutive looks at a finished search before giving up on results
KINDS = {"click", "fill", "select", "scroll", "wait", "lodging_filter_scroll"}


class BadRequest(ValueError):
    """The request cannot be used; the message is safe to show."""


def read_date(value, name: str) -> str:
    try:
        return date.fromisoformat(value).isoformat()
    except (TypeError, ValueError):
        raise BadRequest(f"Enter a valid {name} date") from None


def read_text(value, name: str, limit: int = 80) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit or not value.isprintable():
        raise BadRequest(f"Enter a valid {name}")
    return value.strip()


def read_page(raw) -> dict:
    if not isinstance(raw, dict) or not isinstance(raw.get("actions"), list):
        raise BadRequest("Missing page")
    if not all(isinstance(raw.get(key), str) for key in ("url", "title", "text")):
        raise BadRequest("Incomplete page")
    for action in raw["actions"]:
        if not isinstance(action, dict) or action.get("kind") not in KINDS or not all(
            isinstance(action.get(key), str) for key in ("id", "label")
        ):
            raise BadRequest("Invalid page action")
    return raw


def read_history(raw) -> list[dict]:
    if not isinstance(raw, list) or not all(isinstance(item, dict) for item in raw):
        raise BadRequest("Invalid history")
    return [{key: item.get(key) for key in ("action", "kind", "text", "page_changed")} for item in raw]


def stop(reason: str, message: str, checks: dict | None = None) -> dict:
    return {"type": "stop", "reason": reason, "message": message, "checks": checks or {}}


def blocked(page: dict) -> dict | None:
    """Pages on which Google wants the person, not this program."""
    location = urlparse(page["url"])
    if location.path.startswith("/sorry") or "unusual traffic" in page["text"].casefold():
        return stop("google_blocked", "Google is refusing automated searches right now. Try again later.")
    if (location.hostname or "").startswith("consent."):
        return stop("consent", "Google is asking about cookies. Answer it in that tab, then search again.")
    return None


def stuck(history: list[dict], checks: dict, may_repeat: bool = False) -> dict | None:
    if len(history) >= MAX_ACTIONS + MAX_SETTLE:
        return stop("budget", "This search took too many steps.", checks)
    recent = history[-3:]
    if not may_repeat and len(recent) == 3 and all(
        item["page_changed"] is False and item["kind"] != "wait" for item in recent
    ):
        return stop("stuck", "The page stopped responding to clicks.", checks)
    return None


def looping(action: dict, history: list[dict], checks: dict) -> dict | None:
    repeats = sum(item["action"] == action["label"] for item in history)
    if repeats >= MAX_REPEATS and action["kind"] == "click" and action["label"].strip() not in {"Next", "Previous"}:
        return stop("loop", "The model kept repeating the same click, so the search was stopped.", checks)
    return None


def waits(history: list[dict]) -> int:
    """How many looks in a row have only waited."""
    return next((count for count, item in enumerate(reversed(history)) if item["kind"] != "wait"), len(history))


def decide(page: dict, task: dict, history: list[dict], choose, contradicts,
           unfinished: bool = False) -> tuple[dict | None, dict | None, int]:
    """Take the model's highest-ranked choice that fits the confirmed trip.

    Returns the decision, its action (None for DONE or BLOCKED) and how many
    choices were rejected. If every ranked choice is rejected, the model is
    asked again without them. While ``unfinished``, stopping is rejected too.
    """
    actions = {item["id"]: item for item in page["actions"]}
    rejected: set[str] = set()
    while len(rejected) < MAX_CORRECTIONS:
        shown = {**page, "actions": [item for item in page["actions"] if item["id"] not in rejected]}
        decision = choose(shown, task, history)
        ranked = sorted(decision.get("probabilities") or {}, key=decision.get("probabilities", {}).get, reverse=True)
        before = len(rejected)
        for choice in dict.fromkeys([decision["choice"], *ranked]):
            if choice in rejected:
                continue
            if choice in {"DONE", "BLOCKED"} and unfinished:
                rejected.add(choice)
                continue
            if choice not in actions:
                return {**decision, "choice": choice}, None, len(rejected)
            if not contradicts(actions[choice], task, page):
                return {**decision, "choice": choice}, actions[choice], len(rejected)
            rejected.add(choice)
        if len(rejected) == before:
            break
    return None, None, len(rejected)
