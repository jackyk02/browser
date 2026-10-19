import json

from experiments.browser_eval.protocol import ModelConfig
from experiments.multisite_flights import calendar as calendar_module
from experiments.multisite_flights.calendar import (
    _dense_choice_ids,
    _expanded_selected_date_target,
    make_multisite_calendar_chooser,
    multisite_calendar_request,
)
from experiments.multisite_flights.prompts import MULTISITE_PROMPTS
from experiments.multisite_flights.runner import (
    TASKS_PATH,
    load_tasks,
    make_route_text_helper,
    task_start_url,
    verify_search,
)
from experiments.multisite_flights.state import normalize_travel_body


def test_site_neutral_state_keeps_one_way_and_drops_global_navigation():
    body = {
        "model": "test",
        "state": {
            "page": {"url": "https://www.expedia.com/Flights", "title": "Flights", "text": ""},
            "elements": [
                {"index": "1", "role": "tab", "label": "One-way", "operations": ["CLICK"]},
                {"index": "2", "role": "button", "label": "Sign in", "operations": ["CLICK"]},
            ],
            "recent_actions": [],
        },
        "questions": {
            "action": {
                "type": "choice",
                "criteria": {
                    "CLICK:1": "click tab One-way",
                    "CLICK:2": "click button Sign in",
                    "WAIT": "wait",
                },
                "instructions": {"goal": "Find one-way flights"},
            }
        },
    }
    normalized = normalize_travel_body(body, "expedia")
    assert "CLICK:1" in normalized["questions"]["action"]["criteria"]
    assert "CLICK:2" not in normalized["questions"]["action"]["criteria"]
    assert normalized["state"]["site"] == "expedia"


def test_site_neutral_candidates_expose_goal_relative_field_status():
    body = {
        "model": "test",
        "state": {
            "page": {"url": "https://www.expedia.com/Flights", "title": "Flights", "text": ""},
            "elements": [
                {
                    "index": "1", "role": "tab", "label": "One-way",
                    "operations": ["CLICK"], "selected": "true",
                },
                {
                    "index": "2", "role": "textbox", "label": "Leaving from",
                    "operations": ["TYPE_TEXT", "CLICK"], "value": "San Francisco",
                },
                {
                    "index": "3", "role": "textbox", "label": "Going to",
                    "operations": ["TYPE_TEXT", "CLICK"], "value": "",
                },
            ],
            "recent_actions": [],
        },
        "questions": {
            "action": {
                "type": "choice",
                "criteria": {
                    "CLICK:1": "click tab One-way",
                    "TYPE_TEXT:2": "type text into textbox Leaving from",
                    "TYPE_TEXT:3": "type text into textbox Going to",
                },
                "instructions": {
                    "goal": (
                        "Find one-way flights from Boston (BOS) to Miami (MIA) "
                        "on December 2, 2026"
                    ),
                },
            },
        },
    }
    criteria = normalize_travel_body(body, "expedia")["questions"]["action"]["criteria"]
    assert criteria["CLICK:1"].endswith("already selected")
    assert "origin field; different value present" in criteria["TYPE_TEXT:2"]
    assert "destination field; requested value missing" in criteria["TYPE_TEXT:3"]


def test_booking_expanded_outer_control_and_inner_field_have_distinct_status():
    body = {
        "model": "test",
        "state": {
            "page": {"url": "https://www.booking.com/flights", "title": "Flights", "text": ""},
            "elements": [
                {
                    "index": "1", "role": "button", "label": "Going to",
                    "operations": ["CLICK"], "expanded": "true",
                },
                {
                    "index": "2", "role": "combobox", "label": "Arrival airport or city",
                    "operations": ["TYPE_TEXT", "CLICK"], "value": "",
                },
            ],
            "recent_actions": [],
        },
        "questions": {
            "action": {
                "type": "choice",
                "criteria": {
                    "CLICK:1": "click button Going to",
                    "TYPE_TEXT:2": "type text into combobox Arrival airport or city",
                },
                "instructions": {
                    "goal": (
                        "Find one-way flights from Atlanta (ATL) to Dallas (DFW) "
                        "on December 15, 2026"
                    ),
                },
            },
        },
    }
    criteria = normalize_travel_body(body, "booking")["questions"]["action"]["criteria"]
    assert "expanded; destination field; requested value missing" in criteria["CLICK:1"]
    assert "destination field; requested value missing" in criteria["TYPE_TEXT:2"]


