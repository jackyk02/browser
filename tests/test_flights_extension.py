import base64
import io
import json
import threading
import urllib.error
import urllib.request
import wave
from datetime import date, timedelta
from http.server import ThreadingHTTPServer

import pytest

from extension.build import OUTPUT, page_scripts
from extension.request import assume, checked, clean
from extension.service import BadRequest, make_handler, next_step, read_draft
from extension.speech import is_quiet, read_wav
from extension.stay import hotel_class
from extension.wording import find_day, resolve_day, shift

TASK = {"origin": "Toulouse", "destination": "Lisbon", "date": "2027-03-09"}
SEARCH = "https://www.google.com/travel/flights/search?tfs=" + base64.urlsafe_b64encode(b"\x12\n2027-03-09").decode()


def action(number, kind, label, value="", role="button"):
    return {"id": f"e{number}", "node": number, "kind": kind, "label": label, "value": value, "role": role}


def page(url=SEARCH, text="", flights=("Tuesday, March 9",), origin="Toulouse"):
    actions = [
        action(1, "click", "Change ticket type. One way", "One way", "combobox"),
        action(2, "fill", "Where from?", origin, "combobox"),
        action(3, "fill", "Where to?", "Lisbon", "combobox"),
        action(4, "fill", "Departure", "Tue, Mar 9", "textbox"),
        *[action(5 + i, "click", f"From 69 US dollars. Leaves on {day}. Select flight", role="link")
          for i, day in enumerate(flights)],
    ]
    return {"url": url, "title": "Flights", "text": text, "actions": actions}


def choosing(choice):
    return lambda *_args: {"choice": choice, "confidence": 0.9, "latency_ms": 3}


def never(*_args):
    raise AssertionError("the model must not be asked")


def step(choose=never, history=(), **kwargs):
    return next_step({"task": TASK, "page": page(**kwargs), "history": list(history)}, choose)


def did(label, kind="click", changed=True):
    return {"action": label, "kind": kind, "text": None, "page_changed": changed}


def test_generated_scripts_match_the_harness():
    assert {name: (OUTPUT / name).read_text() for name in page_scripts()} == page_scripts()


def test_done_needs_the_verifier_not_the_model():
    assert step()["type"] == "done"
    wrong = step(choosing("DONE"), flights=("Wednesday, March 10",))
    assert (wrong["type"], wrong["reason"]) == ("stop", "model_stopped")
    assert step(choosing("DONE"), origin="Paris")["checks"]["origin"] is False


@pytest.mark.parametrize("url,text,reason", [
    ("https://www.google.com/sorry/index", "", "google_blocked"),
    (SEARCH, "Our systems have detected unusual traffic", "google_blocked"),
    ("https://consent.google.com/m", "", "consent"),
    ("https://example.com/travel/flights", "", "left_flights"),
    ("https://www.google.com/search?q=x", "", "left_flights"),
])
def test_stops_without_asking_the_model(url, text, reason):
    assert step(url=url, text=text, flights=())["reason"] == reason


def test_limits():
    error = {"text": "Oops, something went wrong.", "flights": ()}
    failing = page(**error)
    failing["actions"].append(action(30, "click", "Reload"))
    assert ask(TASK, failing, choosing("e30"), [did("Reload", changed=False)] * 2)["type"] == "act"
    assert step(history=[did("Reload")] * 3, **error)["reason"] == "google_error"
    assert step(history=[did("Next")] * 72, flights=())["reason"] == "budget"
    assert step(history=[did("Search", changed=False)] * 3, flights=())["reason"] == "stuck"


def test_returns_only_an_observed_action_and_exact_text():
    reply = step(choosing("e3"), flights=())
    assert (reply["type"], reply["id"], reply["text"]) == ("act", "e3", "Lisbon")
    assert step(choosing("e99"), flights=())["reason"] == "invalid_choice"


