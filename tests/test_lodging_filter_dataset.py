import json

from experiments.google_lodging.build_filter_dataset import (
    FILTER_QUESTION_ID,
    TEST_REQUESTS,
    TRAIN_REQUESTS,
    build,
)


def _requested_value(row: dict) -> str:
    state = json.loads(row["state"])
    return state["pending_filter"]["value"]


def test_filter_dataset_holds_live_probe_values_out_as_requested_labels(tmp_path):
    summary = build(tmp_path, copies=1)
    train = [json.loads(line) for line in (tmp_path / "train.jsonl").read_text().splitlines()]
    test = [json.loads(line) for line in (tmp_path / "test.jsonl").read_text().splitlines()]

    assert summary["question_id"] == FILTER_QUESTION_ID
    assert {row["id"] for row in train}.isdisjoint({row["id"] for row in test})
    assert {_requested_value(row) for row in train} == {
        value for values in TRAIN_REQUESTS.values() for value in values
    }
    assert {_requested_value(row) for row in test} == {
        value for values in TEST_REQUESTS.values() for value in values
    }


def test_filter_dataset_uses_exact_options_and_same_category_hard_negatives(tmp_path):
    build(tmp_path, copies=1)
    rows = [
        json.loads(line) for line in (tmp_path / "test.jsonl").read_text().splitlines()
    ]
    for row in rows:
        question = json.loads(row["questions"])[FILTER_QUESTION_ID]
        gold = json.loads(row["gold"])[FILTER_QUESTION_ID]["label"]
        selected = question["criteria"][gold]
        assert (
            "requested exact filter option" in selected
            or "opens requested filter category" in selected
        )
        assert any("different filter option" in value for value in question["criteria"].values())
