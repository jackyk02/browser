import json
from urllib.parse import urlencode

from experiments.browser_eval.export_successful import successful_results
from experiments.browser_eval.selective_fallback import make_selective_fallback_chooser
from experiments.support_browser.app import _detail, _staged_detail, load_tasks, task_url
from experiments.support_browser.build_staged_dataset import build as build_staged
from experiments.support_browser.build_unified_dataset import build
from experiments.support_browser.rebalance_partial_progress import build as rebalance_partial
from experiments.support_browser.runner import make_task_field_text, task_goal, verify_support
from experiments.support_browser.weight_choice_rows import weight


def test_support_tasks_are_balanced_and_disjoint():
    tasks = load_tasks()
    train = [task for task in tasks if task["split"] == "train"]
    dev = [task for task in tasks if task["split"] == "dev"]
    assert len(train) == 60
    assert len(dev) == 10
    for split in (train, dev):
        counts = {}
        for task in split:
            counts[task["route"]] = counts.get(task["route"], 0) + 1
        assert len(set(counts.values())) == 1
    assert {task["message"] for task in train}.isdisjoint(task["message"] for task in dev)
    factorial = [task for task in train if task["id"].startswith("support-factorial-")]
    assert len(factorial) == 20
    assert {
        (task["route"], task["priority"]) for task in factorial
    } == {
        (route, priority)
        for route in {task["route"] for task in factorial}
        for priority in {"low", "normal", "high", "urgent"}
    }


def test_support_goal_contains_required_values_without_route_label():
    task = load_tasks()[0]
    goal = task_goal(task)
    assert task["ticket_id"] in goal
    assert task["priority"] in goal
    assert task["note"] in goal
    assert f"choose {task['route']}" not in goal


def test_exact_text_helper_only_supplies_internal_note():
    task = load_tasks()[0]
    helper = make_task_field_text(task)
    text, metadata = helper({"field": {"label": "Internal note"}})
    assert text == task["note"]
    assert metadata["model"] == "exact-task-helper"


def test_selective_fallback_routes_only_low_margin_decisions():
    calls = []

    def primary(_state, _goal, _history):
        return {
            "choice": "primary",
            "model": "small",
            "latency_ms": 4,
            "raw_answers": {
                "action": {"probabilities": {"a": 0.55, "b": 0.45}}
            },
        }

    def fallback(_state, _goal, _history):
        calls.append(True)
        return {"choice": "fallback", "model": "large", "latency_ms": 9}

    routed = make_selective_fallback_chooser(primary, fallback, 0.2)
    decision = routed({}, "", [])
    assert decision["choice"] == "fallback"
    assert decision["routing"]["used_fallback"]
    assert len(calls) == 1

    routed = make_selective_fallback_chooser(primary, fallback, 0.05)
    decision = routed({}, "", [])
    assert decision["choice"] == "primary"
    assert not decision["routing"]["used_fallback"]
    assert len(calls) == 1

    routed = make_selective_fallback_chooser(
        primary,
        fallback,
        0.05,
        fallback_on_repeat=True,
    )
    decision = routed({}, "", [{"choice": "primary"}])
    assert decision["choice"] == "fallback"
    assert decision["routing"]["reason"] == "repeated_action"
    assert len(calls) == 2


def test_support_verification_requires_every_applied_value():
    task = load_tasks()[0]
    query = urlencode({
        "task": task["id"],
        "ticket": task["ticket_id"],
        "route": task["route"],
        "priority": task["priority"],
        "note": task["note"],
        "verified": "yes",
        "done": "1",
    })
    result = verify_support(
        {"url": f"http://127.0.0.1/?{query}", "text": "Resolution applied"},
        task,
    )
    assert result["passed"]
    failed = verify_support(
        {"url": f"http://127.0.0.1/?{query.replace('verified=yes', 'verified=no')}", "text": "Resolution applied"},
        task,
    )
    assert not failed["passed"]


def test_task_url_uses_task_identifier():
    task = load_tasks()[0]
    assert task_url("http://127.0.0.1:9999/", task).endswith(f"task={task['id']}")


def test_staged_ui_exposes_one_choice_group_at_a_time():
    task = load_tasks()[0]
    route_page = _staged_detail(task, {}).decode()
    assert "Step 1 of 3" in route_page
    assert 'id="route"' in route_page
    assert 'id="priority"' not in route_page

    priority_page = _staged_detail(task, {"route": [task["route"]]}).decode()
    assert "Step 2 of 3" in priority_page
    assert 'id="priority"' in priority_page
    assert "Change resolution route" in priority_page

    final_page = _staged_detail(
        task,
        {"route": [task["route"]], "priority": [task["priority"]]},
    ).decode()
    assert "Step 3 of 3" in final_page
    assert 'id="note"' in final_page
    assert "Change priority" in final_page


def test_standard_ui_can_seed_correct_partial_progress():
    task = load_tasks()[0]
    page = _detail(task, task, {
        "route": [task["route"]],
        "priority": [task["priority"]],
        "note": [task["note"]],
        "verified": ["yes"],
    }).decode()
    assert f'value="{task["route"]}" selected' in page
    assert f'value="{task["priority"]}" selected' in page
    assert f'>{task["note"]}</textarea>' in page
    assert 'id="verified" name="verified" type="checkbox"\n checked' in page


