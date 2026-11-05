import json

from experiments.google_lodging.build_navigation_dataset import QUESTION_ID, build


def test_navigation_dataset_has_balanced_hard_directions_and_disjoint_splits(tmp_path):
    summary = build(tmp_path, copies=1)
    train = [json.loads(line) for line in (tmp_path / "train.jsonl").read_text().splitlines()]
    test = [json.loads(line) for line in (tmp_path / "test.jsonl").read_text().splitlines()]
    assert summary["question_id"] == QUESTION_ID
    assert {row["id"] for row in train}.isdisjoint({row["id"] for row in test})
    for rows in (train, test):
        labels = {json.loads(row["gold"])[QUESTION_ID]["label"] for row in rows}
        assert labels == {"next_month", "previous_month"}
        for row in rows:
            question = json.loads(row["questions"])[QUESTION_ID]
            assert set(question["criteria"]) == {
                "next_month",
                "previous_month",
                "confirm",
                "wait",
            }


def test_navigation_dataset_excludes_observed_live_failure_origin(tmp_path):
    build(tmp_path, copies=1)
    text = (tmp_path / "train.jsonl").read_text() + (tmp_path / "test.jsonl").read_text()
    assert '"visible_date_min":"2026-10-01"' not in text
    assert '"requested_date":"2027-08-04"' not in text
    assert '"requested_date":"2027-08-18"' not in text
