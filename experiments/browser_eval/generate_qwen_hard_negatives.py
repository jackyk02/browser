"""Generate executable per-step hard negatives with a constrained Qwen teacher."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

from .runner import load_env

SYSTEM_PROMPT = """You curate hard negative actions for browser-agent contrastive training.
For each independent example, the ground-truth action is supplied along with the exact executable
candidate menu. Select the requested number of INCORRECT candidate IDs that are most likely to
confuse a competent but imperfect policy. Prefer actions that are semantically or functionally
close to the ground truth, plausible at the current workflow stage, or target a nearby lookalike
control. Never return the ground-truth ID. Never invent or rewrite an action. Return only the
requested JSON object."""


@dataclass(frozen=True)
class TeacherConfig:
    endpoint: str
    model: str
    api_key: str = ""
    top_k: int = 3
    max_tokens: int = 1024
    include_reason: bool = True


def _read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _write(path: Path, rows: list[dict]) -> str:
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def _row_signature(row: dict) -> str:
    canonical = json.dumps(
        {key: row[key] for key in ("state", "questions", "gold")},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def _example(row: dict, top_k: int) -> dict | None:
    questions = json.loads(row["questions"])
    gold = str(json.loads(row["gold"])["action"]["label"])
    question = questions["action"]
    criteria = question["criteria"]
    wrong = [str(label) for label in criteria if str(label) != gold]
    if not wrong:
        return None
    state = json.loads(row["state"])
    page = state.get("page", {})
    compact_state = {
        "page": {
            "url": page.get("url", ""),
            "title": page.get("title", ""),
            "text": page.get("text", "")[:1800],
        },
        "recent_actions": state.get("recent_actions", []),
    }
    instructions = question.get("instructions", {})
    return {
        "signature": _row_signature(row),
        "source_id": row["id"],
        "task_id": row["task_id"],
        "goal": instructions.get("goal", ""),
        "current_browser_state": compact_state,
        "ground_truth": {"candidate_id": gold, "action": criteria[gold]},
        "candidate_actions": [
            {"candidate_id": str(label), "action": value}
            for label, value in criteria.items()
        ],
        "negative_count": min(top_k, len(wrong)),
    }


def unique_examples(rows: list[dict], top_k: int) -> list[dict]:
    unique = {}
    for row in rows:
        example = _example(row, top_k)
        if example is not None:
            unique.setdefault(example["signature"], example)
    return list(unique.values())


def _payload(config: TeacherConfig, examples: list[dict]) -> tuple[dict, dict[str, str]]:
    properties = {}
    keyed = {}
    key_to_signature = {}
    for index, example in enumerate(examples):
        key = f"r{index}"
        key_to_signature[key] = example["signature"]
        wrong_ids = [
            candidate["candidate_id"]
            for candidate in example["candidate_actions"]
            if candidate["candidate_id"] != example["ground_truth"]["candidate_id"]
        ]
        selection_properties = {
            "candidate_ids": {
                "type": "array",
                "items": {"type": "string", "enum": wrong_ids},
                "minItems": example["negative_count"],
                "maxItems": example["negative_count"],
            },
        }
        required = ["candidate_ids"]
        if config.include_reason:
            selection_properties["reason"] = {
                "type": "string", "minLength": 1, "maxLength": 1000
            }
            required.append("reason")
        properties[key] = {
            "type": "object",
            "properties": selection_properties,
            "required": required,
            "additionalProperties": False,
        }
        keyed[key] = {
            field: value
            for field, value in example.items()
            if field not in {"signature", "source_id", "task_id"}
        }
    schema = {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }
    body = {
        "model": config.model,
        "temperature": 0,
        "max_tokens": config.max_tokens,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "browser_hard_negatives", "strict": True, "schema": schema},
        },
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(keyed, ensure_ascii=False)},
        ],
    }
    return body, key_to_signature


def _content_text(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            part.get("text", "")
            for part in content
            if isinstance(part, dict) and part.get("type") in {"text", "output_text"}
        )
    raise ValueError("Qwen returned unsupported message content")


def _validate_batch(
    examples: list[dict], output: dict, key_to_signature: dict[str, str]
) -> list[dict]:
    if set(output) != set(key_to_signature):
        raise ValueError("Qwen output keys do not match the requested examples")
    by_signature = {example["signature"]: example for example in examples}
    validated = []
    for key, signature in key_to_signature.items():
        example = by_signature[signature]
        selection = output[key]
        if set(selection) not in ({"candidate_ids"}, {"candidate_ids", "reason"}):
            raise ValueError(f"Unexpected output keys for {key}")
        candidate_ids = selection["candidate_ids"]
        gold = example["ground_truth"]["candidate_id"]
        allowed = {item["candidate_id"] for item in example["candidate_actions"]} - {gold}
        if (
            not isinstance(candidate_ids, list)
            or len(candidate_ids) != example["negative_count"]
            or len(set(candidate_ids)) != len(candidate_ids)
            or not set(candidate_ids) <= allowed
        ):
            raise ValueError(f"Invalid negative candidates for {key}")
        reason = selection.get("reason", "")
        if reason and not isinstance(reason, str):
            raise ValueError(f"Missing hard-negative rationale for {key}")
        validated.append({
            "signature": signature,
            "source_id": example["source_id"],
            "task_id": example["task_id"],
            "gold_candidate_id": gold,
            "negative_candidate_ids": candidate_ids,
            "reason": reason.strip(),
        })
    return validated


def _post_batch(config: TeacherConfig, examples: list[dict]) -> list[dict]:
    body, key_to_signature = _payload(config, examples)
    headers = {"Authorization": f"Bearer {config.api_key}"} if config.api_key else {}
    started = time.perf_counter()
    response = httpx.post(
        config.endpoint.rstrip("/") + "/chat/completions",
        json=body,
        headers=headers,
        timeout=300,
    )
    if response.is_error:
        detail = response.text[:1000].replace("\n", " ")
        raise RuntimeError(f"Qwen returned HTTP {response.status_code}: {detail}")
    result = response.json()
    content = _content_text(result["choices"][0]["message"]["content"])
    validated = _validate_batch(examples, json.loads(content), key_to_signature)
    latency_ms = round((time.perf_counter() - started) * 1000)
    usage = result.get("usage", {})
    for row in validated:
        row.update({
            "teacher_model": config.model,
            "provider_model": result.get("model"),
            "latency_ms": latency_ms,
            "batch_size": len(examples),
            "usage": usage,
        })
    return validated


def _batches(examples: list[dict], max_rows: int, max_chars: int) -> list[list[dict]]:
    batches: list[list[dict]] = []
    current: list[dict] = []
    current_chars = 0
    for example in examples:
        size = len(json.dumps(example, ensure_ascii=False))
        if current and (len(current) >= max_rows or current_chars + size > max_chars):
            batches.append(current)
            current = []
            current_chars = 0
        current.append(example)
        current_chars += size
    if current:
        batches.append(current)
    return batches


def generate(
    source: Path,
    output: Path,
    config: TeacherConfig,
    max_batch_rows: int = 4,
    max_batch_chars: int = 50000,
    max_examples: int | None = None,
) -> list[dict]:
    rows = _read(source)
    examples = unique_examples(rows, config.top_k)
    if max_examples is not None:
        examples = examples[:max_examples]
    output.mkdir(parents=True, exist_ok=True)
    generations_path = output / "generations.jsonl"
    existing = _read(generations_path) if generations_path.exists() else []
    completed = {row["signature"] for row in existing}
    remaining = [example for example in examples if example["signature"] not in completed]
    batches = _batches(remaining, max_batch_rows, max_batch_chars)
    with generations_path.open("a") as stream:
        for batch_index, batch in enumerate(batches, 1):
            for attempt in range(3):
                try:
                    generated = _post_batch(config, batch)
                    break
                except (httpx.HTTPError, RuntimeError, KeyError, TypeError, ValueError, json.JSONDecodeError):
                    if attempt == 2:
                        raise
                    time.sleep(0.5 * 2**attempt)
            for row in generated:
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
            stream.flush()
            print(
                f"batch {batch_index}/{len(batches)}: {len(generated)} examples; "
                f"{len(existing) + sum(len(item) for item in batches[:batch_index])}/{len(examples)} complete",
                flush=True,
            )
    return _read(generations_path)


def build_dataset(base: Path, generations_path: Path, output: Path) -> dict:
    train_path = base / "train.jsonl"
    test_path = base / "test.jsonl"
    train = _read(train_path)
    test = _read(test_path)
    generations = {row["signature"]: row for row in _read(generations_path)}
    train_tasks = {row["task_id"] for row in train}
    test_tasks = {row["task_id"] for row in test}
    overlap = train_tasks & test_tasks
    if overlap:
        raise ValueError(f"Task leakage between train and test: {sorted(overlap)}")

    focused = []
    missing = 0
    for row in train:
        generated = generations.get(_row_signature(row))
        if generated is None:
            missing += 1
            continue
        questions = json.loads(row["questions"])
        gold = str(json.loads(row["gold"])["action"]["label"])
        criteria = questions["action"]["criteria"]
        selected = {gold, *generated["negative_candidate_ids"]}
        focused_criteria = {
            str(label): value for label, value in criteria.items() if str(label) in selected
        }
        if set(focused_criteria) != selected:
            raise ValueError(f"Generated candidate disappeared from row {row['id']}")
        focused.append({
            **row,
            # Keep the source group ID so the official trainer assigns the original and
            # focused copy to the same train/validation split.
            "augmentation_id": f"{row['id']}:qwen-hardneg-v1",
            "questions": json.dumps({
                "action": {**questions["action"], "criteria": focused_criteria}
            }, ensure_ascii=False),
            "augmentation": "qwen_generated_action_hard_negatives",
            "hard_negative": generated,
        })

    augmentation_ids = [row["augmentation_id"] for row in focused]
    if len(augmentation_ids) != len(set(augmentation_ids)):
        raise ValueError("Focused hard-negative augmentation IDs are not unique")
    focused_dir = output / "focused"
    augmented_dir = output / "augmented" / "all"
    focused_train_sha = _write(focused_dir / "train.jsonl", focused)
    focused_test_sha = _write(focused_dir / "test.jsonl", test)
    augmented_train_sha = _write(augmented_dir / "train.jsonl", train + focused)
    augmented_test_sha = _write(augmented_dir / "test.jsonl", test)
    source_test_sha = hashlib.sha256(test_path.read_bytes()).hexdigest()
    if focused_test_sha != source_test_sha or augmented_test_sha != source_test_sha:
        raise ValueError("Held-out test rows changed while building hard-negative data")
    manifest = {
        "base": str(base.resolve()),
        "teacher_policy": (
            "For every labeled training step, Qwen selects up to top_k plausible but incorrect "
            "actions from the exact executable candidate menu. The focused row contains the gold "
            "action plus only those generated hard negatives. Exact duplicate states reuse one "
            "teacher generation."
        ),
        "teacher_models": sorted({row.get("provider_model") or row["teacher_model"] for row in generations.values()}),
        "base_train_rows": len(train),
        "unique_generated_steps": len(generations),
        "focused_rows": len(focused),
        "unlabeled_rows": missing,
        "augmented_train_rows": len(train) + len(focused),
        "test_rows": len(test),
        "train_tasks": len(train_tasks),
        "test_tasks": len(test_tasks),
        "task_overlap": [],
        "focused_train_sha256": focused_train_sha,
        "augmented_train_sha256": augmented_train_sha,
        "test_sha256": source_test_sha,
        "test_unchanged_from_base": True,
    }
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True, help="Directory containing train.jsonl and test.jsonl")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--endpoint", default="http://127.0.0.1:8091/v1")
    parser.add_argument("--model", default="qwen3.8-27b")
    parser.add_argument("--api-key-env", default="OPENROUTER_API_KEY")
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--max-batch-rows", type=int, default=4)
    parser.add_argument("--max-batch-chars", type=int, default=50000)
    parser.add_argument("--max-tokens", type=int, default=1024)
    parser.add_argument("--no-reason", action="store_true")
    parser.add_argument("--max-examples", type=int)
    parser.add_argument("--build-only", action="store_true")
    args = parser.parse_args()
    if args.env_file:
        load_env(args.env_file)
    if args.top_k < 1:
        parser.error("--top-k must be positive")
    generations_path = args.output / "generations.jsonl"
    if not args.build_only:
        generate(
            args.base / "train.jsonl",
            args.output,
            TeacherConfig(
                args.endpoint,
                args.model,
                os.getenv(args.api_key_env, ""),
                args.top_k,
                args.max_tokens,
                not args.no_reason,
            ),
            args.max_batch_rows,
            args.max_batch_chars,
            args.max_examples,
        )
    if not generations_path.exists():
        parser.error(f"No generations found at {generations_path}")
    print(json.dumps(build_dataset(args.base, generations_path, args.output), indent=2))


if __name__ == "__main__":
    main()
