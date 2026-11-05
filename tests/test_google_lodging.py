import json
from urllib.parse import parse_qs, urlparse

import pytest

from experiments.google_lodging.calendar import _exact_date_request, lodging_calendar_stage_request
from experiments.google_lodging.form_stage import (
    RequestedFilterUnavailable,
    lodging_filter_checks,
    lodging_stage_request,
)
from experiments.google_lodging.runner import (
    PROBE_TASKS_PATH,
    TASKS_PATH,
    load_tasks,
    make_location_text_helper,
    restore_rental_surface_preserving_query,
    task_goal,
    verify,
)
from experiments.google_lodging.state import (
    lodging_autocomplete_request,
    normalize_lodging_body,
    route_lodging_action_mode,
)


def _body():
    return {
        "model": "test",
        "state": {
            "page": {
                "url": "https://www.google.com/travel/search?volatile=1",
                "title": "Google hotels",
                "text": "100 results\nSponsored listing",
            },
            "elements": [
                {
                    "index": "1",
                    "role": "combobox",
                    "label": "Search for places, hotels and more",
                    "operations": ["TYPE_TEXT", "CLICK"],
                    "value": "Seattle",
                    "expanded": "true",
                },
                {
                    "index": "2",
                    "role": "option",
                    "label": "Seattle, Washington",
                    "operations": ["CLICK"],
                },
                {
                    "index": "3",
                    "role": "link",
                    "label": "Sign in",
                    "operations": ["CLICK"],
                },
                {
                    "index": "4",
                    "role": "link",
                    "label": "Sponsored Hotel, $312 per night",
                    "operations": ["CLICK"],
                },
                {
                    "index": "5",
                    "role": "textbox",
                    "label": "Check-in",
                    "operations": ["CLICK", "TYPE_TEXT"],
                    "value": "Tue, Dec 15",
                },
            ],
            "recent_actions": [],
        },
        "questions": {
            "action": {
                "type": "choice",
                "criteria": {
                    "TYPE_TEXT:1": "type text into combobox Search for places, hotels and more",
                    "CLICK:2": "click option Seattle, Washington",
                    "CLICK:3": "click link Sign in",
                    "CLICK:4": "click link Sponsored Hotel, $312 per night",
                    "CLICK:5": "click textbox Check-in",
                    "WAIT": "wait",
                    "DONE": "done",
                },
                "instructions": {
                    "goal": (
                        "Find hotels in Seattle. Check in on December 15, 2026 and check out on December 18, 2026"
                    ),
                },
            },
        },
    }


def test_lodging_task_splits_are_location_disjoint_and_eval_is_declared():
    tasks = load_tasks(TASKS_PATH)
    assert len(tasks) == 20
    assert len({task["id"] for task in tasks}) == len(tasks)
    assert {split: sum(task["split"] == split for task in tasks) for split in ("train", "dev", "eval")} == {
        "train": 8,
        "dev": 6,
        "eval": 6,
    }
    locations = {
        split: {task["location"] for task in tasks if task["split"] == split} for split in ("train", "dev", "eval")
    }
    assert locations["train"].isdisjoint(locations["dev"] | locations["eval"])
    assert locations["dev"].isdisjoint(locations["eval"])


def test_lodging_probe_locations_are_disjoint_from_all_declared_splits():
    tasks = load_tasks(TASKS_PATH)
    probes = load_tasks(PROBE_TASKS_PATH)
    assert len(probes) == 6
    assert {task["split"] for task in probes} == {"probe"}
    assert {task["surface"] for task in probes} == {"hotels"}
    assert {task["location"] for task in probes}.isdisjoint({task["location"] for task in tasks})


def test_extended_lodging_probe_is_disjoint_from_declared_and_first_probe():
    tasks = load_tasks(TASKS_PATH)
    probes = load_tasks(PROBE_TASKS_PATH)
    extended = load_tasks(PROBE_TASKS_PATH.with_name("extended_probe_tasks.json"))
    assert len(extended) == 8
    assert {task["split"] for task in extended} == {"probe"}
    assert {task["surface"] for task in extended} == {"hotels"}
    extended_locations = {task["location"] for task in extended}
    assert extended_locations.isdisjoint({task["location"] for task in [*tasks, *probes]})


def test_rental_probe_is_disjoint_from_declared_and_hotel_probes():
    tasks = load_tasks(TASKS_PATH)
    probes = load_tasks(PROBE_TASKS_PATH)
    extended = load_tasks(PROBE_TASKS_PATH.with_name("extended_probe_tasks.json"))
    rentals = load_tasks(PROBE_TASKS_PATH.with_name("rental_probe_tasks.json"))
    assert len(rentals) == 6
    assert {task["split"] for task in rentals} == {"probe"}
    assert {task["surface"] for task in rentals} == {"vacation_rentals"}
    rental_locations = {task["location"] for task in rentals}
    assert len(rental_locations) == len(rentals)
    assert rental_locations.isdisjoint({task["location"] for task in [*tasks, *probes, *extended]})


def test_extended_rental_probe_is_disjoint_from_every_earlier_manifest():
    earlier = [
        *load_tasks(TASKS_PATH),
        *load_tasks(PROBE_TASKS_PATH),
        *load_tasks(PROBE_TASKS_PATH.with_name("extended_probe_tasks.json")),
        *load_tasks(PROBE_TASKS_PATH.with_name("rental_probe_tasks.json")),
    ]
    extended = load_tasks(PROBE_TASKS_PATH.with_name("extended_rental_probe_tasks.json"))
    assert len(extended) == 4
    assert {task["split"] for task in extended} == {"probe"}
    assert {task["surface"] for task in extended} == {"vacation_rentals"}
    extended_locations = {task["location"] for task in extended}
    assert len(extended_locations) == len(extended)
    assert extended_locations.isdisjoint({task["location"] for task in earlier})


