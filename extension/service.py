"""Local decision service for the flight and hotel extension.

The extension sends the page it observed; this returns one action on that page.
It reuses the evaluated policy, exact-text helper and verifier. It never sends
code or selectors to the browser, and it listens on this computer only.

    python -m extension.service --clm-url http://127.0.0.1:8131 --clm-model clm-travel
"""

from __future__ import annotations

import argparse
import json
import re
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from experiments.browser_eval import manual_roundtrip
from experiments.browser_eval.calendar_multitask_composite import make_calendar_multitask_composite_chooser
from experiments.browser_eval.collect_recovery import make_task_field_text
from experiments.browser_eval.protocol import DEFAULT_PROMPTS, ModelConfig
from experiments.browser_eval.runner import _location_matches, task_goal
from experiments.browser_eval.stable_flight_state import make_stable_joint_action_chooser
from experiments.google_flight_constraints.browser import compact_price_actions
from experiments.google_flight_constraints.policy import make_constraint_chooser
from experiments.google_flight_constraints.runner import constraints_are_active
from experiments.google_flight_constraints.runner import verify as verify_filters
from jev_ultrafast.model import field_context

from . import hotels
from .request import CABINS, choose_kinds, read_message
from .steps import (
    MAX_SETTLE,
    BadRequest,
    blocked,
    decide,
    looping,
    read_date,
    read_history,
    read_page,
    read_text,
    stop,
    stuck,
    waits,
)

MAX_RELOADS = 3
MAX_BODY = 4_000_000
DATE = re.compile(r"[A-Z][a-z]+day, ([A-Z][a-z]+ \d{1,2}, \d{4})")
PRICE = re.compile(r"From ([\d,]+) US dollars")
CABIN = "Change seating class. "
TRIP_TYPES = {"Round trip", "One way", "Multi-city"}


def make_policy(clm_url: str, model: str):
    """The evaluated choosers. For flights: the form first, then the result filters."""
    config = ModelConfig(name=model, endpoint=clm_url.rstrip("/") + "/v1/systemone")
    choose_stay = hotels.make_policy(config)
    base = make_stable_joint_action_chooser(
        config, DEFAULT_PROMPTS, goal_conditioned_trip_type=True, autocomplete_match_status=True,
        autocomplete_match_mode=True, results_evidence_gate=True,
    )
    form = make_calendar_multitask_composite_chooser(config, model, DEFAULT_PROMPTS, base_choose=base)

    def choose(page, task, history):
        if task["kind"] == "hotels":
            return choose_stay(page, task, history)
        chooser = make_constraint_chooser(config, DEFAULT_PROMPTS, task, form) if task["constraints"] else form
        return chooser(page, goal(task), history)

    return choose


def cabin_name(label: str) -> str:
    return re.sub(r"\s+class$|\s*\(.*\)$", "", label.strip().casefold())


def cabin_shown(page: dict) -> str | None:
    """The cabin in Google's own control, such as "Change seating class. First"."""
    label = next((item["label"] for item in page["actions"] if item["label"].startswith(CABIN)), None)
    return cabin_name(label[len(CABIN):]) if label else None


def set_cabin(page: dict, task: dict, checks: dict) -> dict | None:
    """Choose the cabin before the model starts: it was trained on economy trips only."""
    shown = cabin_shown(page)
    if shown in {None, task["cabin"]}:
        return None
    options = {cabin_name(item["label"]): item for item in page["actions"] if item.get("role") == "option"}
    if set(options) & set(CABINS) and task["cabin"] not in options:
        return stop("no_cabin", f"Google does not offer {task['cabin']} class here.", checks)
    control = next(item for item in page["actions"] if item["label"].startswith(CABIN))
    if options and task["cabin"] not in options:
        return None  # another menu is open
    chosen = options.get(task["cabin"], control)
    return {"type": "act", "id": chosen["id"], "text": None, "checks": checks}


def goal(task: dict) -> str:
    """The form's goal. Filters are a separate question once results are open."""
    return manual_roundtrip.goal(task) if task["return"] else task_goal(task)


