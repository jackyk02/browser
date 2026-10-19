"""Convert Mind2Web HTML-action traces into CLM joint-action choices.

The adapter intentionally keeps the Mind2Web representation separate from the
live browser harness.  It uses the task, compact element descriptions, action
history, the demonstrated operation/target, and real same-page candidates.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from html.parser import HTMLParser

OPERATION = {"CLICK": "CLICK", "TYPE": "TYPE_TEXT", "SELECT": "SELECT"}
INTERACTIVE_TAGS = {
    "a", "button", "input", "option", "select", "textarea", "summary",
    "label", "svg",
}
ATTRIBUTE_LABELS = (
    "aria_label", "aria-label", "placeholder", "title", "alt", "name",
    "value", "input_value", "id",
)
TOKEN = re.compile(r"[a-z0-9]+")


def _clean(value: object, limit: int = 180) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text[:limit]


class _NodeText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[str | None] = []
        self.parents: dict[str, str | None] = {}
        self.tags: dict[str, str] = {}
        self.attrs: dict[str, dict[str, str]] = {}
        self.text: dict[str, list[str]] = defaultdict(list)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {key: value or "" for key, value in attrs}
        node_id = values.get("backend_node_id")
        parent = next((item for item in reversed(self.stack) if item is not None), None)
        if node_id:
            self.parents[node_id] = parent
            self.tags[node_id] = tag
            self.attrs[node_id] = values
        self.stack.append(node_id)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if self.stack:
            self.stack.pop()

    def handle_data(self, data: str) -> None:
        value = _clean(data)
        if not value:
            return
        # Attribute text plus a little descendant text is enough to ground an
        # element; collecting every ancestor would reproduce the full page.
        for node_id in self.stack[-4:]:
            if node_id and sum(map(len, self.text[node_id])) < 220:
                self.text[node_id].append(value)


def _attributes(candidate: dict) -> dict[str, str]:
    value = candidate.get("attributes", {})
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            value = {}
    return {str(key): str(item) for key, item in dict(value).items()}


def _all_attributes(candidate: dict, parser: _NodeText) -> dict[str, str]:
    node_id = str(candidate.get("backend_node_id", ""))
    return {**parser.attrs.get(node_id, {}), **_attributes(candidate)}


def _supported_operations(candidate: dict, parser: _NodeText) -> list[str]:
    tag = str(candidate.get("tag") or parser.tags.get(
        str(candidate.get("backend_node_id", "")), "",
    )).casefold()
    attrs = {key.casefold(): value.casefold() for key, value in _all_attributes(candidate, parser).items()}
    role = attrs.get("role", "")
    input_type = attrs.get("type", "text")
    result: list[str] = []
    if tag in {"input", "textarea"} or role in {"textbox", "searchbox"} or attrs.get("contenteditable") == "true":
        if input_type not in {"button", "submit", "reset", "checkbox", "radio"}:
            result.append("TYPE_TEXT")
    if tag == "select" or role in {"listbox"}:
        result.append("SELECT")
    clickable = (
        tag in INTERACTIVE_TAGS
        or attrs.get("is_clickable") == "true"
        or "onclick" in attrs
        or role in {"button", "link", "tab", "option", "radio", "checkbox", "menuitem", "combobox"}
    )
    if clickable:
        result.insert(0, "CLICK")
    return list(dict.fromkeys(result))


def _node_description(candidate: dict, parser: _NodeText) -> str:
    node_id = str(candidate.get("backend_node_id", ""))
    attrs = _all_attributes(candidate, parser)
    tag = _clean(candidate.get("tag") or parser.tags.get(node_id) or "element", 30)
    parts: list[str] = []
    for key in ATTRIBUTE_LABELS:
        if value := _clean(attrs.get(key)):
            if value not in parts and value.casefold() not in {"true", "false"}:
                parts.append(value)
    if text := _clean(" ".join(parser.text.get(node_id, []))):
        if text not in parts:
            parts.append(text)
    if not parts:
        parent = parser.parents.get(node_id)
        for _ in range(2):
            if not parent:
                break
            if text := _clean(" ".join(parser.text.get(parent, [])), 100):
                parts.append(f"near {text}")
                break
            parent = parser.parents.get(parent)
    label = _clean(" | ".join(parts), 220)
    return f"{tag} {label}".strip()


def _tokens(value: str) -> set[str]:
    return {token for token in TOKEN.findall(value.casefold()) if len(token) > 1}


def _score(candidate: dict, description: str, positive: str, goal: str) -> tuple:
    candidate_tokens = _tokens(description)
    positive_tokens = _tokens(positive)
    goal_tokens = _tokens(goal)
    overlap = len(candidate_tokens & positive_tokens)
    goal_overlap = len(candidate_tokens & goal_tokens)
    tag = str(candidate.get("tag", "")).casefold()
    informative = int(bool(candidate_tokens - {tag, "div", "span", "html", "body"}))
    interactive = int(tag in INTERACTIVE_TAGS or "is_clickable" in _attributes(candidate))
    # Stable hash makes tied selection reproducible without privileging DOM order.
    stable = hashlib.sha1(str(candidate.get("backend_node_id", "")).encode()).hexdigest()
    return overlap, goal_overlap, interactive, informative, stable


def compact_task(row: dict, *, max_negatives: int = 15) -> dict:
    """Drop raw HTML while retaining grounded descriptions and hard negatives."""
    actions = []
    representations = list(row.get("action_reprs", []))
    for index, action in enumerate(row.get("actions", [])):
        operation = str(action.get("operation", {}).get("op", "")).upper()
        if operation not in OPERATION:
            continue
        positives = list(action.get("pos_candidates") or [])
        if not positives:
            continue
        positive = next(
            (candidate for candidate in positives if candidate.get("is_original_target")),
            positives[0],
        )
        parser = _NodeText()
        parser.feed(str(action.get("cleaned_html", "")))
        positive_description = _node_description(positive, parser)
        positive_operations = _supported_operations(positive, parser)
        mapped_operation = OPERATION[operation]
        if mapped_operation not in positive_operations:
            positive_operations.append(mapped_operation)
        goal = str(row.get("confirmed_task", ""))
        ranked = []
        positive_id = str(positive.get("backend_node_id", ""))
        for candidate in action.get("neg_candidates") or []:
            if str(candidate.get("backend_node_id", "")) == positive_id:
                continue
            description = _node_description(candidate, parser)
            if not description or description in {"div", "span", "html", "body"}:
                continue
            supported = _supported_operations(candidate, parser)
            if mapped_operation not in supported:
                continue
            ranked.append((
                _score(candidate, description, positive_description, goal),
                candidate,
                description,
                supported,
            ))
        ranked.sort(key=lambda item: item[0], reverse=True)
        negatives = [
            {
                "backend_node_id": str(candidate.get("backend_node_id", "")),
                "tag": str(candidate.get("tag", "element")),
                "description": description,
            }
            for _, candidate, description, supported in ranked[:max_negatives]
        ]
        for item, (_, _, _, supported) in zip(negatives, ranked[:max_negatives]):
            item["supported_operations"] = supported
        actions.append({
            "action_uid": str(action.get("action_uid", "")),
            "operation": operation,
            "value": str(action.get("operation", {}).get("value", "")),
            "action_repr": representations[index] if index < len(representations) else "",
            "positive": {
                "backend_node_id": positive_id,
                "tag": str(positive.get("tag", "element")),
                "description": positive_description,
                "supported_operations": positive_operations,
            },
            "negatives": negatives,
        })
    return {
        "website": str(row.get("website", "")),
        "domain": str(row.get("domain", "")),
        "subdomain": str(row.get("subdomain", "")),
        "annotation_id": str(row.get("annotation_id", "")),
        "confirmed_task": str(row.get("confirmed_task", "")),
        "actions": actions,
    }


def _action_text(operation: str, element: dict, value: str = "") -> str:
    description = _clean(element.get("description"), 220)
    if operation == "TYPE":
        return f"type text into {description}"
    if operation == "SELECT":
        suffix = f" for {value}" if value else ""
        return f"select an option in {description}{suffix}"
    return f"click {description}"


def task_to_choice_rows(task: dict) -> list[dict]:
    rows = []
    history: list[str] = []
    goal = str(task["confirmed_task"])
    for step, action in enumerate(task.get("actions", [])):
        operation = str(action["operation"])
        mapped = OPERATION[operation]
        positive = action["positive"]
        candidates = [positive, *action.get("negatives", [])]
        criteria: dict[str, str] = {}
        for candidate in candidates:
            node_id = str(candidate["backend_node_id"])
            if mapped in candidate.get("supported_operations", [mapped]):
                label = f"{mapped}:{node_id}"
                criteria[label] = _action_text(operation, candidate, str(action.get("value", "")))
        # Operation alternatives on the demonstrated target are executable and
        # semantically hard; unlike arbitrary HTML nodes, they are valid joint
        # actions in the live harness.
        for alternative in positive.get("supported_operations", []):
            if alternative == mapped:
                continue
            label = f"{alternative}:{positive['backend_node_id']}"
            if alternative == "TYPE_TEXT":
                criteria[label] = f"type text into {_clean(positive['description'])}"
            elif alternative == "SELECT":
                criteria[label] = f"select an option in {_clean(positive['description'])}"
            else:
                criteria[label] = f"click {_clean(positive['description'])}"
        # These terminal choices are real harness alternatives and valid hard
        # negatives at every demonstrated nonterminal step.
        criteria.update({
            "WAIT": "wait for the page to update",
            "DONE": "finish because the task is complete",
            "BLOCKED": "stop because the task cannot be completed",
        })
        gold = f"{mapped}:{positive['backend_node_id']}"
        state = {
            "page": {
                "site": task["website"],
                "domain": task["domain"],
                "subdomain": task["subdomain"],
            },
            "elements": [
                {
                    "id": candidate["backend_node_id"],
                    "role": candidate.get("tag", "element"),
                    "label": candidate.get("description", ""),
                    "operations": candidate.get("supported_operations", [mapped]),
                }
                for candidate in candidates
            ],
            "recent_actions": history[-5:],
        }
        question = {
            "action": {
                "type": "choice",
                "criteria": criteria,
                "instructions": {
                    "goal": goal,
                    "history": history[-5:],
                },
            }
        }
        rows.append({
            "id": f"mind2web:{task['annotation_id']}:{step}",
            "task_id": f"mind2web:{task['annotation_id']}",
            "workflow": "all",
            "state": json.dumps(state, ensure_ascii=False, separators=(",", ":")),
            "questions": json.dumps(question, ensure_ascii=False, separators=(",", ":")),
            "gold": json.dumps({"action": {"label": gold}}, separators=(",", ":")),
            "mind2web_website": task["website"],
            "mind2web_domain": task["domain"],
            "mind2web_operation": mapped,
            "representation": "mind2web-compact-candidates-v1",
        })
        history.append(str(action.get("action_repr") or criteria[gold]))
    return rows
