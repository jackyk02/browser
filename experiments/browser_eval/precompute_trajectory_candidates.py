"""Warm general CLM action vectors from a training-only choice dataset."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from .precompute_action_embeddings import warm_actions
from .protocol import ModelConfig


def candidate_catalog(paths: list[Path]) -> list[object]:
    """Return unique criteria values without states, labels, or gold answers."""
    candidates: dict[str, object] = {}
    for source in paths:
        files = sorted(source.rglob("*.jsonl")) if source.is_dir() else [source]
        for path in files:
            for line in path.read_text().splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                questions = row.get("questions", {})
                if isinstance(questions, str):
                    questions = json.loads(questions)
                for question in questions.values():
                    if not isinstance(question, dict):
                        continue
                    for candidate in question.get("criteria", {}).values():
                        key = json.dumps(
                            candidate,
                            ensure_ascii=False,
                            sort_keys=True,
                            separators=(",", ":"),
                        )
                        candidates.setdefault(key, candidate)
    return list(candidates.values())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, action="append", default=[])
    parser.add_argument(
        "--catalog-input",
        type=Path,
        help="Candidate-only JSON list produced in a trusted environment",
    )
    parser.add_argument("--url", default="http://127.0.0.1:8080/v1/systemone")
    parser.add_argument("--model", required=True)
    parser.add_argument("--batch", type=int, default=96)
    parser.add_argument("--catalog-output", type=Path)
    args = parser.parse_args()

    if bool(args.source) == bool(args.catalog_input):
        parser.error("provide either --source or --catalog-input")
    candidates = (
        json.loads(args.catalog_input.read_text())
        if args.catalog_input
        else candidate_catalog(args.source)
    )
    serialized = json.dumps(candidates, ensure_ascii=False, sort_keys=True)
    if args.catalog_output:
        args.catalog_output.parent.mkdir(parents=True, exist_ok=True)
        args.catalog_output.write_text(json.dumps(candidates, ensure_ascii=False, indent=2) + "\n")
    result = warm_actions(
        ModelConfig(args.model, args.url),
        candidates,
        args.batch,
    )
    result.update({
        "sources": [str(path.resolve()) for path in args.source],
        "catalog_input": str(args.catalog_input.resolve()) if args.catalog_input else None,
        "catalog_sha256": hashlib.sha256(serialized.encode()).hexdigest(),
    })
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