def test_lodging_manifest_allows_distinct_filters_in_the_same_category(tmp_path):
    task = {
        "id": "multi-amenity",
        "split": "probe",
        "surface": "hotels",
        "location": "Test City",
        "check_in": "2026-11-10",
        "check_out": "2026-11-12",
        "adults": 2,
        "filters": [
            {"kind": "amenity", "value": "Pool"},
            {"kind": "amenity", "value": "Spa"},
        ],
    }
    path = tmp_path / "tasks.json"
    path.write_text(json.dumps({"tasks": [task]}))
    assert load_tasks(path) == [task]


def test_lodging_manifest_rejects_exact_duplicate_filter(tmp_path):
    task = {
        "id": "duplicate-amenity",
        "split": "probe",
        "surface": "hotels",
        "location": "Test City",
        "check_in": "2026-11-10",
        "check_out": "2026-11-12",
        "adults": 2,
        "filters": [
            {"kind": "amenity", "value": "Pool"},
            {"kind": "amenity", "value": "pool"},
        ],
    }
    path = tmp_path / "tasks.json"
    path.write_text(json.dumps({"tasks": [task]}))
    with pytest.raises(ValueError, match="repeats the same filter"):
        load_tasks(path)


def test_lodging_state_keeps_form_and_autocomplete_but_drops_chrome_and_cards():
    normalized = normalize_lodging_body(_body(), "hotels")
    question = normalized["questions"]["autocomplete_action"]
    assert "TYPE_TEXT:1" in question["criteria"]
    assert "CLICK:2" in question["criteria"]
    assert "CLICK:5" in question["criteria"]
    assert "CLICK:3" not in question["criteria"]
    assert "CLICK:4" not in question["criteria"]
    assert question["criteria"]["CLICK:2"].endswith("first exact")
    assert normalized["state"]["surface"] == "hotels"
    assert "volatile=1" not in normalized["state"]["page"]["url"]
    assert "Sponsored Hotel" not in normalized["state"]["page"]["text"]


def test_lodging_state_keeps_filter_controls_but_not_listing_cards():
    body = _body()
    body["state"]["elements"][0]["expanded"] = "false"
    body["state"]["elements"].extend(
        [
            {
                "index": "6",
                "role": "button",
                "label": "4+ rating, Guest rating, Not selected",
                "operations": ["CLICK"],
            },
            {
                "index": "7",
                "role": "button",
                "label": "Pool, Amenities, Not selected",
                "operations": ["CLICK"],
            },
        ]
    )
    body["questions"]["action"]["criteria"].update(
        {
            "CLICK:6": "click button 4+ rating, Guest rating, Not selected",
            "CLICK:7": "click button Pool, Amenities, Not selected",
        }
    )
    normalized = normalize_lodging_body(body, "hotels")
    criteria = normalized["questions"]["action"]["criteria"]
    assert "CLICK:6" in criteria
    assert "CLICK:7" in criteria
    assert "CLICK:4" not in criteria


def test_lodging_autocomplete_matches_punctuation_and_generic_suffixes():
    body = _body()
    body["state"]["elements"][0]["value"] = "Barcelona, Spain"
    body["state"]["elements"][1]["label"] = "Barcelona Spain hotels"
    normalized = normalize_lodging_body(body, "hotels")
    assert normalized["questions"]["autocomplete_action"]["criteria"]["CLICK:2"].endswith("first exact")


def test_lodging_autocomplete_separates_place_entity_from_query_suggestions():
    body = _body()
    body["state"]["elements"][0]["value"] = "Barcelona, Spain"
    body["state"]["elements"][1]["label"] = "barcelona spain hotels"
    body["state"]["elements"].append(
        {
            "index": "6",
            "role": "option",
            "label": "Barcelona City in Spain",
            "operations": ["CLICK"],
        }
    )
    body["questions"]["action"]["criteria"]["CLICK:6"] = "click option Barcelona City in Spain"
    normalized = normalize_lodging_body(body, "hotels")
    request, labels = lodging_autocomplete_request(
        normalized,
        {"surface": "hotels", "location": "Barcelona, Spain"},
    )
    criteria = request["questions"]["lodging_autocomplete"]["criteria"]
    assert "CLICK:2" not in criteria
    assert criteria["CLICK:6"].startswith("geographic place entity:")
    assert request["state"]["geographic_entity_available"] is True
    assert labels == {"CLICK:6": "CLICK:6"}


def test_lodging_autocomplete_uses_first_query_only_when_no_place_entity_exists():
    body = _body()
    body["state"]["elements"][0]["value"] = "Nashville, Tennessee"
    body["state"]["elements"][1]["label"] = "nashville tennessee hotels"
    body["state"]["elements"].append(
        {
            "index": "6",
            "role": "option",
            "label": "nashville tennessee gaylord",
            "operations": ["CLICK"],
        }
    )
    body["questions"]["action"]["criteria"]["CLICK:6"] = "click option nashville tennessee gaylord"
    normalized = normalize_lodging_body(body, "vacation_rentals")
    request, _ = lodging_autocomplete_request(
        normalized,
        {"surface": "vacation_rentals", "location": "Nashville, Tennessee"},
    )
    criteria = request["questions"]["lodging_autocomplete"]["criteria"]
    assert criteria["CLICK:2"].startswith("primary location query fallback:")
    assert "CLICK:6" not in criteria
    assert request["state"]["geographic_entity_available"] is False