def field_text(task: dict, action: dict, page: dict, history: list[dict]) -> str:
    if action["label"].strip().startswith("Return") and task["return"]:
        return f"{date.fromisoformat(task['return']):%m/%d/%Y}"
    return make_task_field_text(task)(field_context(goal(task), action, page, history))[0]


def airline_names(name: str) -> list[str]:
    """Google's list says "Delta" and "United" but "British Airways"."""
    short = re.sub(r"\s+(air ?lines?|airways)$", "", name, flags=re.IGNORECASE)
    return list(dict.fromkeys(value.casefold() for value in (name, short, f"{short} Airlines", f"{short} Airways")))


def match_airline(task: dict, page: dict, history: list[dict]) -> dict:
    """Use the airline name Google shows, once it has been seen."""
    if not task["constraints"].get("airline"):
        return task
    seen = [action["constraint_airline"] for action in page["actions"]
            if isinstance(action.get("constraint_airline"), str)]
    seen += [item["action"][:-5] for item in history if str(item["action"]).endswith(" only")]
    names = {name.casefold(): name for name in seen}
    for name in airline_names(task["constraints"]["airline"]):
        if name in names:
            return {**task, "constraints": {**task["constraints"], "airline": names[name]}}
    return task


def verify(page: dict, task: dict, history: list[dict]) -> dict:
    """Route, dates, active filters and visible flights, independent of the model."""
    result = verify_filters(page, task, history)
    checks = result["checks"]
    if task["return"]:
        del checks["one_way"]
        checks.update(manual_roundtrip.verify(page, task, history)["checks"])
        checks["date"], checks["year"] = checks.pop("departure"), checks.pop("both_dates_in_url")
    if task["cabin"] != "economy":
        checks["cabin"] = cabin_shown(page) == task["cabin"]
    flights = [action["label"] for action in page["actions"] if "Select flight" in action["label"]]
    limit = task["constraints"].get("max_price_usd")
    if limit and any(str(item["action"]).startswith("Maximum price") for item in history):
        # A limit above Google's own highest one switches the filter off again, so read the prices themselves.
        prices = [int(match[1].replace(",", "")) for label in flights if (match := PRICE.search(label))]
        if len(prices) == len(flights) > 0 and max(prices) <= limit:
            checks["price_filter_active"] = True
    return {"passed": all(checks.values()), "checks": checks, "visible_flights": flights}


def read_task(raw) -> dict:
    if not isinstance(raw, dict):
        raise BadRequest("Missing trip details")
    task = {"kind": "google_flights"}
    for key in ("origin", "destination"):
        task[key] = read_text(raw.get(key), key)
    task["date"] = read_date(raw.get("date"), "departure")
    # The round-trip helpers name the same day "departure".
    task["departure"] = task["date"]
    task["return"] = read_date(raw["return"], "return") if raw.get("return") else None
    if task["return"] and task["return"] <= task["date"]:
        raise BadRequest("The return must be after the departure")
    task["constraints"] = read_constraints(raw.get("constraints") or {})
    task["cabin"] = read_cabin(raw)
    return task


def read_cabin(raw: dict) -> str:
    cabin = raw.get("cabin") or "economy"
    if cabin not in CABINS:
        raise BadRequest("Choose a cabin")
    return cabin