@pytest.mark.parametrize("change", [
    {"task": {**TASK, "origin": ""}}, {"task": {**TASK, "date": "March 9"}}, {"task": None},
    {"page": {}}, {"history": None}, {"page": {**page(), "actions": [{"id": "e1", "kind": "evaluate", "label": "x"}]}},
])
def test_rejects_bad_requests(change):
    with pytest.raises(BadRequest):
        next_step({"task": TASK, "page": page(), "history": [], **change}, never)


def test_only_the_extension_can_call_the_service():
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(never, lambda: True))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    body = json.dumps({"task": TASK, "page": page(), "history": []}).encode()

    def post(**headers):
        request = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/step", body,
                                         {"Content-Type": "application/json", **headers})
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status
        except urllib.error.HTTPError as error:
            return error.code

    try:
        assert post(Origin="chrome-extension://abc") == 200
        assert post(Origin="https://example.com") == 403
        assert post(Host="attacker.example") == 403
        assert post(**{"Content-Type": "text/plain"}) == 403
    finally:
        server.shutdown()
        server.server_close()


ROUND = {**TASK, "return": "2027-03-16"}


def round_page(trip="Round trip", back="Tue, Mar 16", dates=b"\x12\n2027-03-09\x12\n2027-03-16", **kwargs):
    result = page(**kwargs)
    result["url"] = SEARCH.split("tfs=")[0] + "tfs=" + base64.urlsafe_b64encode(dates).decode()
    result["actions"][0] = action(1, "click", f"Change ticket type. {trip}", trip, "combobox")
    result["actions"].insert(4, action(20, "fill", "Return", back, "textbox"))
    return result


def ask(task, page, choose=never, history=()):
    return next_step({"task": task, "page": page, "history": list(history)}, choose)


def test_round_trip_needs_trip_type_and_both_dates():
    assert ask(ROUND, round_page())["type"] == "done"
    assert ask(ROUND, round_page(back="Wed, Mar 17"), choosing("DONE"))["checks"]["return"] is False
    assert ask(ROUND, round_page(dates=b"2027-03-09"), choosing("DONE"))["checks"]["year"] is False
    assert ask(ROUND, round_page(trip="One way"), choosing("DONE"))["checks"]["round_trip"] is False
    with pytest.raises(BadRequest):
        ask({**TASK, "return": "2027-03-09"}, round_page())


def test_filters_must_be_active_before_success():
    task = {**TASK, "constraints": {"nonstop": True}}
    assert ask(task, page(), choosing("DONE"))["checks"]["nonstop_filter_active"] is False
    filtered = page()
    filtered["actions"].append(action(30, "click", "Nonstop, Stops, Selected"))
    filtered["actions"][4]["label"] = "From 69 US dollars. Nonstop flight with TAP. on Tuesday, March 9. Select flight"
    assert ask(task, filtered)["type"] == "done"


@pytest.mark.parametrize("constraints", [
    {"max_price_usd": "300"}, {"max_price_usd": True}, {"carry_on_bags": 2}, {"departure_before_hour": 30},
    {"airline": 5}, {"airline": "x" * 61},
])
def test_rejects_bad_filters(constraints):
    with pytest.raises(BadRequest):
        ask({**TASK, "constraints": constraints}, page())


def ranking(*choices):
    return lambda *_args: {"choice": choices[0], "confidence": 0.9, "latency_ms": 3,
                           "probabilities": {choice: 1 / (n + 2) for n, choice in enumerate(choices)}}


def test_choices_against_the_confirmed_trip_are_never_returned():
    form = {**round_page(flights=()), "url": "https://www.google.com/travel/flights"}
    form["actions"].append(action(30, "click", "Search"))
    # Changing the trip type, reopening a correct date and giving up are all skipped.
    reply = ask(ROUND, form, ranking("e1", "e20", "DONE", "e30"))
    assert (reply["id"], reply["corrected"]) == ("e30", 3)
    empty = {**round_page(flights=(), origin=""), "url": form["url"]}
    empty["actions"].append(action(30, "click", "Search"))
    assert ask(ROUND, empty, ranking("e30", "e4", "e3", "e2"))["id"] == "e2"  # the missing city comes first
    menu = {**form, "actions": [action(1, "click", "One way", role="option"), action(2, "click", "Next")]}
    assert ask(ROUND, menu, choosing("e1"))["reason"] == "contradiction"