def test_lodging_autocomplete_rejects_similarly_named_property_as_location():
    body = _body()
    body["state"]["elements"][0]["value"] = "Africa"
    body["state"]["elements"][1]["label"] = "Africa Town Plaza"
    body["state"]["elements"].append(
        {
            "index": "6",
            "role": "option",
            "label": "Africa Safari Lodge",
            "operations": ["CLICK"],
        }
    )
    body["questions"]["action"]["criteria"]["CLICK:6"] = "click option Africa Safari Lodge"
    normalized = normalize_lodging_body(body, "hotels")
    assert (
        lodging_autocomplete_request(
            normalized,
            {"surface": "hotels", "location": "Africa"},
        )
        is None
    )


def test_lodging_autocomplete_retries_primary_city_when_full_query_only_returns_properties():
    body = _body()
    body["state"]["elements"][0]["value"] = "Sarajevo, Bosnia and Herzegovina"
    body["state"]["elements"][1]["label"] = "Hotel Grand Sarajevo Bosnia and Herzegovina"
    body["state"]["elements"].append(
        {
            "index": "6",
            "role": "option",
            "label": "Apartments Tuffo Sarajevo Bosnia and Herzegovina",
            "operations": ["CLICK"],
        }
    )
    body["questions"]["action"]["criteria"]["CLICK:6"] = "click option Apartments Tuffo"
    normalized = normalize_lodging_body(body, "vacation_rentals")
    request, labels = lodging_autocomplete_request(
        normalized,
        {"surface": "vacation_rentals", "location": "Sarajevo, Bosnia and Herzegovina"},
    )
    assert request["state"]["retry_primary_city"] is True
    assert request["questions"]["lodging_autocomplete"]["criteria"] == {
        "TYPE_TEXT:1": "retry location query with primary city text because no geographic place is offered"
    }
    assert labels == {"TYPE_TEXT:1": "TYPE_TEXT:1"}


def test_lodging_autocomplete_accepts_continent_entity_over_named_property():
    body = _body()
    body["state"]["elements"][0]["value"] = "Africa"
    body["state"]["elements"][1]["label"] = "Africa Town Plaza"
    body["state"]["elements"].append(
        {
            "index": "6",
            "role": "option",
            "label": "Africa Continent",
            "operations": ["CLICK"],
        }
    )
    body["questions"]["action"]["criteria"]["CLICK:6"] = "click option Africa Continent"
    normalized = normalize_lodging_body(body, "hotels")
    request, labels = lodging_autocomplete_request(
        normalized,
        {"surface": "hotels", "location": "Africa"},
    )
    assert request["questions"]["lodging_autocomplete"]["criteria"] == {
        "CLICK:6": "geographic place entity: Africa Continent"
    }
    assert labels == {"CLICK:6": "CLICK:6"}


def test_lodging_autocomplete_rejects_city_continent_search_completion():
    body = _body()
    body["state"]["elements"][0]["value"] = "Baku, Azerbaijan"
    body["state"]["elements"][1]["label"] = "Baku Capital of Azerbaijan"
    body["state"]["elements"].append(
        {
            "index": "6",
            "role": "option",
            "label": "baku azerbaijan continent",
            "operations": ["CLICK"],
        }
    )
    body["questions"]["action"]["criteria"]["CLICK:6"] = (
        "click option baku azerbaijan continent"
    )
    normalized = normalize_lodging_body(body, "vacation_rentals")
    request, labels = lodging_autocomplete_request(
        normalized,
        {"surface": "vacation_rentals", "location": "Baku, Azerbaijan"},
    )
    assert request["questions"]["lodging_autocomplete"]["criteria"] == {
        "CLICK:2": "geographic place entity: Baku Capital of Azerbaijan"
    }
    assert labels == {"CLICK:2": "CLICK:2"}


def test_lodging_autocomplete_does_not_treat_flag_query_as_place_entity():
    body = _body()
    body["state"]["elements"][0]["value"] = "Tallinn, Estonia"
    body["state"]["elements"][1]["label"] = "tallinn estonia hotels"
    body["state"]["elements"].append(
        {
            "index": "6",
            "role": "option",
            "label": "tallinn estonia 🇪🇪",
            "operations": ["CLICK"],
        }
    )
    body["questions"]["action"]["criteria"]["CLICK:6"] = "click option tallinn estonia 🇪🇪"
    normalized = normalize_lodging_body(body, "hotels")
    request, _ = lodging_autocomplete_request(
        normalized,
        {"surface": "hotels", "location": "Tallinn, Estonia"},
    )
    criteria = request["questions"]["lodging_autocomplete"]["criteria"]
    assert criteria["CLICK:2"].startswith("primary location query fallback:")
    assert "CLICK:6" not in criteria
    assert request["state"]["geographic_entity_available"] is False


def test_lodging_autocomplete_accepts_city_entity_with_extra_province():
    body = _body()
    body["state"]["elements"][0]["value"] = "Toronto City"
    body["state"]["elements"][1]["label"] = "toronto city hotels"
    body["state"]["elements"].append(
        {
            "index": "6",
            "role": "option",
            "label": "Toronto City in Ontario, Canada",
            "operations": ["CLICK"],
        }
    )
    body["questions"]["action"]["criteria"]["CLICK:6"] = "click option Toronto City in Ontario, Canada"
    normalized = normalize_lodging_body(body, "hotels")
    request, _ = lodging_autocomplete_request(
        normalized,
        {"surface": "hotels", "location": "Toronto, Canada"},
    )
    assert request["questions"]["lodging_autocomplete"]["criteria"]["CLICK:6"].startswith("geographic place entity:")
    assert request["state"]["geographic_entity_available"] is True


