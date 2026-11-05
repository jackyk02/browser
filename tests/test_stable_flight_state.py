import json

from experiments.browser_eval.build_stable_joint_dataset import transform
from experiments.browser_eval.stable_flight_state import (
    gate_search_completion_on_visible_results,
    normalize_joint_body,
    normalize_price_free_calendar_body,
)
from experiments.browser_eval.unified_policy import tag_policy_request


def _body(extra_element=None, extra_candidate=None):
    elements = [
        {
            "index": "15",
            "role": "combobox",
            "label": "Where from? ",
            "value": "",
            "expanded": "false",
            "operations": ["TYPE_TEXT", "CLICK"],
        },
        {
            "index": "16",
            "role": "combobox",
            "label": "Where to? ",
            "value": "",
            "expanded": "false",
            "operations": ["TYPE_TEXT", "CLICK"],
        },
        {
            "index": "17",
            "role": "textbox",
            "label": "Departure",
            "value": "",
            "operations": ["TYPE_TEXT", "CLICK"],
        },
    ]
    criteria = {
        "TYPE_TEXT:15": "type text into combobox Where from?",
        "TYPE_TEXT:16": "type text into combobox Where to?",
        "CLICK:17": "click textbox Departure",
        "WAIT": "wait",
        "DONE": "done",
        "BLOCKED": "blocked",
    }
    if extra_element:
        elements.append(extra_element)
    if extra_candidate:
        criteria.update(extra_candidate)
    return {
        "model": "test",
        "state": {
            "page": {"url": "https://example.test", "title": "Flights", "text": "variant"},
            "elements": elements,
            "recent_actions": [],
        },
        "questions": {"action": {"type": "choice", "criteria": criteria}},
    }


def test_global_page_variants_normalize_to_same_request():
    plain = normalize_joint_body(_body())
    variant = normalize_joint_body(
        _body(
            {"index": "22", "role": "tab", "label": "Chicago", "operations": ["CLICK"]},
            {"CLICK:22": "click tab Chicago"},
        )
    )
    assert variant == plain


def test_normalizer_retains_form_state_and_removes_indices():
    normalized = normalize_joint_body(_body())
    assert "Where from? = <empty>" in normalized["state"]["page"]["text"]
    assert all("index" not in element for element in normalized["state"]["elements"])
    assert "TYPE_TEXT:15" in normalized["questions"]["action"]["criteria"]


def test_normalizer_preserves_only_result_readiness_signal():
    loading = _body()
    loading["state"]["page"].update(
        url="https://www.google.com/travel/flights/search?tfs=abc",
        text="Search results",
    )
    ready = _body()
    ready["state"]["page"].update(
        url="https://www.google.com/travel/flights/search?tfs=abc",
        text="Search results\n12 results returned.\nTop flights\n$98",
    )
    assert normalize_joint_body(loading)["state"]["page"]["text"].startswith(
        "flight results: not yet visible"
    )
    assert normalize_joint_body(ready)["state"]["page"]["text"].startswith(
        "flight results: visible"
    )


def test_results_evidence_gate_masks_premature_done_and_form_actions():
    loading = _body(
        {"index": "22", "role": "button", "label": "Reload", "operations": ["CLICK"]},
        {"CLICK:22": "click button Reload"},
    )
    loading["state"]["page"].update(
        url="https://www.google.com/travel/flights/search?tfs=abc",
        text="Search results",
    )
    gated = gate_search_completion_on_visible_results(loading)
    assert set(gated["questions"]["action"]["criteria"]) == {"CLICK:22", "WAIT"}


def test_results_evidence_gate_keeps_done_after_cards_are_visible():
    ready = _body()
    ready["state"]["page"].update(
        url="https://www.google.com/travel/flights/search?tfs=abc",
        text="Top flights\nSelect flight",
    )
    gated = gate_search_completion_on_visible_results(ready)
    assert "DONE" in gated["questions"]["action"]["criteria"]


def test_calendar_prices_normalize_to_the_same_state_and_candidate():
    def calendar_body(price):
        return _body(
            {
                "index": "24",
                "role": "button",
                "label": f"Tuesday, December 1, 2026 {price}",
                "value": "",
                "operations": ["CLICK"],
            },
            {"CLICK:24": f"click button Tuesday, December 1, 2026 {price}"},
        )

    cheap = normalize_joint_body(calendar_body("$103"))
    expensive = normalize_joint_body(calendar_body("$289"))

    assert cheap == expensive
    assert cheap["questions"]["action"]["criteria"]["CLICK:24"] == (
        "click button date 2026-12-01"
    )
    date_element = next(
        element for element in cheap["state"]["elements"]
        if element.get("label") == "date 2026-12-01"
    )
    assert date_element["role"] == "button"