def test_text_helper_uses_recent_open_action_for_generic_dialog_field():
    helper = make_route_text_helper({
        "origin": "San Francisco (SFO)",
        "destination": "Los Angeles (LAX)",
    })
    value, metadata = helper({
        "field": {"label": "Airport or city"},
        "recent_actions": [{"action": "Open Going to"}],
    })
    assert value == "Los Angeles"
    assert metadata["model"] == "exact-task-route-helper"


def test_text_helper_prefers_explicit_destination_label_over_recent_origin():
    helper = make_route_text_helper({
        "origin": "San Francisco (SFO)",
        "destination": "Los Angeles (LAX)",
    })
    value, _ = helper({
        "field": {"label": "Going to"},
        "recent_actions": [{"action": "Leaving from"}],
    })
    assert value == "Los Angeles"


def test_multisite_task_splits_are_task_disjoint_and_balanced():
    tasks = load_tasks(TASKS_PATH)
    assert len({task["id"] for task in tasks}) == len(tasks)
    for site in ("booking", "expedia"):
        site_tasks = [task for task in tasks if task["site"] == site]
        assert sum(task["split"] == "train" for task in site_tasks) == 6
        assert sum(task["split"] == "dev" for task in site_tasks) == 2
        assert sum(task["split"] == "eval" for task in site_tasks) == 2
        routes = {
            (task["origin"], task["destination"], task["date"])
            for task in site_tasks
        }
        assert len(routes) == len(site_tasks)


def test_booking_prefill_url_contains_route_but_not_requested_date():
    task = {
        "site": "booking",
        "origin": "San Francisco (SFO)",
        "destination": "Los Angeles (LAX)",
        "date": "2026-11-20",
    }
    url = task_start_url(task, booking_prefill_route=True)
    assert "from=SFO.AIRPORT" in url
    assert "to=LAX.AIRPORT" in url
    assert "2026-11-20" not in url


def test_booking_origin_only_prefill_leaves_destination_model_controlled():
    task = {
        "site": "booking",
        "origin": "San Francisco (SFO)",
        "destination": "Los Angeles (LAX)",
        "date": "2026-11-20",
    }
    url = task_start_url(task, booking_prefill_origin=True)
    assert "from=SFO.AIRPORT" in url
    assert "to=LAX.AIRPORT" not in url
    assert "2026-11-20" not in url


def test_expedia_verifier_requires_route_date_and_visible_results():
    task = {
        "site": "expedia",
        "origin": "San Francisco (SFO)",
        "destination": "Los Angeles (LAX)",
        "date": "2026-11-20",
    }
    page = {
        "url": (
            "https://www.expedia.com/Flights-Search?flight-type=on&"
            "leg1=from:SFO,to:LAX,departure:11/20/2026TANYT"
        ),
        "text": "Recommended flights\nSan Francisco to Los Angeles\nFri, Nov 20",
        "actions": [{"label": "Choose departing flight"}],
    }
    result = verify_search(page, task)
    assert result["passed"] is True, json.dumps(result, indent=2)


def test_booking_result_url_verifies_query_even_without_visible_results():
    task = {
        "site": "booking",
        "origin": "San Francisco (SFO)",
        "destination": "Los Angeles (LAX)",
        "date": "2026-11-20",
    }
    page = {
        "url": (
            "https://flights.booking.com/flights/SFO.AIRPORT-LAX.AIRPORT/?"
            "type=ONEWAY&from=SFO.AIRPORT&to=LAX.AIRPORT&depart=2026-11-20"
        ),
        "text": "Search for flights",
        "actions": [],
    }
    result = verify_search(page, task)
    assert result["passed"] is False
    assert result["query_submitted"] is True


def test_expanded_date_field_maps_to_calendar_confirmation():
    request = {
        "questions": {
            "click_target": {
                "instructions": {"goal": "Find flights on November 20, 2026"},
                "criteria": {
                    "8": {
                        "element": "[8] Date, Fri, Nov 20",
                        "expanded": "true",
                    }
                },
            }
        }
    }
    assert _expanded_selected_date_target(request) == ("8", "2026-11-20")


