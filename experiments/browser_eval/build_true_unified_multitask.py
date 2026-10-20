"""Build a balanced, single-head Google Flights CLM training dataset.

The general policy and calendar policy expose different choice question IDs,
but every row is trained into the same CLM state/action projection pair.  The
calendar source is much larger than the general source, so this builder samples
calendar rows by label and candidate-set size instead of concatenating the two
datasets and allowing calendar examples to dominate the shared weights.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from collections import Counter, defaultdict
from pathlib import Path

from .unified_policy import tag_policy_request


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def _question(row: dict) -> tuple[str, dict, str]:
    questions = json.loads(row["questions"])
    gold = json.loads(row["gold"])
    if len(questions) != 1 or set(questions) != set(gold):
        raise ValueError(f"Expected one aligned question in {row.get('id')}")
    question_id = next(iter(questions))
    return question_id, questions[question_id], str(gold[question_id]["label"])


def _tag(row: dict, source: str, *, policy_tags: bool) -> dict:
    result = {
        **row,
        "id": f"true-unified:{source}:{row['id']}",
        "unified_source": source,
        "representation": (
            "true_unified_tagged_multitask_v2"
            if policy_tags else "true_unified_multitask_v1"
        ),
    }
    if policy_tags:
        body = tag_policy_request({
            "state": json.loads(row["state"]),
            "questions": json.loads(row["questions"]),
        })
        result["state"] = json.dumps(body["state"], separators=(",", ":"))
        result["questions"] = json.dumps(body["questions"], separators=(",", ":"))
    return result


def _stratified_sample(
    rows: list[dict],
    *,
    count_per_stratum: int,
    stratum,
    seed: int,
) -> list[dict]:
    buckets: dict[object, list[dict]] = defaultdict(list)
    for row in rows:
        buckets[stratum(row)].append(row)
    selected = []
    for offset, key in enumerate(sorted(buckets, key=str)):
        candidates = list(buckets[key])
        random.Random(seed + offset).shuffle(candidates)
        if len(candidates) < count_per_stratum:
            raise ValueError(
                f"Stratum {key!r} has {len(candidates)} rows; "
                f"need {count_per_stratum}"
            )
        selected.extend(candidates[:count_per_stratum])
    return selected


def _counts(rows: list[dict]) -> dict:
    questions = Counter()
    sources = Counter()
    labels = Counter()
    candidate_sizes = Counter()
    for row in rows:
        question_id, question, label = _question(row)
        questions[question_id] += 1
        sources[row["unified_source"]] += 1
        labels[f"{question_id}:{label}"] += 1
        candidate_sizes[f"{question_id}:{len(question['criteria'])}"] += 1
    return {
        "questions": dict(sorted(questions.items())),
        "sources": dict(sorted(sources.items())),
        "labels": dict(sorted(labels.items())),
        "candidate_sizes": dict(sorted(candidate_sizes.items())),
    }


def build(
    general: Path,
    calendar: Path,
    output: Path,
    *,
    stage_per_label: int = 312,
    exact_per_candidate_size: int = 520,
    seed: int = 1234,
    policy_tags: bool = True,
    general_copies: int = 1,
) -> dict:
    general_train = _read(general / "train.jsonl")
    general_test = _read(general / "test.jsonl")
    calendar_train = _read(calendar / "train.jsonl")
    calendar_test = _read(calendar / "test.jsonl")

    stage_rows = [row for row in calendar_train if _question(row)[0] == "calendar_stage"]
    exact_rows = [row for row in calendar_train if _question(row)[0] == "click_target"]

    sampled_stage = _stratified_sample(
        stage_rows,
        count_per_stratum=stage_per_label,
        stratum=lambda row: _question(row)[2],
        seed=seed,
    )
    sampled_exact = _stratified_sample(
        exact_rows,
        count_per_stratum=exact_per_candidate_size,
        stratum=lambda row: len(_question(row)[1]["criteria"]),
        seed=seed + 10_000,
    )

    if general_copies < 1:
        raise ValueError("general_copies must be positive")
    tagged_general = [_tag(row, "general", policy_tags=policy_tags) for row in general_train]
    train = []
    for _copy in range(general_copies):
        # Keep the same ID across rehearsal copies. The official trainer splits
        # by ID, so every copy of a browser decision stays wholly in train or
        # validation instead of leaking identical content across both.
        train.extend(dict(row) for row in tagged_general)
    train.extend(_tag(row, "calendar_stage", policy_tags=policy_tags) for row in sampled_stage)
    train.extend(_tag(row, "exact_date", policy_tags=policy_tags) for row in sampled_exact)
    random.Random(seed).shuffle(train)

    test = (
        [_tag(row, "general", policy_tags=policy_tags) for row in general_test]
        + [
            _tag(
                row,
                "calendar_stage" if _question(row)[0] == "calendar_stage" else "exact_date",
                policy_tags=policy_tags,
            )
            for row in calendar_test
        ]
    )

    train_content = [(row["state"], row["questions"], row["gold"]) for row in train]
    test_content = [(row["state"], row["questions"], row["gold"]) for row in test]
    overlap = len(set(train_content) & set(test_content))
    if overlap:
        raise ValueError(f"Train/test content overlap: {overlap}")
    duplicate_train_ids = len(train) - len({row["id"] for row in train})
    expected_duplicate_train_ids = (general_copies - 1) * len(general_train)
    if duplicate_train_ids != expected_duplicate_train_ids:
        raise ValueError(
            "Unexpected duplicate training IDs: "
            f"{duplicate_train_ids} != {expected_duplicate_train_ids}"
        )
    if len({row["id"] for row in test}) != len(test):
        raise ValueError("Duplicate test IDs")

    all_dir = output / "all"
    all_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "policy": (
            "One ordinary CLM state/action projection pair for general actions, "
            "calendar stages, and exact-date choices. All general r73 rows are retained. "
            "Calendar-stage rows are balanced by gold stage, and exact-date rows are "
            "balanced by candidate-set size to prevent calendar volume from dominating."
        ),
        "representation": (
            "true_unified_tagged_multitask_v2"
            if policy_tags else "true_unified_multitask_v1"
        ),
        "sources": {
            "general": str(general.resolve()),
            "calendar": str(calendar.resolve()),
        },
        "sampling": {
            "seed": seed,
            "stage_per_label": stage_per_label,
            "exact_per_candidate_size": exact_per_candidate_size,
            "policy_tags": policy_tags,
            "general_copies": general_copies,
        },
        "train_rows": len(train),
        "test_rows": len(test),
        "train": _counts(train),
        "test": _counts(test),
        "train_test_content_overlap": overlap,
        "intentional_rehearsal_duplicate_ids": duplicate_train_ids,
        "train_sha256": _write(all_dir / "train.jsonl", train),
        "test_sha256": _write(all_dir / "test.jsonl", test),
    }
    output.mkdir(parents=True, exist_ok=True)
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--general", type=Path, required=True)
    parser.add_argument("--calendar", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--stage-per-label", type=int, default=312)
    parser.add_argument("--exact-per-candidate-size", type=int, default=520)
    parser.add_argument("--seed", type=int, default=1234)
    parser.add_argument("--without-policy-tags", action="store_true")
    parser.add_argument("--general-copies", type=int, default=1)
    args = parser.parse_args()
    print(json.dumps(build(
        args.general,
        args.calendar,
        args.output,
        stage_per_label=args.stage_per_label,
        exact_per_candidate_size=args.exact_per_candidate_size,
        seed=args.seed,
        policy_tags=not args.without_policy_tags,
        general_copies=args.general_copies,
    ), indent=2))


if __name__ == "__main__":
    main()