def test_lodging_autocomplete_accepts_capital_entity_without_country_alias_matching():
    body = _body()
    body["state"]["elements"][0]["value"] = "Ljubljana, Slovenia"
    body["state"]["elements"][1]["label"] = "Ljubljana Grand Hotel"
    body["state"]["elements"].append(
        {
            "index": "6",
            "role": "option",
            "label": "Ljubljana Capital of the Republic of Slovenia",
            "operations": ["CLICK"],
        }
    )
    body["questions"]["action"]["criteria"]["CLICK:6"] = (
        "click option Ljubljana Capital of the Republic of Slovenia"
    )
    normalized = normalize_lodging_body(body, "vacation_rentals")
    request, labels = lodging_autocomplete_request(
        normalized,
        {"surface": "vacation_rentals", "location": "Ljubljana, Slovenia"},
    )
    assert request["questions"]["lodging_autocomplete"]["criteria"] == {
        "CLICK:6": "geographic place entity: Ljubljana Capital of the Republic of Slovenia"
    }
    assert labels == {"CLICK:6": "CLICK:6"}


def test_vacation_rentals_prefers_surface_specific_query_before_place_entity():
    body = _body()
    body["state"]["elements"][0]["value"] = "Orlando City"
    body["state"]["elements"][1]["label"] = "orlando city apartments"
    body["state"]["elements"].append(
        {
            "index": "6",
            "role": "option",
            "label": "Orlando City in Florida",
            "operations": ["CLICK"],
        }
    )
    body["questions"]["action"]["criteria"]["CLICK:6"] = "click option Orlando City in Florida"
    normalized = normalize_lodging_body(body, "vacation_rentals")
    request, labels = lodging_autocomplete_request(
        normalized,
        {"surface": "vacation_rentals", "location": "Orlando, Florida"},
    )
    criteria = request["questions"]["lodging_autocomplete"]["criteria"]
    assert set(criteria) == {"CLICK:2"}
    assert criteria["CLICK:2"].startswith("vacation-rental query fallback:")
    assert labels == {"CLICK:2": "CLICK:2"}


def test_vacation_rentals_drops_hotel_query_when_rental_query_is_available():
    body = _body()
    body["state"]["elements"][0]["value"] = "Savannah, Georgia"
    body["state"]["elements"][1]["label"] = "savannah georgia hotels"
    body["state"]["elements"].append(
        {
            "index": "6",
            "role": "option",
            "label": "savannah georgia rentals",
            "operations": ["CLICK"],
        }
    )
    body["questions"]["action"]["criteria"]["CLICK:6"] = "click option savannah georgia rentals"
    normalized = normalize_lodging_body(body, "vacation_rentals")
    request, labels = lodging_autocomplete_request(
        normalized,
        {"surface": "vacation_rentals", "location": "Savannah, Georgia"},
    )
    assert request["questions"]["lodging_autocomplete"]["criteria"] == {
        "CLICK:6": "vacation-rental query fallback: savannah georgia rentals"
    }
    assert labels == {"CLICK:6": "CLICK:6"}


def test_rental_surface_restoration_preserves_completed_google_query(monkeypatch):
    class Browser:
        target = None

        def call(self, method, **params):
            assert method == "Page.navigate"
            self.target = params["url"]

        def evaluate(self, expression):
            assert expression == "document.readyState"
            return "complete"

    agent = type("Agent", (), {})()
    agent.browser = Browser()
    agent.state = {
        "page": {
            "url": ("https://www.google.com/travel/search?q=orlando+city&ts=opaque-completed-form&hl=en"),
        },
    }
    monkeypatch.setattr(
        "experiments.google_lodging.runner._observe_usable",
        lambda current_agent: {"url": current_agent.browser.target, "actions": []},
    )
    monkeypatch.setattr(
        "experiments.google_lodging.runner.annotate_live_surface",
        lambda current_agent: {"selected_surface": "Vacation rentals"},
    )

    result = restore_rental_surface_preserving_query(
        agent,
        {"location": "Orlando, Florida"},
    )
    parsed = urlparse(agent.state["page"]["url"])
    query = parse_qs(parsed.query)
    assert query["q"] == ["Orlando, Florida vacation rentals"]
    assert query["ts"] == ["opaque-completed-form"]
    assert query["ictx"] == ["3"]
    assert result["surface"] == "Vacation rentals"


def test_lodging_stage_compacts_initial_form_to_semantic_choices():
    body = _body()
    body["state"]["elements"][0]["expanded"] = "false"
    normalized = normalize_lodging_body(body, "hotels")
    task = {
        "surface": "hotels",
        "location": "Seattle, Washington",
        "check_in": "2026-12-15",
        "check_out": "2026-12-18",
        "adults": 2,
    }
    request, labels = lodging_stage_request(normalized, task)
    assert set(request["questions"]["lodging_stage"]["criteria"]) == {"open_calendar"}
    assert labels == {"open_calendar": "CLICK:5"}
    assert request["state"]["requested_location"] == "Seattle, Washington"


def test_lodging_stage_requires_location_correction_before_later_fields():
    body = _body()
    body["state"]["elements"][0]["expanded"] = "false"
    body["state"]["elements"][0]["value"] = "United States"
    normalized = normalize_lodging_body(body, "vacation_rentals")
    task = {
        "surface": "vacation_rentals",
        "location": "Nashville, Tennessee",
        "check_in": "2026-12-20",
        "check_out": "2026-12-24",
        "adults": 2,
    }
    request, labels = lodging_stage_request(normalized, task)
    assert set(request["questions"]["lodging_stage"]["criteria"]) == {"set_location"}
    assert labels == {"set_location": "TYPE_TEXT:1"}


