import json

from experiments.multisite_flights.build_cotrain_dataset import (
    _expedia_missing_origin_recovery_rows,
    _is_dense_calendar,
    _is_expedia_form_prefix,
    _normalize_row,
)
from experiments.multisite_flights.state import normalize_expedia_date_labels


def _row(criteria):
    return {
        "questions": json.dumps({"action": {"criteria": criteria}}),
    }


def test_dense_calendar_filter_requires_many_date_candidates():
    dense = _row({f"CLICK:{i}": f"click button date 2026-11-{i:02d}" for i in range(1, 20)})
    sparse = _row({"CLICK:1": "click button Date", "CLICK:2": "click button Search"})
    assert _is_dense_calendar(dense) is True
    assert _is_dense_calendar(sparse) is False


def test_expedia_form_prefix_is_train_stage_shape_not_route_specific():
    assert _is_expedia_form_prefix({
        "task_id": "expedia-sfo-lax-2026-11-20",
        "step_idx": 3,
    })
    assert not _is_expedia_form_prefix({
        "task_id": "expedia-sfo-lax-2026-11-20",
        "step_idx": 4,
    })
    assert not _is_expedia_form_prefix({
        "task_id": "booking-sfo-lax-2026-11-20",
        "step_idx": 2,
    })


def test_expedia_collapsed_date_is_normalized_relative_to_goal():
    body = {
        "state": {
            "page": {"text": "button: Date, Fri, Oct 30 = <empty>"},
            "elements": [
                {"role": "button", "label": "Date, Fri, Oct 30"},
                {"role": "button", "label": "Wednesday, January 27, 2027"},
            ],
        },
        "questions": {"action": {
            "criteria": {
                "CLICK:18": "click button Date, Fri, Oct 30",
                "CLICK:77": "click button Wednesday, January 27, 2027",
            },
            "instructions": {"goal": "Find flights on January 27, 2027."},
        }},
    }
    normalized = normalize_expedia_date_labels(body)
    assert normalized["state"]["elements"][0]["label"] == "Date, another date selected"
    assert normalized["state"]["elements"][1]["label"] == "Wednesday, January 27, 2027"
    assert normalized["questions"]["action"]["criteria"]["CLICK:18"] == (
        "click button Date, another date selected"
    )


def test_expedia_selected_requested_date_is_distinct_and_row_safe():
    row = {
        "id": "row",
        "task_id": "expedia-phx-sea-2027-01-27",
        "state": json.dumps({
            "page": {"text": "button: Date, Wed, Jan 27 = <empty>"},
            "elements": [{"label": "Date, Wed, Jan 27"}],
        }),
        "questions": json.dumps({"action": {
            "criteria": {"CLICK:18": "click button Date, Wed, Jan 27"},
            "instructions": {"goal": "Find flights on January 27, 2027."},
        }}),
    }
    normalized = _normalize_row(row)
    assert "Date, requested date selected" in normalized["state"]
    assert "Date, requested date selected" in normalized["questions"]


def test_expedia_missing_origin_recovery_replaces_mismatched_prefill():
    row = {
        "id": "train-row",
        "task_id": "expedia-sfo-lax-2026-11-20",
        "step_idx": 5,
        "state": json.dumps({
            "page": {"text": "form"},
            "elements": [
                {
                    "role": "textbox", "label": "Leaving from. Results available.",
                    "value": "San Francisco", "index": "13", "operations": ["TYPE_TEXT", "CLICK"],
                },
                {
                    "role": "textbox", "label": "Going to. Results available.",
                    "value": "Los Angeles", "index": "15", "operations": ["TYPE_TEXT", "CLICK"],
                },
            ],
            "recent_actions": [],
        }),
        "questions": json.dumps({"action": {
            "criteria": {
                "TYPE_TEXT:13": "type text into textbox Leaving from",
                "TYPE_TEXT:15": "type text into textbox Going to",
            },
            "instructions": {"goal": "Find flights on November 20, 2026."},
        }}),
        "gold": json.dumps({"action": {"label": "CLICK:17"}}),
    }
    other = {
        **row,
        "id": "other-row",
        "task_id": "expedia-sea-den-2026-11-24",
    }
    other_state = json.loads(other["state"])
    other_state["elements"][0]["value"] = "Seattle"
    other["state"] = json.dumps(other_state)
    recovery = _expedia_missing_origin_recovery_rows([row, other])
    assert len(recovery) == 2
    state = json.loads(recovery[0]["state"])
    assert state["elements"][0]["value"] == "Seattle"
    assert state["elements"][1]["value"] == "Los Angeles"
    assert json.loads(recovery[0]["gold"])["action"]["label"] == "TYPE_TEXT:13"
