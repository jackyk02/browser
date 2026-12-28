"""Drive the real extension and model against local stand-ins for Google Flights and Hotels.

www.google.com is mapped to this computer and every other host is unreachable,
so no request leaves for Google. Needs extension.service running, openssl and
Playwright's Chromium:  python -m extension.tests.e2e [--case NAME] [--video FOLDER]
"""

import argparse
import json
import re
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
# request, expected origin, destination, date and ignored parts; today is Monday 2026-12-28
REQUESTS = [
    ("nonstop flights from Toulouse to Lisbon on March 9", "Toulouse", "Lisbon", "2027-03-09", ["nonstop only"]),
    ("Toulouse to Lisbon on March 9", "Toulouse", "Lisbon", "2027-03-09", []),
    ("Find me a flight from New York to Los Angeles, 9 April 2027", "New York", "Los Angeles", "2027-04-09", []),
    ("San Francisco to Tokyo 2027-05-01 under $900", "San Francisco", "Tokyo", "2027-05-01", ["price limits"]),
    ("from Oslo to Bergen tomorrow", "Oslo", "Bergen", "2026-12-29", []),
    ("Paris to Rome on Friday", "Paris", "Rome", "2027-01-01", []),
    ("Paris to Rome next Friday", "Paris", "Rome", "", []),
    ("round trip from Dublin to Oslo Dec 30", "Dublin", "Oslo", "2026-12-30", ["return flights"]),
    ("Dublin to Oslo February 30", "Dublin", "Oslo", "", []),
    ("somewhere warm", "", "", "", []),
]
STATE = {"mode": "normal", "paths": [], "reloads": 0}


class Fake(BaseHTTPRequestHandler):
    def do_GET(self):
        STATE["paths"].append(self.path)
        STATE.setdefault("opened", time.monotonic())
        if self.path == "/count-reload":
            STATE["reloads"] += 1
        if self.path.startswith("/sorry") or STATE["mode"] == "blocked" and self.path.startswith("/travel/hotels"):
            page = "<title>Sorry</title><p>Our systems have detected unusual traffic from your computer network."
        else:
            hotels = self.path.startswith(("/travel/hotels", "/travel/search"))
            page = (HERE / ("fake_hotels.html" if hotels else "fake_flights.html")).read_text(encoding="utf-8").replace(
                "window.TEST_MODE", json.dumps(STATE["mode"]))
        data = page.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_args):
        pass


