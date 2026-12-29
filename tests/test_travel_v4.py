"""Offline coverage for the shared travel policy and its browser observations."""

import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from experiments.browser_eval import manual_flight, manual_roundtrip, runner
from experiments.browser_eval.protocol import DEFAULT_PROMPTS, ModelConfig
from experiments.google_flight_constraints import browser, policy
from experiments.google_flight_constraints import runner as constraints
from experiments.google_flight_constraints.state import constraint_status
from experiments.google_lodging import runner as lodging
from jev_ultrafast.browser import Browser, StalePage

ROUTE = ["--origin", "Edmonton", "--destination", "Ottawa"]
ONE_WAY = [*ROUTE, "--date", "2027-02-04"]


def test_latency_weights_decisions_and_skips_empty_attempts():
    results = [
        {"metrics": {"decision_count": n, "mean_decision_latency_ms": ms}}
        for n, ms in [(0, None), (1, 100), (3, 20)]
    ]
    assert runner.mean_decision_latency_ms(results) == 40
    assert runner.mean_decision_latency_ms(results[:1]) is None


@pytest.mark.parametrize(("module", "arguments"), [
    (runner, ["--model", "clm"]),
    (manual_flight, ONE_WAY),
    (manual_roundtrip, [*ROUTE, "--departure", "2027-02-04", "--return-date", "2027-02-06"]),
    (constraints, []),
    (lodging, []),
])
def test_default_travel_checkpoint(monkeypatch, tmp_path, module, arguments):
    # Stop before the browser starts or any provider is called.
    configure = Mock(side_effect=StopIteration)
    monkeypatch.setattr(module, "model_config", configure)
    monkeypatch.setattr(module, "load_env", lambda _: None)
    monkeypatch.setattr(sys, "argv", ["test", *arguments, "--output", str(tmp_path)])
    with pytest.raises(StopIteration):
        module.main()
    assert configure.call_args.args[:3] == ("clm", "http://127.0.0.1:8131", "clm-travel-shared-v4")


def test_shared_flight_calendar_and_legacy_model_override(monkeypatch, tmp_path):
    from experiments.browser_eval import calendar_multitask_composite, stable_flight_state

    general, calendar = Mock(), Mock()
    monkeypatch.setattr(stable_flight_state, "make_stable_joint_action_chooser", general)
    monkeypatch.setattr(calendar_multitask_composite, "make_calendar_multitask_composite_chooser", calendar)
    run = Mock(side_effect=StopIteration)
    monkeypatch.setattr(manual_flight, "run_task", run)
    monkeypatch.setattr(manual_flight, "load_env", lambda _: None)
    argv = ["test", *ONE_WAY, "--output", str(tmp_path)]
    monkeypatch.setattr(sys, "argv", argv)
    with pytest.raises(StopIteration):
        manual_flight.main()
    assert general.call_args.args[0].name == calendar.call_args.args[1] == runner.TRAVEL_MODEL
    assert general.call_args.kwargs["results_evidence_gate"]
    assert calendar.call_args.kwargs["base_choose"] is general.return_value
    assert run.call_args.kwargs["wait_backoff_ms"] == 200
    helper = run.call_args.kwargs["field_text_override"]
    assert helper({"field": {"label": "Where from?"}})[0] == "Edmonton"
    monkeypatch.setattr(sys, "argv", [*argv, "--clm-model", "clm-raw", "--clm-url", "http://example.test"])
    with pytest.raises(StopIteration):
        manual_flight.main()
    assert run.call_args.args[1].name == "clm-raw"
    assert run.call_args.kwargs["field_text_override"] is None
    assert run.call_args.kwargs["wait_backoff_ms"] == 0
    assert calendar.call_count == 1


def test_price_dialog_uses_measured_value(monkeypatch):
    page = {
        "url": "https://www.google.com/travel/flights/search",
        "title": "Flights",
        "text": "Flight results",
        "actions": [
            {"kind": "click", "role": "button", "id": "price", "node": 1, "label": "Price, Not selected"},
            {"kind": "click", "role": "button", "id": "close", "node": 2, "label": "Close dialog"},
        ],
    }
    for price in (400, 600, 800):
        page["actions"].append({
            "kind": "select", "id": f"price-{price}", "node": 3, "role": "slider",
            "label": f"Maximum price → ${price}", "constraint_price_value": price,
            "value": str(price), "current_value": "600",
        })
    post = Mock(side_effect=StopIteration)
    monkeypatch.setattr(policy, "_post_json", post)
    task = {"constraints": {"max_price_usd": 700}}
    choose = policy.make_constraint_chooser(ModelConfig(runner.TRAVEL_MODEL, ""), DEFAULT_PROMPTS, task, None)
    with pytest.raises(StopIteration):
        choose(page, "Find flights below $700", [])
    body = post.call_args.args[1]
    assert body["state"]["constraint_status"]["current_max_price_usd"] == 600
    assert set(body["questions"]["flight_constraint"]["criteria"]) == {"CLICK:2"}


def test_past_slider_action_is_not_evidence_of_an_active_cap():
    body = {"state": {"recent_actions": [{"action": "Maximum price → $600"}]}}
    assert constraint_status(body, {"constraints": {"max_price_usd": 600}})["current_max_price_usd"] is None


def test_price_settling_observes_without_replaying_actions(monkeypatch):
    menu = {"url": "https://www.google.com/travel/flights/search", "actions": [{"label": "Price, Not selected"}]}
    loaded = {**menu, "actions": [*menu["actions"], {"label": "Select flight"}]}
    observed = Mock(side_effect=[menu, loaded, menu])
    monkeypatch.setattr(Browser, "observe", observed)
    monkeypatch.setattr(browser.time, "sleep", lambda _: None)
    tab = object.__new__(Browser)
    monkeypatch.setattr(tab, "evaluate", lambda _: [])
    cleanup = browser.install_constraint_browser({"constraints": {"max_price_usd": 500}})
    try:
        assert tab.observe() is loaded
        assert tab.observe() is menu
        assert observed.call_count == 3
    finally:
        cleanup()


def test_rental_switch_discards_the_old_hotel_input(monkeypatch):
    switch = {"label": "Vacation rentals"}
    actions = [{"label": "Search for places, hotels and more"}, {"label": "Open Check-in"}, switch]
    old, fresh = {"actions": actions}, {"actions": actions.copy()}
    tab = Mock()
    tab.observe.side_effect = [StalePage("transition"), fresh]
    agent = SimpleNamespace(browser=tab, state={"page": old})
    marker = object()
    refresh = Mock(return_value=True)
    monkeypatch.setattr(lodging, "_location_refresh_marker", lambda _: marker)
    monkeypatch.setattr(lodging, "_wait_for_location_refresh", refresh)
    monkeypatch.setattr(lodging.time, "sleep", lambda _: None)
    lodging.prepare_surface(agent, {"surface": "vacation_rentals"})
    tab.act.assert_called_once_with(switch, old)
    refresh.assert_called_once_with(tab, marker, timeout=2.0)
    assert agent.state["page"] is fresh
