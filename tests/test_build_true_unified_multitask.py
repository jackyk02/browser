import json
from pathlib import Path

from experiments.browser_eval.build_true_unified_multitask import build


def _row(row_id: str, question_id: str, label: str, criteria: dict[str, str]) -> dict:
    return {
        "id": row_id,
        "workflow": "all",
        "state": json.dumps({"row": row_id}),
        "questions": json.dumps({
            question_id: {"type": "choice", "criteria": criteria}
        }),
        "gold": json.dumps({question_id: {"label": label}}),
        "task_id": f"task-{row_id}",
    }


def _write(folder: Path, split: str, rows: list[dict]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{split}.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in rows)
    )


def test_build_balances_calendar_rows_and_retains_all_general_rows(tmp_path):
    general = tmp_path / "general"
    calendar = tmp_path / "calendar"
    output = tmp_path / "output"
    general_train = [
        _row(f"g{i}", "action", "WAIT", {"WAIT": "wait", "DONE": "done"})
        for i in range(3)
    ]
    stage_train = [
        _row(
            f"s-{label}-{i}",
            "calendar_stage",
            label,
            {"next_month": "next", "wait": "wait"},
        )
        for label in ("next_month", "wait")
        for i in range(3)
    ]
    exact_train = [
        _row(
            f"e-{size}-{i}",
            "click_target",
            "0",
            {str(j): f"date {j}" for j in range(size)},
        )
        for size in (2, 3)
        for i in range(3)
    ]
    general_test = [_row("gt", "action", "DONE", {"WAIT": "wait", "DONE": "done"})]
    calendar_test = [
        _row("st", "calendar_stage", "wait", {"next_month": "next", "wait": "wait"}),
        _row("et", "click_target", "0", {"0": "date 0", "1": "date 1"}),
    ]
    _write(general, "train", general_train)
    _write(general, "test", general_test)
    _write(calendar, "train", stage_train + exact_train)
    _write(calendar, "test", calendar_test)

    manifest = build(
        general,
        calendar,
        output,
        stage_per_label=2,
        exact_per_candidate_size=2,
        seed=7,
        policy_tags=True,
    )

    assert manifest["train_rows"] == 11
    assert manifest["train"]["questions"] == {
        "action": 3,
        "calendar_stage": 4,
        "click_target": 4,
    }
    assert manifest["train_test_content_overlap"] == 0
    rows = [json.loads(line) for line in (output / "all/train.jsonl").read_text().splitlines()]
    assert sum(row["unified_source"] == "general" for row in rows) == 3
    assert all(row["representation"] == "true_unified_tagged_multitask_v2" for row in rows)
    state = json.loads(rows[0]["state"])
    assert state["policy_mode"] in {"action", "calendar_stage", "click_target"}


def test_general_rehearsal_copies_share_ids_without_test_overlap(tmp_path):
    general = tmp_path / "general"
    calendar = tmp_path / "calendar"
    output = tmp_path / "output"
    _write(
        general,
        "train",
        [_row("g0", "action", "WAIT", {"WAIT": "wait", "DONE": "done"})],
    )
    _write(
        general,
        "test",
        [_row("gt", "action", "DONE", {"WAIT": "wait", "DONE": "done"})],
    )
    _write(
        calendar,
        "train",
        [
            _row("s0", "calendar_stage", "wait", {"wait": "wait"}),
            _row("e0", "click_target", "0", {"0": "date 0"}),
        ],
    )
    _write(
        calendar,
        "test",
        [
            _row("st", "calendar_stage", "wait", {"wait": "wait"}),
            _row("et", "click_target", "0", {"0": "date 1"}),
        ],
    )

    manifest = build(
        general,
        calendar,
        output,
        stage_per_label=1,
        exact_per_candidate_size=1,
        policy_tags=False,
        general_copies=4,
    )

    assert manifest["train_rows"] == 6
    assert manifest["intentional_rehearsal_duplicate_ids"] == 3
    assert manifest["train_test_content_overlap"] == 0
    rows = [json.loads(line) for line in (output / "all/train.jsonl").read_text().splitlines()]
    general_rows = [row for row in rows if row["unified_source"] == "general"]
    assert len(general_rows) == 4
    assert len({row["id"] for row in general_rows}) == 1
    assert all(row["representation"] == "true_unified_multitask_v1" for row in rows)
