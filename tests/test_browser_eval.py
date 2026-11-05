import json
from pathlib import Path

from experiments.browser_eval import (
    airport_composite,
    build_hard_negatives,
    calendar_composite,
    canonical_candidates,
    collect_recovery,
    field_composite,
    goal_conditioned_targets,
    progress_composite,
    qwen_teacher,
    terminal_composite,
)
from experiments.browser_eval import runner as browser_eval_runner
from experiments.browser_eval.add_choice_rehearsal import add_rehearsal
from experiments.browser_eval.airport_composite import airport_specialist_request
from experiments.browser_eval.augment_calendar_counterfactuals import (
    _calendar_options,
    _replace_goal_date,
)
from experiments.browser_eval.balance_choice_click_targets import stage
from experiments.browser_eval.build_airport_specialist import _task_folds
from experiments.browser_eval.build_calendar_controller_dataset import structure as structure_controller
from experiments.browser_eval.build_calendar_specialist_dataset import (
    _limit_source_states,
    _target_is_date,
)
from experiments.browser_eval.build_canonical_airport_specialist import canonicalize_row
from experiments.browser_eval.build_cross_route_cache import cross_route_candidates
from experiments.browser_eval.build_dynamic_destination_rehearsal import (
    is_dynamic_destination_row,
)
from experiments.browser_eval.build_exhaustive_calendar_exact_dataset import (
    build as build_exhaustive_calendar_exact_dataset,
)
from experiments.browser_eval.build_exhaustive_calendar_exact_dataset import (
    example as exhaustive_calendar_exact_example,
)
from experiments.browser_eval.build_field_specialist import field_row
from experiments.browser_eval.build_joint_action_dataset import joint_action_row
from experiments.browser_eval.build_operation_specialist import operation_row
from experiments.browser_eval.build_progress_specialist import progress_row
from experiments.browser_eval.build_qwen_hard_negative_curriculum import (
    build as build_qwen_hard_negative_curriculum,
)
from experiments.browser_eval.build_recovery_booster import build as build_recovery_booster
from experiments.browser_eval.build_terminal_specialist import terminal_row
from experiments.browser_eval.build_unified_date_auxiliary import (
    transform as unified_date_auxiliary,
)
from experiments.browser_eval.build_unified_finetune import (
    _operation_rehearsal,
    _tag,
    _unique_content,
)
from experiments.browser_eval.build_workflow_specialist import workflow_rows
from experiments.browser_eval.calendar_composite import calendar_specialist_request, exact_date_answer
from experiments.browser_eval.calendar_stage_composite import calendar_stage_request
from experiments.browser_eval.deduplicate_choice_dataset import _unique
from experiments.browser_eval.export_successful import choice_rows
from experiments.browser_eval.field_composite import field_specialist_request
from experiments.browser_eval.form_stage_composite import form_stage_request
from experiments.browser_eval.generate_qwen_hard_negatives import (
    TeacherConfig as HardNegativeTeacherConfig,
)
from experiments.browser_eval.generate_qwen_hard_negatives import (
    _payload as hard_negative_payload,
)
from experiments.browser_eval.generate_qwen_hard_negatives import (
    _row_signature as hard_negative_signature,
)
from experiments.browser_eval.generate_qwen_hard_negatives import (
    _validate_batch as validate_hard_negative_batch,
)
from experiments.browser_eval.generate_qwen_hard_negatives import (
    build_dataset as build_qwen_hard_negative_dataset,
)
from experiments.browser_eval.generate_qwen_hard_negatives import (
    unique_examples as unique_hard_negative_examples,
)
from experiments.browser_eval.joint_action import flatten_questions
from experiments.browser_eval.merge_choice_datasets import merge as merge_choice_datasets
from experiments.browser_eval.openai_decisions import (
    decisions_request,
    make_openai_decisions_chooser,
)
from experiments.browser_eval.patch_finetune_distillation import patch_source as patch_distillation
from experiments.browser_eval.patch_finetune_preservation import patch_source
from experiments.browser_eval.precompute_action_embeddings import (
    airport_candidates,
    date_candidates,
    warm_actions,
)
from experiments.browser_eval.precompute_flight_embeddings import (
    joint_airport_candidates,
    joint_date_candidates,
    requested_date_query,
    warm_requested_date_queries,
)
from experiments.browser_eval.precompute_trajectory_candidates import candidate_catalog
from experiments.browser_eval.progress_composite import progress_specialist_request
from experiments.browser_eval.protocol import DEFAULT_PROMPTS, ModelConfig, build_request, candidate_actions
from experiments.browser_eval.runner import (
    _install_isolated_browser_context,
    _wait_backoff_delay_ms,
    load_env,
    load_tasks,
    task_goal,
    verify_flights,
)
from experiments.browser_eval.structure_calendar_specialist_dataset import structure_row
from experiments.browser_eval.sweep_checkpoint_blends import parse_alphas

ROOT = Path(__file__).resolve().parents[1]


def test_wait_backoff_is_bounded_and_resets_after_non_wait_action():
    waits = [{"kind": "wait"}] * 5

    assert _wait_backoff_delay_ms([], 200) == 0
    assert _wait_backoff_delay_ms(waits[:1], 200) == 200
    assert _wait_backoff_delay_ms(waits[:4], 200) == 1600
    assert _wait_backoff_delay_ms(waits, 200) == 2000
    assert _wait_backoff_delay_ms(waits + [{"kind": "click"}], 200) == 0
    assert _wait_backoff_delay_ms(waits, 0) == 0


def page():
    return {
        "url": "https://example.test",
        "title": "Example",
        "text": "Example",
        "actions": [
            {"id": "fill", "kind": "fill", "node": 1, "label": "Search", "role": "textbox", "value": ""},
            {"id": "click", "kind": "click", "node": 1, "label": "Open Search", "role": "textbox"},
            {"id": "wait", "kind": "wait", "label": "Wait"},
        ],
    }


def test_load_env_replaces_stale_browser_websocket(monkeypatch, tmp_path):
    expected = "ws://127.0.0.1:9222/devtools/browser/current"
    browser_file = tmp_path / "artifacts/browser/browser.json"
    browser_file.parent.mkdir(parents=True)
    browser_file.write_text(json.dumps({"ws": expected}))
    monkeypatch.setattr(browser_eval_runner, "ROOT", tmp_path)
    monkeypatch.setenv("BU_CDP_WS", "ws://127.0.0.1:1/devtools/browser/stale")
    load_env(tmp_path / "missing.env")
    assert __import__("os").environ["BU_CDP_WS"] == expected


def test_isolated_browser_context_routes_target_and_disposes(monkeypatch):
    from jev_ultrafast import browser as browser_module

    calls = []

    def fake_cdp(method, **params):
        calls.append((method, params))
        if method == "Target.createBrowserContext":
            return {"browserContextId": "fresh-context"}
        if method == "Target.attachToTarget":
            return {"sessionId": "fresh-session"}
        return {}

    monkeypatch.setattr(browser_module, "cdp", fake_cdp)
    monkeypatch.setattr(browser_module, "ensure_daemon", lambda: None)
    cleanup = _install_isolated_browser_context()

    browser_module.cdp("Target.createTarget", url="about:blank", background=True)
    browser_module.cdp("Target.attachToTarget", targetId="fresh-target", flatten=True)
    cleanup()
    cleanup()

    assert calls == [
        ("Target.createBrowserContext", {}),
        (
            "Target.createTarget",
            {
                "url": "about:blank",
                "background": True,
                "browserContextId": "fresh-context",
            },
        ),
        (
            "Target.attachToTarget",
            {"targetId": "fresh-target", "flatten": True},
        ),
        (
            "Network.setCookie",
            {
                "session_id": "fresh-session",
                "name": "CONSENT",
                "value": "YES+cb.20210720-07-p0.en+FX+410",
                "domain": ".google.com",
                "path": "/",
                "secure": True,
                "sameSite": "Lax",
            },
        ),
        (
            "Network.setCookie",
            {
                "session_id": "fresh-session",
                "name": "SOCS",
                "value": (
                    "CAESNQgjEitib3FfaWRlbnRpdHlmcm9udGVuZHVpc2VydmVyXzIwMjYxMDA3LjA4X3Aw"
                    "GgJlbiACGgYIgICm1gY"
                ),
                "domain": ".google.com",
                "path": "/",
                "secure": True,
                "sameSite": "Lax",
            },
        ),
        ("Target.disposeBrowserContext", {"browserContextId": "fresh-context"}),
    ]
    assert browser_module.cdp is fake_cdp


def test_workflow_rows_keep_main_form_questions_and_exclude_calendar():
    row = {
        "id": "flight-step",
        "task_id": "flights-a-b-2027-04-30",
        "state": "{}",
        "questions": json.dumps({
            "operation": {"criteria": {"CLICK": "click", "TYPE_TEXT": "type"}},
            "click_target": {"criteria": {
                "12": {"element": "[12] Change ticket type. Round trip"},
                "17": {"element": "[17] Open Departure"},
            }},
            "type_text_target": {"criteria": {
                "15": {"element": "[15] Where from?"},
            }},
        }),
        "gold": json.dumps({
            "operation": {"label": "CLICK"},
            "click_target": {"label": "12"},
        }),
    }

    selected = workflow_rows(row)

    assert [item["specialist_question"] for item in selected] == [
        "operation",
        "click_target",
    ]
    assert {item["workflow_stage"] for item in selected} == {"Change ticket type."}
    assert all(len(json.loads(item["questions"])) == 1 for item in selected)

    row["questions"] = json.dumps({
        **json.loads(row["questions"]),
        "click_target": {"criteria": {"44": {"element": "[44] Next"}}},
    })
    row["gold"] = json.dumps({
        "operation": {"label": "CLICK"},
        "click_target": {"label": "44"},
    })
    assert workflow_rows(row) == []


def test_dynamic_destination_rehearsal_requires_coded_completed_origin():
    row = {
        "questions": json.dumps({
            "type_text_target": {
                "criteria": {
                    "15": {"element": "[15] Where from? London LHR"},
                    "16": {"element": "[16] Where to? "},
                },
            },
        }),
        "gold": json.dumps({"type_text_target": {"label": "16"}}),
    }
    assert is_dynamic_destination_row(row)

    questions = json.loads(row["questions"])
    questions["type_text_target"]["criteria"]["15"]["element"] = "[15] Where from?"
    row["questions"] = json.dumps(questions)
    assert not is_dynamic_destination_row(row)


def test_merge_choice_datasets_adds_only_novel_verified_rows(tmp_path):
    task_id = next(task["id"] for task in load_tasks() if task["split"] == "train")
    base = tmp_path / "base"
    supplement = tmp_path / "supplement"
    output = tmp_path / "output"
    base.mkdir()
    supplement.mkdir()
    shared = {
        "id": "shared",
        "task_id": task_id,
        "state": "state",
        "questions": "questions",
        "gold": "gold",
    }
    novel = {**shared, "id": "novel", "state": "new-state"}
    (base / "train.jsonl").write_text(json.dumps(shared) + "\n")
    (base / "test.jsonl").write_text(json.dumps(shared) + "\n")
    (supplement / "train.jsonl").write_text(
        json.dumps(shared) + "\n" + json.dumps(novel) + "\n",
    )

    manifest = merge_choice_datasets(base, [supplement], output)

    assert manifest["added_train_rows"] == 1
    assert len((output / "train.jsonl").read_text().splitlines()) == 2
    assert (output / "test.jsonl").read_text() == (base / "test.jsonl").read_text()