def test_lodging_stage_accepts_google_city_spelling_canonicalization():
    body = _body()
    body["state"]["elements"][0]["expanded"] = "false"
    body["state"]["elements"][0]["value"] = "marrakech morocco"
    normalized = normalize_lodging_body(body, "vacation_rentals")
    task = {
        "surface": "vacation_rentals",
        "location": "Marrakesh, Morocco",
        "check_in": "2026-12-20",
        "check_out": "2026-12-24",
        "adults": 2,
    }
    request, labels = lodging_stage_request(normalized, task)
    assert set(request["questions"]["lodging_stage"]["criteria"]) == {"open_calendar"}
    assert labels == {"open_calendar": "CLICK:5"}


def test_lodging_stage_does_not_fuzzily_match_short_different_city():
    body = _body()
    body["state"]["elements"][0]["expanded"] = "false"
    body["state"]["elements"][0]["value"] = "Miami, Florida"
    normalized = normalize_lodging_body(body, "hotels")
    task = {
        "surface": "hotels",
        "location": "Milan, Italy",
        "check_in": "2026-12-20",
        "check_out": "2026-12-24",
        "adults": 2,
    }
    request, labels = lodging_stage_request(normalized, task)
    assert set(request["questions"]["lodging_stage"]["criteria"]) == {"set_location"}
    assert labels == {"set_location": "TYPE_TEXT:1"}


def test_lodging_stage_does_not_offer_done_in_transient_empty_state():
    body = {
        "model": "test",
        "state": {"page": {"text": ""}, "elements": [], "recent_actions": []},
        "questions": {"action": {"criteria": {"WAIT": "wait", "DONE": "done"}}},
    }
    task = {
        "surface": "hotels",
        "location": "Seattle, Washington",
        "check_in": "2026-12-15",
        "check_out": "2026-12-18",
        "adults": 2,
    }
    request, labels = lodging_stage_request(body, task)
    assert set(request["questions"]["lodging_stage"]["criteria"]) == {"wait"}
    assert labels == {"wait": "WAIT"}


def test_lodging_stage_routes_completed_form_to_requested_filter():
    body = _body()
    body["state"]["elements"][0]["expanded"] = "false"
    body["state"]["elements"].extend(
        [
            {
                "index": "6",
                "role": "textbox",
                "label": "Check-out",
                "operations": ["CLICK", "TYPE_TEXT"],
                "value": "Fri, Dec 18",
            },
            {
                "index": "7",
                "role": "button",
                "label": "Number of travelers. Current number of travelers is 2.",
                "operations": ["CLICK"],
            },
            {
                "index": "8",
                "role": "button",
                "label": "4+ rating, Guest rating, Not selected",
                "operations": ["CLICK"],
            },
        ]
    )
    body["questions"]["action"]["criteria"].update(
        {
            "CLICK:6": "click textbox Check-out",
            "CLICK:7": "click button Number of travelers. Current number of travelers is 2.",
            "CLICK:8": "click button 4+ rating, Guest rating, Not selected",
        }
    )
    task = {
        "surface": "hotels",
        "location": "Seattle, Washington",
        "check_in": "2026-12-15",
        "check_out": "2026-12-18",
        "adults": 2,
        "filters": [{"kind": "guest_rating", "value": "4+"}],
    }
    request, labels = lodging_stage_request(normalize_lodging_body(body, "hotels"), task)
    assert request["state"]["pending_filter"] == {"kind": "guest_rating", "value": "4+"}
    assert request["questions"]["lodging_filter"]["criteria"] == {
        "filter_1": (
            "click visible filter control: requested exact filter option: "
            "4+ rating, Guest rating, Not selected"
        )
    }
    assert labels == {"filter_1": "CLICK:8"}


def test_lodging_stage_prefers_shared_sheet_for_multiple_filters():
    body = _body()
    body["state"]["elements"][0]["expanded"] = "false"
    body["state"]["elements"].extend(
        [
            {
                "index": "6",
                "role": "textbox",
                "label": "Check-out",
                "operations": ["CLICK", "TYPE_TEXT"],
                "value": "Fri, Dec 18",
            },
            {
                "index": "7",
                "role": "button",
                "label": "Number of travelers. Current number of travelers is 2.",
                "operations": ["CLICK"],
            },
            {"index": "8", "role": "button", "label": "All filters", "operations": ["CLICK"]},
            {
                "index": "9",
                "role": "button",
                "label": "Pool, Amenities, Not selected",
                "operations": ["CLICK"],
            },
        ]
    )
    body["questions"]["action"]["criteria"].update(
        {
            "CLICK:6": "click textbox Check-out",
            "CLICK:7": "click button Number of travelers. Current number of travelers is 2.",
            "CLICK:8": "click button All filters",
            "CLICK:9": "click button Pool, Amenities, Not selected",
        }
    )
    task = {
        "surface": "hotels",
        "location": "Seattle, Washington",
        "check_in": "2026-12-15",
        "check_out": "2026-12-18",
        "adults": 2,
        "filters": [
            {"kind": "amenity", "value": "Pool"},
            {"kind": "amenity", "value": "Spa"},
        ],
    }
    request, labels = lodging_stage_request(normalize_lodging_body(body, "hotels"), task)
    assert request["questions"]["lodging_filter"]["criteria"] == {
        "open_all_filters": "open the shared filter sheet for all requested filters"
    }
    assert labels == {"open_all_filters": "CLICK:8"}


