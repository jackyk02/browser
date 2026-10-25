import json

from experiments.browser_eval.build_sort_focus import build


def _step(step: int, criteria: dict, choice: str) -> dict:
    operation, _, target = choice.partition(":")
    return {
        "step": step,
        "model_request": {
            "state": {"page": {"url": "https://www.google.com/travel/flights/search"}},
            "questions": {
                "action": {
                    "criteria": criteria,
                    "instructions": {
                        "goal": "Sort the visible results from lowest to highest price."
                    },
                }
            },
        },
        "selected_discrete_action": {
            "operation": operation,
            "target": target or None,
        },
    }


def test_build_keeps_verified_menu_open_and_price_correction(tmp_path):
    closed = {
        "CLICK:35": "click button Sorted by top flights, Change sort order.",
        "DONE": "done",
    }
    opened = {
        **closed,
        "CLICK:37": "click menuitemradio Top flights",
        "CLICK:38": "click menuitemradio Price",
    }
    sorted_by_price = {
        "CLICK:35": "click button Sorted by price, Change sort order.",
        "DONE": "done",
    }
    trace = tmp_path / "route.json"
    trace.write_text(
        json.dumps(
            {
                "success": False,
                "model": {"name": "sort-model"},
                "trajectory": [
                    _step(0, closed, "CLICK:35"),
                    _step(1, opened, "CLICK:35"),
                    _step(2, sorted_by_price, "CLICK:35"),
                ],
            }
        )
    )
    output = tmp_path / "focus.jsonl"

    manifest = build([trace], output)
    rows = [json.loads(line) for line in output.read_text().splitlines()]

    assert manifest["rows"] == 3
    assert {row["augmentation"] for row in rows} == {
        "observed_sort_verified_menu_open",
        "observed_sort_full_candidate_correction",
    }
    assert {json.loads(row["gold"])["action"]["label"] for row in rows} == {
        "CLICK:35",
        "CLICK:38",
        "DONE",
    }