def test_unavailable_filters_and_repeats_stop():
    airlines = page(flights=())
    airlines["actions"].append({**action(30, "click", "KLM only"), "constraint_airline": "KLM"})
    assert ask({**TASK, "constraints": {"airline": "TAP"}}, airlines)["reason"] == "no_airline"
    prices = page(flights=())
    prices["actions"].append({**action(30, "select", "Maximum price → $150"), "constraint_price_value": 150})
    assert ask({**TASK, "constraints": {"max_price_usd": 100}}, prices)["reason"] == "no_price"
    toggled = page(flights=())
    toggled["actions"].append(action(30, "click", "Swap"))
    assert ask(TASK, toggled, choosing("e30"), [did("Swap")] * 5)["reason"] == "loop"


MONDAY = date(2026, 12, 28)


@pytest.mark.parametrize("words,after,expected", [
    ("March 9", None, "2027-03-09"), ("9th of March 2027", None, "2027-03-09"), ("2027-03-09", None, "2027-03-09"),
    ("Dec 27", None, "2027-12-27"), ("the 15th", None, "2027-01-15"), ("the first of March", None, "2027-03-01"),
    ("tomorrow", None, "2026-12-29"), ("in two weeks", None, "2027-01-11"), ("Thursday", None, "2026-12-31"),
    ("next Friday", None, "2027-01-08"), ("next weekend", None, "2027-01-08"),
    ("next weekend", date(2027, 1, 8), "2027-01-10"), ("Sunday", date(2026, 12, 31), "2027-01-03"),
    ("ten days later", date(2027, 1, 18), "2027-01-28"), ("February 30", None, None), ("in March", None, None),
    ("spring break", None, None), (None, None, None),
])
def test_resolve_day(words, after, expected):
    found = resolve_day(words, MONDAY, after)
    assert (found and found.isoformat()) == expected


def test_request_values_must_come_from_the_text():
    text = "Oslo to Rome on March 9, two people"
    raw = checked({"origin": "Oslo", "destination": "Rome", "depart_words": "March 10", "passengers": 2,
                   "leave_before_hour": 12, "nonstop": "yes", "max_price": 10**9, "cabin": "yacht"})
    trip = clean(raw, text, MONDAY)
    assert trip["date"] == "" and trip["unsupported"] == ["2 passengers"]
    assert not any(trip["constraints"].values())


@pytest.mark.parametrize("words,text,expected", [
    ("the day before", "wedding on Saturday March 20, arrive the day before", ("2027-03-19", True)),
    ("two days after", "meeting on 12 Jan, home two days after", ("2027-01-14", True)),
    ("the day before", "March 20 or March 21, the day before", (None, False)),  # which event is unclear
    ("10th", "to San Francisco febuary 10th", ("2027-02-10", False)),
    ("2 weeks from today", "2 weeks from today", ("2027-01-11", True)),
    ("3/12", "LAX to JFK 3/12", ("2027-03-12", False)), ("25/12", "25/12", ("2027-12-25", False)),
    ("5 de marzo", "el 5 de marzo", ("2027-03-05", False)), ("4. märz", "am 4. märz", ("2027-03-04", False)),
])
def test_find_day(words, text, expected):
    found, counted = find_day(words, text, MONDAY)
    assert ((found and found.isoformat()), counted) == expected


def draft(**changes):
    return read_draft({"origin": "Dublin", "destination": "Oslo", "date": "2027-02-02", "return": "2027-02-09",
                       "trip": "round_trip", "constraints": {"nonstop": True}, **changes})