def sweep_case(number: int):
    """A generated trip: 12 routes, varied dates, one way and round trip, with and without filters."""
    routes = ["Madrid Vienna", "Chicago Miami", "Tokyo Seoul", "Prague Athens", "Boston Denver", "Oslo Milan",
              "Toronto Vancouver", "Berlin Rome", "Montreal Orlando", "Sydney Perth", "Porto Geneva", "Seattle Austin"]
    origin, destination = routes[number % 12].split()
    leave = date.today() + timedelta(days=9 + (number * 37) % 230)
    back = leave + timedelta(days=2 + (number * 5) % 23) if number % 3 else None
    filters, count = [("", 5), (", nonstop", 4), (", under $300", 3), (" on Delta, nonstop", 1)][number // 2 % 4]
    request = f"{origin} to {destination} on {leave:%B} {leave.day}" + (
        f", back {back:%B} {back.day}" if back else "") + filters
    return f"sweep {number}: {request}", "normal", request, leave, back, "done", "", count


def stay_case(number: int):
    """A generated stay: 13 places, varied dates, lengths, guests and filters."""
    places = ["Lisbon", "Rome", "Oslo", "Austin", "Kyoto", "Nice", "Chicago", "Madrid", "Tokyo", "Boston", "Doha",
              "Prague", "Miami"]
    arrive = date.today() + timedelta(days=5 + (number * 41) % 240)
    leave = arrive + timedelta(days=1 + (number * 7) % 12)
    wish, count = [("", 6), (" with a pool", 4), (", 5 stars", 1), (" with a spa, rated 4.5 or higher", 2)][number % 4]
    request = (f"hotel in {places[number % 13]}{wish}, {arrive:%B} {arrive.day} to {leave:%B} {leave.day}, "
               f"{number % 5 + 1} adults")
    return f"stay {number}: {request}", "normal", request, arrive, leave, "done", "", count


def run_prompt(number: int, messages: list[str], expected: dict) -> int:
    """One prompt of hard.py, through the extension: every search must finish with exactly the expected trip."""
    sys.argv = sys.argv[:1]
    return main([(f"prompt {number}", "rich", tuple(messages), None, None, "done", "", expected)])


READ_VIEWS = """() => new Promise(resolve => {
  const port = chrome.runtime.connect({name: 'panel'});
  port.onMessage.addListener(views => { resolve(views); port.disconnect(); });
})"""


def prompt_problems(panel, expected: dict) -> dict:
    views = panel.evaluate(READ_VIEWS)
    problems = {}
    for kind, fields in expected.items():
        view = views[kind]
        task = {**(view.get("task") or {}), **((view.get("task") or {}).get("constraints") or {})}
        wrong = {key: (task.get(key), value) for key, value in fields.items()
                 if (task.get(key) or None) != (value or None)}
        listed = panel.locator(f"[data-kind={kind}] li.flight").count()
        print(f"  {kind}: {view.get('message')} | {len(view.get('steps') or [])} steps, {listed} listed, "
              f"{view.get('seconds', 0):.1f}s")
        if wrong or view["status"] != "done" or not listed:
            problems[kind] = wrong or [view.get("message"), (view.get("steps") or [])[-12:]]
    return problems


def main(prompt: list | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", type=Path)
    parser.add_argument("--sweep", type=int, help="run one generated trip, numbered from 0")
    parser.add_argument("--stay", type=int, help="run one generated stay, numbered from 0")
    parser.add_argument("--voice", type=Path, help="play this recording of the --case request to the microphone")
    parser.add_argument("--list", action="store_true", help="print the case names")
    parser.add_argument("--case", help="run one case; separate cases can run at the same time")
    args = parser.parse_args()
    today = date.today()
    soon, later = date.today() + timedelta(days=24), date.today() + timedelta(days=130)
    say = lambda day: f"{day:%B} {day.day}"  # noqa: E731
    back, later_back = soon + timedelta(days=7), later + timedelta(days=30)
    # name, page behaviour, request, leave, return, end status, message, flights listed
    cases = [
        ("near date", "normal", f"Valencia to Lyon on {say(soon)}", soon, None, "done", "", 5),
        ("far date", "normal", f"flights from Toulouse to Lisbon on {say(later)}, {later.year}",
         later, None, "done", "", 5),
        ("round trip", "normal", f"Dublin to Oslo {say(soon)}, back {say(back)}", soon, back, "done", "", 5),
        ("far round trip", "normal", f"New York to Lisbon leaving {say(later)} for 30 days",
         later, later_back, "done", "", 5),
        ("nonstop and price", "normal", f"Valencia to Lyon {say(soon)}, nonstop, under $280",
         soon, None, "done", "", 2),
        ("airline", "normal", f"Toulouse to Lisbon {say(soon)} with Delta Air Lines",
         soon, None, "done", "", 2),
        ("morning with bag", "normal", f"Dublin to Oslo {say(soon)} before 9am with a carry-on",
         soon, None, "done", "", 2),
        ("round trip with filters", "normal",
         f"Dublin to Oslo {say(soon)} to {say(back)}, direct, max $400, Delta only", soon, back, "done", "", 1),
        ("spoken", "normal", f"I want to fly from Dublin to Rome on {say(soon)}", soon, None, "done", "", 5),
        ("answers a question", "normal", (f"I want to be in Oslo on {say(soon)}", "Dublin"), soon, None, "done", "", 5),
        ("asks where to", "normal", (f"I need a flight from Dublin on {say(soon)}", "Oslo"), soon, None, "done", "", 5),
        ("own location", "located", f"take me to Oslo on {say(soon)}", soon, None, "done", "", 5),
        ("no dates", "normal", "round trip from Dublin to Oslo", today + timedelta(days=14), today + timedelta(days=21),
         "done", "", 5),
        ("follow-up", "normal", (f"Dublin to Oslo {say(soon)}", f"make it nonstop and come back {say(back)}"),
         soon, back, "done", "", 4),
        ("new trip", "normal", (f"Dublin to Oslo {say(soon)} nonstop", f"now Toulouse to Lisbon on {say(back)}"),
         back, None, "done", "", 5),
        ("airline not offered", "normal", f"Dublin to Oslo {say(soon)} on Finnair",
         soon, None, "stopped", "does not list", 0),
        ("price too low", "normal", f"Dublin to Oslo {say(soon)} under $100",
         soon, None, "stopped", "Nothing is under", 0),
        ("nothing matches", "normal", f"Dublin to Oslo {say(soon)} with British Airways before 9am", soon, None,
         "stopped", "no flights that match", 0),
        ("recovers after errors", "recovers", f"Dublin to Oslo {say(soon)}", soon, None, "done", "", 5),
        ("keeps failing", "oops", f"Dublin to Oslo {say(soon)}", soon, None, "stopped", "keeps failing", 0),
        ("stop button", "oops", f"Dublin to Oslo {say(soon)}", soon, None, "stopped", "Stopped.", 0),
        ("first class", "normal", f"first class Dublin to Oslo {say(soon)} to {say(back)}",
         soon, back, "done", "", 5),
        ("business follow-up", "normal", (f"Dublin to Oslo {say(soon)}", "business class please"),
         soon, None, "done", "", 5),
        ("no first class", "nofirst", f"first class Dublin to Oslo {say(soon)}", soon, None, "stopped",
         "does not offer first class", 0),
        ("blocked", "blocked", f"New York to Lisbon {say(soon)}", soon, None, "stopped", "refusing automated", 0),
    ]
    stay, night = soon + timedelta(days=3), soon + timedelta(days=1)
    # The same for places to stay; the expected dates are check-in and check-out.
    hotels = [
        ("hotel", "normal", f"a hotel in Lisbon from {say(soon)} to {say(stay)}", soon, stay, "done", "", 6),
        ("hotel far ahead", "normal", f"somewhere to sleep in Kyoto for a week from {say(later)}, just me",
         later, later + timedelta(days=7), "done", "", 6),
        ("hotel with pool", "normal", f"hotel in Rome {say(soon)} for 3 nights with a pool, 3 adults",
         soon, stay, "done", "", 4),
        ("hotel with filters", "normal",
         f"pet friendly hotel with a gym in Austin, {say(soon)} to {say(stay)}, rated at least 4.5, two of us",
         soon, stay, "done", "", 2),
        ("hotel under a price", "normal", f"hotel in Oslo {say(soon)} to {say(stay)} under $130 a night",
         soon, stay, "done", "", 3),
        ("hotel no dates", "normal", "find me a hotel in Nice", today + timedelta(days=14), today + timedelta(days=15),
         "done", "", 6),
        ("hotel tomorrow", "normal", "hotel in Rome tomorrow for one night, 2 adults", today + timedelta(days=1),
         today + timedelta(days=2), "done", "", 6),
        ("vacation rental", "normal", f"an apartment in Lisbon {say(soon)} to {say(stay)} for 4 adults",
         soon, stay, "done", "", 6),
        ("rental that switches", "switches", f"vacation rental in Nice {say(soon)} to {say(stay)}, 2 adults",
         soon, stay, "done", "", 6),
        ("hotel follow-up", "normal", (f"hotel in Lisbon {say(soon)} to {say(stay)}", "one night less, and with a spa"),
         soon, stay - timedelta(days=1), "done", "", 2),
        ("hotel after flight", "normal", (f"Dublin to Oslo {say(soon)}, back {say(stay)}", "now a hotel there"),
         soon, stay, "done", "", 6),
        ("flight after hotel", "normal", (f"hotel in Oslo {say(soon)} to {say(stay)}", "and flights there from Dublin"),
         soon, stay, "done", "", 5),
        ("five stars", "normal", f"5 star hotels in Rome {say(soon)} to {say(stay)}", soon, stay, "done", "", 1),
        ("no class filter", "noclass", f"5 star hotels in Rome {say(soon)} to {say(stay)}", soon, stay, "done", "", 1),
        ("hotel class and pool", "normal", f"4 or 5 star hotel in Rome with a pool {say(soon)} to {say(stay)}",
         soon, stay, "done", "", 3),
        ("asks which city", "normal", (f"I need a hotel on {say(soon)}", "Chicago"), soon, night, "done", "", 6),
        ("filter not offered", "few", f"hotel in Rome {say(soon)} to {say(stay)} with an indoor pool",
         soon, stay, "stopped", "does not offer the filter", 0),
        ("no places", "empty", f"hotel in Rome {say(soon)} to {say(stay)}", soon, stay, "stopped", "no places", 0),
        ("unknown place", "unknown", f"hotel in Rome {say(soon)} to {say(stay)}", soon, stay, "stopped",
         "does not list a place", 0),
        ("hotel blocked", "blocked", f"hotel in Rome {say(soon)} to {say(stay)}", soon, stay, "stopped",
         "refusing automated", 0),
    ]
    # One message for both; checked below for each search. Expected flights and places listed.
    both = [
        ("both", "normal", "i live in sf and i m going to hawaii for christmas, find 5 star hotels in big island, and "
         f"find flight for me i want first class and round trip from {soon:%b} {soon.day} to {stay:%b} {stay.day}",
         soon, stay, "done", "", (5, 1)),
        ("both plain", "normal", f"Boston to Madrid {say(soon)} to {say(stay)} and a hotel there, two of us",
         soon, stay, "done", "", (5, 6)),
        ("both follow-up", "normal", (f"flights and a hotel, Dublin to Oslo, {say(soon)} to {say(stay)}",
                                      "add a pool to the hotel"), soon, stay, "done", "", (5, 4)),
    ]
    cases += both
    stays = {case[0] for case in hotels} - {"flight after hotel"}
    cases += hotels
    if args.stay is not None:
        cases = [stay_case(args.stay)]
        stays = {cases[0][0]}
    elif args.sweep is not None:
        cases = [sweep_case(args.sweep)]
    elif args.list:
        print("\n".join(case[0] for case in cases))
        return 0
    elif args.case:
        cases = [case for case in cases if case[0] == args.case]
    cases = prompt or cases
    if not cases:
        parser.error("unknown case")
    failures = []
    with tempfile.TemporaryDirectory() as tmp:
        cert, key = f"{tmp}/cert.pem", f"{tmp}/key.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj",
                        "/CN=www.google.com", "-keyout", key, "-out", cert], check=True, capture_output=True)
        server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        extension = str(ROOT / "extension/chrome")
        options, voice = {}, []
        if args.voice:
            voice = ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
                     f"--use-file-for-fake-audio-capture={args.voice}%noloop"]
        if args.video:
            options = {"record_video_dir": str(args.video), "record_video_size": {"width": 1120, "height": 780}}
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch_persistent_context(
                    f"{tmp}/profile", channel="chromium", headless=True, timeout=20_000, **options,
                    args=[f"--disable-extensions-except={extension}", f"--load-extension={extension}", "--no-sandbox",
                          # Chromium crashes without these on kernels with 64 KB pages.
                          "--disable-gpu", "--disable-software-rasterizer", "--disable-dev-shm-usage", "--no-zygote",
                          *voice, "--ignore-certificate-errors", "--host-resolver-rules=MAP www.google.com 127.0.0.1:"
                          f"{server.server_port}, MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"])
                workers = browser.service_workers
                worker = workers[0] if workers else browser.wait_for_event("serviceworker", timeout=15_000)
                if args.voice:
                    browser.grant_permissions(["microphone"])
                panel = browser.new_page()
                panel.set_viewport_size({"width": 400, "height": 860})
                errors = []
                panel.on("pageerror", lambda error: errors.append(str(error)))
                panel.goto(f"chrome-extension://{worker.url.split('/')[2]}/panel.html")
                for request, *expected in REQUESTS if args.case in (None, "blocked") else []:
                    trip = panel.evaluate("""async text => { const {parseRequest} = await import('./parse.js');
                        return parseRequest(text, new Date(2026, 11, 28)); }""", request)
                    if list(trip.values()) != expected:
                        failures.append("request parsing")
                        print("FAIL parsing", request, trip)
                for name, mode, request, day, returning, status, expected, count in cases:
                    def shoot(moment, slug=re.sub(r"[^a-z0-9]+", "-", name.lower())):
                        panel.screenshot(path=str(args.video / f"{moment}-{slug}.png"), full_page=True)

                    STATE.update(mode=mode, paths=[], reloads=0)
                    if panel.is_visible("#new"):
                        panel.click("#new")
                    messages = request if isinstance(request, tuple) else (request,)
                    for number, message in enumerate(messages):
                        if number:
                            panel.wait_for_selector("body:not([data-status=running], [data-status=reading])",
                                                    timeout=60_000)
                            if args.video:
                                shoot(f"before-message-{number + 1}")
                        if args.voice:
                            panel.click("#mic")
                            panel.wait_for_selector("#mic[aria-pressed=false]", timeout=60_000)
                        else:
                            panel.fill("#request", message)
                            STATE.pop("opened", None)
                            asked = time.monotonic()
                            panel.click("#read")
                    panel.wait_for_selector("body[data-status=running], body[data-status=ready] .outcome:not([hidden])",
                                            timeout=30_000)  # some searches stop at once
                    if not args.voice:
                        print(f"site opened {STATE.get('opened', time.monotonic()) - asked:.1f}s after Go, "
                              f"request read after {time.monotonic() - asked:.1f}s")
                    if prompt:
                        panel.wait_for_selector("body:not([data-status=running], [data-status=reading])",
                                                timeout=190_000)
                        problems = prompt_problems(panel, count)
                        print("FAIL" if problems else "PASS", name, f"{time.monotonic() - asked:.1f}s after Go",
                              problems or "", flush=True)
                        failures += [name] if problems else []
                        continue
                    dates = (day.isoformat(), returning.isoformat() if returning else "")
                    kinds = ("flights", "hotels") if isinstance(count, tuple) else (
                        "hotels",) if name in stays else ("flights",)
                    counts = count if isinstance(count, tuple) else (count,)
                    started = time.monotonic()
                    if name == "stop button":
                        panel.wait_for_selector("text=Waiting before looking again", timeout=20_000)
                        panel.click("[data-kind=flights] [data-id=stop]")
                    if args.video:
                        panel.wait_for_selector(".search:not([hidden]) .progress li.ok:nth-child(2), "
                                                "body:not([data-status=running])", timeout=30_000)
                        shoot("running")
                    panel.wait_for_selector("body:not([data-status=running])", timeout=190_000)
                    ok = STATE["reloads"] <= 3 and not any(
                        "booking" in path or "signin" in path for path in STATE["paths"])
                    seconds = time.monotonic() - started
                    for kind, listed in zip(kinds, counts, strict=True):
                        section = panel.locator(f"[data-kind={kind}]")
                        part = lambda key, section=section: section.locator(f"[data-id={key}]")  # noqa: E731
                        fields = ("#check-in", "#check-out") if kind == "hotels" else ("#date", "#return")
                        parsed = tuple(panel.input_value(field) for field in fields)
                        message, steps = part("message").text_content(), part("steps").locator("li").all_text_contents()
                        corrected = (part("corrected").text_content() or "0").split()[0]
                        found = section.locator("li.flight").count()
                        good = (part("message").get_attribute("data-status") == status and parsed == dates
                                and expected in message and found == listed)
                        ok = ok and good
                        print(f"  {kind}: {message} | {len(steps)} steps, {corrected} corrected, {found} listed")
                        if not good:
                            print("   ", parsed, found, steps[-14:])
                    print(f"{'PASS' if ok else 'FAIL'} {name}: {STATE['reloads']} reloads, {seconds:.1f}s", flush=True)
                    if args.video:
                        shoot("panel")
                    if not ok:
                        failures.append(name)
                if errors:
                    failures.append("panel errors")
                    print(errors)
                browser.close()
        finally:
            server.shutdown()
    return bool(failures)


if __name__ == "__main__":
    sys.exit(main())
