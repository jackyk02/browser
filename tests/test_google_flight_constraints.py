import json

from experiments.google_flight_constraints.browser import compact_price_actions
from experiments.google_flight_constraints.build_dataset import (
    TEST_PRICES,
    TRAIN_PRICES,
    build,
)
from experiments.google_flight_constraints.build_extended_dataset import (
    TEST_AIRLINES,
    TRAIN_AIRLINES,
)
from experiments.google_flight_constraints.build_extended_dataset import (
    build as build_extended,
)
from experiments.google_flight_constraints.build_time_dataset import (
    LIVE_PROBE_HOURS,
    TEST_HOURS,
    TRAIN_HOURS,
)
from experiments.google_flight_constraints.build_time_dataset import (
    build as build_time,
)
from experiments.google_flight_constraints.runner import TASKS_PATH, load_tasks, task_goal, verify
from experiments.google_flight_constraints.state import (
    EXTENDED_QUESTION_ID,
    QUESTION_ID,
    make_constraint_request,
)


def _body(criteria, elements=()):
    return {
        "model": "clm-test",
        "state": {
            "page": {
                "url": "https://www.google.com/travel/flights/search?test=1",
                "text": "Flight results: visible",
            },
            "elements": list(elements),
            "recent_actions": [],
        },
        "questions": {
            "action": {
                "type": "choice",
                "criteria": criteria,
                "instructions": {"goal": "Find nonstop flights under $500."},
            }
        },
    }


def test_constraint_task_manifest_is_route_and_date_disjoint():
    tasks = load_tasks(TASKS_PATH)
    assert len(tasks) == 12
    assert {task["split"] for task in tasks} == {"dev", "eval"}
    assert len({task["id"] for task in tasks}) == len(tasks)
    dev = [task for task in tasks if task["split"] == "dev"]
    held_out = [task for task in tasks if task["split"] == "eval"]
    assert {(task["origin"], task["destination"]) for task in dev}.isdisjoint(
        {(task["origin"], task["destination"]) for task in held_out}
    )
    assert {task["date"] for task in dev}.isdisjoint({task["date"] for task in held_out})


def test_price_action_compaction_keeps_target_neighborhood_and_endpoints():
    actions = [
        {
            "id": f"price-{value}",
            "constraint_price_value": value,
        }
        for value in range(100, 1100, 50)
    ]
    compact = compact_price_actions(actions, 525)
    assert [item["constraint_price_value"] for item in compact] == [
        100,
        400,
        450,
        500,
        550,
        600,
        1050,
    ]


def test_price_action_compaction_leaves_small_action_sets_unchanged():
    actions = [
        {"id": f"price-{value}", "constraint_price_value": value}
        for value in (100, 200, 300, 400)
    ]
    assert compact_price_actions(actions, 350) == actions


def test_task_goal_states_requested_constraints():
    goal = task_goal(
        {
            "origin": "Porto",
            "destination": "Geneva",
            "date": "2026-11-18",
            "constraints": {"nonstop": True, "max_price_usd": 500},
        }
    )
    assert "show only nonstop flights" in goal
    assert "set the maximum price to $500" in goal


def test_constraint_router_opens_stops_before_price():
    body = _body(
        {
            "CLICK:1": "click button Stops, Not selected",
            "CLICK:2": "click button Price, Not selected",
            "CLICK:3": "click button Airlines, Not selected",
            "DONE": "done",
        },
        elements=(
            {"role": "button", "label": "Stops, Not selected"},
            {"role": "button", "label": "Price, Not selected"},
        ),
    )
    routed, retained = make_constraint_request(
        body, {"constraints": {"nonstop": True, "max_price_usd": 500}}
    )
    assert set(routed["questions"]) == {QUESTION_ID}
    assert retained == {"CLICK:1", "CLICK:2", "CLICK:3"}
    assert routed["questions"][QUESTION_ID]["criteria"]["CLICK:1"]["status"][
        "requested_nonstop"
    ]
    old_status = routed["questions"][QUESTION_ID]["criteria"]["CLICK:1"]["status"]
    assert "requested_carry_on_bags" not in old_status
    assert "requested_departure_before_hour" not in old_status
    old_rules = routed["questions"][QUESTION_ID]["instructions"]["rules"]
    assert "carry-on" not in old_rules
    assert "departure" not in old_rules


