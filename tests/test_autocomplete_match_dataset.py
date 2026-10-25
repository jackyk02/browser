import json

from experiments.browser_eval.build_autocomplete_match_dataset import transform_row
from experiments.browser_eval.stable_flight_state import annotate_autocomplete_match_body


def _body():
    return {
        "state": {
            "elements": [
                {
                    "role": "combobox",
                    "label": "Where to?",
                    "value": "Oslo",
                    "expanded": "true",
                }
            ]
        },
        "questions": {
            "action": {
                "criteria": {
                    "CLICK:3": "click option Oslo, Norway | occurrence 1 of 2",
                    "CLICK:5": "click option airport OSL",
                    "CLICK:6": "click option Oslofjord, Norway",
                    "CLICK:8": "click option Oslob, Philippines",
                    "CLICK:11": "click option Oslo, Norway | occurrence 2 of 2",
                    "WAIT": "wait",
                }
            }
        },
    }


def test_autocomplete_relation_tags_do_not_change_candidate_ids():
    result = annotate_autocomplete_match_body(_body())
    criteria = result["questions"]["action"]["criteria"]
    assert list(criteria) == [
        "CLICK:3", "CLICK:5", "CLICK:6", "CLICK:8", "CLICK:11", "WAIT"
    ]
    assert criteria["CLICK:3"]["typed_query_relation"] == "first exact"
    assert criteria["CLICK:5"]["typed_query_relation"] == "different"
    assert criteria["CLICK:6"]["typed_query_relation"] == "longer prefix"
    assert criteria["CLICK:8"]["typed_query_relation"] == "longer prefix"
    assert criteria["CLICK:11"]["typed_query_relation"] == "later exact"
    assert criteria["WAIT"] == "wait"


def test_iata_query_matches_airport_code():
    body = _body()
    body["state"]["elements"][0]["value"] = "OSL"
    result = annotate_autocomplete_match_body(body)
    criteria = result["questions"]["action"]["criteria"]
    assert criteria["CLICK:5"]["typed_query_relation"] == "first exact"


def test_dataset_transform_preserves_gold_label():
    body = _body()
    row = {
        "id": "example",
        "task_id": "train-example",
        "state": json.dumps(body["state"]),
        "questions": json.dumps(body["questions"]),
        "gold": json.dumps({"action": {"label": "CLICK:3"}}),
    }
    transformed, changed = transform_row(row)
    assert changed is True
    assert transformed["gold"] == row["gold"]
    assert json.loads(transformed["questions"])["action"]["criteria"]["CLICK:3"][
        "typed_query_relation"
    ] == "first exact"


def test_mode_transform_renames_question_and_gold_together():
    body = _body()
    row = {
        "id": "example",
        "task_id": "train-example",
        "state": json.dumps(body["state"]),
        "questions": json.dumps(body["questions"]),
        "gold": json.dumps({"action": {"label": "CLICK:3"}}),
    }
    transformed, changed = transform_row(row, mode_question=True)
    assert changed is True
    assert set(json.loads(transformed["questions"])) == {"autocomplete_action"}
    assert json.loads(transformed["gold"]) == {
        "autocomplete_action": {"label": "CLICK:3"}
    }
    assert json.loads(transformed["questions"])["autocomplete_action"]["criteria"][
        "CLICK:3"
    ] == "click autocomplete option | typed query relation: first exact"