def test_booking_calendar_normalizes_navigation_and_unselected_dates():
    request = {
        "state": {
            "page": {
                "url": "https://www.booking.com/flights/index.en-us.html",
                "text": "calendar",
            }
        },
        "questions": {
            "click_target": {
                "instructions": {
                    "goal": "Find one-way flights on January 27, 2027",
                },
                "criteria": {
                    "1": {"element": "[1] Previous month", "role": "button"},
                    "2": {"element": "[2] Next month", "role": "button"},
                    "100": {
                        "element": (
                            "[100] Friday, November 14, 2026, "
                            "Select as departure date"
                        ),
                        "selected": "false",
                        "role": "checkbox",
                    },
                    **{
                        str(day + 2): {
                            "element": (
                                f"[{day + 2}] Friday, November {day}, 2026, "
                                "Select as departure date"
                            ),
                            "selected": "false",
                            "role": "gridcell",
                        }
                        for day in range(1, 15)
                    },
                },
            }
        },
    }
    routed = multisite_calendar_request(request, "calendar", [])
    assert routed is not None
    body, targets = routed
    assert body["state"]["selected_date"] is None
    assert body["questions"]["calendar_stage"]["criteria"] == {
        "next_month": "move the calendar to later dates",
        "previous_month": "move the calendar to earlier dates",
        "wait": "wait for the calendar animation to settle",
    }
    assert targets["next_month"] == "2"
    assert targets["previous_month"] == "1"
    assert "100" not in targets.values()

    request["questions"]["click_target"]["instructions"]["goal"] = (
        "Find one-way flights on November 14, 2026"
    )
    visible = multisite_calendar_request(request, "calendar", [])
    assert visible is not None
    assert visible[1]["select_date"] == "16"

    routed_after_next = multisite_calendar_request(
        request,
        "calendar",
        [{"action": "Next month"}],
    )
    assert routed_after_next is not None
    assert routed_after_next[0]["state"]["last_calendar_action"] == "next_month"


def test_expedia_iso_calendar_maps_to_shared_date_vocabulary():
    request = {
        "state": {
            "page": {
                "url": "https://www.expedia.com/Flights",
                "text": "calendar",
            }
        },
        "questions": {
            "click_target": {
                "instructions": {
                    "goal": "Find one-way flights on November 14, 2026",
                },
                "criteria": {
                    "1": {"element": "[1] Previous month", "role": "button"},
                    "2": {"element": "[2] Next month", "role": "button"},
                    "3": {"element": "[3] date 2026-11-14", "role": "button"},
                    **{
                        str(day + 3): {
                            "element": f"[{day + 3}] date 2026-11-{day:02d}",
                            "role": "button",
                        }
                        for day in range(15, 29)
                    },
                    "18": {"element": "[18] Done", "role": "button"},
                },
            }
        },
    }
    routed = multisite_calendar_request(
        request,
        "calendar",
        [{"action": "date 2026-11-14"}],
    )
    assert routed is not None
    body, targets = routed
    assert body["state"]["selected_date"] == "2026-11-14"
    assert "confirm" in body["questions"]["calendar_stage"]["criteria"]
    assert targets["confirm"] == "18"


def test_expedia_human_date_selection_routes_to_explicit_done():
    request = {
        "state": {
            "page": {
                "url": "https://www.expedia.com/Flights",
                "text": "December 2026\nJanuary 2027",
            }
        },
        "questions": {
            "click_target": {
                "instructions": {
                    "goal": "Find one-way flights on January 27, 2027",
                },
                "criteria": {
                    "1": {"element": "[1] Previous month", "role": "button"},
                    "2": {"element": "[2] Next month", "role": "button"},
                    "3": {"element": "[3] Done", "role": "button"},
                    "4": {
                        "element": "[4] Date, Wed, Jan 27",
                        "expanded": "true",
                        "role": "button",
                    },
                    **{
                        str(day + 10): {
                            "element": (
                                f"[{day + 10}] Wednesday, January {day}, 2027"
                                + (", Selected date" if day == 27 else "")
                            ),
                            "role": "button",
                        }
                        for day in range(15, 29)
                    },
                },
            }
        },
    }
    routed = multisite_calendar_request(
        request,
        "calendar",
        [{"action": "Wednesday, January 27, 2027"}],
    )
    assert routed is not None
    body, targets = routed
    assert body["state"]["selected_date"] == "2027-01-27"
    assert body["state"]["last_calendar_action"] == "select_date"
    assert targets["confirm"] == "3"


def test_sparse_booking_calendar_after_navigation_only_offers_settle_wait():
    request = {
        "state": {
            "page": {
                "url": "https://www.booking.com/flights/index.en-us.html",
                "text": "calendar transition",
            }
        },
        "questions": {
            "click_target": {
                "instructions": {
                    "goal": "Find one-way flights on December 15, 2026",
                },
                "criteria": {
                    "1": {"element": "[1] Previous month", "role": "button"},
                    "2": {"element": "[2] Next month", "role": "button"},
                },
            }
        },
    }
    routed = multisite_calendar_request(
        request,
        "calendar",
        [{"action": "Next month"}],
    )
    assert routed is not None
    body, targets = routed
    assert body["questions"]["calendar_stage"]["criteria"] == {
        "wait": "wait for the calendar animation to settle",
    }
    assert targets == {"wait": None}