def test_constraint_router_recognizes_live_price_action_format():
    body = _body(
        {
            "SELECT:1": "select Maximum price → $400",
            "SELECT:2": "select Maximum price → $500",
            "SELECT:3": "select Maximum price → $600",
            "CLICK:4": "click button Close dialog",
            "WAIT": "wait",
        },
        elements=(
            {"role": "button", "label": "Price, Not selected"},
            {"role": "slider", "label": "Maximum price", "value": "3200"},
        ),
    )
    routed, retained = make_constraint_request(body, {"constraints": {"max_price_usd": 500}})
    assert retained == {"SELECT:1", "SELECT:2", "SELECT:3"}
    statuses = [
        candidate["status"]
        for candidate in routed["questions"][QUESTION_ID]["criteria"].values()
    ]
    assert all(status["price_dialog_open"] for status in statuses)


def test_constraint_router_marks_best_route_specific_price_step():
    body = _body(
        {
            "SELECT:1": "select Maximum price → $450",
            "SELECT:2": "select Maximum price → $480",
            "SELECT:3": "select Maximum price → $510",
            "CLICK:4": "click button Close dialog",
        },
        elements=(
            {"role": "button", "label": "Price, Not selected"},
            {"role": "slider", "label": "Maximum price", "value": "2400"},
        ),
    )
    routed, _ = make_constraint_request(body, {"constraints": {"max_price_usd": 500}})
    criteria = routed["questions"][QUESTION_ID]["criteria"]
    assert criteria["SELECT:2"]["status"]["target_max_price_usd"] == 480
    assert criteria["SELECT:2"]["price_relation"].startswith("highest selectable")
    assert criteria["SELECT:1"]["price_relation"] == "lower than best valid maximum"
    assert criteria["SELECT:3"]["price_relation"] == "exceeds requested maximum"


def test_constraint_router_waits_for_result_filters_instead_of_finishing():
    body = _body({"WAIT": "wait", "DONE": "done", "BLOCKED": "blocked"})
    routed, retained = make_constraint_request(body, {"constraints": {"nonstop": True}})
    assert retained == {"WAIT", "BLOCKED"}
    criteria = routed["questions"][QUESTION_ID]["criteria"]
    assert {candidate["candidate"] for candidate in criteria.values()} == {"wait", "blocked"}
    assert all("wait for flight results" in candidate["stage"] for candidate in criteria.values())


def test_constraint_router_marks_requested_stop_option():
    body = _body(
        {
            "CLICK:1": "click radio Any number of stops",
            "CLICK:2": "click radio Nonstop only",
            "CLICK:3": "click radio 1 stop or fewer",
            "CLICK:4": "click button Close dialog",
        },
        elements=({"role": "button", "label": "Stops, Not selected"},),
    )
    routed, retained = make_constraint_request(body, {"constraints": {"nonstop": True}})
    assert retained == {"CLICK:1", "CLICK:2", "CLICK:3"}
    criteria = routed["questions"][QUESTION_ID]["criteria"]
    assert criteria["CLICK:2"]["stop_relation"] == "requested exact stop option"
    assert criteria["CLICK:1"]["stop_relation"] == "different stop option"


def test_constraint_router_marks_requested_airline():
    body = _body(
        {
            "CLICK:1": "click button KLM only",
            "CLICK:2": "click button Lufthansa only",
            "CLICK:3": "click button SWISS only",
            "CLICK:4": "click button Close dialog",
        },
        elements=(
            {"role": "button", "label": "Airlines, Not selected"},
            {"role": "button", "label": "KLM only"},
            {"role": "button", "label": "Lufthansa only"},
            {"role": "button", "label": "SWISS only"},
        ),
    )
    routed, retained = make_constraint_request(body, {"constraints": {"airline": "Lufthansa"}})
    assert retained == {"CLICK:1", "CLICK:2", "CLICK:3"}
    criteria = routed["questions"][EXTENDED_QUESTION_ID]["criteria"]
    assert criteria["CLICK:2"]["airline_relation"] == "requested exact airline"
    assert criteria["CLICK:1"]["airline_relation"] == "different airline or alliance"


def test_constraint_router_marks_requested_filter_category_for_airline():
    body = _body(
        {
            "CLICK:1": "click button Stops, Not selected",
            "CLICK:2": "click button Airlines, Not selected",
            "CLICK:3": "click button Price, Not selected",
        },
        elements=(
            {"role": "button", "label": "Stops, Not selected"},
            {"role": "button", "label": "Airlines, Not selected"},
            {"role": "button", "label": "Price, Not selected"},
        ),
    )
    routed, retained = make_constraint_request(body, {"constraints": {"airline": "Lufthansa"}})
    assert retained == {"CLICK:1", "CLICK:2", "CLICK:3"}
    criteria = routed["questions"][EXTENDED_QUESTION_ID]["criteria"]
    assert criteria["CLICK:2"]["filter_relation"] == "requested filter category"
    assert criteria["CLICK:1"]["filter_relation"] == "different filter category"


