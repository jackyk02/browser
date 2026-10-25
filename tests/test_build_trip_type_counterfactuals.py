from __future__ import annotations

import json

from experiments.browser_eval.build_trip_type_counterfactuals import build


def _row(*, expanded: bool) -> dict:
    criteria = {
        "CLICK:1": "click combobox Change ticket type. Round trip",
        "TYPE_TEXT:4": "type text into combobox Where from?",
    }
    elements = [
        {
            "role": "combobox",
            "label": "Change ticket type. Round trip",
            "value": "Round trip",
            "expanded": str(expanded).lower(),
        }
    ]
    if expanded:
        criteria = {
            "CLICK:2": "click option Round trip",
            "CLICK:3": "click option One way",
        }
        elements.extend(
            [
                {"role": "option", "label": "Round trip", "value": "0"},
                {"role": "option", "label": "One way", "value": "0"},
            ]
        )
    goal = (
        "Find one-way flights from Copenhagen to Rome on March 4, 2027, for one "
        "adult in economy. Stop when matching flight options are visible. Do not "
        "select or book a flight."
    )
    return {
        "id": f"source-{expanded}",
        "workflow": "all",
        "state": json.dumps({"elements": elements}),
        "questions": json.dumps(
            {
                "action": {
                    "type": "choice",
                    "criteria": criteria,
                    "instructions": {"goal": goal, "rules": "Advance the goal."},
                }
            }
        ),
        "gold": json.dumps({"action": {"label": "CLICK:3"}}),
        "task_id": "source-task",
        "trajectory_id": "source-task",
        "step_idx": int(expanded),
    }


def test_pairs_identical_states_with_opposite_goals(tmp_path) -> None:
    source = tmp_path / "source.jsonl"
    source.write_text("".join(json.dumps(_row(expanded=value)) + "\n" for value in (False, True)))
    output = tmp_path / "paired.jsonl"

    manifest = build(source, output)
    rows = [json.loads(line) for line in output.read_text().splitlines()]

    assert manifest["rows"] == 4
    assert manifest["groups"] == 2
    assert len({row["state"] for row in rows}) == 2
    assert all(sum(other["id"] == row["id"] for other in rows) == 2 for row in rows)

    closed = [row for row in rows if row["step_idx"] == 0]
    closed_by_type = {
        row["counterfactual"]["desired_ticket_type"]: json.loads(row["gold"])[
            "action"
        ]["label"]
        for row in closed
    }
    assert closed_by_type == {"One way": "CLICK:1", "Round trip": "TYPE_TEXT:4"}

    menu = [row for row in rows if row["step_idx"] == 1]
    menu_by_type = {
        row["counterfactual"]["desired_ticket_type"]: json.loads(row["gold"])[
            "action"
        ]["label"]
        for row in menu
    }
    assert menu_by_type == {"One way": "CLICK:3", "Round trip": "CLICK:2"}

    goals = [
        json.loads(row["questions"])["action"]["instructions"]["goal"] for row in rows
    ]
    assert any("one-way flights" in goal for goal in goals)
    assert any(
        "round-trip flights" in goal and "returning on March 9, 2027" in goal
        for goal in goals
    )
