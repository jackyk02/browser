from __future__ import annotations

import json

import pytest

from experiments.browser_eval.build_grouped_focus_curriculum import build


def _row(row_id: str, task_id: str, state: str) -> dict:
    return {
        "id": row_id,
        "task_id": task_id,
        "state": state,
        "questions": '{"action":{"type":"choice","criteria":{"a":"A","b":"B"}}}',
        "gold": '{"action":{"label":"a"}}',
    }


def _write(path, rows) -> None:
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))


def test_repeats_share_ids_and_preserve_holdout(tmp_path) -> None:
    base = tmp_path / "base"
    base.mkdir()
    _write(base / "train.jsonl", [_row("base", "train-task", "base")])
    _write(base / "test.jsonl", [_row("test", "test-task", "test")])
    focus = tmp_path / "focus.jsonl"
    _write(focus, [_row("focus", "focus-task", "focus")])

    output = tmp_path / "output"
    manifest = build(base, focus, output, copies=3)
    rows = [json.loads(line) for line in (output / "all/train.jsonl").read_text().splitlines()]

    assert manifest["train_rows"] == 4
    assert [row["id"] for row in rows].count("focus") == 3
    assert (output / "all/test.jsonl").read_bytes() == (base / "test.jsonl").read_bytes()
    assert manifest["test_unchanged_from_base"] is True


def test_rejects_task_overlap(tmp_path) -> None:
    base = tmp_path / "base"
    base.mkdir()
    _write(base / "train.jsonl", [_row("base", "train-task", "base")])
    _write(base / "test.jsonl", [_row("test", "held-out", "test")])
    focus = tmp_path / "focus.jsonl"
    _write(focus, [_row("focus", "held-out", "focus")])

    with pytest.raises(ValueError, match="Task leakage"):
        build(base, focus, tmp_path / "output")


def test_counterfactual_rows_share_a_split_group(tmp_path) -> None:
    base = tmp_path / "base"
    base.mkdir()
    _write(base / "train.jsonl", [_row("base", "train-task", "base")])
    _write(base / "test.jsonl", [_row("test", "test-task", "test")])
    focus = tmp_path / "focus.jsonl"
    paired = [
        {
            **_row("paired", "paired", "same-state"),
            "questions": f'{{"goal":"{goal}"}}',
            "counterfactual_group": "paired",
        }
        for goal in ("one-way", "round-trip")
    ]
    _write(focus, paired)

    manifest = build(base, focus, tmp_path / "output", copies=2)

    assert manifest["focused_unique_rows"] == 2
    assert manifest["focused_split_groups"] == 1


def test_rejects_unmarked_repeated_focus_ids(tmp_path) -> None:
    base = tmp_path / "base"
    base.mkdir()
    _write(base / "train.jsonl", [_row("base", "train-task", "base")])
    _write(base / "test.jsonl", [_row("test", "test-task", "test")])
    focus = tmp_path / "focus.jsonl"
    _write(
        focus,
        [
            _row("repeated", "focus-task", "first"),
            _row("repeated", "focus-task", "second"),
        ],
    )

    with pytest.raises(ValueError, match="counterfactual group"):
        build(base, focus, tmp_path / "output")
