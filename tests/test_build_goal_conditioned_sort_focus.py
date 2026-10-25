import json

from experiments.browser_eval.build_goal_conditioned_sort_focus import build
from experiments.browser_eval.stable_flight_state import goal_condition_sort_body


def _body(goal: str) -> dict:
    return {
        "state": {"page": {"url": "https://www.google.com/travel/flights/search"}},
        "questions": {
            "action": {
                "criteria": {
                    "CLICK:1": "click button Sorted by top flights, Change sort order.",
                    "DONE": "done",
                },
                "instructions": {"goal": goal},
            }
        },
    }


def test_goal_condition_sort_body_only_changes_price_sort_states():
    conditioned = goal_condition_sort_body(
        _body("Sort the visible results from lowest to highest price.")
    )
    assert conditioned["questions"]["action"]["criteria"]["CLICK:1"] == {
        "goal": "Sort the visible results from lowest to highest price.",
        "sort_status": "price sort menu closed",
        "candidate": "click button Sorted by top flights, Change sort order.",
    }
    assert goal_condition_sort_body(_body("Find a flight.")) == _body("Find a flight.")


def test_goal_condition_sort_body_distinguishes_open_and_finished_states():
    goal = "Sort the visible results from lowest to highest price."
    menu = _body(goal)
    menu["questions"]["action"]["criteria"] = {
        "CLICK:7": "click menuitemradio Price",
        "CLICK:8": "click menuitemradio Top flights",
        "DONE": "done",
    }
    conditioned_menu = goal_condition_sort_body(menu)
    assert conditioned_menu["questions"]["action"]["criteria"]["CLICK:7"] == {
        "goal": goal,
        "sort_status": "price sort menu open",
        "candidate": "click menuitemradio Price",
    }

    finished = _body(goal)
    finished["questions"]["action"]["criteria"] = {
        "CLICK:1": "click button Sorted by price, Change sort order.",
        "DONE": "done",
    }
    conditioned_finished = goal_condition_sort_body(finished)
    assert conditioned_finished["questions"]["action"]["criteria"]["DONE"] == {
        "goal": goal,
        "sort_status": "already sorted by price",
        "candidate": "done",
    }


def test_build_conditions_every_focus_row(tmp_path):
    body = _body("Sort the visible results from lowest to highest price.")
    row = {
        "id": "sort:1",
        "task_id": "sort-task",
        "step_idx": 0,
        "state": json.dumps(body["state"]),
        "questions": json.dumps(body["questions"]),
        "gold": json.dumps({"action": {"label": "CLICK:1"}}),
    }
    source = tmp_path / "source.jsonl"
    source.write_text(json.dumps(row) + "\n")
    output = tmp_path / "conditioned.jsonl"

    manifest = build(source, output)
    written = json.loads(output.read_text())

    assert manifest["conditioned_rows"] == 1
    assert written["representation"] == "goal_conditioned_sort_candidate_v2_status"
