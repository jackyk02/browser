"""Build a shareable source archive without local credentials or raw artifacts."""

from __future__ import annotations

import argparse
import re
import subprocess
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "dist" / "browser-agent-research-share.tar.gz"
SECRET_PATTERNS = {
    "OpenAI-style key": re.compile(rb"sk-(?:proj-)?[A-Za-z0-9_-]{20,}"),
    "private key": re.compile(rb"-----BEGIN (?:OPENSSH |RSA |EC )?PRIVATE KEY-----"),
}
SKIP_SUFFIXES = {".pyc", ".pyo"}


def shareable_files() -> list[Path]:
    """Return tracked and untracked, non-ignored files in stable order."""
    result = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=ROOT,
        check=True,
        capture_output=True,
    )
    paths = []
    for raw in result.stdout.split(b"\0"):
        if not raw:
            continue
        relative = Path(raw.decode())
        path = ROOT / relative
        if path.is_file() and path.suffix not in SKIP_SUFFIXES:
            paths.append(relative)
    return sorted(paths)


def scan(files: list[Path]) -> None:
    findings = []
    for relative in files:
        data = (ROOT / relative).read_bytes()
        for label, pattern in SECRET_PATTERNS.items():
            if pattern.search(data):
                findings.append(f"{relative}: {label}")
    if findings:
        raise SystemExit("Refusing to package possible secrets:\n" + "\n".join(findings))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    files = shareable_files()
    scan(files)
    output = args.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(output, "w:gz") as archive:
        for relative in files:
            archive.add(ROOT / relative, arcname=Path("browser-agent-research") / relative)
    print(f"Wrote {output} with {len(files)} files")


if __name__ == "__main__":
    main()