def test_successful_result_export_discovery_is_task_family_agnostic(tmp_path):
    (tmp_path / "support-task.json").write_text(json.dumps({
        "success": True,
        "task": {"id": "support-task", "split": "train"},
        "trajectory": [],
    }))
    (tmp_path / "summary.json").write_text(json.dumps({"successes": 1}))
    assert [row["task"]["id"] for row in successful_results(tmp_path, "train")] == ["support-task"]


def test_unified_dataset_keeps_domains_and_support_split_disjoint(tmp_path):
    def write(folder, name, rows):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text("".join(json.dumps(row) + "\n" for row in rows))

    flight = tmp_path / "flight"
    support_train = tmp_path / "support-train"
    support_dev = tmp_path / "support-dev"
    row = {
        "id": "flight-row",
        "state": "{}",
        "questions": "{}",
        "gold": json.dumps({"operation": {"label": "CLICK"}}),
        "task_id": "flight-task",
    }
    write(flight, "train.jsonl", [row])
    write(flight, "test.jsonl", [{**row, "id": "flight-test", "task_id": "flight-dev"}])
    write(support_train, "train.jsonl", [{**row, "id": "support-row", "task_id": "support-train"}])
    write(support_dev, "test.jsonl", [{**row, "id": "support-test", "task_id": "support-dev"}])
    result = build(flight, support_train, support_dev, tmp_path / "out", support_copies=2)
    assert result["train_rows_by_domain"] == {
        "google_flights": 1,
        "customer_support_browser": 2,
    }
    assert result["test_rows_by_domain"] == {
        "google_flights": 1,
        "customer_support_browser": 1,
    }


def test_operation_weighting_keeps_copies_in_one_row_group(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    selected = {
        "id": "select-row",
        "gold": json.dumps({"operation": {"label": "SELECT"}}),
    }
    other = {
        "id": "click-row",
        "gold": json.dumps({"operation": {"label": "CLICK"}}),
    }
    (source / "train.jsonl").write_text(json.dumps(selected) + "\n" + json.dumps(other) + "\n")
    (source / "test.jsonl").write_text(json.dumps(other) + "\n")
    result = weight(source, tmp_path / "weighted", "SELECT", 3)
    rows = [json.loads(line) for line in (tmp_path / "weighted/train.jsonl").read_text().splitlines()]
    assert result["train_rows"] == 4
    assert [row["id"] for row in rows].count("select-row") == 3


def test_partial_progress_rehearsal_preserves_ids_and_dev_split(tmp_path):
    base = tmp_path / "base"
    partial = tmp_path / "partial"
    base.mkdir()
    partial.mkdir()
    task_id = next(task["id"] for task in load_tasks() if task["split"] == "train")
    base_row = {"id": "base", "task_id": task_id}
    partial_row = {"id": "partial", "task_id": task_id}
    test_row = {"id": "dev"}
    (base / "train.jsonl").write_text(json.dumps(base_row) + "\n")
    (base / "test.jsonl").write_text(json.dumps(test_row) + "\n")
    (partial / "train.jsonl").write_text(
        json.dumps(base_row) + "\n" + json.dumps(partial_row) + "\n"
    )
    (partial / "test.jsonl").write_text(json.dumps(test_row) + "\n")
    result = rebalance_partial(base, partial, tmp_path / "out", base_copies=3)
    rows = [
        json.loads(line)
        for line in (tmp_path / "out/train.jsonl").read_text().splitlines()
    ]
    assert result["train_rows"] == 4
    assert [row["id"] for row in rows].count("base") == 3


def test_staged_dataset_weights_route_decisions_and_keeps_dev_separate(tmp_path):
    tasks = load_tasks()
    train_task = next(task for task in tasks if task["split"] == "train")
    dev_task = next(task for task in tasks if task["split"] == "dev")
    questions = {
        "operation": {"criteria": {"SELECT": "select"}},
        "select_target": {
            "criteria": {"2:1": {"element": "[2:1] Resolution route → Issue refund"}}
        },
    }
    row = {
        "id": "route-row",
        "state": "{}",
        "questions": json.dumps(questions),
        "gold": json.dumps({
            "operation": {"label": "SELECT"},
            "select_target": {"label": "2:1"},
        }),
        "task_id": train_task["id"],
    }
    train_source = tmp_path / "train-source"
    train_source.mkdir()
    (train_source / "train.jsonl").write_text(json.dumps(row) + "\n")
    dev_source = tmp_path / "dev-source"
    dev_source.mkdir()
    (dev_source / "test.jsonl").write_text(json.dumps({
        **row,
        "id": "dev-row",
        "task_id": dev_task["id"],
    }) + "\n")
    result = build_staged(
        [train_source],
        dev_source,
        tmp_path / "out",
        route_select_copies=3,
        route_recovery_copies=1,
    )
    assert result["unique_train_rows"] == 1
    assert result["weighted_train_rows"] == 3
    assert result["test_rows"] == 1
