"""Convert a tree of local typed-decision JSONL splits to CLM parquet layout."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def convert(source: Path, output: Path) -> list[dict]:
    import pyarrow as pa
    import pyarrow.parquet as pq

    converted = []
    for path in sorted(source.rglob("*.jsonl")):
        if path.name not in {"train.jsonl", "test.jsonl"}:
            continue
        rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        relative = path.relative_to(source)
        target = (output / relative).with_suffix(".parquet")
        target.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(pa.Table.from_pylist(rows), target)
        converted.append({"source": str(path), "target": str(target), "rows": len(rows)})
    if not converted:
        raise ValueError(f"No train/test JSONL files found under {source}")
    return converted


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(convert(args.source, args.output), indent=2))


if __name__ == "__main__":
    main()
