"""Build requested-filter choice rows with semantically similar hard negatives."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
from pathlib import Path

from .form_stage import FILTER_INSTRUCTIONS, FILTER_QUESTION_ID

CATEGORIES = {
    "guest_rating": ("guest rating", ("3+", "3.5+", "4+", "4.5+")),
    "amenity": (
        "amenities",
        ("Pool", "Spa", "Free Wi-Fi", "Parking", "Breakfast", "Fitness center", "Kitchen"),
    ),
    "property_type": (
        "property type",
        ("Hotel", "Apartment", "Vacation home", "Resort", "Guest house", "Hostel"),
    ),
}

TRAIN_REQUESTS = {
    "guest_rating": ("3+", "3.5+", "4.5+"),
    "amenity": ("Spa", "Free Wi-Fi", "Parking", "Breakfast", "Fitness center"),
    "property_type": ("Hotel", "Vacation home", "Resort", "Guest house"),
}

TEST_REQUESTS = {
    "guest_rating": ("4+",),
    "amenity": ("Pool",),
    "property_type": ("Apartment", "Hostel"),
}


def _candidate(value: str, category: str, relation: str) -> str:
    return f"click visible filter control: {relation}: {value}, {category.title()}, Not selected"


def _category_candidate(category: str) -> str:
    return f"click visible filter control: opens requested filter category: {category.title()}, Not selected"


def _filter_key(kind: str, value: str) -> str:
    normalized = re.sub(r"[^a-z0-9]+", "_", value.casefold()).strip("_")
    return f"{kind}:{normalized}"


def _row(kind: str, requested: str, mode: str, split: str, variant: int) -> dict:
    category, values = CATEGORIES[kind]
    rng = random.Random(f"{split}:{kind}:{requested}:{mode}:{variant}")
    distractors = [value for value in values if value != requested]
    rng.shuffle(distractors)
    options: list[tuple[str, bool]] = []
    if mode == "select":
        options.append((_candidate(requested, category, "requested exact filter option"), True))
        options.extend((_candidate(value, category, "different filter option"), False) for value in distractors[:4])
        options.append(
            (
                _category_candidate(category),
                False,
            )
        )
    else:
        options.append(
            (
                _category_candidate(category),
                True,
            )
        )
        options.extend((_candidate(value, category, "different filter option"), False) for value in distractors[:4])
    rng.shuffle(options)
    criteria = {f"filter_{index}": text for index, (text, _) in enumerate(options, start=1)}
    gold = next(f"filter_{index}" for index, (_, selected) in enumerate(options, start=1) if selected)
    spec = {"kind": kind, "value": requested}
    state = {
        "surface": "hotels" if variant % 2 == 0 else "vacation_rentals",
        "requested_location": "held-out synthetic location",
        "current_location": "held-out synthetic location",
        "location_menu_open": False,
        "requested_check_in": "2028-01-10",
        "requested_check_out": "2028-01-14",
        "current_check_in": "Jan 10",
        "current_check_out": "Jan 14",
        "requested_adults": 2,
        "current_adults": 2,
        "guest_menu_open": False,
        "results": "visible",
        "requested_filters": [spec],
        "filter_status": {_filter_key(kind, requested): False},
        "last_action": None,
        "pending_filter": spec,
    }
    row_id = f"{split}:{kind}:{requested}:{mode}:{variant}"
    return {
        "id": row_id,
        "workflow": "all",
        "state": json.dumps(state, ensure_ascii=False, separators=(",", ":")),
        "questions": json.dumps(
            {
                FILTER_QUESTION_ID: {
                    "type": "choice",
                    "criteria": criteria,
                    "instructions": FILTER_INSTRUCTIONS,
                }
            },
            ensure_ascii=False,
            separators=(",", ":"),
        ),
        "gold": json.dumps(
            {FILTER_QUESTION_ID: {"label": gold}},
            separators=(",", ":"),
        ),
        "task_id": row_id,
        "source": "synthetic_lodging_filter_hard_negatives",
    }


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def build(output: Path, copies: int = 6) -> dict:
    train_base = [
        _row(kind, value, mode, "train", variant)
        for kind, values in TRAIN_REQUESTS.items()
        for value in values
        for mode in ("select", "open")
        for variant in range(8)
    ]
    train = [{**row, "id": f"{row['id']}:repeat-{repeat}"} for repeat in range(copies) for row in train_base]
    test = [
        _row(kind, value, mode, "test", variant)
        for kind, values in TEST_REQUESTS.items()
        for value in values
        for mode in ("select", "open")
        for variant in range(24)
    ]
    output.mkdir(parents=True, exist_ok=True)
    manifest = {
        "policy": (
            "Synthetic requested-option relations with same-category hard negatives; "
            "live probe values 4+, Pool, Apartment, and Hostel are excluded as requested training labels."
        ),
        "question_id": FILTER_QUESTION_ID,
        "train_unique_rows": len(train_base),
        "train_rows": len(train),
        "test_rows": len(test),
        "train_copies": copies,
        "train_sha256": _write(output / "train.jsonl", train),
        "test_sha256": _write(output / "test.jsonl", test),
        "eval_split_opened": False,
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--copies", type=int, default=6)
    args = parser.parse_args()
    print(json.dumps(build(args.output, args.copies), indent=2))


if __name__ == "__main__":
    main()
