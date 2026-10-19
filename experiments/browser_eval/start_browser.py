"""Start the experiment's isolated Chrome profile with remote debugging enabled."""

import argparse
import json
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
folder = ROOT / "artifacts/browser"
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--profile-name", default="chrome-profile")
args = parser.parse_args()
if Path(args.profile_name).name != args.profile_name:
    parser.error("--profile-name must be one directory name")
profile = folder / args.profile_name
folder.mkdir(parents=True, exist_ok=True)
with (folder / "chrome.log").open("a") as log:
    process = subprocess.Popen(
        [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "--remote-debugging-port=0",
            f"--user-data-dir={profile}",
            "--no-first-run",
            "--no-default-browser-check",
            "about:blank",
        ],
        stdout=log,
        stderr=log,
        start_new_session=True,
    )
port_file = profile / "DevToolsActivePort"
deadline = time.monotonic() + 20
while not port_file.exists():
    if process.poll() is not None or time.monotonic() > deadline:
        raise RuntimeError("Dedicated Chrome did not start")
    time.sleep(0.1)
port, path = port_file.read_text().splitlines()[:2]
connection = {
    "pid": process.pid,
    "ws": f"ws://127.0.0.1:{port}{path}",
    "profile": str(profile),
}
(folder / "browser.json").write_text(json.dumps(connection, indent=2))
print(json.dumps(connection, indent=2))