def test_lodging_stage_reports_unavailable_filter_after_panel_is_fully_observed():
    body = _body()
    body["state"]["elements"][0]["expanded"] = "false"
    body["state"]["elements"].extend(
        [
            {
                "index": "6",
                "role": "textbox",
                "label": "Check-out",
                "operations": ["CLICK", "TYPE_TEXT"],
                "value": "Fri, Dec 18",
            },
            {
                "index": "7",
                "role": "button",
                "label": "Number of travelers. Current number of travelers is 2.",
                "operations": ["CLICK"],
            },
            {
                "index": "8",
                "role": "button",
                "label": "Close dialog",
                "operations": ["CLICK"],
            },
            {
                "index": "9",
                "role": "checkbox",
                "label": "Pool",
                "operations": ["CLICK"],
            },
        ]
    )
    body["state"]["recent_actions"] = [{"action": "Amenities, Not selected"}]
    body["questions"]["action"]["criteria"].update(
        {
            "CLICK:6": "click textbox Check-out",
            "CLICK:7": "click button Number of travelers. Current number of travelers is 2.",
            "CLICK:8": "click button Close dialog",
            "CLICK:9": "click checkbox Pool",
        }
    )
    task = {
        "surface": "hotels",
        "location": "Seattle, Washington",
        "check_in": "2026-12-15",
        "check_out": "2026-12-18",
        "adults": 2,
        "filters": [{"kind": "amenity", "value": "Spa"}],
    }
    with pytest.raises(RequestedFilterUnavailable, match="amenity='Spa'"):
        lodging_stage_request(normalize_lodging_body(body, "hotels"), task)


def test_lodging_stage_continues_with_second_filter_in_same_open_category():
    body = _body()
    body["state"]["elements"] = [
        {"index": "1", "role": "button", "label": "Close dialog", "operations": ["CLICK"]},
        {
            "index": "2",
            "role": "checkbox",
            "label": "Pet-friendly",
            "operations": ["CLICK"],
            "checked": "true",
        },
        {"index": "3", "role": "checkbox", "label": "Kitchen", "operations": ["CLICK"]},
    ]
    body["state"]["recent_actions"] = [
        {"action": "Amenities, Not selected", "kind": "click"},
        {"action": "Pet-friendly", "kind": "click"},
    ]
    body["questions"]["action"]["criteria"] = {
        "CLICK:1": "click button Close dialog",
        "CLICK:2": "click checkbox Pet-friendly",
        "CLICK:3": "click checkbox Kitchen",
        "WAIT": "wait",
    }
    task = {
        "surface": "vacation_rentals",
        "location": "Seattle",
        "check_in": "2026-12-15",
        "check_out": "2026-12-18",
        "adults": 2,
        "filters": [
            {"kind": "amenity", "value": "Pet-friendly"},
            {"kind": "amenity", "value": "Kitchen"},
        ],
    }
    request, labels = lodging_stage_request(body, task)
    assert request["state"]["pending_filter"] == {"kind": "amenity", "value": "Kitchen"}
    assert request["questions"]["lodging_filter"]["criteria"] == {
        "filter_1": "click visible filter control: requested exact filter option: Kitchen"
    }
    assert labels == {"filter_1": "CLICK:3"}


def test_lodging_stage_closes_completed_category_before_opening_next_category():
    body = _body()
    body["state"]["elements"] = [
        {"index": "1", "role": "button", "label": "Close dialog", "operations": ["CLICK"]},
        {
            "index": "2",
            "role": "radio",
            "label": "4.5+ guest rating",
            "operations": ["CLICK"],
            "checked": "true",
        },
    ]
    body["state"]["recent_actions"] = [
        {"action": "Guest rating, Not selected", "kind": "click"},
        {"action": "4.5+ guest rating", "kind": "click"},
    ]
    body["questions"]["action"]["criteria"] = {
        "CLICK:1": "click button Close dialog",
        "CLICK:2": "click radio 4.5+ guest rating",
        "WAIT": "wait",
    }
    task = {
        "surface": "hotels",
        "location": "Seattle",
        "check_in": "2026-12-15",
        "check_out": "2026-12-18",
        "adults": 2,
        "filters": [
            {"kind": "guest_rating", "value": "4.5+"},
            {"kind": "amenity", "value": "Free breakfast"},
        ],
    }
    request, labels = lodging_stage_request(body, task)
    assert request["questions"]["lodging_filter"]["criteria"] == {
        "confirm_filters": "close the filter sheet after applying requested filters"
    }
    assert labels == {"confirm_filters": "CLICK:1"}


def test_lodging_filter_check_requires_visible_selected_state():
    task = {"filters": [{"kind": "amenity", "value": "Pool"}]}
    unselected = [{"role": "button", "label": "Pool, Amenities, Not selected"}]
    selected = [{"role": "button", "label": "Pool, Amenities, Selected", "selected": "true"}]
    assert lodging_filter_checks(unselected, task) == {"amenity:pool": False}
    assert lodging_filter_checks(selected, task) == {"amenity:pool": True}


def test_lodging_goal_names_requested_filters():
    goal = task_goal(
        {
            "surface": "hotels",
            "location": "Seattle, Washington",
            "check_in": "2026-12-15",
            "check_out": "2026-12-18",
            "adults": 2,
            "filters": [
                {"kind": "guest_rating", "value": "4+"},
                {"kind": "amenity", "value": "Pool"},
            ],
        }
    )
    assert "guest rating of 4+ or higher" in goal
    assert "Pool amenity" in goal


def test_non_autocomplete_lodging_question_uses_conditional_mode():
    body = _body()
    body["state"]["elements"][0]["expanded"] = "false"
    routed = route_lodging_action_mode(normalize_lodging_body(body, "hotels"))
    assert set(routed["questions"]) == {"lodging_action"}


