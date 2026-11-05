"""Build a location-disjoint lodging autocomplete choice dataset."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from pathlib import Path

from .state import LODGING_AUTOCOMPLETE_QUESTION_ID

TRAIN_LOCATIONS = (
    ("Amsterdam", "Netherlands"),
    ("Austin", "Texas"),
    ("Berlin", "Germany"),
    ("Boston", "Massachusetts"),
    ("Brussels", "Belgium"),
    ("Chicago", "Illinois"),
    ("Copenhagen", "Denmark"),
    ("Denver", "Colorado"),
    ("Dublin", "Ireland"),
    ("Florence", "Italy"),
    ("Geneva", "Switzerland"),
    ("Helsinki", "Finland"),
    ("Lisbon", "Portugal"),
    ("Madrid", "Spain"),
    ("Melbourne", "Australia"),
    ("Milan", "Italy"),
    ("Montreal", "Canada"),
    ("Munich", "Germany"),
    ("Oslo", "Norway"),
    ("Paris", "France"),
    ("Portland", "Oregon"),
    ("Reykjavik", "Iceland"),
    ("Rome", "Italy"),
    ("Singapore", "Singapore"),
    ("Stockholm", "Sweden"),
    ("Sydney", "Australia"),
    ("Tokyo", "Japan"),
    ("Vienna", "Austria"),
    ("Warsaw", "Poland"),
    ("Zurich", "Switzerland"),
)

DEV_LOCATIONS = (
    ("Barcelona", "Spain"),
    ("Nashville", "Tennessee"),
    ("Orlando", "Florida"),
    ("San Diego", "California"),
    ("Seattle", "Washington"),
    ("Toronto", "Canada"),
)

QUERY_SUFFIXES = (
    "hotels",
    "where to stay",
    "lodging",
    "best places to stay",
    "hostels",
    "beach resorts",
    "accommodation",
    "vacation rentals",
)


def _row(city: str, region: str, surface: str, variant: int, split: str) -> dict:
    requested = f"{city}, {region}"
    query = requested.casefold()
    options = [
        (f"search-query suggestion: {city} {region} {QUERY_SUFFIXES[(variant + i) % len(QUERY_SUFFIXES)]}", False)
        for i in range(5)
    ]
    entity_forms = (
        f"geographic place entity: {city} City in {region}",
        f"geographic place entity: {city}, {region}",
        f"geographic place entity: {city} in {region}",
    )
    entity_available = variant % 2 == 0
    if entity_available:
        options.append((entity_forms[variant % len(entity_forms)], True))
    else:
        options[0] = (
            f"primary location query fallback: {city} {region} hotels",
            True,
        )
    options.append((f"search-query suggestion: flights to {city} {region}", False))
    rng = random.Random(f"{split}:{city}:{surface}:{variant}")
    rng.shuffle(options)
    criteria = {f"option_{index}": text for index, (text, _) in enumerate(options)}
    gold = next(f"option_{index}" for index, (_, selected) in enumerate(options) if selected)
    question = {
        LODGING_AUTOCOMPLETE_QUESTION_ID: {
            "type": "choice",
            "criteria": criteria,
            "instructions": (
                "Select the geographic place entity matching requested_location. "
                "If no geographic entity is offered, select the primary location query "
                "fallback. Never select a later keyword/search-query completion."
            ),
        }
    }
    return {
        "id": f"{split}:{surface}:{city.casefold().replace(' ', '-')}:{variant}",
        "workflow": "all",
        "state": json.dumps(
            {
                "surface": surface,
                "requested_location": requested,
                "typed_query": query,
                "geographic_entity_available": entity_available,
            },
            ensure_ascii=False,
        ),
        "questions": json.dumps(question, ensure_ascii=False),
        "gold": json.dumps({LODGING_AUTOCOMPLETE_QUESTION_ID: {"label": gold}}),
        "task_id": f"{split}-{surface}-{city.casefold().replace(' ', '-')}",
        "source": "synthetic_lodging_autocomplete_semantic_kind",
    }


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def build(output: Path, copies: int = 8) -> dict:
    train_base = [
        _row(city, region, surface, variant, "train")
        for city, region in TRAIN_LOCATIONS
        for surface in ("hotels", "vacation_rentals")
        for variant in range(4)
    ]
    train = [{**row, "id": f"{row['id']}:repeat-{repeat}"} for repeat in range(copies) for row in train_base]
    dev = [
        _row(city, region, surface, variant, "dev")
        for city, region in DEV_LOCATIONS
        for surface in ("hotels", "vacation_rentals")
        for variant in range(4)
    ]
    if {row["task_id"] for row in train} & {row["task_id"] for row in dev}:
        raise ValueError("Autocomplete train/dev location leakage")
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "policy": (
            "synthetic semantic-kind curriculum; train/dev locations disjoint; sealed lodging eval locations excluded"
        ),
        "question_id": LODGING_AUTOCOMPLETE_QUESTION_ID,
        "train_locations": len(TRAIN_LOCATIONS),
        "dev_locations": len(DEV_LOCATIONS),
        "train_rows": len(train),
        "dev_rows": len(dev),
        "train_copies": copies,
        "train_sha256": _write(output / "train.jsonl", train),
        "dev_sha256": _write(output / "test.jsonl", dev),
        "eval_split_opened": False,
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--copies", type=int, default=8)
    args = parser.parse_args()
    print(json.dumps(build(args.output, args.copies), indent=2))


if __name__ == "__main__":
    main()
