import json

from experiments.browser_eval.build_trip_type_progression_focus import build, classify


def _row(row_id: str, requested: str, current: str, candidate: str) -> dict:
    label = "ACTION:1"
    return {
        "id": row_id,
        "task_id": f"task-{row_id}",
        "state": json.dumps(
            {
                "elements": [
                    {
                        "role": "combobox",
                        "label": f"Change ticket type. {current}",
                        "value": current,
                    }
                ]
            }
        ),
        "questions": json.dumps(
            {
                "action": {
                    "criteria": {label: candidate},
                    "instructions": {
                        "goal": f"Find {requested} flights from A to B."
                    },
                }
            }
        ),
        "gold": json.dumps({"action": {"label": label}}),
    }


def test_classify_requires_satisfied_ticket_type():
    matched = _row(
        "round", "round-trip", "Round trip", "type text into combobox Where to?"
    )
    mismatched = _row(
        "wrong", "round-trip", "One way", "type text into combobox Where to?"
    )
    assert classify(matched) == ("Round trip", "type_destination")
    assert classify(mismatched) is None


def test_build_balances_each_stage(tmp_path):
    source = tmp_path / "train.jsonl"
    rows = [
        _row("ow-1", "one-way", "One way", "click button Search"),
        _row("ow-1", "one-way", "One way", "click button Search"),
        _row("ow-2", "one-way", "One way", "click button Search"),
        _row("rt-1", "round-trip", "Round trip", "click button Search"),
        _row("ow-origin", "one-way", "One way", "type text into combobox Where from?"),
        _row("rt-origin", "round-trip", "Round trip", "type text into combobox Where from?"),
    ]
    source.write_text("".join(json.dumps(row) + "\n" for row in rows))
    output = tmp_path / "focus.jsonl"
    manifest = build(source, output, seed=1, max_each_per_stage=8)
    selected = [json.loads(line) for line in output.read_text().splitlines()]

    assert manifest["rows"] == 4
    assert {row["id"] for row in selected} >= {"rt-1", "rt-origin"}
    assert manifest["stages"]["search"]["selected_each"] == 1
    assert manifest["stages"]["type_origin"]["selected_each"] == 1