def test_location_helper_supplies_only_location_field():
    helper = make_location_text_helper({"surface": "hotels", "location": "Seattle, Washington"})
    value, metadata = helper({"field": {"label": "Search for places, hotels and more"}})
    assert value == "Seattle City"
    assert metadata["model"] == "exact-task-location-helper"
    with pytest.raises(ValueError):
        helper({"field": {"label": "Check-in"}})

    rentals_helper = make_location_text_helper(
        {
            "surface": "vacation_rentals",
            "location": "Nashville, Tennessee",
        }
    )
    value, _ = rentals_helper({"field": {"label": "Search for places, hotels and more"}})
    assert value == "Nashville City"

    full_helper = make_location_text_helper(
        {
            "surface": "hotels",
            "location": "Cape Town, South Africa",
            "location_query_style": "full",
        }
    )
    value, _ = full_helper({"field": {"label": "Search for places, hotels and more"}})
    assert value == "Cape Town, South Africa"

    retry_task = {
        "surface": "vacation_rentals",
        "location": "Sarajevo, Bosnia and Herzegovina",
        "location_query_style": "full",
        "_retry_location_primary": True,
    }
    retry_helper = make_location_text_helper(retry_task)
    value, _ = retry_helper({"field": {"label": "Search for places, hotels and more"}})
    assert value == "Sarajevo"
    assert retry_task["_retry_location_primary"] is True

    raw_city_helper = make_location_text_helper(
        {
            "surface": "hotels",
            "location": "Cape Town, South Africa",
            "location_query_style": "raw-city",
        }
    )
    value, _ = raw_city_helper({"field": {"label": "Search for places, hotels and more"}})
    assert value == "Cape Town"

    entity_helper = make_location_text_helper(
        {
            "surface": "hotels",
            "location": "Cape Town, South Africa",
            "location_query_style": "city-in-region",
        }
    )
    value, _ = entity_helper({"field": {"label": "Search for places, hotels and more"}})
    assert value == "Cape Town City in South Africa"


def test_lodging_calendar_routes_to_learned_checkin_then_checkout():
    criteria = {
        str(index): {"element": f"[{index}] Tuesday, December {day}, 2026"}
        for index, day in enumerate(range(1, 32), start=1)
    }
    criteria["15"] = {"element": "[15] Tuesday, December 15, 2026"}
    criteria["18"] = {"element": "[18] Friday, December 18, 2026"}
    criteria["40"] = {"element": "[40] Next"}
    request = {
        "state": {"page": {"text": "December"}},
        "questions": {
            "click_target": {
                "criteria": criteria,
                "instructions": {
                    "goal": ("Find hotels. Check in on December 15, 2026 and check out on December 18, 2026")
                },
            }
        },
    }
    body, targets = lodging_calendar_stage_request(request, "test", [])
    assert body["state"]["requested_date"] == "2026-12-15"
    assert targets["select_date"] == "15"
    assert set(body["questions"]) == {"lodging_calendar_stage"}

    request["questions"]["click_target"]["criteria"]["15"] = {
        "element": "[15] Tuesday, December 15, 2026, selected check-in date"
    }
    # Google's default annotation is not proof that this run clicked check-in.
    body, targets = lodging_calendar_stage_request(request, "test", [])
    assert body["state"]["requested_date"] == "2026-12-15"
    assert body["state"]["calendar_stage"] == "check_in"

    body, targets = lodging_calendar_stage_request(
        request,
        "test",
        [{"action": "Tuesday, December 15, 2026"}],
    )
    assert body["state"]["requested_date"] == "2026-12-18"
    assert targets["select_date"] == "18"

    request["questions"]["click_target"]["criteria"]["15"] = {
        "element": "[15] Tuesday, December 15, 2026, departure date."
    }
    body, _ = lodging_calendar_stage_request(
        request,
        "test",
        [{"action": "Tuesday, December 15, 2026"}],
    )
    assert body["state"]["calendar_stage"] == "check_out"


def test_lodging_exact_date_request_uses_cacheable_relation_labels():
    request = {
        "questions": {
            "click_target": {
                "criteria": {
                    "97": {"element": "[97] Tuesday, June 22, 2027"},
                    "98": {"element": "[98] Wednesday, June 23, 2027"},
                    "99": {"element": "[99] Thursday, June 24, 2027"},
                }
            }
        }
    }
    body = _exact_date_request(request, "test", "2027-06-23")
    assert set(body["questions"]) == {"lodging_exact_date"}
    assert body["questions"]["lodging_exact_date"]["criteria"] == {
        "97": "other date",
        "98": "exact requested date",
        "99": "other date",
    }


def test_lodging_calendar_uses_executed_history_when_google_omits_selected_label():
    criteria = {
        str(index): {"element": f"[{index}] Tuesday, December {day}, 2026"}
        for index, day in enumerate(range(1, 32), start=1)
    }
    criteria["40"] = {"element": "[40] Done"}
    request = {
        "questions": {
            "click_target": {
                "criteria": criteria,
                "instructions": {
                    "goal": ("Find hotels. Check in on December 15, 2026 and check out on December 18, 2026")
                },
            }
        }
    }
    body, targets = lodging_calendar_stage_request(
        request,
        "test",
        [{"action": "Tuesday, December 15, 2026"}],
    )
    assert body["state"]["selected_check_in"] == "2026-12-15"
    assert body["state"]["calendar_stage"] == "check_out"
    assert body["state"]["requested_date"] == "2026-12-18"
    assert body["state"]["last_calendar_action"] == "select_date"
    assert targets["select_date"] == "18"

    body, targets = lodging_calendar_stage_request(
        request,
        "test",
        [
            {"action": "Tuesday, December 15, 2026"},
            {"action": "Friday, December 18, 2026"},
        ],
    )
    assert body["state"]["calendar_stage"] == "confirm"
    assert set(body["questions"]["lodging_calendar_stage"]["criteria"]) == {"confirm"}
    assert targets["confirm"] == "40"