def read_draft(raw) -> dict | None:
    """The form so far; unlike a trip to search, any part may be missing."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise BadRequest("Invalid trip")
    result = {"trip": "round_trip" if raw.get("trip") == "round_trip" else "one_way",
              "cabin": read_cabin(raw),
              "constraints": read_constraints(raw.get("constraints") or {})}
    for key in ("origin", "destination"):
        value = raw.get(key) or ""
        if not isinstance(value, str) or len(value) > 80 or value and not value.isprintable():
            raise BadRequest(f"Enter a valid {key}")
        result[key] = value
    for key in ("date", "return"):
        result[key] = read_date(raw[key], key) if raw.get(key) else ""
    return result


def read_constraints(raw) -> dict:
    if not isinstance(raw, dict):
        raise BadRequest("Invalid filters")
    result = {}
    if raw.get("nonstop"):
        result["nonstop"] = True
    for key, low, high in (("max_price_usd", 1, 99_999), ("carry_on_bags", 1, 1), ("departure_before_hour", 1, 23)):
        value = raw.get(key)
        if value is not None:
            if type(value) is not int or not low <= value <= high:
                raise BadRequest("Invalid filters")
            result[key] = value
    airline = raw.get("airline")
    if airline:
        if not isinstance(airline, str) or len(airline) > 60 or not airline.isprintable():
            raise BadRequest("Enter a valid airline")
        result["airline"] = airline.strip()
    return result


def form_values(page: dict, task: dict) -> dict[str, bool]:
    """Which search fields already hold the confirmed values."""
    values = {item["label"].strip(): item.get("value") for item in page["actions"] if item["kind"] == "fill"}
    result = {"Where from?": _location_matches(values.get("Where from?"), task["origin"]),
              "Where to?": _location_matches(values.get("Where to?"), task["destination"])}
    for name, day in (("Departure", task["date"]), ("Return", task["return"])):
        if day:
            chosen = date.fromisoformat(day)
            result[name] = values.get(name) == f"{chosen:%a, %b} {chosen.day}"
    return result


def contradicts(action: dict, task: dict, page: dict) -> bool:
    """Whether a click would go against the trip the person confirmed."""
    label, constraints = action["label"].strip(), task["constraints"]
    trip = "Round trip" if task["return"] else "One way"
    if label.startswith(CABIN) or action.get("role") == "option" and cabin_name(label) in CABINS:
        return True  # set_cabin does this
    if label.startswith("Change ticket type."):
        return action.get("value") == trip
    if action.get("role") == "option" and label in TRIP_TYPES:
        return label != trip
    if "search" not in urlparse(page["url"]).path:
        filled = form_values(page, task)
        field = re.sub(r"^Open ", "", label)
        if field in filled:
            cities = filled["Where from?"] and filled["Where to?"]
            return filled[field] or (field in {"Departure", "Return"} and not cities)
        if label in {"Search", "Search for flights"}:
            return not all(filled.values())
    if action.get("constraint_stop"):
        return label != "Nonstop only"
    if action.get("constraint_airline"):
        return action["constraint_airline"] != constraints.get("airline")
    if action.get("constraint_time_value") is not None:
        return action["constraint_time_value"] != constraints.get("departure_before_hour")
    if action.get("constraint_price_value") is not None:
        allowed = [item["constraint_price_value"] for item in page["actions"]
                   if item.get("constraint_price_value") is not None
                   and item["constraint_price_value"] <= constraints.get("max_price_usd", 0)]
        return action["constraint_price_value"] != max(allowed, default=None)
    if match := DATE.match(label):
        return datetime.strptime(match[1], "%B %d, %Y").date().isoformat() not in {task["date"], task["return"]}
    return False


def second_bag(page: dict, history: list[dict]) -> dict | None:
    """Close the bag dialog after one bag, whatever it reports, so a second is never added."""
    add = "Add carry-on bag"
    if any(item["action"] == add for item in history) and any(item["label"] == add for item in page["actions"]):
        return next((item for item in page["actions"] if item["label"] == "Close dialog"), None)
    return None


def next_step(body: dict, choose) -> dict:
    """Return done, stop, or one observed action."""
    if isinstance(body.get("task"), dict) and body["task"].get("kind") == "hotels":
        return hotels.next_step(body, choose)
    task, page, history = read_task(body.get("task")), read_page(body.get("page")), read_history(body.get("history"))
    location = urlparse(page["url"])
    text = page["text"].casefold()
    if problem := blocked(page):
        return problem
    if location.scheme != "https" or location.hostname != "www.google.com" or (
        not location.path.startswith("/travel/flights")
    ):
        return stop("left_flights", "The tab is no longer on Google Flights.")

    task = match_airline(task, page, history)
    constraints = task["constraints"]
    verification = verify(page, task, history)
    checks = verification["checks"]
    if verification["passed"]:
        return {"type": "done", "checks": checks, "flights": verification["visible_flights"], "url": page["url"]}

    reloads = sum(str(item["action"]).casefold() == "reload" for item in history)
    page_error = "something went wrong" in text
    if page_error and reloads >= MAX_RELOADS:
        return stop("google_error", "Google Flights keeps failing to load results. Try again later.", checks)
    if problem := stuck(history, checks, may_repeat=page_error):
        return problem

    airlines = [action["constraint_airline"] for action in page["actions"] if action.get("constraint_airline")]
    if constraints.get("airline") and airlines and constraints["airline"] not in airlines:
        return stop("no_airline", f"Google does not list {constraints['airline']} for this trip.", checks)
    limit = constraints.get("max_price_usd")
    prices = [action["constraint_price_value"] for action in page["actions"]
              if isinstance(action.get("constraint_price_value"), int)]
    if limit and prices and min(prices) > limit:
        return stop("no_price", f"Nothing is under ${limit:,}. Google's lowest limit here is ${min(prices):,}.", checks)
    page = {**page, "actions": compact_price_actions(page["actions"], limit)}

    wait = next((item for item in page["actions"] if item["kind"] == "wait"), None)
    settled = waits(history)
    if wait and constraints and not page_error and constraints_are_active(
        {"checks": {"one_way": True, **checks}}, task
    ) and not any("dialog" in item["label"].casefold() for item in page["actions"]):
        # Every filter is on. Google is still updating the list, or it is empty.
        if settled < MAX_SETTLE:
            return {"type": "act", "id": wait["id"], "text": None, "settle": True, "checks": checks}
        return stop("no_results", "Everything is filled in, but Google shows no flights that match.", checks)

    if location.path == "/travel/flights" and (cabin := set_cabin(page, task, checks)):
        chosen = next((item for item in page["actions"] if item["id"] == cabin.get("id")), None)
        return chosen and looping(chosen, history, checks) or cabin
    if close := second_bag(page, history):
        return {"type": "act", "id": close["id"], "text": None, "checks": checks}
    decision, action, rejected = decide(page, task, history, choose, contradicts,
                                        unfinished="search" not in location.path)
    if decision is None:
        return stop("contradiction", "The model kept choosing things that do not match your trip.", checks)
    if action is None and decision["choice"] in {"DONE", "BLOCKED"}:
        if wait and location.path == "/travel/flights/search" and settled < MAX_SETTLE:
            return {"type": "act", "id": wait["id"], "text": None, "settle": True, "checks": checks}
        return stop("model_stopped", "The model stopped before the search was confirmed.", checks)
    if action is None:
        return stop("invalid_choice", "The model chose something that is not on the page.", checks)
    if problem := looping(action, history, checks):
        return problem
    value = field_text(task, action, page, history) if action["kind"] == "fill" else None
    return {"type": "act", "id": action["id"], "text": value, "checks": checks, "corrected": rejected,
            "confidence": decision["confidence"], "latency_ms": decision["latency_ms"]}


def read_context(body: dict) -> dict:
    """What a message is read with: the searches on screen, and which kind to read it as (all, to choose)."""
    asked = body.get("asked") if isinstance(body.get("asked"), str) else ""
    kind = body.get("kind")
    if kind not in {None, "flights", "hotels"}:
        raise BadRequest("Unknown search")
    return {"kind": kind, "both": body.get("both") is True, "asked": asked and f"The form asked: {asked[:200]}",
            "today": date.fromisoformat(read_date(body.get("today"), "current")),
            "trip": read_draft(body.get("trip")), "stay": hotels.read_draft(body.get("stay"))}


def make_handler(choose, ping, read=None, transcribe=None):
    class Handler(BaseHTTPRequestHandler):
        def reply(self, status: int, payload: dict):
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def allowed(self) -> bool:
            # Web pages can reach local ports, so accept only the extension and
            # non-browser clients, and only by a local name (no DNS rebinding).
            origin = self.headers.get("Origin")
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            return host in {"127.0.0.1", "localhost"} and (
                origin is None or origin.startswith("chrome-extension://")
            )

        def do_GET(self):
            if not self.allowed():
                return self.reply(403, {"error": "Not allowed"})
            if self.path != "/health":
                return self.reply(404, {"error": "Not found"})
            ready = ping()
            self.reply(200 if ready else 503, {"ok": ready})

        def do_POST(self):
            kind = "audio/wav" if self.path == "/voice" else "application/json"
            if not self.allowed() or self.headers.get("Content-Type", "").split(";")[0] != kind:
                return self.reply(403, {"error": "Not allowed"})
            if self.path not in {"/step", "/request", "/voice"}:
                return self.reply(404, {"error": "Not found"})
            try:
                length = int(self.headers.get("Content-Length", ""))
                if not 0 < length <= MAX_BODY:
                    raise BadRequest("Request is too large")
                data = self.rfile.read(length)
                if self.path == "/voice":
                    return self.reply(200, {"text": transcribe(data)})
                body = json.loads(data)
                if not isinstance(body, dict):
                    raise BadRequest("Invalid request")
                if self.path == "/step":
                    return self.reply(200, next_step(body, choose))
                text = body.get("text")
                if not isinstance(text, str) or not text.strip() or len(text) > 1000:
                    raise BadRequest("Describe your trip in up to 1,000 characters")
                self.reply(200, read(text.strip(), read_context(body)))
            except BadRequest as exc:
                self.reply(400, {"error": str(exc)})
            except json.JSONDecodeError:
                self.reply(400, {"error": "Invalid JSON"})
            except ValueError as exc:  # an unusable model answer or text field; nothing was executed
                self.reply(422, {"error": str(exc)})
            except RuntimeError as exc:  # model connection; the client reports it safely
                self.reply(502, {"error": str(exc)})

        def log_message(self, *_args):  # page contents and trips stay out of logs
            pass

    return Handler


def main() -> None:
    import httpx

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8140)
    parser.add_argument("--clm-url", default="http://127.0.0.1:8131")
    parser.add_argument("--clm-model", default="clm-travel")
    parser.add_argument("--chat-url", default="http://127.0.0.1:8091", help="reads free-form requests")
    parser.add_argument("--speech-url", default="http://127.0.0.1:8092", help="extension/speech.py")
    parser.add_argument("--chat-model", default="qwen3-8b-chat")
    args = parser.parse_args()

    def ping() -> bool:
        try:
            return args.clm_model in httpx.get(args.clm_url.rstrip("/") + "/health", timeout=5).json()["models"]
        except (httpx.HTTPError, KeyError, ValueError):
            return False

    def read(text: str, context: dict) -> dict:
        kind, asked, trip, stay = (context[key] for key in ("kind", "asked", "trip", "stay"))
        try:
            if kind is None:
                current = [name for name, value in (("flights", trip), ("hotels", stay)) if value]
                return {"kinds": choose_kinds(text, current, args.chat_url, args.chat_model, asked)}
            return read_message(kind, text, context["today"], args.chat_url, args.chat_model, trip, stay, asked,
                                context["both"])
        except BadRequest:
            raise
        except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError) as exc:
            raise RuntimeError("Could not read that request. Fill in the details below instead.") from exc

    def transcribe(audio: bytes) -> str:
        try:
            response = httpx.post(args.speech_url, content=audio, headers={"Content-Type": "audio/wav"}, timeout=60)
            if response.status_code == 400:
                raise BadRequest(response.json()["error"])
            return response.raise_for_status().json()["text"]
        except (httpx.HTTPError, KeyError) as exc:
            raise RuntimeError("Voice is not available right now. Type your trip instead.") from exc

    handler = make_handler(make_policy(args.clm_url, args.clm_model), ping, read, transcribe)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler)
    print(f"Travel extension service on http://127.0.0.1:{args.port} (model ready: {ping()})", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