def test_constraint_router_closes_selected_airline_dialog():
    body = _body(
        {
            "CLICK:1": "click button KLM only",
            "CLICK:2": "click button Lufthansa only",
            "CLICK:3": "click button Close dialog",
        },
        elements=(
            {"role": "button", "label": "Airlines, Not selected"},
            {"role": "button", "label": "KLM only", "checked": "false"},
            {"role": "button", "label": "Lufthansa only", "checked": "true"},
        ),
    )
    routed, retained = make_constraint_request(body, {"constraints": {"airline": "Lufthansa"}})
    assert retained == {"CLICK:3"}
    candidate = routed["questions"][EXTENDED_QUESTION_ID]["criteria"]["CLICK:3"]
    assert "close airline dialog" in candidate["stage"]


def test_constraint_router_opens_and_increments_carry_on_bags():
    body = _body(
        {
            "CLICK:1": "click button Stops, Not selected",
            "CLICK:2": "click button Bags, Not selected",
            "CLICK:3": "click button Price, Not selected",
        },
        elements=(
            {"role": "button", "label": "Stops, Not selected"},
            {"role": "button", "label": "Bags, Not selected"},
            {"role": "button", "label": "Price, Not selected"},
        ),
    )
    routed, retained = make_constraint_request(
        body, {"constraints": {"carry_on_bags": 1}}
    )
    assert retained == {"CLICK:1", "CLICK:2", "CLICK:3"}
    criteria = routed["questions"][EXTENDED_QUESTION_ID]["criteria"]
    assert criteria["CLICK:2"]["filter_relation"] == "requested filter category"

    body = _body(
        {
            "CLICK:1": "click button Remove carry-on bag",
            "CLICK:2": "click button Add carry-on bag",
            "CLICK:3": "click button Close dialog",
        }
    )
    body["state"]["page"]["text"] = "Bags 0 carry-on bags selected"
    routed, retained = make_constraint_request(
        body, {"constraints": {"carry_on_bags": 1}}
    )
    assert retained == {"CLICK:2"}
    candidate = routed["questions"][EXTENDED_QUESTION_ID]["criteria"]["CLICK:2"]
    assert "increase carry-on bag count" in candidate["stage"]


def test_constraint_router_closes_satisfied_carry_on_bag_dialog():
    body = _body(
        {
            "CLICK:1": "click button Remove carry-on bag",
            "CLICK:2": "click button Add carry-on bag",
            "CLICK:3": "click button Close dialog",
        }
    )
    body["state"]["page"]["text"] = "Bags 1 carry-on bag selected"
    routed, retained = make_constraint_request(
        body, {"constraints": {"carry_on_bags": 1}}
    )
    assert retained == {"CLICK:3"}
    candidate = routed["questions"][EXTENDED_QUESTION_ID]["criteria"]["CLICK:3"]
    assert "close bag dialog" in candidate["stage"]


def test_constraint_router_closes_unrequested_bag_dialog_without_key_error():
    body = _body(
        {
            "CLICK:1": "click button Add carry-on bag",
            "CLICK:2": "click button Close dialog",
        }
    )
    body["state"]["page"]["text"] = "Bags 0 carry-on bags selected"
    routed, retained = make_constraint_request(body, {"constraints": {"nonstop": True}})
    assert retained == {"CLICK:2"}
    candidate = routed["questions"][QUESTION_ID]["criteria"]["CLICK:2"]
    assert candidate["stage"] == "close unrelated bag dialog"


def test_constraint_router_selects_latest_departure_boundary():
    body = _body(
        {
            "SELECT:1": "select Latest departure → 12:00 AM [hour 0]",
            "SELECT:2": "select Latest departure → 12:00 PM [hour 12]",
            "SELECT:3": "select Latest departure → 6:00 PM [hour 18]",
            "CLICK:4": "click button Close dialog",
        },
        elements=(
            {
                "role": "slider",
                "label": "Latest departure → 12:00 PM [hour 12]",
                "current_value": "24",
            },
        ),
    )
    routed, retained = make_constraint_request(
        body, {"constraints": {"departure_before_hour": 12}}
    )
    assert retained == {"SELECT:1", "SELECT:2", "SELECT:3"}
    criteria = routed["questions"][EXTENDED_QUESTION_ID]["criteria"]
    assert "requested_carry_on_bags" in criteria["SELECT:2"]["status"]
    assert "requested_departure_before_hour" in criteria["SELECT:2"]["status"]
    assert criteria["SELECT:2"]["departure_time_relation"] == (
        "requested exact latest departure boundary"
    )
    assert criteria["SELECT:3"]["departure_time_relation"] == (
        "later than requested latest departure boundary"
    )


