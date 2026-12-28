"""Drive the real extension and model against a local stand-in for Google Flights.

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
        if self.path.startswith("/sorry"):
            page = "<title>Sorry</title><p>Our systems have detected unusual traffic from your computer network."
        else:
            page = (HERE / "fake_flights.html").read_text(encoding="utf-8").replace(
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", type=Path)
    parser.add_argument("--sweep", type=int, help="run one generated trip, numbered from 0")
    parser.add_argument("--voice", type=Path, help="play this recording of the --case request to the microphone")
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
        ("blocked", "blocked", f"New York to Lisbon {say(soon)}", soon, None, "stopped", "refusing automated", 0),
    ]
    if args.sweep is not None:
        cases = [sweep_case(args.sweep)]
    elif args.case:
        cases = [case for case in cases if case[0] == args.case]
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
                    panel.wait_for_selector("body[data-status=running]", timeout=30_000)
                    if not args.voice:
                        print(f"site opened {STATE.get('opened', time.monotonic()) - asked:.1f}s after Go, "
                              f"request read after {time.monotonic() - asked:.1f}s")
                    dates = (day.isoformat(), returning.isoformat() if returning else "")
                    parsed = (panel.input_value("#date"), panel.input_value("#return"))
                    started = time.monotonic()
                    if name == "stop button":
                        panel.wait_for_selector("text=Waiting before looking again", timeout=20_000)
                        panel.click("#stop")
                    if args.video:
                        panel.wait_for_selector("#progress li.ok:nth-child(2), body:not([data-status=running])",
                                                timeout=30_000)
                        shoot("running")
                    panel.wait_for_selector("body:not([data-status=running])", timeout=190_000)
                    message = panel.text_content("#message")
                    steps = panel.locator("#steps li").all_text_contents()
                    corrected = (panel.text_content("#corrected") or "0").split()[0]
                    flights = panel.locator("li.flight").count()
                    ok = (panel.get_attribute("#message", "data-status") == status and parsed == dates
                          and expected in message and flights == count
                          and STATE["reloads"] <= 3
                          and not any("booking" in path or "signin" in path for path in STATE["paths"]))
                    print(f"{'PASS' if ok else 'FAIL'} {name}: {message} | {len(steps)} steps, "
                          f"{STATE['reloads']} reloads, {corrected} corrected, "
                          f"{time.monotonic() - started:.1f}s", flush=True)
                    if args.video:
                        shoot("panel")
                    if not ok:
                        failures.append(name)
                        print("   ", parsed, flights, steps[-14:])
                if errors:
                    failures.append("panel errors")
                    print(errors)
                browser.close()
        finally:
            server.shutdown()
    return bool(failures)


if __name__ == "__main__":
    sys.exit(main())