def test_booking_iso_dates_route_to_unique_exact_gridcell():
    criteria = {
        "1": {"element": "[1] Previous month", "role": "button"},
        "2": {"element": "[2] Next month", "role": "button"},
    }
    for day in range(1, 16):
        criteria[str(day * 2 + 1)] = {
            "element": f"[{day * 2 + 1}] date 2026-12-{day:02d} selected departure",
            "role": "gridcell",
            "selected": "false",
        }
        criteria[str(day * 2 + 2)] = {
            "element": f"[{day * 2 + 2}] date 2026-12-{day:02d} selected departure",
            "role": "checkbox",
            "checked": "false",
        }
    request = {
        "state": {
            "page": {
                "url": "https://www.booking.com/flights/index.en-us.html",
                "text": "calendar",
            }
        },
        "questions": {
            "click_target": {
                "instructions": {
                    "goal": "Find one-way flights on December 15, 2026",
                },
                "criteria": criteria,
            }
        },
    }
    routed = multisite_calendar_request(request, "calendar", [])
    assert routed is not None
    body, targets = routed
    assert body["questions"]["calendar_stage"]["criteria"]["select_date"]
    assert targets["select_date"] == "31"


def test_dense_calendar_choice_ids_preserve_candidates_and_browser_mapping():
    request = {
        "questions": {
            "click_target": {
                "type": "choice",
                "criteria": {
                    "3": "date: 2026-12-01",
                    "5": "date: 2026-12-02",
                    "91": "date: 2026-12-15",
                },
            }
        }
    }
    normalized, mapping = _dense_choice_ids(request, "click_target")
    assert normalized["questions"]["click_target"]["criteria"] == {
        "0": "date: 2026-12-01",
        "1": "date: 2026-12-02",
        "2": "date: 2026-12-15",
    }
    assert mapping == {"0": "3", "1": "5", "2": "91"}
    assert request["questions"]["click_target"]["criteria"]["91"] == (
        "date: 2026-12-15"
    )


def test_booking_exact_date_uses_normalized_calendar_request(monkeypatch):
    actions = [
        {"id": "previous", "kind": "click", "node": 1, "role": "button", "label": "Previous month"},
        {"id": "next", "kind": "click", "node": 2, "role": "button", "label": "Next month"},
    ]
    for day in range(1, 16):
        label = f"Tuesday, December {day}, 2026, Select as departure date"
        actions.extend([
            {
                "id": f"day-{day}", "kind": "click", "node": day * 2 + 1,
                "role": "gridcell", "label": label, "selected": "false",
            },
            {
                "id": f"check-{day}", "kind": "click", "node": day * 2 + 2,
                "role": "checkbox", "label": label, "checked": "false",
            },
        ])
    actions.append({"id": "wait", "kind": "wait", "label": "Wait for the page to update"})

    def post(_config, body):
        question_name = next(iter(body["questions"]))
        criteria = body["questions"][question_name]["criteria"]
        if question_name == "calendar_stage":
            choice = "select_date"
        else:
            choice = next(label for label, value in criteria.items() if value == "date: 2026-12-15")
        return {
            "model": "calendar",
            "answers": {
                question_name: {
                    "choice": choice,
                    "probabilities": {label: float(label == choice) for label in criteria},
                    "confidence": 1.0,
                }
            },
            "_transport": {"server_latency_ms": 1.0},
        }

    monkeypatch.setattr(calendar_module, "_post_json", post)
    chooser = make_multisite_calendar_chooser(
        ModelConfig("general", "http://example.test"),
        "calendar",
        MULTISITE_PROMPTS,
        base_choose=lambda *_: (_ for _ in ()).throw(AssertionError("unexpected fallback")),
    )
    decision = chooser(
        {
            "url": "https://www.booking.com/flights/index.en-us.html",
            "title": "Flights",
            "text": "Booking calendar",
            "actions": actions,
        },
        "Find one-way flights on December 15, 2026",
        [],
    )

    assert decision["choice"] == "day-15"
    assert decision["model"] == "calendar"
    assert decision["calendar_stage"] == "select_date"
