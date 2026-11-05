import json

from experiments.google_lodging.build_exact_date_dataset import QUESTION_ID, build


def test_exact_date_dataset_is_year_disjoint_and_has_adjacent_hard_negatives(tmp_path):
    summary = build(tmp_path, copies=1)
    train = [json.loads(line) for line in (tmp_path / "train.jsonl").read_text().splitlines()]
    test = [json.loads(line) for line in (tmp_path / "test.jsonl").read_text().splitlines()]
    assert summary["question_id"] == QUESTION_ID
    assert {row["id"] for row in train}.isdisjoint({row["id"] for row in test})
    assert all("2027-" not in row["state"] + row["questions"] for row in [*train, *test])
    assert all("2029-" not in row["state"] + row["questions"] for row in train)
    assert all(int(json.loads(row["state"])["requested_date"][:4]) >= 2028 for row in test)
    for row in [train[0], test[0]]:
        requested = json.loads(row["state"])["requested_date"]
        question = json.loads(row["questions"])[QUESTION_ID]
        gold = json.loads(row["gold"])[QUESTION_ID]["label"]
        assert question["criteria"][gold] == f"date: {requested}"
        assert len(question["criteria"]) >= 62


def test_exact_date_dataset_sizes_are_stable(tmp_path):
    summary = build(tmp_path, copies=2)
    assert summary["train_unique_rows"] == 288
    assert summary["train_rows"] == 576
    assert summary["test_rows"] == 96
