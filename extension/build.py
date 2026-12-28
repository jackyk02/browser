"""Copy the harness's page scripts into the extension, unchanged.

Run after editing the harness, the flight filters or the lodging runner: python -m extension.build
"""

import ast
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = Path(__file__).with_name("chrome") / "generated"


def strings(path: str) -> list[str]:
    source = ast.parse((ROOT / path).read_text(encoding="utf-8"))
    return [node.value for node in ast.walk(source)
            if isinstance(node, ast.Constant) and isinstance(node.value, str)]


def page_scripts() -> dict[str, str]:
    constants = strings("jev_ultrafast/browser.py")
    filters = strings("experiments/google_flight_constraints/browser.py")

    def containing(text: str) -> str:
        matches = [value for value in filters if text in value and value.startswith("(")]
        if len(matches) != 1:
            raise ValueError(f"Expected one filter script containing {text!r}")
        return matches[0]

    def expression(prefix: str) -> str:
        matches = [value for value in constants if value.startswith(prefix)]
        if len(matches) != 1 or not matches[0].endswith(")("):
            raise ValueError(f"Expected one page script starting with {prefix!r}")
        return matches[0][:-1]  # drop the opening parenthesis of the call

    return {
        "snapshot.js": (ROOT / "jev_ultrafast/snapshot.js").read_text(encoding="utf-8"),
        "settle.js": expression("(context => new Promise"),
        "target.js": expression("(action => {"),
        "filter-observe.js": containing("requestedDepartureBefore) => {"),
        "filter-clear-airlines.js": containing("control.click();"),
        "filter-airline.js": containing("element.type!=='checkbox'"),
        "filter-act.js": containing("element.type!=='range'"),
        "hotels.json": hotel_scripts(),
    }


# Each hotel page script, found by a phrase that only it contains.
HOTEL_SCRIPTS = {
    "rebind": "semantic rebind exists",
    "closeDialog": "value==='close dialog' && hitTested(element)",
    "chooseFilter": "element.scrollIntoView({block:'center'",
    "date": "value.includes(args.dateLabel)) && hitTested(element)",
    "calendarState": "return {signature,requested}",
    "calendarMove": "actual!==args.label",
    "scrollFilters": "element.scrollTop>before",
    "calendarOpen": "'[role=\"grid\"] [role=\"gridcell\"]')]\n",
    "reopenCalendar": "value==='open check-in'",
    "placeChosen": "committed:new URL(",
    "refreshMark": "now: performance.now()",
    "refreshed": "travelRpc = performance",
    "filtersOpen": ".some(dialog=>{",
    "surface": "selected_surface:selected?.label",
}


def hotel_scripts() -> str:
    """The lodging runner's page scripts, with markers where it writes a task's own dates."""
    from experiments.google_lodging.runner import _install_lodging_snapshot
    from jev_ultrafast import browser

    first, second = "2031-01-01", "2031-01-02"
    names = {first: "Wednesday, January 1, 2031", second: "Thursday, January 2, 2031"}
    cleanup = _install_lodging_snapshot({"check_in": first, "check_out": second, "filters": [{}]})
    try:
        snapshot = browser.READ_STATE
    finally:
        cleanup()
    for written, marker in ((json.dumps([first, second]), "__DATES__"), (json.dumps(names), "__DATE_NAMES__"),
                            ("lodgingFilterMode=true", "lodgingFilterMode=__FILTERS__")):
        if written not in snapshot:
            raise ValueError(f"The lodging page reader no longer contains {written}")
        snapshot = snapshot.replace(written, marker)
    if "2031" in snapshot:
        raise ValueError("The lodging page reader has another task value")
    result = {"snapshot": snapshot}
    constants = strings("experiments/google_lodging/runner.py")
    for name, phrase in HOTEL_SCRIPTS.items():
        matches = {value for value in constants if phrase in value and value.lstrip()[:1] in "(["}
        if len(matches) != 1:
            raise ValueError(f"Expected one lodging script containing {phrase!r}, found {len(matches)}")
        result[name] = matches.pop()
    return json.dumps(result, indent=1) + "\n"


if __name__ == "__main__":
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for name, text in page_scripts().items():
        (OUTPUT / name).write_text(text, encoding="utf-8")
        print("wrote", OUTPUT / name)
