from __future__ import annotations

import json

from experiments.browser_eval.build_postcalendar_balanced_curriculum import build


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


def test_build_balances_recovery_rows_and_preserves_holdout(tmp_path) -> None:
    base = tmp_path / "base"
    base.mkdir()
    base_train = [_row("base", "train-task", "base")]
    base_test = [_row("test", "held-out-task", "test")]
    _write(base / "train.jsonl", base_train)
    _write(base / "test.jsonl", base_test)

    search = tmp_path / "search.jsonl"
    destination = tmp_path / "destination.jsonl"
    _write(search, [_row("search", "search-task", "search")])
    _write(destination, [_row("destination", "destination-task", "destination")])

    output = tmp_path / "output"
    manifest = build(base, search, destination, output, copies=2)

    assert manifest["train_rows"] == 5
    assert manifest["test_rows"] == 1
    assert manifest["task_overlap"] == []
    assert (output / "all" / "test.jsonl").read_text() == (
        json.dumps(base_test[0], ensure_ascii=False, separators=(",", ":")) + "\n"
    )
