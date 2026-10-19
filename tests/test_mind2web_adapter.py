import json

from experiments.mind2web.adapter import compact_task, task_to_choice_rows
from experiments.mind2web.build_cotrain_dataset import _balance_operations, _heldout_website
from experiments.mind2web.evaluate_offline import _aggregate
from experiments.mind2web.fetch_sample import offsets


def _candidate(node_id, tag, **attrs):
    return {
        "backend_node_id": str(node_id),
        "tag": tag,
        "attributes": json.dumps({"backend_node_id": str(node_id), **attrs}),
    }


def test_compact_task_keeps_ground_truth_and_real_same_page_negatives():
    row = {
        "website": "example",
        "domain": "Travel",
        "subdomain": "Flights",
        "annotation_id": "task-1",
        "confirmed_task": "Enter Boston as the origin",
        "action_reprs": ["[textbox] Leaving from -> TYPE: Boston"],
        "actions": [{
            "action_uid": "step-1",
            "cleaned_html": (
                '<html backend_node_id="1"><body backend_node_id="2">'
                '<input backend_node_id="10" placeholder="Leaving from"/>'
                '<input backend_node_id="11" placeholder="Going to"/>'
                '<button backend_node_id="12">Search flights</button>'
                '</body></html>'
            ),
            "operation": {"op": "TYPE", "original_op": "TYPE", "value": "Boston"},
            "pos_candidates": [{
                **_candidate(10, "input", placeholder="Leaving from"),
                "is_original_target": True,
            }],
            "neg_candidates": [
                _candidate(11, "input", placeholder="Going to"),
                _candidate(12, "button"),
            ],
        }],
    }
    task = compact_task(row)
    assert task["actions"][0]["positive"]["description"] == "input Leaving from"
    assert {item["backend_node_id"] for item in task["actions"][0]["negatives"]} == {"11"}
    choice = task_to_choice_rows(task)[0]
    criteria = json.loads(choice["questions"])["action"]["criteria"]
    assert choice["mind2web_operation"] == "TYPE_TEXT"
    assert json.loads(choice["gold"])["action"]["label"] == "TYPE_TEXT:10"
    assert "TYPE_TEXT:11" in criteria
    assert "CLICK:10" in criteria
    assert all(not key.startswith("TYPE_TEXT:12") for key in criteria)
    assert {"WAIT", "DONE", "BLOCKED"} <= set(criteria)


def test_sampling_offsets_cover_both_ends_without_duplicates():
    result = offsets(1009, 10, 20)
    assert result[0] == 0
    assert result[-1] == 989
    assert len(result) == len(set(result)) == 10


def test_website_split_is_deterministic():
    assert _heldout_website("some-site") == _heldout_website("some-site")
    assert _heldout_website("some-site") == _heldout_website("SOME-SITE")


def test_offline_aggregate_reports_task_exact_separately():
    rows = [
        {"task_id": "a", "correct": True, "server_ms": 1},
        {"task_id": "a", "correct": False, "server_ms": 3},
        {"task_id": "b", "correct": True, "server_ms": 2},
    ]
    result = _aggregate(rows)
    assert result["accuracy"] == 2 / 3
    assert result["task_exact"] == 1 / 2


def test_operation_balance_only_repeats_scarce_training_rows():
    rows = [
        {"id": "c1", "mind2web_operation": "CLICK"},
        {"id": "c2", "mind2web_operation": "CLICK"},
        {"id": "t1", "mind2web_operation": "TYPE_TEXT"},
    ]
    result = _balance_operations(rows, 2)
    assert [row["mind2web_operation"] for row in result].count("CLICK") == 2
    assert [row["mind2web_operation"] for row in result].count("TYPE_TEXT") == 2
    assert len({row["id"] for row in result}) == len(result)