def test_unified_rows_are_source_tagged_and_dev_content_is_unique():
    base = {
        "id": "step",
        "task_id": "flights-a-b-2027-04-30",
        "state": "state",
        "questions": "questions",
        "gold": "gold",
    }
    tagged = _tag([base], "workflow_rehearsal")[0]

    assert tagged["id"] == "step:unified:workflow_rehearsal"
    assert tagged["unified_source"] == "workflow_rehearsal"
    assert _unique_content([tagged, {**tagged, "id": "duplicate"}]) == [tagged]

    operation_row = {
        **base,
        "questions": json.dumps({"operation": {"criteria": {"WAIT": "wait"}}}),
        "gold": json.dumps({"operation": {"label": "WAIT"}}),
    }
    rehearsal = _operation_rehearsal([operation_row], {"WAIT", "DONE"}, 2)
    assert len(rehearsal) == 2
    assert all(row["unified_source"] == "rare_operation_rehearsal" for row in rehearsal)


def test_checkpoint_blend_alpha_parser():
    assert parse_alphas("0, 0.25,1") == [0.0, 0.25, 1.0]


def test_preservation_trainer_patch_has_strict_anchors():
    source = (ROOT / "tests/fixtures/clm_finetune_anchors.txt").read_text()
    patched = patch_source(source)
    assert '--train-heads", choices=["both", "state", "action"]' in patched
    assert 'if args.train_heads == "state":' in patched
    assert 'if parameter.requires_grad' in patched


def test_distillation_trainer_patch_has_strict_anchors():
    source = (ROOT / "tests/fixtures/clm_finetune_anchors.txt").read_text()
    patched = patch_distillation(source)
    assert '--preserve-questions"' in patched
    assert "teacher_logits = []" in patched
    assert "loss = loss + args.preserve_weight * distillation" in patched


def test_external_adapter_preserves_operation_target_protocol():
    body, targets, controls, operations = build_request(page(), "Find a book", [], "model", DEFAULT_PROMPTS)
    assert set(body["questions"]) == {"operation", "type_text_target", "click_target"}
    assert set(operations) == {"TYPE_TEXT", "CLICK", "WAIT", "DONE", "BLOCKED"}
    assert targets["TYPE_TEXT"]["1"]["id"] == "fill"
    assert controls["WAIT"]["id"] == "wait"
    candidates = candidate_actions(body)
    assert {candidate["id"] for candidate in candidates} == {
        "TYPE_TEXT:1", "CLICK:1", "WAIT", "DONE", "BLOCKED"
    }


