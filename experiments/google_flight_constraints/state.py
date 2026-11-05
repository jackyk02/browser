"""Compact CLM request for flight constraint selection."""

from __future__ import annotations

import copy
import re

QUESTION_ID = "flight_constraint"
EXTENDED_QUESTION_ID = "flight_constraint_v2"
LEGACY_INSTRUCTIONS = {
    "rules": (
        "Choose one currently valid browser action that advances the requested flight constraints. "
        "Use the requested nonstop, maximum-price, and airline values, current filter status, and "
        "recent actions. "
        "Do not clear or reopen a satisfied filter. Close an open filter dialog after its requested "
        "value is selected. DONE only when every requested constraint is visibly active and flight "
        "results are visible."
    )
}
INSTRUCTIONS = {
    "rules": (
        "Choose one currently valid browser action that advances the requested flight constraints. "
        "Use the requested nonstop, maximum-price, airline, and carry-on bag values, current "
        "filter status, and "
        "recent actions. "
        "Do not clear or reopen a satisfied filter. Close an open filter dialog after its requested "
        "value is selected. DONE only when every requested constraint is visibly active and flight "
        "results are visible."
    )
}


def _fold(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip().casefold()


def _price(value: object) -> int | None:
    match = re.search(r"\$\s*([0-9][0-9,]*)", str(value or ""))
    return int(match.group(1).replace(",", "")) if match else None


def _bag_count(value: object) -> int | None:
    text = str(value or "")
    match = re.search(r"\b(\d+)\s+carry-on\s+bags?(?:\s+selected)?\b", text, re.IGNORECASE)
    return int(match.group(1)) if match else None


def _departure_hour(value: object) -> int | None:
    match = re.search(r"latest departure.*?\[hour\s+(\d{1,2})\]", str(value or ""), re.I)
    return int(match.group(1)) if match else None


def _price_relation(value: int, target: int) -> str:
    if value == target:
        return "highest selectable value not exceeding requested maximum"
    if value < target:
        return "lower than best valid maximum"
    return "exceeds requested maximum"


def _stop_relation(candidate: object) -> str | None:
    text = _fold(candidate)
    if not text.startswith("click radio "):
        return None
    return (
        "requested exact stop option"
        if text == "click radio nonstop only"
        else "different stop option"
    )


def _airline_relation(candidate: object, requested: object) -> str | None:
    text = _fold(candidate)
    if not text.startswith("click button ") or not text.endswith(" only"):
        return None
    value = text.removeprefix("click button ").removesuffix(" only")
    return (
        "requested exact airline"
        if value == _fold(requested)
        else "different airline or alliance"
    )


def _departure_time_relation(candidate: object, requested: object) -> str | None:
    value = _departure_hour(candidate)
    if value is None or requested is None:
        return None
    target = int(requested)
    if value == target:
        return "requested exact latest departure boundary"
    if value < target:
        return "earlier than requested latest departure boundary"
    return "later than requested latest departure boundary"


def _filter_relation(candidate: object, requested: dict, status: dict) -> str | None:
    text = _fold(candidate)
    if not text.startswith("click button "):
        return None
    pending = []
    if requested.get("nonstop") and not status["nonstop_active"]:
        pending.append("stops,")
    if (
        requested.get("max_price_usd") is not None
        and status["current_max_price_usd"]
        != (status.get("target_max_price_usd") or requested["max_price_usd"])
    ):
        pending.append("price,")
    if requested.get("airline") and not status["airline_active"]:
        pending.append("airlines,")
    if (
        requested.get("carry_on_bags") is not None
        and status.get("current_carry_on_bags") != int(requested["carry_on_bags"])
    ):
        pending.append("bags,")
    if (
        requested.get("departure_before_hour") is not None
        and status.get("current_departure_before_hour")
        != int(requested["departure_before_hour"])
    ):
        pending.append("times,")
    if not any(text.startswith(f"click button {prefix}") for prefix in pending):
        if any(
            text.startswith(f"click button {prefix}")
            for prefix in (
                "stops,",
                "price,",
                "airlines,",
                "bags,",
                "times,",
                "emissions,",
                "connecting airports,",
                "duration,",
            )
        ):
            return "different filter category"
        return None
    return "requested filter category"


def constraint_goal(task: dict) -> str:
    requested = task.get("constraints", {})
    clauses = []
    if requested.get("nonstop"):
        clauses.append("show only nonstop flights")
    if requested.get("max_price_usd") is not None:
        clauses.append(f"set the maximum price to ${int(requested['max_price_usd']):,}")
    if requested.get("airline"):
        clauses.append(f"show only flights from {requested['airline']}")
    if requested.get("carry_on_bags") is not None:
        clauses.append(f"include {int(requested['carry_on_bags'])} carry-on bag")
    if requested.get("departure_before_hour") is not None:
        clauses.append(
            f"depart no later than hour {int(requested['departure_before_hour'])}:00"
        )
    return "Find one-way flights and " + " and ".join(clauses) + "."


def constraint_question_id(task: dict) -> str:
    """Route newly introduced filter families without changing r203's mode."""
    requested = task.get("constraints", {})
    return (
        EXTENDED_QUESTION_ID
        if requested.get("airline")
        or requested.get("carry_on_bags") is not None
        or requested.get("departure_before_hour") is not None
        else QUESTION_ID
    )


def constraint_status(body: dict, task: dict) -> dict:
    state = body.get("state", {})
    elements = state.get("elements", [])
    criteria = body.get("questions", {}).get("action", {}).get("criteria", {})
    texts = {_fold(label): _fold(candidate) for label, candidate in criteria.items()}
    stop_button = next(
        (element for element in elements if "stops," in _fold(element.get("label"))),
        {},
    )
    price_button = next(
        (element for element in elements if "price," in _fold(element.get("label"))),
        {},
    )
    airline_button = next(
        (element for element in elements if "airlines," in _fold(element.get("label"))),
        {},
    )
    bag_button = next(
        (element for element in elements if "bags," in _fold(element.get("label"))),
        {},
    )
    times_button = next(
        (element for element in elements if "times," in _fold(element.get("label"))),
        {},
    )
    selected_stop = next(
        (
            element.get("label")
            for element in elements
            if element.get("role") == "radio" and _fold(element.get("checked")) == "true"
        ),
        None,
    )
    slider = next((element for element in elements if element.get("role") == "slider"), {})
    requested = task.get("constraints", {})
    nonstop_active = (
        "nonstop" in _fold(stop_button.get("label"))
        or _fold(selected_stop) == "nonstop only"
    )
    requested_price = requested.get("max_price_usd")
    requested_airline = requested.get("airline")
    requested_bags = requested.get("carry_on_bags")
    requested_departure_before = requested.get("departure_before_hour")
    selected_airlines = [
        _fold(element.get("label")).removesuffix(" only")
        for element in elements
        if element.get("role") == "button"
        and _fold(element.get("label")).endswith(" only")
        and _fold(element.get("checked")) == "true"
    ]
    airline_active = bool(requested_airline) and (
        _fold(requested_airline) in _fold(airline_button.get("label"))
        or _fold(requested_airline) in selected_airlines
    )
    current_bags = _bag_count(bag_button.get("label"))
    if current_bags is None:
        current_bags = _bag_count(state.get("page", {}).get("text"))
    if current_bags is None:
        current_bags = next(
            (
                parsed
                for element in elements
                if (parsed := _bag_count(element.get("label"))) is not None
            ),
            None,
        )
    departure_slider = next(
        (
            element
            for element in elements
            if element.get("role") == "slider"
            and "latest departure" in _fold(element.get("label"))
        ),
        {},
    )
    current_departure_before = None
    if departure_slider:
        try:
            current_departure_before = int(departure_slider.get("current_value"))
        except (TypeError, ValueError):
            current_departure_before = None
    if current_departure_before is None:
        current_departure_before = _departure_hour(times_button.get("label"))
    if current_departure_before is None:
        current_departure_before = next(
            (
                parsed
                for item in reversed(state.get("recent_actions", []))
                if (parsed := _departure_hour(item.get("action"))) is not None
            ),
            None,
        )
    current_price = _price(price_button.get("label"))
    if current_price is None and slider:
        try:
            current_price = int(slider.get("value"))
        except (TypeError, ValueError):
            current_price = None
    filter_controls_visible = any(
        "stops," in text
        or "price," in text
        or "airlines," in text
        or "bags," in text
        or "times," in text
        for text in texts.values()
    )
    if current_price is None:
        recent = state.get("recent_actions", [])
        current_price = next(
            (
                parsed
                for item in reversed(recent)
                if (parsed := _price(item.get("action"))) is not None
                and "maximum price" in _fold(item.get("action"))
            ),
            None,
        )
    return {
        "requested_nonstop": bool(requested.get("nonstop")),
        "nonstop_active": nonstop_active,
        "requested_max_price_usd": requested_price,
        "current_max_price_usd": current_price,
        "requested_airline": requested_airline,
        "airline_active": airline_active,
        "requested_carry_on_bags": requested_bags,
        "current_carry_on_bags": current_bags,
        "requested_departure_before_hour": requested_departure_before,
        "current_departure_before_hour": current_departure_before,
        "stop_dialog_open": any("click radio" in text for text in texts.values()),
        "price_dialog_open": any("select maximum price" in text for text in texts.values()),
        "airline_dialog_open": any(
            text.startswith("click button ") and text.endswith(" only")
            for text in texts.values()
        ),
        "bag_dialog_open": any(
            "carry-on bag" in text and ("add" in text or "remove" in text)
            for text in texts.values()
        ),
        "times_dialog_open": any(
            "latest departure" in text and "[hour" in text
            for text in texts.values()
        ),
        "results_visible": (
            filter_controls_visible
            or "flight results: visible" in _fold(state.get("page", {}).get("text"))
        ),
        "results_error": bool(state.get("page", {}).get("results_error")),
    }


def make_constraint_request(body: dict, task: dict) -> tuple[dict, set[str]] | None:
    """Return a filter-only question and retained executable labels when relevant."""
    page_url = str(body.get("state", {}).get("page", {}).get("url", ""))
    submitted_search = any(
        _fold(item.get("action")) == "search"
        for item in body.get("state", {}).get("recent_actions", [])
    )
    if "/travel/flights/search" not in page_url and not submitted_search:
        return None
    result = copy.deepcopy(body)
    question = result.get("questions", {}).get("action", {})
    criteria = question.get("criteria", {})
    candidate_texts = {_fold(label): _fold(candidate) for label, candidate in criteria.items()}
    status = constraint_status(result, task)
    requested = task.get("constraints", {})
    selectable_prices = sorted(
        {
            parsed
            for candidate in criteria.values()
            if (parsed := _price(candidate)) is not None
            and "select maximum price" in _fold(candidate)
        }
    )
    requested_price = requested.get("max_price_usd")
    target_price = None
    if requested_price is not None and selectable_prices:
        target_price = max(
            (value for value in selectable_prices if value <= requested_price),
            default=min(selectable_prices),
        )
    status["target_max_price_usd"] = target_price
    # Preserve the exact compact schemas used to train each mode. Adding null
    # keys changes Qwen's state embedding and can perturb an otherwise frozen
    # inherited policy. Airline/legacy rows predate bag and time fields; bag
    # rows predate time fields; time rows intentionally include both groups.
    model_status = dict(status)
    if (
        requested.get("carry_on_bags") is None
        and requested.get("departure_before_hour") is None
    ):
        for key in (
            "requested_carry_on_bags",
            "current_carry_on_bags",
            "bag_dialog_open",
        ):
            model_status.pop(key, None)
    if requested.get("departure_before_hour") is None:
        for key in (
            "requested_departure_before_hour",
            "current_departure_before_hour",
            "times_dialog_open",
        ):
            model_status.pop(key, None)
    pending_nonstop = bool(requested.get("nonstop")) and not status["nonstop_active"]
    pending_price = (
        requested_price is not None
        and status["current_max_price_usd"] != (target_price or requested_price)
    )
    pending_airline = bool(requested.get("airline")) and not status["airline_active"]
    pending_bags = (
        requested.get("carry_on_bags") is not None
        and status["current_carry_on_bags"] != int(requested["carry_on_bags"])
    )
    pending_departure_time = (
        requested.get("departure_before_hour") is not None
        and status["current_departure_before_hour"]
        != int(requested["departure_before_hour"])
    )
    if not (
        pending_nonstop
        or pending_price
        or pending_airline
        or pending_bags
        or pending_departure_time
        or status["stop_dialog_open"]
        or status["price_dialog_open"]
        or status["airline_dialog_open"]
        or status["bag_dialog_open"]
        or status["times_dialog_open"]
    ):
        if not requested:
            return None
    kept: dict[str, object] = {}
    if status["stop_dialog_open"]:
        if status["nonstop_active"]:
            patterns = ("click button close dialog",)
            stage = "close stop dialog after requested nonstop option was selected"
        else:
            patterns = ("click radio ",)
            stage = "select requested stop constraint"
    elif status["price_dialog_open"]:
        if status["current_max_price_usd"] == target_price:
            patterns = ("click button close dialog",)
            stage = "close price dialog after requested maximum was selected"
        else:
            patterns = ("select maximum price",)
            stage = "select requested maximum price"
    elif status["airline_dialog_open"]:
        if not requested.get("airline"):
            patterns = ("click button close dialog",)
            stage = "close unrelated airline dialog"
        elif status["airline_active"]:
            patterns = ("click button close dialog",)
            stage = "close airline dialog after requested airline was selected"
        else:
            patterns = ("click button ",)
            stage = "select requested airline"
    elif status["bag_dialog_open"]:
        requested_bag_value = requested.get("carry_on_bags")
        current_bags = int(status["current_carry_on_bags"] or 0)
        if requested_bag_value is None:
            patterns = ("click button close dialog",)
            stage = "close unrelated bag dialog"
        elif current_bags == int(requested_bag_value):
            patterns = ("click button close dialog",)
            stage = "close bag dialog after requested carry-on count was selected"
        elif current_bags < int(requested_bag_value):
            patterns = ("click button add carry-on bag",)
            stage = "increase carry-on bag count to requested value"
        else:
            patterns = ("click button remove carry-on bag",)
            stage = "decrease carry-on bag count to requested value"
    elif status["times_dialog_open"]:
        requested_hour_value = requested.get("departure_before_hour")
        if requested_hour_value is None:
            patterns = ("click button close dialog",)
            stage = "close unrelated times dialog"
        elif status["current_departure_before_hour"] == int(requested_hour_value):
            patterns = ("click button close dialog",)
            stage = "close times dialog after requested departure boundary was selected"
        else:
            patterns = ("select latest departure",)
            stage = "select requested latest departure boundary"
    elif status["results_error"]:
        patterns = ("click button reload",)
        stage = "reload flight results after an observed Google results error"
    elif (
        pending_nonstop
        or pending_price
        or pending_airline
        or pending_bags
        or pending_departure_time
    ):
        requested_filter_visible = any(
            text.startswith("click button stops,") if pending_nonstop else False
            for text in candidate_texts.values()
        ) or any(
            text.startswith("click button price,") if pending_price else False
            for text in candidate_texts.values()
        ) or any(
            text.startswith("click button airlines,") if pending_airline else False
            for text in candidate_texts.values()
        ) or any(
            text.startswith("click button bags,") if pending_bags else False
            for text in candidate_texts.values()
        ) or any(
            text.startswith("click button times,") if pending_departure_time else False
            for text in candidate_texts.values()
        )
        if not requested_filter_visible:
            patterns = ("wait", "blocked")
            stage = "wait for flight results and filter controls to become visible"
        else:
            patterns = (
                "click button stops,",
                "click button price,",
                "click button airlines,",
                "click button bags,",
                "click button times,",
                "click button emissions,",
                "click button connecting airports,",
                "click button duration,",
            )
            stage = "open the next requested filter"
    else:
        patterns = ("done",)
        stage = "finish only if every requested constraint and results are visible"
    for label, candidate in criteria.items():
        text = _fold(candidate)
        if any(text.startswith(pattern) or _fold(label) == pattern for pattern in patterns):
            if (
                status["airline_dialog_open"]
                and stage == "select requested airline"
                and not text.endswith(" only")
            ):
                continue
            value = _price(candidate) if "select maximum price" in text else None
            enriched = {
                "goal": constraint_goal(task),
                "stage": stage,
                "status": model_status,
                "candidate": candidate,
            }
            if value is not None and target_price is not None:
                enriched["price_relation"] = _price_relation(value, target_price)
            if (relation := _stop_relation(candidate)) is not None:
                enriched["stop_relation"] = relation
            if (relation := _airline_relation(candidate, requested.get("airline"))) is not None:
                enriched["airline_relation"] = relation
            if (
                relation := _departure_time_relation(
                    candidate, requested.get("departure_before_hour")
                )
            ) is not None:
                enriched["departure_time_relation"] = relation
            if (relation := _filter_relation(candidate, requested, status)) is not None:
                enriched["filter_relation"] = relation
            kept[str(label)] = enriched
    if not kept:
        return None
    question_id = constraint_question_id(task)
    question["criteria"] = kept
    question["instructions"] = {
        **(INSTRUCTIONS if question_id == EXTENDED_QUESTION_ID else LEGACY_INSTRUCTIONS),
        "goal": constraint_goal(task),
    }
    result["questions"] = {question_id: question}
    result["state"] = {
        "constraint_status": model_status,
        "recent_actions": result.get("state", {}).get("recent_actions", [])[-6:],
    }
    return result, set(kept)