def test_lodging_calendar_waits_for_late_confirmation_instead_of_reclicking_date():
    request = {
        "state": {"page": {"text": "lodging fast calendar"}},
        "questions": {
            "click_target": {
                "criteria": {
                    "1": {"element": "[1] Tuesday, December 15, 2026"},
                    "2": {"element": "[2] Friday, December 18, 2026"},
                },
                "instructions": {
                    "goal": ("Find hotels. Check in on December 15, 2026 and check out on December 18, 2026")
                },
            }
        },
    }
    body, _ = lodging_calendar_stage_request(
        request,
        "test",
        [
            {"action": "Tuesday, December 15, 2026"},
            {"action": "Friday, December 18, 2026"},
        ],
    )
    assert body["state"]["calendar_stage"] == "confirm"
    assert set(body["questions"]["lodging_calendar_stage"]["criteria"]) == {"wait"}


def test_lodging_fast_calendar_routes_one_visible_required_date():
    request = {
        "state": {"page": {"text": "lodging fast calendar"}},
        "questions": {
            "click_target": {
                "criteria": {
                    "1": {"element": "[1] Wednesday, January 13, 2027"},
                    "2": {"element": "[2] Done"},
                },
                "instructions": {
                    "goal": ("Find hotels. Check in on January 13, 2027 and check out on January 16, 2027")
                },
            }
        },
    }
    body, targets = lodging_calendar_stage_request(request, "test", [])
    assert body["state"]["calendar_stage"] == "check_in"
    assert body["state"]["requested_date"] == "2027-01-13"
    assert set(body["questions"]["lodging_calendar_stage"]["criteria"]) == {"select_date"}
    assert targets["select_date"] == "1"


def test_verifier_requires_exact_year_clicks_and_all_visible_fields():
    task = {
        "surface": "hotels",
        "location": "Seattle, Washington",
        "check_in": "2026-12-15",
        "check_out": "2026-12-18",
        "adults": 2,
    }
    page = {
        "url": "https://www.google.com/travel/search?qs=hotel",
        "selected_surface": "Hotels",
        "text": "100 results\nHotel Example\n4 stars\n$210 per night",
        "actions": [
            {"kind": "fill", "label": "Search for places, hotels and more", "value": "Seattle"},
            {"kind": "fill", "label": "Check-in", "value": "Tue, Dec 15"},
            {"kind": "fill", "label": "Check-out", "value": "Fri, Dec 18"},
            {"kind": "click", "label": "Number of travelers. Current number of travelers is 2."},
        ],
    }
    history = [
        {"action": "Tuesday, December 15, 2026"},
        {"action": "Friday, December 18, 2026"},
    ]
    result = verify(page, task, history)
    assert result["passed"]
    assert result["checks"]["exact_date_years"]

    result = verify(page, task, history[:1])
    assert not result["passed"]
    assert not result["checks"]["exact_date_years"]

    rental_task = {**task, "surface": "vacation_rentals"}
    rental_page = {**page, "url": page["url"] + "&ictx=3"}
    result = verify(rental_page, rental_task, history)
    assert not result["passed"]
    assert not result["checks"]["surface"]


def test_verifier_accepts_a_visible_single_vacation_rental_result():
    task = {
        "surface": "vacation_rentals",
        "location": "Dushanbe",
        "check_in": "2027-07-20",
        "check_out": "2027-07-24",
        "adults": 3,
        "filters": [],
    }
    page = {
        "url": "https://www.google.com/travel/search?ictx=3",
        "selected_surface": "Vacation rentals",
        "text": "Dushanbe · 1 result\nFamily 3room apartment",
        "actions": [
            {
                "kind": "fill",
                "label": "Search for places, hotels and more",
                "value": "Dushanbe",
            },
            {"kind": "fill", "label": "Check-in", "value": "Tue, Jul 20"},
            {"kind": "fill", "label": "Check-out", "value": "Sat, Jul 24"},
            {
                "kind": "click",
                "label": "Number of travelers. Current number of travelers is 3.",
            },
        ],
    }
    history = [
        {"action": "Tuesday, July 20, 2027"},
        {"action": "Saturday, July 24, 2027"},
    ]

    result = verify(page, task, history)

    assert result["passed"]
    assert result["checks"]["visible_results"]


def test_verifier_rejects_property_name_that_only_contains_requested_location():
    task = {
        "surface": "hotels",
        "location": "Africa",
        "check_in": "2026-11-04",
        "check_out": "2026-11-10",
        "adults": 2,
    }
    page = {
        "url": "https://www.google.com/travel/search?qs=hotel",
        "selected_surface": "Hotels",
        "text": "100 results\nHotel Example\n4 stars\n$210 per night",
        "actions": [
            {
                "kind": "fill",
                "label": "Search for places, hotels and more",
                "value": "Africa Town Plaza",
            },
            {"kind": "fill", "label": "Check-in", "value": "Wed, Nov 4"},
            {"kind": "fill", "label": "Check-out", "value": "Tue, Nov 10"},
            {
                "kind": "click",
                "label": "Number of travelers. Current number of travelers is 2.",
            },
        ],
    }
    history = [
        {"action": "Wednesday, November 4, 2026"},
        {"action": "Tuesday, November 10, 2026"},
    ]
    result = verify(page, task, history)
    assert not result["passed"]
    assert not result["checks"]["location"]
    assert result["observed"]["location_kind"] == "likely named property or unrelated suggestion"