def test_constraint_router_closes_satisfied_times_dialog():
    body = _body(
        {
            "SELECT:1": "select Latest departure → 12:00 PM [hour 12]",
            "CLICK:2": "click button Close dialog",
        },
        elements=(
            {
                "role": "slider",
                "label": "Latest departure → 12:00 PM [hour 12]",
                "current_value": "12",
            },
        ),
    )
    routed, retained = make_constraint_request(
        body, {"constraints": {"departure_before_hour": 12}}
    )
    assert retained == {"CLICK:2"}
    candidate = routed["questions"][EXTENDED_QUESTION_ID]["criteria"]["CLICK:2"]
    assert "close times dialog" in candidate["stage"]


def test_constraint_router_exposes_reload_for_observed_results_error():
    body = _body(
        {
            "CLICK:1": "click button Reload",
            "WAIT": "wait",
            "BLOCKED": "blocked",
        },
        elements=(
            {"role": "button", "label": "up to $500, Price, Selected"},
            {"role": "button", "label": "Reload"},
        ),
    )
    body["state"]["page"]["results_error"] = True
    routed, retained = make_constraint_request(body, {"constraints": {"max_price_usd": 500}})
    assert retained == {"CLICK:1"}
    candidate = routed["questions"][QUESTION_ID]["criteria"]["CLICK:1"]
    assert "observed Google results error" in candidate["stage"]


def test_constraint_dataset_uses_disjoint_price_thresholds_and_live_action_text(tmp_path):
    manifest = build(tmp_path, copies=2)
    assert set(TRAIN_PRICES).isdisjoint(TEST_PRICES)
    assert manifest["eval_split_opened"] is False
    train = [json.loads(line) for line in (tmp_path / "train.jsonl").read_text().splitlines()]
    assert len(train) == manifest["train_rows"]
    for row in train:
        questions = json.loads(row["questions"])
        gold = json.loads(row["gold"])[QUESTION_ID]["label"]
        criteria = questions[QUESTION_ID]["criteria"]
        assert gold in criteria
        candidate = criteria[gold]["candidate"]
        assert "select slider Maximum price" not in candidate


def test_extended_constraint_dataset_holds_out_airline_names(tmp_path):
    manifest = build_extended(tmp_path, copies=1)
    assert set(TRAIN_AIRLINES).isdisjoint(TEST_AIRLINES)
    assert manifest["eval_split_opened"] is False
    test_rows = [
        json.loads(line) for line in (tmp_path / "test.jsonl").read_text().splitlines()
    ]
    airline_rows = [
        row for row in test_rows if row["source"] == "synthetic_flight_airline_hard_negatives"
    ]
    assert airline_rows
    select_rows = [row for row in airline_rows if ":select_airline:" in row["task_id"]]
    assert select_rows
    for row in select_rows:
        questions = json.loads(row["questions"])
        gold = json.loads(row["gold"])
        assert set(questions) == {EXTENDED_QUESTION_ID}
        assert set(gold) == {EXTENDED_QUESTION_ID}
        label = gold[EXTENDED_QUESTION_ID]["label"]
        assert questions[EXTENDED_QUESTION_ID]["criteria"][label][
            "airline_relation"
        ] == "requested exact airline"


def test_time_dataset_holds_out_live_probe_hours_and_marks_exact_boundary(tmp_path):
    manifest = build_time(tmp_path, copies=1)
    assert set(TRAIN_HOURS).isdisjoint(TEST_HOURS)
    assert set(LIVE_PROBE_HOURS).isdisjoint(TRAIN_HOURS)
    assert set(LIVE_PROBE_HOURS).isdisjoint(TEST_HOURS)
    assert manifest["eval_split_opened"] is False
    rows = [json.loads(line) for line in (tmp_path / "test.jsonl").read_text().splitlines()]
    time_rows = [
        row
        for row in rows
        if row["source"] == "synthetic_flight_time_boundary_hard_negatives"
        and ":select_time:" in row["task_id"]
    ]
    assert time_rows
    for row in time_rows:
        questions = json.loads(row["questions"])
        gold = json.loads(row["gold"])[EXTENDED_QUESTION_ID]["label"]
        assert questions[EXTENDED_QUESTION_ID]["criteria"][gold][
            "departure_time_relation"
        ] == "requested exact latest departure boundary"


