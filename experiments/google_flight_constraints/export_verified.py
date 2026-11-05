"""Export successful constraint trajectories without screenshots or final snapshots."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


def export(source: Path, output: Path) -> dict:
    rows = []
    rejected = []
    for path in sorted(source.glob("*.json")):
        if path.name == "summary.json":
            continue
        result = json.loads(path.read_text())
        if not result.get("success") or not result.get("verification", {}).get("passed"):
            rejected.append(result.get("task", {}).get("id", path.stem))
            continue
        rows.append(
            {
                "task": result["task"],
                "goal": result["goal"],
                "teacher_model": result["model"],
                "verification": result["verification"],
                "metrics": result["metrics"],
                "trajectory": result["trajectory"],
                "harness_hashes": result["harness_hashes"],
                "source_result": path.name,
            }
        )
    output.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(row) + "\n" for row in rows)
    output.write_text(text)
    manifest = {
        "source": str(source),
        "output": str(output),
        "verified_successes": len(rows),
        "rejected": rejected,
        "steps": sum(len(row["trajectory"]) for row in rows),
        "sha256": hashlib.sha256(text.encode()).hexdigest(),
        "policy": "Only independently verified end-to-end successes are exported.",
    }
    output.with_suffix(".manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(export(args.source, args.output), indent=2))


if __name__ == "__main__":
    main()
