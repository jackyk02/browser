from __future__ import annotations

import json

from experiments.browser_eval.build_goal_conditioned_trip_type_dataset import build


def _row(row_id: str, ticket: bool) -> dict:
    criteria = {
        "CLICK:1": "click combobox Change ticket type. Round trip",
        "TYPE_TEXT:4": "type text into combobox Where from?",
    } if ticket else {"CLICK:8": "click button Search", "WAIT": "wait"}
    return {
        "id": row_id,
        "task_id": row_id,
        "state": json.dumps(
            {
                "page": {"text": "Flights"},
                "elements": [
                    *(
                        [
                            {
                                "label": "Change ticket type. Round trip",
                                "value": "Round trip",
                            }
                        ]
                        if ticket
                        else []
                    ),
                    {"label": "Where from?", "value": "" if ticket else "Zurich"}
                ],
            }
        ),
        "questions": json.dumps(
            {
                "action": {
                    "type": "choice",
                    "criteria": criteria,
                    "instructions": {"goal": "Find one-way flights from A to B"},
                }
            }
        ),
        "gold": json.dumps({"action": {"label": next(iter(criteria))}}),
        "step_idx": 0,
    }


def _write(path, rows) -> None:
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))


def test_conditions_only_ticket_type_states(tmp_path) -> None:
    base = tmp_path / "base"
    base.mkdir()
    _write(base / "train.jsonl", [_row("ticket", True), _row("search", False)])
    _write(base / "test.jsonl", [_row("heldout", True)])

    manifest = build(base, tmp_path / "output")
    train = [
        json.loads(line)
        for line in (tmp_path / "output/train.jsonl").read_text().splitlines()
    ]
    ticket_question = json.loads(train[0]["questions"])["action"]
    search_question = json.loads(train[1]["questions"])["action"]

    assert manifest["conditioned_train_rows"] == 1
    assert ticket_question["criteria"]["CLICK:1"] == {
        "goal": "Find one-way flights from A to B",
        "candidate": "click combobox Change ticket type. Round trip",
    }
    assert search_question["criteria"]["CLICK:8"] == "click button Search"
