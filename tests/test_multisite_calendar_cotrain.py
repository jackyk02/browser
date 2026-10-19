import json
from pathlib import Path

from experiments.multisite_flights.build_calendar_cotrain_dataset import build


def _write(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))


def _base_row(row_id: str, task_id: str) -> dict:
    return {
        "id": row_id,
        "task_id": task_id,
        "step_idx": 0,
        "state": json.dumps({"requested_date": "2026-11-20"}),
        "questions": json.dumps({
            "click_target": {"type": "choice", "criteria": {"1": "date: 2026-11-20"}},
        }),
        "gold": json.dumps({"click_target": {"label": "1"}}),
    }


def _site_row(row_id: str, task_id: str, requested: str) -> dict:
    dates = [f"2026-11-{day:02d}" for day in range(1, 29)]
    criteria = {"CLICK:1": "click button Previous month", "CLICK:2": "click button Next month"}
    criteria.update({f"CLICK:{index + 3}": f"click gridcell date {value}" for index, value in enumerate(dates)})
    criteria["CLICK:40"] = "click button Done"
    return {
        "id": row_id,
        "task_id": task_id,
        "step_idx": 1,
        "state": json.dumps({"elements": [], "recent_actions": []}),
        "questions": json.dumps({
            "action": {"type": "choice", "criteria": criteria, "instructions": {"goal": "flight"}},
        }),
        "gold": json.dumps({"action": {"label": "CLICK:2" if requested > dates[-1] else "CLICK:3"}}),
    }


def test_build_keeps_task_disjoint_multisite_calendar_rows(tmp_path):
    base = tmp_path / "base"
    train = tmp_path / "train"
    dev = tmp_path / "dev"
    out = tmp_path / "out"
    _write(base / "train.jsonl", [_base_row("base-train", "google-train")])
    _write(base / "test.jsonl", [_base_row("base-test", "google-dev")])
    _write(train / "train.jsonl", [
        _site_row("site-train", "booking-a-b-2027-01-15", "2027-01-15"),
    ])
    _write(dev / "test.jsonl", [
        _site_row("site-dev", "booking-c-d-2027-02-15", "2027-02-15"),
    ])
    manifest = build(base, train, dev, out, copies=2)
    assert manifest["multisite_train_rows_once"] > 0
    assert manifest["multisite_test_rows"] == 1
    assert set(manifest["multisite_train_tasks"]).isdisjoint(manifest["multisite_dev_tasks"])
    assert (out / "all" / "train.jsonl").exists()