def test_calendar_selected_field_is_preserved_without_price():
    normalized = normalize_joint_body(_body(
        {
            "index": "25",
            "role": "button",
            "label": "Wednesday, December 2, 2026, departure date. $144",
            "value": "",
            "operations": ["CLICK"],
        },
        {"CLICK:25": "click button Wednesday, December 2, 2026, departure date. $144"},
    ))

    labels = [element.get("label") for element in normalized["state"]["elements"]]
    assert "date 2026-12-02 selected departure" in labels


def test_dense_calendar_normalizer_preserves_ids_and_removes_prices():
    criteria = {
        f"CLICK:{index}": f"click button Monday, October {index}, 2026 ${100 + index}"
        for index in range(1, 15)
    }
    body = {
        "model": "test",
        "state": {
            "page": {"url": "https://example.test", "title": "Flights", "text": "volatile"},
            "elements": [
                {
                    "role": "button",
                    "label": f"Monday, October {index}, 2026 ${100 + index}",
                    "operations": ["CLICK"],
                }
                for index in range(1, 15)
            ],
            "recent_actions": [],
        },
        "questions": {"action": {"criteria": criteria}},
    }

    normalized = normalize_price_free_calendar_body(body)

    assert set(normalized["questions"]["action"]["criteria"]) == set(criteria)
    assert normalized["questions"]["action"]["criteria"]["CLICK:1"] == (
        "click button date 2026-10-01"
    )
    assert "$" not in normalized["state"]["page"]["text"]


def test_unified_state_removes_offscreen_accessibility_dates():
    elements = []
    criteria = {
        "CLICK:90": "click button Next",
        "CLICK:91": "click button Done.",
        "WAIT": "wait",
    }
    for month, offset in (("October", 0), ("November", 20), ("December", 40)):
        for day in range(1, 15):
            index = str(offset + day)
            label = f"Monday, {month} {day}, 2026 $123"
            elements.append({
                "index": index,
                "role": "button",
                "label": label,
                "operations": ["CLICK"],
            })
            criteria[f"CLICK:{index}"] = f"click button {label}"
    body = {
        "model": "test",
        "state": {
            "page": {
                "url": "https://www.google.com/travel/flights",
                "title": "Flights",
                "text": "October\nNovember\n1\n2\n3\nDone",
            },
            "elements": elements,
            "recent_actions": [],
        },
        "questions": {"action": {
            "criteria": criteria,
            "instructions": {"goal": "Find one-way flights on December 20, 2026."},
        }},
    }

    normalized = normalize_joint_body(body)
    candidates = normalized["questions"]["action"]["criteria"]

    assert any("date 2026-10" in value for value in candidates.values())
    assert any("date 2026-11" in value for value in candidates.values())
    assert not any("date 2026-12" in value for value in candidates.values())
    assert "CLICK:90" in candidates
    assert normalized["state"]["requested_date"] == "2026-12-20"


def test_dataset_adds_empty_origin_only_for_origin_gold():
    body = _body()
    body["state"]["elements"][0]["value"] = "San Francisco"
    row = {
        "id": "row",
        "workflow": "all",
        "state": json.dumps(body["state"]),
        "questions": json.dumps(body["questions"]),
        "gold": json.dumps({"action": {"label": "TYPE_TEXT:15"}}),
    }
    rows = transform(row)
    assert len(rows) == 2
    empty_state = json.loads(rows[1]["state"])
    origin = next(element for element in empty_state["elements"] if "Where from" in element["label"])
    assert origin["value"] == ""


def test_dataset_balances_destination_only_in_training_mode():
    body = _body()
    body["state"]["elements"][0]["value"] = "San Francisco"
    row = {
        "id": "row",
        "workflow": "all",
        "state": json.dumps(body["state"]),
        "questions": json.dumps(body["questions"]),
        "gold": json.dumps({"action": {"label": "TYPE_TEXT:16"}}),
    }
    assert len(transform(row)) == 1
    balanced = transform(row, balance_destination=True)
    assert len(balanced) == 2
    assert balanced[0]["state"] == balanced[1]["state"]
    assert balanced[1]["id"].endswith(":stable-destination-balance")
def test_tag_policy_request_preserves_choice_keys_and_marks_both_sides():
    body = {
        "model": "shared",
        "state": {"requested_date": "2026-12-02"},
        "questions": {
            "click_target": {
                "type": "choice",
                "criteria": {"4": "date: 2026-12-02", "5": "date: 2026-12-03"},
                "instructions": "Choose the exact requested date.",
            }
        },
    }

    tagged = tag_policy_request(body)

    assert tagged["state"] == {
        "policy_mode": "click_target",
        "requested_date": "2026-12-02",
    }
    assert tagged["questions"]["click_target"]["criteria"] == {
        "4": "policy mode click_target: date: 2026-12-02",
        "5": "policy mode click_target: date: 2026-12-03",
    }
    assert body["state"] == {"requested_date": "2026-12-02"}