def test_qwen_teacher_can_only_select_an_observed_discrete_action(monkeypatch):
    captured = {}

    def fake_post(config, payload):
        captured["payload"] = payload
        return {
            "model": "qwen/provider-model",
            "choices": [{"message": {"content": json.dumps({
                "candidate_id": "CLICK:1",
                "reason": "Open the observed search control.",
            })}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        }, 12.4

    monkeypatch.setattr(qwen_teacher, "_post_chat", fake_post)
    chooser = qwen_teacher.make_qwen_chooser(qwen_teacher.QwenTeacherConfig(
        endpoint="https://example.test/v1",
        model="qwen-teacher",
        api_key="secret",
    ))

    decision = chooser(page(), "Find a book", [])

    assert decision["choice"] == "click"
    assert decision["operation"] == "CLICK"
    assert decision["target"] == "1"
    assert decision["provider_model"] == "qwen/provider-model"
    enum = captured["payload"]["response_format"]["json_schema"]["schema"][
        "properties"
    ]["candidate_id"]["enum"]
    assert set(enum) == {"TYPE_TEXT:1", "CLICK:1", "WAIT", "DONE", "BLOCKED"}
    state = json.loads(captured["payload"]["messages"][1]["content"])[
        "current_browser_state"
    ]
    assert set(state) == {"page", "recent_actions"}
    assert all(
        "target_element" not in candidate
        for candidate in json.loads(captured["payload"]["messages"][1]["content"])[
            "candidate_actions"
        ]
    )
    assert all(
        "operation_description" not in candidate
        for candidate in json.loads(captured["payload"]["messages"][1]["content"])[
            "candidate_actions"
        ]
    )


def test_qwen_field_helper_requires_one_strict_text_value(monkeypatch):
    captured = {}

    def fake_post(config, payload):
        captured["payload"] = payload
        return {
            "model": "qwen/provider-model",
            "choices": [{"message": {"content": json.dumps({"text": "Phoenix"})}}],
            "usage": {"prompt_tokens": 8, "completion_tokens": 3},
        }, 9.6

    monkeypatch.setattr(qwen_teacher, "_post_chat", fake_post)
    helper = qwen_teacher.make_qwen_field_text(qwen_teacher.QwenTeacherConfig(
        endpoint="https://example.test/v1",
        model="qwen-teacher",
        api_key="secret",
    ))

    value, metadata = helper({"goal": "Fly to Phoenix", "field": {"label": "Where to?"}})

    assert value == "Phoenix"
    assert metadata["model"] == "qwen-teacher"
    schema = captured["payload"]["response_format"]["json_schema"]["schema"]
    assert schema["required"] == ["text"]
    assert schema["additionalProperties"] is False


def test_qwen_local_endpoint_does_not_require_external_credentials():
    assert collect_recovery._is_local_endpoint("http://127.0.0.1:8100/v1")
    assert collect_recovery._is_local_endpoint("http://localhost:8100/v1")
    assert not collect_recovery._is_local_endpoint("https://openrouter.ai/api/v1")


def test_exact_task_field_helper_tracks_the_active_flight_field():
    helper = collect_recovery.make_task_field_text({
        "origin": "Milan (MXP)",
        "destination": "Zurich (ZRH)",
        "date": "2026-12-10",
    })
    base = {"field": {"label": "Where else?"}, "recent_actions": []}

    assert helper({**base, "recent_actions": [{"action": "Open Where from?"}]})[0] == "Milan"
    assert helper({**base, "recent_actions": [{"action": "Open Where to?"}]})[0] == "Zurich"
    assert helper({"field": {"label": "Departure"}, "recent_actions": []})[0] == "12/10/2026"


def test_exact_airport_code_field_helper_varies_autocomplete_query():
    helper = collect_recovery.make_task_field_text({
        "origin": "Milan (MXP)",
        "destination": "Zurich (ZRH)",
        "date": "2026-12-10",
    }, airport_codes=True)
    base = {"field": {"label": "Where else?"}, "recent_actions": []}

    assert helper({**base, "recent_actions": [{"action": "Open Where from?"}]})[0] == "MXP"
    assert helper({**base, "recent_actions": [{"action": "Open Where to?"}]})[0] == "ZRH"
    assert helper({"field": {"label": "Where from?"}, "recent_actions": []})[1]["model"] == (
        "exact-airport-code-field-helper"
    )


def test_hard_negative_similarity_ignores_candidate_indices():
    airport = {"element": "[5] Columbus Airport (CMH)", "role": "option"}
    same_airport = {"element": "[3] Columbus Airport (CMH)", "role": "option"}
    unrelated = {"element": "[3] Search", "role": "button"}

    assert build_hard_negatives._semantic_similarity(airport, same_airport) > 0.99
    assert build_hard_negatives._semantic_similarity(airport, unrelated) < 0.8


def test_hard_negative_builder_exposes_question_filter():
    assert "selected_questions" in build_hard_negatives.build.__annotations__


def test_goal_conditioned_target_binds_goal_to_each_observed_candidate():
    row = {
        "id": "row-1",
        "questions": json.dumps({
            "operation": {"type": "choice", "criteria": {"CLICK": "click"}},
            "click_target": {
                "type": "choice",
                "criteria": {
                    "3": {"element": "[3] Columbus, Ohio"},
                    "5": {"element": "[5] Columbus Airport (CMH)"},
                },
                "instructions": {"goal": "Fly from Columbus (CMH) to Dublin"},
            },
        }),
        "gold": json.dumps({
            "operation": {"label": "CLICK"},
            "click_target": {"label": "5"},
        }),
    }

    conditioned = goal_conditioned_targets.condition_row(row)
    questions = json.loads(conditioned["questions"])

    assert set(questions) == {"click_target"}
    assert json.loads(conditioned["gold"]) == {"click_target": {"label": "5"}}
    assert questions["click_target"]["criteria"]["5"] == {
        "goal": "Fly from Columbus (CMH) to Dublin",
        "candidate": {"element": "[5] Columbus Airport (CMH)"},
    }
    assert conditioned["representation"] == "goal_conditioned_candidate_v1"


def test_airport_specialist_folds_hold_out_complete_tasks():
    folds = _task_folds(["task-c", "task-a", "task-d", "task-b"], 3)

    assert folds == [{"task-a", "task-d"}, {"task-b"}, {"task-c"}]
    assert not any(left & right for index, left in enumerate(folds) for right in folds[index + 1:])


def test_airport_specialist_only_conditions_visible_requested_airports():
    request = {
        "model": "base",
        "state": {"page": {}, "elements": [], "recent_actions": []},
        "questions": {
            "click_target": {
                "type": "choice",
                "criteria": {
                    "3": {"element": "[3] Columbus, Ohio", "role": "option"},
                    "5": {"element": "[5] Columbus Airport (CMH)", "role": "option"},
                },
                "instructions": {"goal": "Fly from Columbus (CMH) to Dublin (DUB)"},
            }
        },
    }

    specialist = airport_specialist_request(request, "airport-model")

    assert specialist["model"] == "airport-model"
    assert specialist["questions"]["click_target"]["criteria"]["5"] == {
        "goal": "Fly from Columbus (CMH) to Dublin (DUB)",
        "candidate": {"element": "[5] Columbus Airport (CMH)", "role": "option"},
    }
    request["questions"]["click_target"]["criteria"]["5"]["role"] = "button"
    assert airport_specialist_request(request, "airport-model") is None


def test_canonical_airport_request_uses_stable_code_actions_and_compact_state():
    request = {
        "questions": {
            "click_target": {
                "type": "choice",
                "criteria": {
                    "3": {"element": "[3] Columbus, Ohio", "role": "option"},
                    "5": {
                        "element": "[5] John Glenn Columbus International Airport (CMH)",
                        "role": "option",
                    },
                    "7": {"element": "[7] Toggle nearby airports", "role": "button"},
                    "8": {"element": "[8] Columbus Airport (CSG)", "role": "option"},
                },
                "instructions": {"goal": "Fly from Columbus (CMH) to Dublin (DUB)"},
            }
        }
    }

    specialist = canonical_candidates.canonical_airport_request(request, "airport-cache")

    assert specialist == {
        "model": "airport-cache",
        "state": {"requested_airport": "CMH"},
        "questions": {
            "click_target": {
                "type": "choice",
                "criteria": {"5": "airport: CMH", "8": "airport: CSG"},
                "instructions": (
                    "Choose the visible airport whose IATA code exactly equals "
                    "requested_airport."
                ),
            }
        },
    }


def test_canonical_airport_training_rows_remove_dom_position_labels():
    row = {
        "id": "example-row",
        "state": "{}",
        "questions": json.dumps({
            "click_target": {
                "criteria": {
                    "5": {
                        "element": "[5] John Glenn Columbus International Airport (CMH)",
                        "role": "option",
                    },
                    "6": {"element": "[6] Columbus Airport (CSG)", "role": "option"},
                }
            }
        }),
        "gold": json.dumps({"click_target": {"label": "5"}}),
    }

    result = canonicalize_row(row, ["DUB", "LHR"], negatives=2)
    criteria = json.loads(result["questions"])["click_target"]["criteria"]
    gold = json.loads(result["gold"])["click_target"]["label"]

    assert set(criteria) == {"option_0", "option_1", "option_2", "option_3"}
    assert criteria[gold] == "airport: CMH"
    assert gold != "5"


def test_preemptive_canonical_airport_skips_base(monkeypatch):
    state = {
        "url": "https://example.test",
        "title": "Flights",
        "text": "Columbus CMH and CSG",
        "actions": [
            {"id": "cmh", "kind": "click", "node": 5,
             "label": "John Glenn Columbus International Airport (CMH)", "role": "option"},
            {"id": "csg", "kind": "click", "node": 8,
             "label": "Columbus Airport (CSG)", "role": "option"},
        ],
    }

    def unexpected_base(*_args):
        raise AssertionError("base CLM should not run")

    def specialist(_config, body):
        assert body["state"] == {"requested_airport": "CMH"}
        return {
            "model": "airport-cache",
            "answers": {"click_target": {
                "choice": "1",
                "confidence": 0.9,
                "probabilities": {"1": 0.95, "2": 0.05},
            }},
            "usage": {"input_tokens": 0},
            "_transport": {"server_latency_ms": 2.0},
        }

    monkeypatch.setattr(airport_composite, "_post_json", specialist)
    chooser = airport_composite.make_airport_composite_chooser(
        ModelConfig("base", "https://example.test"),
        "airport-cache",
        DEFAULT_PROMPTS,
        unexpected_base,
        canonical=True,
        preemptive=True,
    )
    decision = chooser(state, "Fly from Columbus (CMH) to Dublin (DUB)", [])

    assert decision["choice"] == "cmh"
    assert decision["airport_preempted_base"]
    assert decision["usage"]["input_tokens"] == 0


def test_airport_composite_replaces_only_the_click_target(monkeypatch):
    state = {
        "url": "https://example.test",
        "title": "Flights",
        "text": "Columbus Ohio CMH",
        "actions": [
            {"id": "city", "kind": "click", "node": 3, "label": "Columbus, Ohio",
             "role": "option"},
            {"id": "airport", "kind": "click", "node": 5,
             "label": "Columbus Airport (CMH)", "role": "option"},
        ],
    }
    request, _, _, _ = build_request(
        state,
        "Fly from Columbus (CMH) to Dublin (DUB)",
        [],
        "base",
        DEFAULT_PROMPTS,
    )

    def base_chooser(state, goal, history):
        return {
            "choice": "city",
            "operation": "CLICK",
            "target": "1",
            "latency_ms": 100,
            "request": request,
            "raw_answers": {"click_target": {}},
        }

    monkeypatch.setattr(airport_composite, "_post_json", lambda config, body: {
        "model": config.name,
        "answers": {"click_target": {
            "choice": "2",
            "confidence": 1.0,
            "probabilities": {"1": 0.0, "2": 1.0},
        }},
    })
    chooser = airport_composite.make_airport_composite_chooser(
        ModelConfig("base", "http://example.test"),
        "airport-model",
        DEFAULT_PROMPTS,
        base_chooser,
    )

    decision = chooser(state, "Fly from Columbus (CMH) to Dublin (DUB)", [])

    assert decision["operation"] == "CLICK"
    assert decision["airport_base_target"] == "1"
    assert decision["target"] == "2"
    assert decision["choice"] == "airport"
    assert decision["airport_specialist_used"] is True


def test_field_specialist_only_conditions_flight_field_targets():
    request = {
        "model": "base",
        "state": {"page": {}, "elements": [], "recent_actions": []},
        "questions": {
            "type_text_target": {
                "type": "choice",
                "criteria": {
                    "15": {"element": "[15] Where from? Paris CDG", "current_value": "Paris"},
                    "16": {"element": "[16] Where to? ", "current_value": ""},
                    "17": {"element": "[17] Departure", "current_value": ""},
                },
                "instructions": {"goal": "Fly from Paris (CDG) to London (LHR)"},
            }
        },
    }

    specialist = field_specialist_request(request, "field-model")

    assert specialist["model"] == "field-model"
    assert specialist["questions"]["type_text_target"]["criteria"]["16"] == {
        "goal": "Fly from Paris (CDG) to London (LHR)",
        "candidate": {"element": "[16] Where to? ", "current_value": ""},
    }
    del request["questions"]["type_text_target"]["criteria"]["16"]
    assert field_specialist_request(request, "field-model") is None


def test_field_composite_replaces_only_the_type_target(monkeypatch):
    state = {
        "url": "https://example.test",
        "title": "Flights",
        "text": "Paris London",
        "actions": [
            {"id": "origin", "kind": "fill", "node": 15,
             "label": "Where from? Paris CDG", "role": "combobox", "value": "Paris"},
            {"id": "destination", "kind": "fill", "node": 16,
             "label": "Where to? ", "role": "combobox", "value": ""},
        ],
    }
    request, _, _, _ = build_request(
        state,
        "Fly from Paris (CDG) to London (LHR)",
        [],
        "base",
        DEFAULT_PROMPTS,
    )

    def base_chooser(state, goal, history):
        return {
            "choice": "origin",
            "operation": "TYPE_TEXT",
            "target": "1",
            "latency_ms": 100,
            "request": request,
            "raw_answers": {"type_text_target": {}},
        }

    monkeypatch.setattr(field_composite, "_post_json", lambda config, body: {
        "model": config.name,
        "answers": {"type_text_target": {
            "choice": "2",
            "confidence": 1.0,
            "probabilities": {"1": 0.0, "2": 1.0},
        }},
    })
    chooser = field_composite.make_field_composite_chooser(
        ModelConfig("base", "http://example.test"),
        "field-model",
        DEFAULT_PROMPTS,
        base_chooser,
    )

    decision = chooser(state, "Fly from Paris (CDG) to London (LHR)", [])

    assert decision["operation"] == "TYPE_TEXT"
    assert decision["field_base_target"] == "1"
    assert decision["target"] == "2"
    assert decision["choice"] == "destination"
    assert decision["field_specialist_used"] is True


def test_field_composite_skips_specialist_for_expected_route_field(monkeypatch):
    state = {
        "url": "https://example.test",
        "title": "Flights",
        "text": "Paris London",
        "actions": [
            {"id": "origin", "kind": "fill", "node": 15,
             "label": "Where from? Paris CDG", "role": "combobox", "value": "Paris"},
            {"id": "destination", "kind": "fill", "node": 16,
             "label": "Where to? ", "role": "combobox", "value": ""},
        ],
    }
    request, _, _, _ = build_request(
        state,
        "Fly from Paris (CDG) to London (LHR)",
        [],
        "base",
        DEFAULT_PROMPTS,
    )

    def unexpected_post(*_args):
        raise AssertionError("field specialist should not be called")

    monkeypatch.setattr(field_composite, "_post_json", unexpected_post)
    chooser = field_composite.make_field_composite_chooser(
        ModelConfig("base", "http://example.test"),
        "field-model",
        DEFAULT_PROMPTS,
        lambda *_args: {
            "choice": "destination",
            "operation": "TYPE_TEXT",
            "target": "2",
            "latency_ms": 100,
            "request": request,
            "raw_answers": {"type_text_target": {}},
        },
    )

    decision = chooser(state, "Fly from Paris (CDG) to London (LHR)", [])

    assert decision["target"] == "2"
    assert not decision["field_specialist_used"]
    assert decision["field_specialist_reason"] == "base_target_already_valid"
    assert decision["latency_ms"] == 100


def test_field_specialist_row_keeps_goal_conditioned_origin_destination_question():
    row = {
        "id": "field-row",
        "questions": json.dumps({
            "type_text_target": {
                "type": "choice",
                "criteria": {
                    "15": {"element": "[15] Where from? Paris CDG", "current_value": "Paris"},
                    "16": {"element": "[16] Where to? ", "current_value": ""},
                },
                "instructions": {"goal": "Fly from Paris (CDG) to London (LHR)"},
            },
        }),
        "gold": json.dumps({"type_text_target": {"label": "16"}}),
    }

    filtered = field_row(row)
    question = json.loads(filtered["questions"])["type_text_target"]

    assert set(json.loads(filtered["questions"])) == {"type_text_target"}
    assert question["criteria"]["16"]["goal"].startswith("Fly from Paris")
    assert filtered["representation"] == "goal_conditioned_candidate_v1"

    standard = field_row(row, goal_conditioned=False)
    standard_question = json.loads(standard["questions"])["type_text_target"]
    assert standard_question["criteria"]["16"] == {
        "element": "[16] Where to? ",
        "current_value": "",
    }
    assert standard["representation"] == "standard_candidate_v1"


def test_operation_specialist_row_drops_unrelated_target_questions():
    row = {
        "questions": json.dumps({
            "operation": {"type": "choice", "criteria": {"CLICK": "click"}},
            "click_target": {"type": "choice", "criteria": {"1": "button"}},
        }),
        "gold": json.dumps({
            "operation": {"label": "CLICK"},
            "click_target": {"label": "1"},
        }),
    }

    filtered = operation_row(row)

    assert set(json.loads(filtered["questions"])) == {"operation"}
    assert json.loads(filtered["gold"]) == {"operation": {"label": "CLICK"}}


def test_eval_tasks_are_disjoint_and_goal_is_stable():
    tasks = load_tasks()
    goals = [(task["split"], task_goal(task)) for task in tasks]
    assert len({goal for _, goal in goals}) == len(goals)
    assert {split for split, _ in goals} == {"train", "dev", "eval", "final_eval"}


def test_flight_verifier_requires_independent_final_evidence():
    task = {
        "origin": "Zurich", "destination": "London", "date": "2026-10-05",
    }
    observed = {
        "url": "https://www.google.com/travel/flights",
        "text": "Flights",
        "actions": [],
    }
    result = verify_flights(observed, task)
    assert not result["passed"]
    assert not any(result["checks"].values())


def test_flight_verifier_accepts_dynamic_airport_labels_and_requires_iata_code():
    task = {
        "origin": "Valencia (VLC)", "destination": "Berlin (BER)", "date": "2027-05-28",
    }
    encoded = "CBwQAhoeEgoyMDI3LTA1LTI4agcIARIDVkxDcgcIARIDQkVSQAFIAXABggELCP___________wGYAQI"
    flight = (
        "Nonstop. Leaves Valencia Airport on Friday, May 28 and arrives at Berlin "
        "Brandenburg Airport on Friday, May 28. Select flight"
    )
    observed = {
        "url": f"https://www.google.com/travel/flights/search?tfs={encoded}",
        "text": "Track prices departing 2027-05-28",
        "actions": [
            {"kind": "click", "label": "Change ticket type. One way", "value": "One way"},
            {"kind": "fill", "label": "Where from? València VLC", "value": "València"},
            {"kind": "fill", "label": "Where to? Berlin BER", "value": "Berlin"},
            {"kind": "fill", "label": "Departure", "value": "Fri, May 28"},
            {"kind": "click", "label": flight, "value": ""},
        ],
    }
    assert verify_flights(observed, task)["passed"]
    observed["actions"][1]["label"] = "Where from? València VLL"
    assert not verify_flights(observed, task)["checks"]["origin"]


def test_model_config_never_serializes_api_key():
    value = ModelConfig("jev", "https://example.test", "secret")
    assert "secret" not in json.dumps({"name": value.name, "endpoint": value.endpoint})


def test_successful_trajectory_becomes_clm_choice_row():
    request, _, _, _ = build_request(page(), "Find a book", [], "model", DEFAULT_PROMPTS)
    result = {
        "task": {"id": "train-example", "split": "train"},
        "prompt_sha256": "prompt",
        "snapshot": {"decisions": [{
            "request": request,
            "choice": "fill",
            "operation": "TYPE_TEXT",
            "target": "1",
            "elapsed_ms": 1,
        }], "history": [{
            "choice": "fill", "operation": "TYPE_TEXT", "target": "1", "executed_ms": 2,
        }], "status": "ready"},
    }
    row = choice_rows(result)[0]
    assert json.loads(row["gold"]) == {
        "operation": {"label": "TYPE_TEXT"},
        "type_text_target": {"label": "1"},
    }
    assert json.loads(row["questions"])["type_text_target"]["criteria"]["1"]
    result["snapshot"]["decisions"][0]["request"]["state"]["page"]["text"] = "Changed"
    assert choice_rows(result)[0]["id"] != row["id"]


def test_successful_joint_trajectory_preserves_complete_action_question():
    request, _, _, _ = build_request(page(), "Find a book", [], "model", DEFAULT_PROMPTS)
    criteria, _ = flatten_questions(request["questions"])
    joint_request = {
        **request,
        "questions": {"action": {"type": "choice", "criteria": criteria}},
    }
    result = {
        "task": {"id": "train-joint-example", "split": "train"},
        "prompt_sha256": "prompt",
        "snapshot": {"decisions": [{
            "request": joint_request,
            "choice": "fill",
            "operation": "TYPE_TEXT",
            "target": "1",
            "joint_action_label": "TYPE_TEXT:1",
            "elapsed_ms": 1,
        }], "history": [{
            "choice": "fill", "operation": "TYPE_TEXT", "target": "1", "executed_ms": 2,
        }], "status": "ready"},
    }

    row = choice_rows(result)[0]

    assert json.loads(row["gold"]) == {"action": {"label": "TYPE_TEXT:1"}}
    assert json.loads(row["questions"]) == joint_request["questions"]


def test_joint_action_row_accepts_already_joint_supervision():
    row = {
        "id": "route-a:0",
        "task_id": "route-a",
        "state": "{}",
        "questions": json.dumps({
            "action": {"criteria": {"CLICK:1": "click button Search"}},
        }),
        "gold": json.dumps({"action": {"label": "CLICK:1"}}),
    }

    converted = joint_action_row(row)

    assert converted is not None
    assert json.loads(converted["gold"]) == {"action": {"label": "CLICK:1"}}
    assert converted["joint_source_question"] == "action"


def test_unified_date_auxiliary_uses_joint_runtime_candidate_text():
    row = {
        "id": "date-row",
        "task_id": "calendar-exact-2026-12-20",
        "state": json.dumps({"requested_date": "2026-12-20"}),
        "questions": json.dumps({
            "click_target": {
                "criteria": {"0": "date: 2026-12-19", "1": "date: 2026-12-20"},
            }
        }),
        "gold": json.dumps({"click_target": {"label": "1"}}),
    }

    transformed = unified_date_auxiliary(row)

    assert json.loads(transformed["state"]) == {"requested_date": "2026-12-20"}
    assert json.loads(transformed["questions"])["action"]["criteria"] == {
        "CLICK:0": "click button date 2026-12-19",
        "CLICK:1": "click button date 2026-12-20",
    }
    assert json.loads(transformed["gold"]) == {"action": {"label": "CLICK:1"}}


def test_triggered_recovery_returns_to_clm_after_fixed_expert_window(monkeypatch):
    def fake_make_chooser(config, prompts):
        return lambda state, goal, history: config.name

    monkeypatch.setattr(collect_recovery, "make_chooser", fake_make_chooser)
    chooser = collect_recovery.recovery_chooser(
        collect_recovery.ModelConfig("clm", "clm"),
        collect_recovery.ModelConfig("expert", "expert"),
        {},
        switch_after=0,
        trigger_text="requested date",
        expert_steps=4,
        trigger_delay=1,
    )
    state = {"actions": [{"label": "requested date"}]}
    assert chooser(state, "goal", []) == "clm"
    assert [chooser(state, "goal", []) for _ in range(4)] == ["expert"] * 4
    assert chooser(state, "goal", []) == "clm"


def test_stage_triggered_recovery_returns_to_clm_after_fixed_expert_window(monkeypatch):
    def fake_make_chooser(config, prompts):
        return lambda state, goal, history: config.name

    monkeypatch.setattr(collect_recovery, "make_chooser", fake_make_chooser)
    chooser = collect_recovery.recovery_chooser(
        collect_recovery.ModelConfig("clm", "clm"),
        collect_recovery.ModelConfig("expert", "expert"),
        {},
        switch_after=0,
        trigger=lambda state, history: True,
        expert_steps=3,
    )
    state = {"actions": []}
    assert [chooser(state, "goal", []) for _ in range(3)] == ["expert"] * 3
    assert chooser(state, "goal", []) == "clm"


def test_after_requested_date_mode_builds_the_date_trigger():
    task = {"date": "2027-06-18"}
    assert collect_recovery.requested_date_trigger(task, "after-requested-date") == (
        "Friday, June 18, 2027"
    )


def test_after_search_recovery_triggers_on_results_url():
    trigger = collect_recovery.stage_trigger({}, "after-search")
    assert trigger({"url": "https://www.google.com/travel/flights/search?tfs=x"}, [])
    assert not trigger({"url": "https://www.google.com/travel/flights"}, [])


def test_after_origin_recovery_requires_requested_origin_and_empty_destination():
    trigger = collect_recovery.stage_trigger({"origin": "Stockholm"}, "after-origin")
    state = {"actions": [
        {
            "kind": "fill",
            "label": "Where from?",
            "current_value": "Stockholm",
        },
        {"kind": "fill", "label": "Where to? ", "current_value": ""},
    ]}
    assert trigger(state, [])
    state["actions"][1]["current_value"] = "Berlin"
    assert not trigger(state, [])


def test_completed_form_recovery_requires_filled_fields_and_search():
    trigger = collect_recovery.stage_trigger({}, "after-completed-form-action")
    state = {"actions": [
        {"kind": "fill", "label": "Where from?", "current_value": "Stockholm"},
        {"kind": "fill", "label": "Where to? ", "current_value": "Berlin"},
        {"kind": "fill", "label": "Departure", "current_value": "Wed, Apr 14"},
        {"kind": "click", "label": "Search"},
    ]}
    assert trigger(state, [])
    state["actions"][2]["current_value"] = ""
    assert not trigger(state, [])


def test_choice_content_deduplication_preserves_first_row():
    first = {"id": "a", "state": "s", "questions": "q", "gold": "g"}
    duplicate = {**first, "id": "b"}
    different = {"id": "c", "state": "s2", "questions": "q", "gold": "g"}

    rows, removed = _unique([first, duplicate, different])

    assert rows == [first, different]
    assert removed == 1


def test_calendar_stage_accepts_google_price_suffix():
    assert stage("Friday, April 30, 2027 , 159 US dollars") == "calendar_day"


def test_calendar_counterfactual_extracts_dates_and_rewrites_only_goal_text():
    row = {
        "questions": json.dumps({
            "click_target": {
                "type": "choice",
                "criteria": {
                    "7": {"element": "[7] Friday, April 30, 2027 , 159 US dollars"},
                    "8": {"element": "[8] Next"},
                },
                "instructions": {
                    "goal": "Find flights on June 3, 2027.",
                    "rules": ["Select the requested date."],
                },
            },
        }),
    }

    assert [(key, value.isoformat()) for key, value in _calendar_options(row)] == [
        ("7", "2027-04-30")
    ]
    rewritten = _replace_goal_date(
        json.loads(row["questions"]), "June 3, 2027", "April 30, 2027"
    )
    assert rewritten["click_target"]["instructions"]["goal"] == (
        "Find flights on April 30, 2027."
    )
    assert rewritten["click_target"]["instructions"]["rules"] == [
        "Select the requested date."
    ]


def test_choice_rehearsal_does_not_repeat_counterfactual_rows(tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    base = {"id": "base", "state": "s", "questions": "q", "gold": "g"}
    counterfactual = {
        **base,
        "id": "date",
        "augmentation": "calendar_date_counterfactual",
    }
    (source / "train.jsonl").write_text(
        json.dumps(base) + "\n" + json.dumps(counterfactual) + "\n"
    )
    (source / "test.jsonl").write_text("")

    result = add_rehearsal(source, tmp_path / "out", copies=2)

    assert result["base_rows"] == 1
    assert result["counterfactual_rows"] == 1
    assert result["added_train_rows"] == 2


def test_recovery_booster_keeps_base_and_selects_only_targeted_rows(tmp_path):
    base = tmp_path / "base"
    recovery = tmp_path / "recovery"
    base.mkdir()
    recovery.mkdir()
    base_row = {"id": "base", "state": "{}", "questions": "{}", "gold": "{}"}
    (base / "train.jsonl").write_text(json.dumps(base_row) + "\n")
    (base / "test.jsonl").write_text("")
    rows = [
        {
            "id": "destination",
            "task_id": "train-a",
            "state": "{}",
            "questions": json.dumps({"type_text_target": {"criteria": {
                "7": {"element": "[7] Where to? "},
            }}}),
            "gold": json.dumps({
                "operation": {"label": "TYPE_TEXT"},
                "type_text_target": {"label": "7"},
            }),
        },
        {
            "id": "wait",
            "task_id": "train-a",
            "state": "{}",
            "questions": "{}",
            "gold": json.dumps({"operation": {"label": "WAIT"}}),
        },
        {
            "id": "click",
            "task_id": "train-a",
            "state": "{}",
            "questions": json.dumps({"click_target": {"criteria": {
                "3": {"element": "[3] Search"},
            }}}),
            "gold": json.dumps({
                "operation": {"label": "CLICK"},
                "click_target": {"label": "3"},
            }),
        },
    ]
    (recovery / "train.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))

    manifest = build_recovery_booster(
        base,
        [recovery],
        tmp_path / "out",
        destination_copies=2,
        terminal_copies=3,
        search_copies=4,
    )

    assert manifest["recovery_rows_selected"] == 3
    assert manifest["added_train_rows"] == 9
    assert manifest["train_rows"] == 10


def test_calendar_specialist_keeps_only_rows_whose_gold_target_is_a_date():
    questions = {
        "click_target": {
            "type": "choice",
            "criteria": {
                "7": {"element": "[7] Friday, April 30, 2027 , 159 US dollars"},
                "8": {"element": "[8] Next"},
            },
        },
    }
    row = {"questions": json.dumps(questions), "gold": json.dumps({
        "click_target": {"label": "7"},
    })}
    assert _target_is_date(row)
    row["gold"] = json.dumps({"click_target": {"label": "8"}})
    assert not _target_is_date(row)


def test_calendar_specialist_can_keep_one_source_state_per_task():
    rows = [
        {"id": "a1", "task_id": "task-a", "source_row_id": "a"},
        {"id": "a2", "task_id": "task-a", "source_row_id": "a"},
        {"id": "b1", "task_id": "task-a", "source_row_id": "b"},
        {"id": "c1", "task_id": "task-c", "source_row_id": "c"},
    ]
    assert [row["id"] for row in _limit_source_states(rows, 1)] == ["a1", "a2", "c1"]


def test_structured_calendar_row_removes_non_date_candidates():
    row = {
        "id": "flight-step",
        "task_id": "flights-a-b-2027-04-30",
        "state": "{}",
        "questions": json.dumps({"click_target": {
            "criteria": {
                "7": {"element": "[7] Friday, April 30, 2027 , 159 US dollars"},
                "8": {"element": "[8] Next"},
            },
        }}),
        "gold": json.dumps({"click_target": {"label": "7"}}),
    }
    structured = structure_row(row)
    assert json.loads(structured["state"]) == {"requested_date": "2027-04-30"}
    assert json.loads(structured["questions"])["click_target"]["criteria"] == {
        "7": "date: 2027-04-30"
    }


def test_calendar_composite_normalizes_only_an_exact_visible_requested_date():
    request = {
        "questions": {
            "click_target": {
                "criteria": {
                    "7": {"element": "[7] Thursday, June 17, 2027 , 99 US dollars"},
                    "8": {"element": "[8] Friday, June 18, 2027 , 109 US dollars"},
                    "9": {"element": "[9] Next"},
                },
                "instructions": {
                    "goal": "Find one-way flights on June 18, 2027, for one adult.",
                },
            },
        },
    }

    specialist = calendar_specialist_request(request, "calendar-model")

    assert specialist == {
        "model": "calendar-model",
        "state": {"requested_date": "2027-06-18"},
        "questions": {
            "click_target": {
                "type": "choice",
                "criteria": {
                    "7": "date: 2027-06-17",
                    "8": "date: 2027-06-18",
                },
                "instructions": "Choose the candidate date exactly equal to requested_date.",
            }
        },
    }

    request["questions"]["click_target"]["instructions"]["goal"] = (
        "Find one-way flights on June 19, 2027, for one adult."
    )
    assert calendar_specialist_request(request, "calendar-model") is None

    request["questions"]["click_target"]["instructions"]["goal"] = (
        "Find one-way flights on June 18, 2027, for one adult."
    )
    request["questions"]["click_target"]["criteria"]["8"]["element"] = (
        "[8] Friday, June 18, 2027, departure date."
    )
    assert calendar_specialist_request(request, "calendar-model") is None


def test_calendar_stage_request_uses_small_stable_candidates():
    criteria = {
        str(day): {"element": f"[{day}] Monday, October {day}, 2026 ${100 + day}"}
        for day in range(1, 15)
    }
    criteria.update({
        "20": {"element": "[20] Next"},
        "21": {"element": "[21] Done. Search for one-way flights"},
    })
    request = {
        "questions": {
            "click_target": {
                "criteria": criteria,
                "instructions": {
                    "goal": "Find one-way flights on October 8, 2026, for one adult.",
                },
            },
        },
    }

    routed = calendar_stage_request(request, "calendar-stage", [])

    assert routed is not None
    body, targets = routed
    assert body["state"] == {
        "requested_date": "2026-10-08",
        "visible_date_min": "2026-10-01",
        "visible_date_max": "2026-10-01",
        "selected_date": None,
        "last_calendar_action": "none",
    }
    assert body["questions"]["calendar_stage"]["criteria"] == {
        "select_date": "select the requested date that is visible",
        "next_month": "move the calendar to later dates",
        "confirm": "confirm the selected requested date",
        "wait": "wait for the calendar animation to settle",
    }
    assert targets["select_date"] == "8"

    abstract, _ = calendar_stage_request(
        request,
        "calendar-stage",
        [],
        abstract_state=True,
    )
    assert abstract["state"] == {
        "requested_date_position": "visible",
        "requested_date_selected": False,
        "last_calendar_action": "none",
    }


def test_calendar_stage_request_marks_recent_navigation_for_learned_wait():
    criteria = {
        str(day): {"element": f"[{day}] Monday, October {day}, 2026"}
        for day in range(1, 15)
    }
    criteria["20"] = {"element": "[20] Next"}
    request = {
        "questions": {
            "click_target": {
                "criteria": criteria,
                "instructions": {
                    "goal": "Find one-way flights on December 8, 2026, for one adult.",
                },
            },
        },
    }

    body, _ = calendar_stage_request(
        request,
        "calendar-stage",
        [{"action": "Next"}],
    )

    assert body["state"]["last_calendar_action"] == "next_month"
    assert "select_date" not in body["questions"]["calendar_stage"]["criteria"]


def test_roundtrip_calendar_moves_from_departure_to_return_then_confirm():
    criteria = {
        str(day): {"element": f"[{day}] Monday, November {day}, 2026"}
        for day in range(1, 21)
    }
    criteria.update({
        "30": {"element": "[30] Next"},
        "31": {"element": "[31] Done. Search for round-trip flights"},
    })
    request = {
        "questions": {
            "click_target": {
                "criteria": criteria,
                "instructions": {
                    "goal": (
                        "Find round-trip flights from Berlin to Prague, departing on "
                        "November 10, 2026 and returning on November 15, 2026."
                    ),
                },
            },
        },
    }

    body, targets = calendar_stage_request(request, "calendar-stage", [])
    assert body["state"]["requested_date"] == "2026-11-10"
    assert targets["select_date"] == "10"

    criteria["10"]["element"] = "[10] Tuesday, November 10, 2026, departure date."
    body, targets = calendar_stage_request(request, "calendar-stage", [])
    assert body["state"]["requested_date"] == "2026-11-15"
    assert targets["select_date"] == "15"
    exact = calendar_specialist_request(request, "calendar-model")
    assert exact["state"] == {"requested_date": "2026-11-15"}

    criteria["15"]["element"] = "[15] Sunday, November 15, 2026, return date."
    body, targets = calendar_stage_request(request, "calendar-stage", [])
    assert body["state"]["requested_date"] == "2026-11-15"
    assert body["state"]["selected_date"] == "2026-11-15"
    assert "select_date" not in targets
    assert targets["confirm"] == "31"
    assert calendar_specialist_request(request, "calendar-model") is None


def test_roundtrip_calendar_accepts_stable_cached_date_labels():
    criteria = {
        str(day): {"element": f"[{day}] date 2026-11-{day:02d}"}
        for day in range(20, 29)
    }
    criteria.update({
        "30": {"element": "[30] Next"},
        "31": {"element": "[31] Done. Search for round-trip flights"},
    })
    request = {
        "questions": {
            "click_target": {
                "criteria": criteria,
                "instructions": {
                    "goal": (
                        "Find round-trip flights from Dublin to Barcelona, departing on "
                        "November 20, 2026 and returning on November 27, 2026."
                    ),
                },
            },
        },
    }

    criteria["20"]["element"] += " selected departure"
    body, targets = calendar_stage_request(request, "calendar-stage", [])
    assert body["state"]["requested_date"] == "2026-11-27"
    assert targets["select_date"] == "27"

    criteria["27"]["element"] += " selected return"
    body, targets = calendar_stage_request(request, "calendar-stage", [])
    assert body["state"]["selected_date"] == "2026-11-27"
    assert "select_date" not in targets
    assert targets["confirm"] == "31"


def test_roundtrip_where_else_keeps_the_active_airport_field():
    from experiments.browser_eval.manual_roundtrip import city_text_helper

    helper = city_text_helper({"origin": "Amsterdam", "destination": "Copenhagen"})
    origin_value, _ = helper({
        "field": {"label": "Where else?"},
        "recent_actions": [{"action": "Where from? ", "text": "Amsterdam"}],
    })
    destination_value, _ = helper({
        "field": {"label": "Where else?"},
        "recent_actions": [{"action": "Where to? ", "text": "Copenhagen"}],
    })

    assert origin_value == "Amsterdam"
    assert destination_value == "Copenhagen"


def test_roundtrip_control_initializes_one_way_outside_policy_history():
    from experiments.browser_eval.manual_roundtrip import set_initial_ticket_type

    closed = {
        "actions": [{
            "id": "ticket",
            "kind": "click",
            "label": "Change ticket type. Round trip",
            "value": "Round trip",
        }],
    }
    opened = {
        "actions": [
            {
                "id": "ticket",
                "kind": "click",
                "label": "Change ticket type. Round trip",
                "value": "Round trip",
            },
            {"id": "one-way", "kind": "click", "label": "One way", "value": ""},
        ],
    }
    selected = {
        "actions": [{
            "id": "ticket",
            "kind": "click",
            "label": "Change ticket type. One way",
            "value": "One way",
        }],
    }

    class Browser:
        def __init__(self):
            self.pages = iter((opened, selected))
            self.actions = []

        def act(self, action, page):
            self.actions.append((action["id"], page))

        def observe(self, screenshot=False):
            assert screenshot is False
            return next(self.pages)

    browser = Browser()
    agent = type("Agent", (), {
        "browser": browser,
        "screenshots": False,
        "state": {"page": closed, "history": [], "started_at": None},
    })()

    setup = set_initial_ticket_type(agent, "One way")

    assert setup == {
        "requested": "One way",
        "observed": "One way",
        "outside_policy_history": True,
    }
    assert [action_id for action_id, _ in browser.actions] == ["ticket", "one-way"]
    assert agent.state["page"] == selected
    assert agent.state["history"] == []
    assert agent.state["started_at"] is None


def test_calendar_stage_ignores_offscreen_accessibility_dates():
    criteria = {
        str(day): {"element": f"[{day}] Monday, November {day}, 2026"}
        for day in range(1, 15)
    }
    criteria.update({
        "53": {"element": "[53] Sunday, December 20, 2026"},
        "55": {"element": "[55] Next"},
        "56": {"element": "[56] Done."},
    })
    request = {
        "state": {"page": {"text": "October\nNovember\n1\n2\n3\n20\nDone"}},
        "questions": {
            "click_target": {
                "criteria": criteria,
                "instructions": {
                    "goal": "Find one-way flights on December 20, 2026, for one adult.",
                },
            },
        },
    }

    body, targets = calendar_stage_request(request, "calendar-stage", [])

    assert "select_date" not in body["questions"]["calendar_stage"]["criteria"]
    assert targets["next_month"] == "55"
    assert body["state"]["visible_date_max"] == "2026-11-01"
    assert calendar_specialist_request(request, "calendar-model") is None


def test_calendar_stage_recognizes_month_headings_with_years():
    criteria = {
        str(day): {"element": f"[{day}] Monday, January {day}, 2027"}
        for day in range(1, 29)
    }
    criteria.update({
        "30": {"element": "[30] Next"},
        "31": {"element": "[31] Done"},
    })
    request = {
        "state": {"page": {"text": "December\nJanuary 2027\nFebruary 2027"}},
        "questions": {
            "click_target": {
                "criteria": criteria,
                "instructions": {"goal": "Find one-way flights on January 18, 2027."},
            },
        },
    }

    body, targets = calendar_stage_request(request, "calendar-stage", [])

    assert body["state"]["visible_date_min"] == "2027-01-01"
    assert body["state"]["visible_date_max"] == "2027-01-01"
    assert targets["select_date"] == "18"


def test_form_stage_request_compacts_completed_fields_and_recent_search():
    request = {
        "state": {
            "page": {"url": "https://www.google.com/travel/flights", "title": "", "text": ""},
            "elements": [
                {"label": "Change ticket type. One way", "value": "One way"},
                {"label": "Where from?", "value": "Porto"},
                {"label": "Where to?", "value": ""},
                {"label": "Departure", "value": ""},
            ],
        },
        "questions": {
            "operation": {"instructions": {
                "goal": "Find one-way flights from Porto to Copenhagen on January 8, 2027.",
            }},
            "type_text_target": {"criteria": {
                "15": {"element": "[15] Where from?"},
                "16": {"element": "[16] Where to?"},
            }},
            "click_target": {"criteria": {
                "17": {"element": "[17] Open Departure"},
                "18": {"element": "[18] Search"},
            }},
        },
    }

    body, targets = form_stage_request(
        request,
        "form-stage",
        [{"action": "Search"}],
    )

    assert body["state"] == {
        "origin_matches_requested": True,
        "destination_matches_requested": False,
        "departure_complete": False,
        "last_form_action": "search",
    }
    assert set(body["questions"]["form_stage"]["criteria"]) == {
        "fill_origin", "fill_destination", "open_departure", "search", "wait",
    }
    assert targets["fill_destination"] == ("TYPE_TEXT", "16")
    assert targets["wait"] is None


def test_form_stage_request_does_not_intercept_results_page():
    request = {
        "state": {"page": {"url": "https://www.google.com/travel/flights/search"}},
        "questions": {},
    }
    assert form_stage_request(request, "form-stage", []) is None


def test_exact_calendar_controller_chooses_the_observed_matching_date():
    request = {
        "state": {"requested_date": "2027-06-03"},
        "questions": {
            "click_target": {
                "criteria": {
                    "58": "date: 2027-06-02",
                    "59": "date: 2027-06-03",
                    "60": "date: 2027-06-04",
                }
            }
        },
    }

    assert exact_date_answer(request) == {
        "choice": "59",
        "probabilities": {"58": 0.0, "59": 1.0, "60": 0.0},
        "confidence": 1.0,
    }


def _calendar_page(selected: str | None = None):
    actions = []
    for day in range(1, 15):
        label = f"Monday, October {day}, 2026"
        if selected == f"2026-10-{day:02d}":
            label += ", departure date."
        actions.append({
            "id": f"date-{day}",
            "kind": "click",
            "node": day,
            "label": label,
            "role": "button",
        })
    actions.extend([
        {"id": "previous", "kind": "click", "node": 20, "label": "Previous", "role": "button"},
        {"id": "next", "kind": "click", "node": 21, "label": "Next", "role": "button"},
        {"id": "done", "kind": "click", "node": 22, "label": "Done.", "role": "button"},
    ])
    return {
        "url": "https://www.google.com/travel/flights",
        "title": "Flights",
        "text": "Departure calendar",
        "actions": actions,
    }


def test_preemptive_calendar_controller_skips_base_for_exact_navigation(monkeypatch):
    def unexpected_base(*_args):
        raise AssertionError("base CLM should not run for deterministic calendar navigation")

    monkeypatch.setattr(calendar_composite, "make_chooser", lambda *_args: unexpected_base)
    chooser = calendar_composite.make_calendar_composite_chooser(
        ModelConfig("base", "https://example.test"),
        "exact",
        DEFAULT_PROMPTS,
        preemptive=True,
    )

    page = _calendar_page()
    page["actions"].append({"id": "wait", "kind": "wait", "label": "Wait for the page to update"})
    decision = chooser(
        page,
        "Find one-way flights from Zurich to London on December 18, 2026, for one adult.",
        [],
    )

    assert decision["choice"] == "next"
    assert decision["operation"] == "CLICK"
    assert decision["calendar_preempted_base"]
    assert decision["calendar_specialist_reason"] == "next_month"
    assert decision["usage"]["input_tokens"] == 0


def test_preemptive_calendar_controller_waits_after_navigation(monkeypatch):
    def unexpected_base(*_args):
        raise AssertionError("base CLM should not run while calendar navigation settles")

    monkeypatch.setattr(calendar_composite, "make_chooser", lambda *_args: unexpected_base)
    chooser = calendar_composite.make_calendar_composite_chooser(
        ModelConfig("base", "https://example.test"),
        "exact",
        DEFAULT_PROMPTS,
        preemptive=True,
    )

    page = _calendar_page()
    page["actions"].append({"id": "wait", "kind": "wait", "label": "Wait for the page to update"})
    decision = chooser(
        page,
        "Find one-way flights from Zurich to London on December 18, 2026, for one adult.",
        [{"action": "Next", "kind": "click", "page_changed": True}],
    )

    assert decision["choice"] == "wait"
    assert decision["operation"] == "WAIT"
    assert decision["calendar_preempted_base"]
    assert decision["calendar_specialist_reason"] == "settle_after_navigation"


def test_preemptive_calendar_controller_selects_then_confirms_without_base(monkeypatch):
    def unexpected_base(*_args):
        raise AssertionError("base CLM should not run for deterministic calendar navigation")

    monkeypatch.setattr(calendar_composite, "make_chooser", lambda *_args: unexpected_base)
    chooser = calendar_composite.make_calendar_composite_chooser(
        ModelConfig("base", "https://example.test"),
        "exact",
        DEFAULT_PROMPTS,
        preemptive=True,
    )
    goal = "Find one-way flights from Zurich to London on October 5, 2026, for one adult."

    selected = chooser(_calendar_page(), goal, [])
    confirmed = chooser(_calendar_page(selected="2026-10-05"), goal, [])

    assert selected["choice"] == "date-5"
    assert selected["calendar_specialist_reason"] == "exact_date"
    assert confirmed["choice"] == "done"
    assert confirmed["calendar_specialist_reason"] == "confirm"


def test_preemptive_learned_calendar_skips_base_when_requested_date_is_visible(monkeypatch):
    def unexpected_base(*_args):
        raise AssertionError("base CLM should not run for a visible requested date")

    def specialist(_config, body):
        assert body["state"] == {"requested_date": "2026-10-05"}
        return {
            "model": "calendar-cache",
            "answers": {"click_target": {
                "choice": "5",
                "confidence": 0.98,
                "probabilities": {
                    str(index): float(index == 5) for index in range(1, 15)
                },
            }},
            "usage": {"input_tokens": 0},
            "_transport": {"server_latency_ms": 2.0},
        }

    monkeypatch.setattr(calendar_composite, "make_chooser", lambda *_args: unexpected_base)
    monkeypatch.setattr(calendar_composite, "_post_json", specialist)
    chooser = calendar_composite.make_calendar_composite_chooser(
        ModelConfig("base", "https://example.test"),
        "calendar-cache",
        DEFAULT_PROMPTS,
        preemptive=True,
    )
    decision = chooser(
        _calendar_page(),
        "Find one-way flights from Zurich to London on October 5, 2026, for one adult.",
        [],
    )

    assert decision["choice"] == "date-5"
    assert decision["calendar_preempted_base"]
    assert decision["calendar_specialist_model"] == "calendar-cache"


def test_action_catalogs_are_canonical_and_warmed_in_batches(monkeypatch):
    assert date_candidates(
        __import__("datetime").date(2027, 1, 1),
        __import__("datetime").date(2027, 1, 3),
    ) == ["date: 2027-01-01", "date: 2027-01-02", "date: 2027-01-03"]
    assert airport_candidates(["cmh", "DUB", "cmh"]) == ["airport: CMH", "airport: DUB"]

    calls = []

    def fake_post(config, body):
        calls.append((config, body))
        return {"usage": {"input_tokens": len(body["questions"]["catalog"]["criteria"])}}

    monkeypatch.setattr(
        "experiments.browser_eval.precompute_action_embeddings._post_json",
        fake_post,
    )
    result = warm_actions(
        ModelConfig("airport-cache", "https://example.test"),
        [f"airport: A{index:02d}" for index in range(5)],
        batch=2,
    )

    assert result["calls"] == 3
    assert result["encoder_tokens"] == 5
    assert [len(body["questions"]["catalog"]["criteria"]) for _, body in calls] == [2, 2, 1]


def test_requested_date_queries_warm_the_exact_production_state(monkeypatch):
    calls = []

    def fake_post(config, body):
        calls.append((config, body))
        return {"usage": {"input_tokens": 3}}

    monkeypatch.setattr(
        "experiments.browser_eval.precompute_flight_embeddings._post_json",
        fake_post,
    )
    start = __import__("datetime").date(2027, 1, 8)
    body = requested_date_query(start, "calendar-cache")
    assert body["state"] == {"requested_date": "2027-01-08"}
    assert body["questions"]["click_target"]["instructions"] == (
        "Choose the candidate date exactly equal to requested_date."
    )

    result = warm_requested_date_queries(
        ModelConfig("calendar-cache", "https://example.test"),
        start,
        start + __import__("datetime").timedelta(days=2),
        workers=1,
    )

    assert result["requested_dates"] == 3
    assert result["calls"] == 3
    assert result["encoder_tokens"] == 9
    assert [request["state"]["requested_date"] for _, request in calls] == [
        "2027-01-08",
        "2027-01-09",
        "2027-01-10",
    ]


def test_exhaustive_calendar_exact_dataset_is_date_disjoint(tmp_path):
    date_module = __import__("datetime")
    requested = date_module.date(2027, 1, 8)
    row = exhaustive_calendar_exact_example(requested, 3)
    questions = json.loads(row["questions"])
    gold = json.loads(row["gold"])["click_target"]["label"]
    criteria = questions["click_target"]["criteria"]
    assert criteria[gold] == "date: 2027-01-08"
    assert "date: 2027-01-07" in criteria.values()
    assert "date: 2027-01-09" in criteria.values()

    manifest = build_exhaustive_calendar_exact_dataset(
        requested,
        requested + date_module.timedelta(days=9),
        tmp_path,
    )
    train = [json.loads(line) for line in (tmp_path / "train.jsonl").read_text().splitlines()]
    test = [json.loads(line) for line in (tmp_path / "test.jsonl").read_text().splitlines()]
    train_dates = {json.loads(row["state"])["requested_date"] for row in train}
    test_dates = {json.loads(row["state"])["requested_date"] for row in test}
    assert train_dates.isdisjoint(test_dates)
    assert manifest["train_rows"] == len(train)
    assert manifest["test_rows"] == len(test)


def test_openai_decisions_adapter_preserves_questions_and_candidates(monkeypatch):
    captured = {}

    def fake_post(config, body):
        captured.update(body)
        answers = []
        for question in body["questions"]:
            if question["name"] == "type_text_target":
                answers.append({"type": "refusal", "name": question["name"]})
                continue
            values = [choice["value"] for choice in question["choices"]]
            selected = "CLICK" if question["name"] == "operation" else values[0]
            answers.append({
                "type": "choice",
                "name": question["name"],
                "choice": selected,
                "confidence": 1.0,
                "probabilities": [
                    {"value": value, "probability": 1.0 if value == selected else 0.0}
                    for value in values
                ],
            })
        return {
            "model": config.name,
            "answers": answers,
            "usage": {"input_tokens": 42, "total_tokens": 42},
            "_transport": {"server_latency_ms": 5.0, "request_id": "req_test"},
        }

    monkeypatch.setattr(
        "experiments.browser_eval.openai_decisions._post_decision",
        fake_post,
    )
    chooser = make_openai_decisions_chooser(
        ModelConfig("gpt-6-luna", "https://api.openai.com/v1/decisions", "test"),
        DEFAULT_PROMPTS,
    )
    state = page()
    state["actions"].append({
        "id": "fill-two",
        "kind": "fill",
        "node": 2,
        "label": "Second field",
        "role": "textbox",
        "value": "",
    })
    decision = chooser(state, "Click Search", [])

    assert decision["operation"] == "CLICK"
    assert decision["choice"] == "click"
    assert decision["provider_request_id"] == "req_test"
    assert {question["name"] for question in captured["questions"]} == {
        "operation",
        "type_text_target",
    }
    operation = next(q for q in captured["questions"] if q["name"] == "operation")
    assert [choice["value"] for choice in operation["choices"]] == [
        "TYPE_TEXT",
        "CLICK",
        "WAIT",
        "DONE",
        "BLOCKED",
    ]
    assert json.loads(captured["input"])["page"]["url"] == "https://example.test"


def test_openai_decisions_request_serializes_structured_descriptions():
    request = {
        "model": "gpt-6-luna",
        "state": {"message": "damaged"},
        "questions": {
            "tool": {
                "type": "choice",
                "criteria": {
                    "refund": {"purpose": "Return money"},
                    "cancel": {"purpose": "Stop renewal"},
                },
                "instructions": {"rule": "Choose one"},
            }
        },
    }
    body = decisions_request(request)
    assert body["questions"][0]["choices"] == [
        {"value": "refund", "description": '{"purpose":"Return money"}'},
        {"value": "cancel", "description": '{"purpose":"Stop renewal"}'},
    ]


def test_training_candidate_catalog_excludes_states_and_deduplicates(tmp_path):
    source = tmp_path / "train.jsonl"
    source.write_text("\n".join([
        json.dumps({
            "state": {"secret": "excluded"},
            "gold": {"operation": {"label": "CLICK"}},
            "questions": json.dumps({
                "operation": {"criteria": {"0": "CLICK", "1": "TYPE_TEXT"}},
                "click_target": {"criteria": {
                    "7": {"element": "[7] Search", "role": "button"},
                }},
            }),
        }),
        json.dumps({
            "questions": {
                "operation": {"criteria": {"0": "CLICK"}},
                "click_target": {"criteria": {
                    "7": {"role": "button", "element": "[7] Search"},
                }},
            },
        }),
    ]) + "\n")

    assert candidate_catalog([source]) == [
        "CLICK",
        "TYPE_TEXT",
        {"element": "[7] Search", "role": "button"},
    ]


def test_progress_row_keeps_only_departure_or_search_targets():
    question = {
        "criteria": {
            "7": {"element": "[7] Open Departure", "role": "textbox"},
            "8": {"element": "[8] Search", "role": "button"},
        }
    }
    row = {
        "questions": json.dumps({"operation": {}, "click_target": question}),
        "gold": json.dumps({
            "operation": {"label": "CLICK"},
            "click_target": {"label": "7"},
        }),
    }
    selected = progress_row(row)
    assert set(json.loads(selected["questions"])) == {"click_target"}
    assert json.loads(selected["gold"])["click_target"]["label"] == "7"

    row["gold"] = json.dumps({"click_target": {"label": "9"}})
    assert progress_row(row) is None


def test_terminal_row_keeps_only_wait_or_done_on_results_pages():
    row = {
        "state": json.dumps({"page": {
            "url": "https://www.google.com/travel/flights/search?tfs=abc",
        }}),
        "questions": json.dumps({
            "operation": {"criteria": {"CLICK": "click", "DONE": "done"}},
            "click_target": {"criteria": {"1": "bag fees"}},
        }),
        "gold": json.dumps({
            "operation": {"label": "DONE"},
            "click_target": {"label": "1"},
        }),
    }

    selected = terminal_row(row)

    assert set(json.loads(selected["questions"])) == {"operation"}
    assert json.loads(selected["gold"]) == {"operation": {"label": "DONE"}}
    row["gold"] = json.dumps({"operation": {"label": "CLICK"}})
    assert terminal_row(row) is None
    row["gold"] = json.dumps({"operation": {"label": "WAIT"}})
    row["state"] = json.dumps({"page": {"url": "https://www.google.com/travel/flights"}})
    assert terminal_row(row) is None


def test_progress_specialist_requires_two_populated_route_fields():
    request = {
        "state": {"page": "state"},
        "questions": {"click_target": {
            "criteria": {
                "1": {"element": "[1] Open Where from? Zurich ZRH"},
                "2": {"element": "[2] Open Where to? London LHR"},
                "3": {"element": "[3] Open Departure"},
                "4": {"element": "[4] Search"},
            }
        }},
    }
    specialist = progress_specialist_request(request, "progress-model")
    assert specialist["model"] == "progress-model"
    assert set(specialist["questions"]) == {"click_target"}

    request["questions"]["click_target"]["criteria"]["2"]["element"] = "[2] Open Where to? "
    assert progress_specialist_request(request, "progress-model") is None


def _route_complete_page():
    return {
        "url": "https://www.google.com/travel/flights",
        "title": "Flights",
        "text": "Zurich to London",
        "actions": [
            {"id": "origin", "kind": "click", "node": 1,
             "label": "Open Where from? Zurich ZRH", "role": "combobox"},
            {"id": "destination", "kind": "click", "node": 2,
             "label": "Open Where to? London LHR", "role": "combobox"},
            {"id": "departure", "kind": "click", "node": 3,
             "label": "Open Departure", "role": "textbox"},
            {"id": "search", "kind": "click", "node": 4,
             "label": "Search", "role": "button"},
        ],
    }


def _base_click(target: str):
    choices = {"1": "origin", "2": "destination", "3": "departure", "4": "search"}
    return {
        "choice": choices[target],
        "operation": "CLICK",
        "target": target,
        "probabilities": {choices[target]: 1.0},
        "raw_answers": {"click_target": {}},
        "latency_ms": 25,
    }


def test_progress_composite_skips_specialist_for_valid_base_target(monkeypatch):
    def unexpected_post(*_args):
        raise AssertionError("progress specialist should not be called")

    monkeypatch.setattr(progress_composite, "_post_json", unexpected_post)
    chooser = progress_composite.make_progress_composite_chooser(
        ModelConfig("base", "https://example.test"),
        "progress-model",
        DEFAULT_PROMPTS,
        base_chooser=lambda *_args: _base_click("3"),
    )

    decision = chooser(_route_complete_page(), "Fly from Zurich to London", [])

    assert decision["target"] == "3"
    assert not decision["progress_specialist_used"]
    assert decision["progress_specialist_reason"] == "base_target_already_valid"
    assert decision["latency_ms"] == 25


def test_progress_composite_recovers_suspicious_base_target(monkeypatch):
    def specialist_post(config, request):
        assert config.name == "progress-model"
        assert set(request["questions"]) == {"click_target"}
        return {
            "model": "progress-model",
            "answers": {"click_target": {
                "choice": "4",
                "probabilities": {"1": 0.0, "2": 0.0, "3": 0.1, "4": 0.9},
                "confidence": 0.9,
            }},
        }

    monkeypatch.setattr(progress_composite, "_post_json", specialist_post)
    chooser = progress_composite.make_progress_composite_chooser(
        ModelConfig("base", "https://example.test"),
        "progress-model",
        DEFAULT_PROMPTS,
        base_chooser=lambda *_args: _base_click("1"),
    )

    decision = chooser(_route_complete_page(), "Fly from Zurich to London", [])

    assert decision["progress_base_target"] == "1"
    assert decision["target"] == "4"
    assert decision["choice"] == "search"
    assert decision["progress_specialist_used"]
    assert decision["progress_specialist_reason"] == "suspicious_route_complete_target"


def _results_page():
    return {
        "url": "https://www.google.com/travel/flights/search?tfs=abc",
        "title": "Flights from Zurich to London",
        "text": "Best departing flights",
        "actions": [
            {"id": "bag-fees", "kind": "click", "node": 1,
             "label": "Bag fees", "role": "button"},
            {"id": "wait", "kind": "wait", "label": "Wait for the page to update"},
        ],
    }


def test_terminal_composite_recovers_nonterminal_results_action(monkeypatch):
    def specialist_post(config, request):
        assert config.name == "terminal-model"
        criteria = request["questions"]["operation"]["criteria"]
        return {
            "model": "terminal-model",
            "answers": {"operation": {
                "choice": "DONE",
                "probabilities": {
                    label: 1.0 if label == "DONE" else 0.0 for label in criteria
                },
                "confidence": 1.0,
            }},
        }

    monkeypatch.setattr(terminal_composite, "_post_json", specialist_post)
    chooser = terminal_composite.make_terminal_composite_chooser(
        ModelConfig("base", "https://example.test"),
        "terminal-model",
        DEFAULT_PROMPTS,
        base_chooser=lambda *_args: {
            "choice": "bag-fees",
            "operation": "CLICK",
            "target": "1",
            "raw_answers": {"operation": {}},
            "latency_ms": 20,
        },
    )

    decision = chooser(_results_page(), "Find flights from Zurich to London", [])

    assert decision["terminal_base_operation"] == "CLICK"
    assert decision["operation"] == "DONE"
    assert decision["choice"] == "DONE"
    assert decision["terminal_specialist_used"]


def test_terminal_composite_skips_specialist_for_done(monkeypatch):
    def unexpected_post(*_args):
        raise AssertionError("terminal specialist should not be called")

    monkeypatch.setattr(terminal_composite, "_post_json", unexpected_post)
    chooser = terminal_composite.make_terminal_composite_chooser(
        ModelConfig("base", "https://example.test"),
        "terminal-model",
        DEFAULT_PROMPTS,
        base_chooser=lambda *_args: {
            "choice": "DONE",
            "operation": "DONE",
            "target": None,
            "raw_answers": {"operation": {}},
            "latency_ms": 20,
        },
    )

    decision = chooser(_results_page(), "Find flights from Zurich to London", [])

    assert decision["operation"] == "DONE"
    assert not decision["terminal_specialist_used"]
    assert decision["terminal_specialist_reason"] == "base_operation_already_terminal"

def test_calendar_controller_keeps_navigation_and_date_candidates():
    row = {
        "id": "flight-step",
        "task_id": "flights-a-b-2027-04-30",
        "state": "{}",
        "questions": json.dumps({"click_target": {
            "criteria": {
                "7": {"element": "[7] Friday, April 30, 2027 , 159 US dollars"},
                "8": {"element": "[8] Next"},
                "9": {"element": "[9] Done. Search for one-way flights"},
            },
        }}),
        "gold": json.dumps({"click_target": {"label": "8"}}),
    }
    structured = structure_controller(row, "2027-06-01", "8", "next")
    assert json.loads(structured["state"]) == {
        "requested_date": "2027-06-01",
        "visible_date_min": "2027-04-30",
        "visible_date_max": "2027-04-30",
        "selected_date": None,
    }
    assert json.loads(structured["questions"])["click_target"]["criteria"] == {
        "7": "date: 2027-04-30",
        "8": "next_month",
        "9": "confirm_calendar",
    }


def test_cross_route_cache_keeps_only_candidates_shared_across_tasks(tmp_path):
    source = tmp_path / "train.jsonl"
    rows = [
        {
            "task_id": "route-a",
            "questions": {
                "operation": {
                    "criteria": {
                        "CLICK": "Click an element",
                        "TYPE_TEXT": "Type text",
                    }
                }
            },
        },
        {
            "task_id": "route-b",
            "questions": {
                "operation": {
                    "criteria": {
                        "CLICK": "Click an element",
                        "DONE": "Finish the task",
                    }
                }
            },
        },
    ]
    source.write_text("".join(json.dumps(row) + "\n" for row in rows))

    assert cross_route_candidates([source], min_tasks=2) == ["Click an element"]


def test_joint_action_row_flattens_operation_and_target():
    request, _, _, _ = build_request(page(), "Fill the search field", [], "test", DEFAULT_PROMPTS)
    row = {
        "id": "route-a:0",
        "task_id": "route-a",
        "state": json.dumps(request["state"]),
        "questions": json.dumps(request["questions"]),
        "gold": json.dumps({
            "operation": {"label": "TYPE_TEXT"},
            "type_text_target": {"label": "1"},
        }),
    }

    converted = joint_action_row(row)

    assert converted is not None
    questions = json.loads(converted["questions"])
    assert questions["action"]["criteria"]["TYPE_TEXT:1"] == "type text into textbox Search"
    assert json.loads(converted["gold"]) == {"action": {"label": "TYPE_TEXT:1"}}


def test_joint_action_row_rejects_operation_only_target_rehearsal():
    request, _, _, _ = build_request(page(), "Fill the search field", [], "test", DEFAULT_PROMPTS)
    row = {
        "id": "route-a:0",
        "task_id": "route-a",
        "state": json.dumps(request["state"]),
        "questions": json.dumps(request["questions"]),
        "gold": json.dumps({"operation": {"label": "TYPE_TEXT"}}),
    }

    assert joint_action_row(row) is None


def test_joint_action_row_can_include_focused_target_supervision():
    request, _, _, _ = build_request(page(), "Fill the search field", [], "test", DEFAULT_PROMPTS)
    row = {
        "id": "route-a:0",
        "task_id": "route-a",
        "state": json.dumps(request["state"]),
        "questions": json.dumps({"type_text_target": request["questions"]["type_text_target"]}),
        "gold": json.dumps({"type_text_target": {"label": "1"}}),
    }

    converted = joint_action_row(row, include_focused=True)

    assert converted is not None
    assert json.loads(converted["gold"]) == {"action": {"label": "TYPE_TEXT:1"}}
    assert converted["joint_source_question"] == "type_text_target"


def test_joint_actions_disambiguate_duplicate_visible_targets():
    questions = {
        "operation": {
            "criteria": {"CLICK": "Click an element"},
        },
        "click_target": {
            "criteria": {
                "3": {"element": "[3] Barcelona, Spain", "role": "option"},
                "7": {"element": "[7] Barcelona, Spain", "role": "option"},
            }
        },
    }

    criteria, _ = flatten_questions(questions)

    assert criteria == {
        "CLICK:3": "click option Barcelona, Spain | occurrence 1 of 2",
        "CLICK:7": "click option Barcelona, Spain | occurrence 2 of 2",
    }


def test_candidate_actions_reads_joint_action_request():
    request, _, _, _ = build_request(page(), "Fill the search field", [], "test", DEFAULT_PROMPTS)
    row = {
        "id": "route-a:0",
        "task_id": "route-a",
        "state": json.dumps(request["state"]),
        "questions": json.dumps(request["questions"]),
        "gold": json.dumps({
            "operation": {"label": "TYPE_TEXT"},
            "type_text_target": {"label": "1"},
        }),
    }
    converted = joint_action_row(row)
    joint = {
        "state": request["state"],
        "questions": json.loads(converted["questions"]),
    }

    candidates = candidate_actions(joint)

    selected = next(item for item in candidates if item["id"] == "TYPE_TEXT:1")
    assert selected["operation"] == "TYPE_TEXT"
    assert selected["target"] == "1"
    assert selected["target_element"]["label"] == "Search"


def test_joint_flight_cache_candidates_use_live_canonical_action_text():
    airports = joint_airport_candidates()
    dates = joint_date_candidates(
        __import__("datetime").date(2026, 11, 20),
        __import__("datetime").date(2026, 11, 21),
    )

    assert len(airports) == 26**3
    assert airports[0] == "click option airport AAA"
    assert airports[-1] == "click option airport ZZZ"
    assert dates == [
        "click button date 2026-11-20",
        "click button date 2026-11-21",
    ]


def _hard_negative_row(row_id="route-a:0"):
    return {
        "id": row_id,
        "task_id": "route-a",
        "state": json.dumps({"page": {"text": "Where from? Zurich"}, "recent_actions": []}),
        "questions": json.dumps({
            "action": {
                "type": "choice",
                "criteria": {
                    "CLICK:1": "click option Zurich, Switzerland",
                    "CLICK:2": "click option Zurich, Kansas",
                    "CLICK:3": "click option Zurich Airport parking",
                    "WAIT": "wait",
                },
                "instructions": {"goal": "Find flights from Zurich to London"},
            }
        }),
        "gold": json.dumps({"action": {"label": "CLICK:1"}}),
    }


def test_qwen_hard_negative_payload_excludes_gold_and_validates_real_ids():
    examples = unique_hard_negative_examples([_hard_negative_row()], top_k=2)
    payload, key_to_signature = hard_negative_payload(
        HardNegativeTeacherConfig("https://example.test/v1", "qwen-27b", top_k=2),
        examples,
    )
    schema = payload["response_format"]["json_schema"]["schema"]
    allowed = schema["properties"]["r0"]["properties"]["candidate_ids"]["items"]["enum"]
    assert "CLICK:1" not in allowed
    assert set(allowed) == {"CLICK:2", "CLICK:3", "WAIT"}

    validated = validate_hard_negative_batch(
        examples,
        {"r0": {"candidate_ids": ["CLICK:2", "CLICK:3"], "reason": "Nearby lookalikes"}},
        key_to_signature,
    )
    assert validated[0]["negative_candidate_ids"] == ["CLICK:2", "CLICK:3"]


def test_qwen_hard_negative_dataset_reuses_duplicate_label_and_keeps_holdout(tmp_path):
    base = tmp_path / "base"
    base.mkdir()
    rows = [_hard_negative_row("route-a:0"), _hard_negative_row("route-a:1")]
    (base / "train.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
    heldout = {**_hard_negative_row("route-b:0"), "task_id": "route-b"}
    (base / "test.jsonl").write_text(json.dumps(heldout) + "\n")
    generations = tmp_path / "generations.jsonl"
    generations.write_text(json.dumps({
        "signature": hard_negative_signature(rows[0]),
        "source_id": rows[0]["id"],
        "task_id": "route-a",
        "gold_candidate_id": "CLICK:1",
        "negative_candidate_ids": ["CLICK:2", "CLICK:3"],
        "reason": "Two plausible Zurich lookalikes",
        "teacher_model": "qwen-27b",
        "provider_model": "qwen-27b",
    }) + "\n")

    manifest = build_qwen_hard_negative_dataset(base, generations, tmp_path / "output")

    assert manifest["unique_generated_steps"] == 1
    assert manifest["focused_rows"] == 2
    assert manifest["augmented_train_rows"] == 4
    assert manifest["test_unchanged_from_base"]
    focused = [
        json.loads(line)
        for line in (tmp_path / "output/focused/train.jsonl").read_text().splitlines()
    ]
    assert set(json.loads(focused[0]["questions"])["action"]["criteria"]) == {
        "CLICK:1", "CLICK:2", "CLICK:3"
    }
    assert focused[0]["id"] == rows[0]["id"]
    assert focused[0]["augmentation_id"].endswith(":qwen-hardneg-v1")


def test_qwen_hard_negative_curriculum_keeps_errors_and_low_margin_rows(tmp_path):
    base = tmp_path / "base"
    base.mkdir()
    rows = [_hard_negative_row("route-a:0"), _hard_negative_row("route-a:1")]
    (base / "train.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
    heldout = {**_hard_negative_row("route-b:0"), "task_id": "route-b"}
    (base / "test.jsonl").write_text(json.dumps(heldout) + "\n")
    focused = tmp_path / "focused.jsonl"
    focused.write_text("".join(json.dumps(row) + "\n" for row in rows))
    scores = tmp_path / "scores.jsonl"
    scores.write_text("".join(json.dumps(row) + "\n" for row in [
        {
            "id": "route-a:0",
            "comparisons": {"action": {
                "gold": "CLICK:1", "predicted": "CLICK:2", "correct": False,
                "probabilities": {"CLICK:1": 0.3, "CLICK:2": 0.6, "CLICK:3": 0.1},
            }},
        },
        {
            "id": "route-a:1",
            "comparisons": {"action": {
                "gold": "CLICK:1", "predicted": "CLICK:1", "correct": True,
                "probabilities": {"CLICK:1": 0.9, "CLICK:2": 0.08, "CLICK:3": 0.02},
            }},
        },
    ]))

    manifest = build_qwen_hard_negative_curriculum(
        base, focused, scores, tmp_path / "curriculum", min_probability_ratio=0.2, copies=3
    )

    assert manifest["selected_unique_rows"] == 1
    assert manifest["selected_baseline_errors"] == 1
    assert manifest["rehearsal_rows"] == 3
    assert manifest["train_rows"] == 5
    assert manifest["test_unchanged_from_base"]
