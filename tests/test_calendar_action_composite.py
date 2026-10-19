from experiments.browser_eval.calendar_action_composite import calendar_action_request
from experiments.browser_eval.calendar_multitask_composite import calendar_multitask_request


def _request():
    return {
        "state": {"page": {"text": "October\nNovember"}},
        "questions": {
            "click_target": {
                "instructions": {
                    "goal": "Find one-way flights on October 20, 2027."
                },
                "criteria": {
                    "1": {"element": "[1] Previous"},
                    "2": {"element": "[2] Next"},
                    "3": {"element": "[3] Done"},
                    **{
                        str(10 + day): {
                            "element": f"[{10 + day}] Wednesday, October {day}, 2027"
                        }
                        for day in range(1, 32)
                    },
                },
            }
        },
    }


def test_calendar_action_request_is_one_choice_over_dates_and_controls():
    routed = calendar_action_request(_request(), "calendar-v1", [])

    assert routed is not None
    body, targets = routed
    assert body["model"] == "calendar-v1"
    assert set(body["questions"]) == {"calendar_action"}
    criteria = body["questions"]["calendar_action"]["criteria"]
    assert criteria["date:2027-10-20"] == "select date 2027-10-20"
    assert criteria["next_month"] == "move the calendar to later dates"
    assert criteria["confirm"] == "confirm the selected requested date"
    assert criteria["wait"] == "wait for the calendar animation to settle"
    assert targets["date:2027-10-20"] == "30"
    assert targets["next_month"] == "2"
    assert targets["wait"] is None
    assert body["state"] == {
        "requested_date": "2027-10-20",
        "visible_month_min": "2027-10-01",
        "visible_month_max": "2027-10-01",
        "selected_date": None,
        "last_calendar_action": "none",
    }


def test_calendar_action_request_tracks_recent_navigation_for_learned_wait():
    body, _ = calendar_action_request(
        _request(),
        "calendar-v1",
        [{"action": "Next"}],
    )
    assert body["state"]["last_calendar_action"] == "next_month"


def test_calendar_action_request_ignores_non_dense_pages():
    request = _request()
    request["questions"]["click_target"]["criteria"] = {
        "1": {"element": "[1] Wednesday, October 20, 2027"},
        "2": {"element": "[2] Next"},
    }
    assert calendar_action_request(request, "calendar-v1", []) is None


def test_calendar_multitask_request_uses_one_model_for_calendar_stage():
    routed = calendar_multitask_request(_request(), "calendar-multitask-v1", [])

    assert routed is not None
    body, stage_targets = routed
    assert body["model"] == "calendar-multitask-v1"
    assert set(body["questions"]) == {"calendar_stage"}
    assert "select_date" in body["questions"]["calendar_stage"]["criteria"]
    assert stage_targets["select_date"] == "30"