def update(message, **answer):
    base = {"origin": "Dublin", "destination": "Oslo", "depart_words": "2027-02-02", "return_words": "2027-02-09",
            "nonstop": True}
    return clean(checked({**base, **answer}), message, MONDAY, draft())


def test_follow_ups_change_only_what_they_mention():
    later = update("leave a day later", depart_offset_days=1)
    assert (later["date"], later["return"], later["trip"]) == ("2027-02-03", "2027-02-09", "round_trip")
    assert later["constraints"]["nonstop"] is True
    assert update("stay 10 days instead", nights=10)["return"] == "2027-02-12"
    assert update("just one way please")["return"] == ""
    assert update("stops are fine")["constraints"]["nonstop"] is False


@pytest.mark.parametrize("changes", [{"origin": 5}, {"date": "soon"}, {"constraints": {"max_price_usd": "x"}}])
def test_rejects_bad_drafts(changes):
    with pytest.raises(BadRequest):
        draft(**changes)


def recording(level, rate=16_000, seconds=1):
    data = io.BytesIO()
    with wave.open(data, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes(int(level * 32767).to_bytes(2, "little", signed=True) * rate * seconds)
    return data.getvalue()


def test_recordings_are_checked():
    pytest.importorskip("numpy")
    assert is_quiet(read_wav(recording(0.001))) and not is_quiet(read_wav(recording(0.2)))
    for bad in (recording(0.2, rate=8000), recording(0.2, seconds=61)):
        with pytest.raises(ValueError):
            read_wav(bad)


@pytest.mark.parametrize("message,trip,expected", [
    ("Dublin to Oslo", "one_way", ("2027-01-11", "")),
    ("Dublin to Oslo and back", "round_trip", ("2027-01-11", "2027-01-18")),
    ("Dublin to Oslo in March", "one_way", ("2027-03-15", "")), ("late December", "one_way", ("2026-12-29", "")),
    ("I may go to Oslo", "one_way", ("2027-01-11", "")),
])
def test_missing_days_are_assumed_and_reported(message, trip, expected):
    result = assume({"destination": "Oslo", "date": "", "return": "", "trip": trip}, message, MONDAY)
    assert (result["date"], result["return"]) == expected
    assert len(result["assumed"]) == 1 + bool(expected[1])


def test_nothing_is_assumed_when_stated_or_without_a_destination():
    stated_trip = {"destination": "Oslo", "date": "2027-03-01", "return": "", "trip": "one_way"}
    assert assume(stated_trip, "", MONDAY) == {**stated_trip, "assumed": []}
    assert assume({**stated_trip, "destination": "", "date": ""}, "", MONDAY)["date"] == ""


STAY = {"kind": "hotels", "surface": "hotels", "location": "Lisbon, Portugal", "check_in": "2027-01-30",
        "check_out": "2027-02-01", "adults": 2, "amenities": [], "stars": [], "min_rating": None}


def hotel_page(extra=(), place="Lisbon, Portugal", dates=("Sat, Jan 30", "Mon, Feb 1"), url="", results=True):
    actions = [
        action(1, "fill", "Search for places, hotels and more", place, "combobox"),
        action(2, "fill", "Check-in", dates[0], "textbox"), action(3, "click", "Open Check-in", dates[0], "textbox"),
        action(4, "fill", "Check-out", dates[1], "textbox"),
        action(5, "click", "Number of travelers. Current number of travelers is 2."),
        action(6, "click", "All filters"),
        *extra, {"id": "wait", "kind": "wait", "label": "Wait for the page to update"},
    ]
    return {"url": url or "https://www.google.com/travel/search?q=x&ts=abc", "title": "Hotels", "actions": actions,
            "text": "Lisbon 120 results" if results else "", "selected_surface": "Hotels"}


def stay_step(choose=never, history=(), stay=None, **kwargs):
    return next_step({"task": {**STAY, **(stay or {})}, "page": hotel_page(**kwargs), "history": list(history)}, choose)


def test_a_stay_is_done_only_when_the_page_shows_all_of_it():
    assert stay_step()["type"] == "done"
    assert stay_step(dates=("Fri, Jan 29", "Mon, Feb 1"), choose=choosing("e3"))["checks"]["check_in"] is False
    waiting = stay_step(results=False)
    assert (waiting["id"], waiting["settle"]) == ("wait", True)
    assert stay_step(results=False, history=[did("Wait", "wait")] * 12)["reason"] == "no_results"


def test_a_stay_never_opens_a_property_or_leaves_google_travel():
    listing = action(9, "click", "View prices for Harbour House", role="link")
    answer = {"choice": "e9", "probabilities": {"e9": 0.9, "e3": 0.1}, "confidence": 0.9, "latency_ms": 1}
    result = stay_step(lambda *_: answer, extra=[listing], dates=("", ""))
    assert (result["id"], result["corrected"]) == ("e3", 1)
    assert stay_step(url="https://www.google.com/travel/flights")["reason"] == "left_hotels"
    assert stay_step(url="https://www.google.com/sorry/index")["reason"] == "google_blocked"


def test_check_in_is_not_chosen_twice_but_a_lost_click_is_repeated():
    days = [action(9, "click", "Saturday, January 30, 2027"), action(10, "click", "Next")]
    answer = {"choice": "e9", "probabilities": {"e9": 0.9, "e10": 0.1}, "confidence": 0.9, "latency_ms": 1}
    opened, first = did("Open Check-in"), did("Saturday, January 30, 2027")
    assert stay_step(lambda *_: answer, [opened], extra=days, dates=("", ""))["id"] == "e9"
    assert stay_step(lambda *_: answer, [opened, first], extra=days, dates=("", ""))["id"] == "e10"
    lost = [opened, first, did("Monday, February 1, 2027"), did("Done")]
    assert stay_step(history=lost, extra=days, dates=("", ""))["id"] == "wait"
    assert stay_step(lambda *_: answer, [*lost, did("Wait", "wait")], extra=days, dates=("", ""))["id"] == "e9"


def test_a_cabin_is_set_before_the_model_is_asked():
    form = page(url="https://www.google.com/travel/flights", flights=())
    control = action(20, "click", "Change seating class. Economy", role="combobox")
    options = [action(21, "click", "Economy", role="option"), action(22, "click", "First", role="option")]
    body = {"task": {**TASK, "cabin": "first"}, "history": []}
    assert next_step({**body, "page": {**form, "actions": [*form["actions"], control]}}, never)["id"] == "e20"
    menu = {**form, "actions": [*form["actions"], control, *options]}
    assert next_step({**body, "page": menu}, never)["id"] == "e22"
    menu["actions"].pop()
    assert next_step({**body, "page": menu}, never)["reason"] == "no_cabin"
    assert step(choosing("DONE"), flights=("Tuesday, March 9",))["type"] == "done"


@pytest.mark.parametrize("text,expected", [
    ("5 star hotels", [5]), ("a four-star place", [4]), ("4 or 5 stars", [4, 5]), ("at least 3 stars", [3, 4, 5]),
    ("4 star or better", [4, 5]), ("rated 4 stars", []), ("a hotel", []),
])
def test_hotel_class(text, expected):
    assert hotel_class(text) == expected


@pytest.mark.parametrize("text,days", [
    ("a day later", 1), ("push it back two weeks", 14), ("bring the trip forward a day", -1), ("3 days earlier", -3),
    ("make it cheaper", None),
])
def test_shift(text, days):
    assert shift(text) == (days and timedelta(days=days))


@pytest.mark.parametrize("raw", [
    {**STAY, "adults": 0}, {**STAY, "check_out": "2027-01-30"}, {**STAY, "amenities": ["Casino"]},
    {**STAY, "stars": [9]}, {**STAY, "location": ""},
])
def test_unusable_stays_are_refused(raw):
    with pytest.raises(BadRequest):
        next_step({"task": raw, "page": hotel_page(), "history": []}, never)
