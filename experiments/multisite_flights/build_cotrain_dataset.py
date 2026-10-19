"""Build a Google/Booking/Expedia joint-action co-training dataset."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

from .state import (
    annotate_candidate_status,
    normalize_expedia_date_labels,
    normalize_travel_body,
)

DATE_ACTION = re.compile(r"\bdate\s+\d{4}-\d{2}-\d{2}\b", re.IGNORECASE)


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def _is_dense_calendar(row: dict) -> bool:
    questions = json.loads(row["questions"])
    criteria = questions.get("action", {}).get("criteria", {})
    return sum(DATE_ACTION.search(str(value)) is not None for value in criteria.values()) >= 14


def _site(row: dict) -> str:
    task_id = str(row["task_id"])
    if task_id.startswith("booking-"):
        return "booking"
    if task_id.startswith("expedia-"):
        return "expedia"
    return "google_flights"


def _is_expedia_form_prefix(row: dict) -> bool:
    """Return train-only Expedia states before calendar interaction begins."""
    return _site(row) == "expedia" and int(row.get("step_idx", -1)) <= 3


def _tag(row: dict, source: str, suffix: str) -> dict:
    return {
        **row,
        "id": f"{row['id']}:cotrain:{suffix}",
        "cotrain_source": source,
        "cotrain_site": _site(row),
    }


def _normalize_row(row: dict) -> dict:
    if _site(row) not in {"booking", "expedia"}:
        return row
    body = {
        "state": json.loads(row["state"]),
        "questions": json.loads(row["questions"]),
    }
    if _site(row) == "expedia":
        body = normalize_expedia_date_labels(body)
    body = annotate_candidate_status(body)
    return {
        **row,
        "state": json.dumps(body["state"], ensure_ascii=False),
        "questions": json.dumps(body["questions"], ensure_ascii=False),
    }


def _expedia_missing_origin_recovery_rows(rows: list[dict]) -> list[dict]:
    """Create one train-only wrong-origin recovery state per Expedia task.

    Expert traces normally fill origin first, so they do not teach the policy
    what to do if the site retains a nonempty default origin while destination
    is already populated. Derive decoys only from other verified training
    routes; the correct action is to replace the mismatched origin.
    """
    sources = []
    seen_tasks = set()
    for row in rows:
        if _site(row) != "expedia" or row["task_id"] in seen_tasks:
            continue
        state = json.loads(row["state"])
        textboxes = [
            element for element in state.get("elements", [])
            if str(element.get("role", "")).casefold() == "textbox"
        ]
        origin = next(
            (
                element for element in textboxes
                if "leaving from" in str(element.get("label", "")).casefold()
            ),
            None,
        )
        destination = next(
            (
                element for element in textboxes
                if "going to" in str(element.get("label", "")).casefold()
            ),
            None,
        )
        if not origin or not destination:
            continue
        if not origin.get("value") or not destination.get("value"):
            continue
        questions = json.loads(row["questions"])
        origin_choice = f"TYPE_TEXT:{origin['index']}"
        criteria = questions.get("action", {}).get("criteria", {})
        if origin_choice not in criteria:
            continue

        sources.append((row, state, questions, origin, destination, origin_choice))
        seen_tasks.add(row["task_id"])

    output = []
    origin_values = [source[3].get("value") for source in sources]
    for index, (row, state, questions, origin, destination, origin_choice) in enumerate(sources):
        decoy = origin_values[(index + 1) % len(sources)] if len(sources) > 1 else None
        if not decoy or decoy == origin.get("value"):
            continue
        origin["value"] = decoy
        origin["label"] = "Leaving from."
        state["recent_actions"] = [{
            "action": str(destination.get("label", "Going to")),
            "kind": "fill",
            "text": str(destination["value"]),
            "page_changed": True,
        }]
        body = normalize_travel_body(
            {"state": state, "questions": questions},
            "expedia",
            retain_indices=True,
        )
        output.append({
            **row,
            "id": f"{row['id']}:expedia-wrong-origin-recovery",
            "state": json.dumps(body["state"], ensure_ascii=False),
            "questions": json.dumps(body["questions"], ensure_ascii=False),
            "gold": json.dumps({"action": {"label": origin_choice}}),
            "augmentation": "expedia_wrong_origin_recovery_v1",
        })
    return output


def _stats(rows: list[dict], sha256: str) -> dict:
    return {
        "rows": len(rows),
        "tasks": len({row["task_id"] for row in rows}),
        "site_rows": dict(sorted(Counter(_site(row) for row in rows).items())),
        "site_tasks": {
            site: len({row["task_id"] for row in rows if _site(row) == site})
            for site in sorted({_site(row) for row in rows})
        },
        "sha256": sha256,
    }


def build(
    base: Path,
    multisite_train: Path,
    multisite_dev: Path,
    output: Path,
    multisite_copies: int,
    expedia_form_copies: int = 0,
    expedia_recovery_copies: int = 0,
    real_recovery_train: Path | None = None,
    real_recovery_copies: int = 0,
) -> dict:
    base_train = _read(base / "train.jsonl")
    base_test = _read(base / "test.jsonl")
    site_train_all = _read(multisite_train / "train.jsonl")
    site_test_all = _read(multisite_dev / "test.jsonl")
    site_train = [
        _normalize_row(row)
        for row in site_train_all
        if not _is_dense_calendar(row)
    ]
    site_test = [
        _normalize_row(row)
        for row in site_test_all
        if not _is_dense_calendar(row)
    ]

    train_tasks = {row["task_id"] for row in site_train}
    test_tasks = {row["task_id"] for row in site_test}
    if overlap := train_tasks & test_tasks:
        raise ValueError(f"Multisite train/dev leakage: {sorted(overlap)}")
    if ({row["task_id"] for row in base_train} | {row["task_id"] for row in base_test}) & (
        train_tasks | test_tasks
    ):
        raise ValueError("Google and multisite task ids overlap")
    if multisite_copies < 1:
        raise ValueError("multisite_copies must be positive")
    if expedia_form_copies < 0:
        raise ValueError("expedia_form_copies cannot be negative")
    if expedia_recovery_copies < 0:
        raise ValueError("expedia_recovery_copies cannot be negative")
    if real_recovery_copies < 0:
        raise ValueError("real_recovery_copies cannot be negative")
    if real_recovery_copies and real_recovery_train is None:
        raise ValueError("real_recovery_train is required when copies are requested")

    real_recovery_rows = []
    if real_recovery_train is not None:
        real_recovery_all = _read(real_recovery_train / "train.jsonl")
        real_recovery_rows = [
            _normalize_row(row)
            for row in real_recovery_all
            if not _is_dense_calendar(row)
        ]
        recovery_tasks = {row["task_id"] for row in real_recovery_rows}
        if recovery_tasks & test_tasks:
            raise ValueError(
                "Real recovery rows overlap held-out development tasks: "
                f"{sorted(recovery_tasks & test_tasks)}"
            )
        if any(not task_id.startswith("expedia-") for task_id in recovery_tasks):
            raise ValueError("Real recovery rows must be Expedia training tasks")

    train = [
        _tag(row, "r73_google_rehearsal", "google")
        for row in base_train
    ]
    for copy in range(multisite_copies):
        train.extend(
            _tag(row, "multisite_verified_submission", f"site-{copy}")
            for row in site_train
        )
    expedia_form_rows = [row for row in site_train if _is_expedia_form_prefix(row)]
    for copy in range(expedia_form_copies):
        train.extend(
            _tag(row, "expedia_form_prefix", f"expedia-form-{copy}")
            for row in expedia_form_rows
        )
    recovery_rows = _expedia_missing_origin_recovery_rows(site_train)
    for copy in range(expedia_recovery_copies):
        train.extend(
            _tag(row, "expedia_missing_origin_recovery", f"expedia-recovery-{copy}")
            for row in recovery_rows
        )
    for copy in range(real_recovery_copies):
        train.extend(
            _tag(row, "expedia_real_wrong_origin_recovery", f"real-recovery-{copy}")
            for row in real_recovery_rows
        )
    test = [
        *(_tag(row, "r73_google_fixed_dev", "google-dev") for row in base_test),
        *(_tag(row, "multisite_task_disjoint_dev", "site-dev") for row in site_test),
    ]

    ids = [row["id"] for row in train + test]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate co-training row ids")
    folder = output / "all"
    train_hash = _write(folder / "train.jsonl", train)
    test_hash = _write(folder / "test.jsonl", test)
    manifest = {
        "format": "official-clm-typed-choice",
        "policy": (
            "Initialize from r73; rehearse the complete r73 Google Flights set; add only "
            "independently verified Booking/Expedia query-submission prefixes. Dense calendar "
            "rows are excluded because deployment retains a separate learned calendar head."
        ),
        "representations": {
            "google_flights": "stable-flight-state-v2",
            "booking_expedia": "site-neutral-travel-v3-candidate-status",
        },
        "expedia_collapsed_date": (
            "goal-relative requested/other label; literal daily default removed"
        ),
        "multisite_copies": multisite_copies,
        "expedia_form_copies": expedia_form_copies,
        "expedia_form_unique_rows": len(expedia_form_rows),
        "expedia_recovery_copies": expedia_recovery_copies,
        "expedia_recovery_unique_rows": len(recovery_rows),
        "real_recovery_copies": real_recovery_copies,
        "real_recovery_unique_rows": len(real_recovery_rows),
        "real_recovery_source": (
            str(real_recovery_train.resolve()) if real_recovery_train else None
        ),
        "excluded_multisite_dense_calendar": {
            "train": len(site_train_all) - len(site_train),
            "test": len(site_test_all) - len(site_test),
        },
        "train": _stats(train, train_hash),
        "test": _stats(test, test_hash),
        "multisite_train_tasks": sorted(train_tasks),
        "multisite_dev_tasks": sorted(test_tasks),
        "sealed_multisite_eval": (
            "experiments/multisite_flights/tasks.json tasks with split=eval; not read here"
        ),
    }
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--multisite-train", type=Path, required=True)
    parser.add_argument("--multisite-dev", type=Path, required=True)
    parser.add_argument("--multisite-copies", type=int, default=4)
    parser.add_argument("--expedia-form-copies", type=int, default=0)
    parser.add_argument("--expedia-recovery-copies", type=int, default=0)
    parser.add_argument("--real-recovery-train", type=Path)
    parser.add_argument("--real-recovery-copies", type=int, default=0)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(
        args.base,
        args.multisite_train,
        args.multisite_dev,
        args.output,
        args.multisite_copies,
        args.expedia_form_copies,
        args.expedia_recovery_copies,
        args.real_recovery_train,
        args.real_recovery_copies,
    ), indent=2))


if __name__ == "__main__":
    main()
