"""Copy the harness's page scripts into the extension, unchanged.

Run after editing the harness or the flight-filter page scripts: python -m extension.build
"""

import ast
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
    }


if __name__ == "__main__":
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for name, text in page_scripts().items():
        (OUTPUT / name).write_text(text, encoding="utf-8")
        print("wrote", OUTPUT / name)