def test_constraint_verifier_requires_active_filters_and_filtered_cards():
    task = {
        "origin": "Porto",
        "destination": "Geneva",
        "date": "2026-11-18",
        "constraints": {"nonstop": True, "max_price_usd": 500},
    }
    page = {
        "url": "https://www.google.com/travel/flights/search?test=1",
        "text": "Porto Geneva Wed, Nov 18 2026 Top flights",
        "actions": [
            {"label": "Nonstop, Stops, Selected"},
            {"label": "up to $500, Price, Selected"},
            {
                "label": (
                    "From 320 US dollars. Nonstop flight with Test Air. Leaves Porto and arrives "
                    "in Geneva on Wednesday, November 18. Select flight"
                )
            },
        ],
    }
    result = verify(page, task, [])
    assert result["checks"]["nonstop_filter_active"]
    assert result["checks"]["visible_results_nonstop"]
    assert result["checks"]["price_filter_active"]
    assert result["checks"]["visible_results_within_price"]


def test_constraint_verifier_accepts_route_specific_step_below_request():
    task = {
        "origin": "Porto",
        "destination": "Geneva",
        "date": "2026-11-18",
        "constraints": {"max_price_usd": 500},
    }
    page = {
        "url": "https://www.google.com/travel/flights/search?test=1",
        "text": "Porto Geneva Wed, Nov 18 2026 Top flights",
        "actions": [
            {"label": "up to $480, Price, Selected"},
            {
                "label": (
                    "From 320 US dollars. Nonstop flight with Test Air. Leaves Porto and arrives "
                    "in Geneva on Wednesday, November 18. Select flight"
                )
            },
        ],
    }
    result = verify(page, task, [])
    assert result["checks"]["price_filter_active"]


def test_constraint_verifier_requires_requested_airline():
    task = {
        "origin": "Porto",
        "destination": "Geneva",
        "date": "2026-12-08",
        "constraints": {"airline": "KLM"},
    }
    page = {
        "url": "https://www.google.com/travel/flights/search?test=1",
        "text": "Porto Geneva Tue, Dec 8 2026 Top flights",
        "actions": [
            {"label": "KLM, Airlines, Selected"},
            {
                "label": (
                    "From 320 US dollars. Nonstop flight with KLM. Leaves Porto and arrives "
                    "in Geneva on Tuesday, December 8. Select flight"
                )
            },
        ],
    }
    result = verify(page, task, [])
    assert result["checks"]["airline_filter_active"]
    assert result["checks"]["visible_results_requested_airline"]


def test_constraint_verifier_requires_requested_carry_on_count():
    task = {
        "origin": "Porto",
        "destination": "Geneva",
        "date": "2026-12-08",
        "constraints": {"carry_on_bags": 1},
    }
    page = {
        "url": "https://www.google.com/travel/flights/search?test=1",
        "text": "Porto Geneva Tue, Dec 8 2026 Top flights",
        "actions": [
            {"label": "1 carry-on bag, Bags, Selected"},
            {
                "label": (
                    "From 320 US dollars. Nonstop flight with Test Air. Leaves Porto and arrives "
                    "in Geneva on Tuesday, December 8. Select flight"
                )
            },
        ],
    }
    result = verify(page, task, [])
    assert result["checks"]["carry_on_bag_filter_active"]


def test_constraint_verifier_requires_departures_within_time_boundary():
    task = {
        "origin": "Porto",
        "destination": "Geneva",
        "date": "2026-12-08",
        "constraints": {"departure_before_hour": 12},
    }
    page = {
        "url": "https://www.google.com/travel/flights/search?test=1",
        "text": "Porto Geneva Tue, Dec 8 2026 Top flights",
        "actions": [
            {"label": "12:00 AM – 12:00 PM, Times, Selected"},
            {
                "label": (
                    "From 320 US dollars. Nonstop flight with Test Air. Leaves Porto Airport "
                    "at 11:30 AM on Tuesday, December 8 and arrives in Geneva. Select flight"
                )
            },
        ],
    }
    result = verify(page, task, [])
    assert result["checks"]["departure_time_filter_active"]
    assert result["checks"]["visible_results_depart_before"]
