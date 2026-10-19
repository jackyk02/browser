#!/usr/bin/env python3
"""Train a candidate-conditioned residual scorer over frozen CLM embeddings.

The released CLM head embeds the state and each candidate independently and
scores their cosine similarity.  This experiment preserves those embeddings
and the selected CLM checkpoint, then learns a small residual score from the
projected state/candidate interaction.  The final logit is::

    CLM cosine logit + residual([state * candidate, abs(state - candidate)])

The final residual layer starts at zero, so epoch zero is exactly the supplied
CLM checkpoint.  Task IDs, rather than individual rows, define the validation
split to prevent steps from the same browser trajectory appearing in both
training and validation.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F


def _json(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def _sha1(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()


@dataclass
class Example:
    row_id: str
    task_id: str
    state: str
    candidates: list[str]
    label: int


class InteractionResidual(nn.Module):
    def __init__(self, projection_dim: int, hidden: int, dropout: float, features: str):
        super().__init__()
        self.features = features
        feature_width = projection_dim * (4 if features == "full" else 2)
        self.net = nn.Sequential(
            nn.LayerNorm(feature_width),
            nn.Linear(feature_width, hidden),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(hidden, 1),
        )
        nn.init.zeros_(self.net[-1].weight)
        nn.init.zeros_(self.net[-1].bias)

    def forward(self, state: torch.Tensor, candidates: torch.Tensor) -> torch.Tensor:
        state = state.unsqueeze(1).expand_as(candidates)
        parts = [state * candidates, (state - candidates).abs()]
        if self.features == "full":
            parts = [state, candidates, *parts]
        features = torch.cat(parts, dim=-1)
        return self.net(features).squeeze(-1)


def read_rows(path: Path, build_pairs) -> list[Example]:
    examples = []
    with path.open() as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            state = _json(row["state"])
            questions = _json(row["questions"])
            gold = _json(row["gold"])
            for qid, (state_text, keys, candidates) in build_pairs(state, questions).items():
                answer = gold.get(qid, {})
                label = str(answer.get("label"))
                if label not in keys:
                    continue
                examples.append(
                    Example(
                        row_id=str(row["id"]),
                        task_id=str(row.get("task_id") or row["id"]),
                        state=state_text,
                        candidates=candidates,
                        label=keys.index(label),
                    )
                )
    return examples


def load_cache(path: Path) -> dict[str, np.ndarray]:
    data = np.load(path)
    return dict(zip(data["keys"].tolist(), data["vecs"], strict=True))


def make_buckets(examples: list[Example], cache: dict[str, np.ndarray]):
    grouped = defaultdict(list)
    for example in examples:
        try:
            state = cache[_sha1(example.state)]
            candidates = [cache[_sha1(text)] for text in example.candidates]
        except KeyError as error:
            raise KeyError(f"embedding cache is missing text for row {example.row_id}") from error
        grouped[len(candidates)].append((example, state, candidates))
    buckets = []
    for count, rows in sorted(grouped.items()):
        buckets.append(
            {
                "count": count,
                "examples": [row[0] for row in rows],
                "state": torch.tensor(np.stack([row[1] for row in rows]), dtype=torch.float32),
                "candidates": torch.tensor(
                    np.stack([row[2] for row in rows]), dtype=torch.float32
                ),
                "labels": torch.tensor([row[0].label for row in rows], dtype=torch.long),
            }
        )
    return buckets


def split_train_validation(examples: list[Example], seed: int, fraction: float):
    tasks = sorted({example.task_id for example in examples})
    random.Random(seed).shuffle(tasks)
    count = max(1, min(len(tasks) - 1, round(len(tasks) * fraction)))
    validation_tasks = set(tasks[:count])
    train = [example for example in examples if example.task_id not in validation_tasks]
    validation = [example for example in examples if example.task_id in validation_tasks]
    return train, validation, sorted(validation_tasks)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clm-repo", type=Path, required=True)
    parser.add_argument("--train-jsonl", type=Path, required=True)
    parser.add_argument("--test-jsonl", type=Path, required=True)
    parser.add_argument("--embedding-cache", type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--hidden", type=int, default=256)
    parser.add_argument("--features", choices=("interaction", "full"), default="full")
    parser.add_argument("--dropout", type=float, default=0.1)
    parser.add_argument("--residual-scale", type=float, default=1.0)
    parser.add_argument("--epochs", type=int, default=30)
    parser.add_argument("--patience", type=int, default=6)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--learning-rate", type=float, default=1e-3)
    parser.add_argument("--weight-decay", type=float, default=1e-3)
    parser.add_argument("--validation-fraction", type=float, default=0.2)
    parser.add_argument("--seed", type=int, default=1234)
    parser.add_argument("--device", default="cuda")
    args = parser.parse_args()

    sys.path[:0] = [str(args.clm_repo / "src"), str(args.clm_repo / "train")]
    from clm.heads import make_head  # noqa: PLC0415
    from clm.schema import build_pairs  # noqa: PLC0415

    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    device = torch.device(args.device if torch.cuda.is_available() else "cpu")
    args.output.mkdir(parents=True, exist_ok=True)

    all_train = read_rows(args.train_jsonl, build_pairs)
    test_examples = read_rows(args.test_jsonl, build_pairs)
    train_examples, validation_examples, validation_tasks = split_train_validation(
        all_train, args.seed, args.validation_fraction
    )
    cache = load_cache(args.embedding_cache)
    data = {
        "train": make_buckets(train_examples, cache),
        "validation": make_buckets(validation_examples, cache),
        "test": make_buckets(test_examples, cache),
    }

    checkpoint = torch.load(args.checkpoint, map_location="cpu", weights_only=False)
    config = checkpoint["cfg"]
    projection_dim = int(config["projection_dim"])
    head_args = (
        int(config.get("width", 1536)),
        int(config.get("depth", 3)),
        projection_dim,
        config.get("activation", "gelu"),
        bool(config.get("layernorm", True)),
        bool(config.get("residual", False)),
    )
    state_head = make_head(*head_args).to(device)
    action_head = make_head(*head_args).to(device)
    state_head.load_state_dict(checkpoint["state_head"])
    action_head.load_state_dict(checkpoint["action_head"])
    state_head.eval()
    action_head.eval()
    for parameter in list(state_head.parameters()) + list(action_head.parameters()):
        parameter.requires_grad_(False)
    logit_scale = torch.as_tensor(checkpoint["logit_scale"], device=device).exp().clamp(max=100)

    residual = InteractionResidual(projection_dim, args.hidden, args.dropout, args.features).to(device)
    optimizer = torch.optim.AdamW(
        residual.parameters(), lr=args.learning_rate, weight_decay=args.weight_decay
    )

    @torch.no_grad()
    def project(bucket):
        state = F.normalize(state_head(bucket["state"].to(device)), dim=-1)
        shape = bucket["candidates"].shape
        candidates = F.normalize(
            action_head(bucket["candidates"].reshape(-1, shape[-1]).to(device)), dim=-1
        ).view(shape[0], shape[1], -1)
        return state, candidates

    projected = {
        split: [(bucket, *project(bucket)) for bucket in buckets]
        for split, buckets in data.items()
    }

    def logits(state, candidates):
        base = logit_scale * torch.einsum("bd,bkd->bk", state, candidates)
        return base + args.residual_scale * residual(state, candidates)

    @torch.no_grad()
    def evaluate(split: str):
        residual.eval()
        correct = total = 0
        task_ok = defaultdict(lambda: True)
        losses = []
        for bucket, state, candidates in projected[split]:
            labels = bucket["labels"].to(device)
            scores = logits(state, candidates)
            matches = scores.argmax(-1).eq(labels).tolist()
            losses.append(F.cross_entropy(scores, labels, reduction="sum").item())
            correct += sum(matches)
            total += len(matches)
            for example, match in zip(bucket["examples"], matches, strict=True):
                task_ok[example.task_id] = task_ok[example.task_id] and match
        return {
            "accuracy": correct / max(1, total),
            "cross_entropy": sum(losses) / max(1, total),
            "task_exact": sum(task_ok.values()) / max(1, len(task_ok)),
            "correct": correct,
            "total": total,
            "tasks_exact": sum(task_ok.values()),
            "tasks": len(task_ok),
        }

    history = [{"epoch": 0, **{split: evaluate(split) for split in projected}}]
    print(json.dumps(history[-1]), flush=True)
    best_accuracy = history[-1]["validation"]["accuracy"]
    best_loss = history[-1]["validation"]["cross_entropy"]
    best_epoch = 0
    stale = 0

    def save(path: Path, epoch: int):
        torch.save(
            {
                "interaction_residual": residual.state_dict(),
                "cfg": {
                    "architecture": "candidate-interaction-residual-v1",
                    "projection_dim": projection_dim,
                    "hidden": args.hidden,
                    "features": args.features,
                    "dropout": args.dropout,
                    "residual_scale": args.residual_scale,
                    "base_checkpoint": str(args.checkpoint),
                },
                "epoch": epoch,
            },
            path,
        )

    save(args.output / "best_interaction.pt", 0)
    generator = torch.Generator().manual_seed(args.seed)
    for epoch in range(1, args.epochs + 1):
        residual.train()
        batches = []
        for bucket_index, (bucket, _, _) in enumerate(projected["train"]):
            for indices in torch.randperm(len(bucket["labels"]), generator=generator).split(
                args.batch_size
            ):
                batches.append((bucket_index, indices))
        random.Random(args.seed + epoch).shuffle(batches)
        train_loss = 0.0
        for bucket_index, indices in batches:
            bucket, state, candidates = projected["train"][bucket_index]
            labels = bucket["labels"][indices].to(device)
            loss = F.cross_entropy(logits(state[indices], candidates[indices]), labels)
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(residual.parameters(), 1.0)
            optimizer.step()
            train_loss += loss.item()
        metrics = {split: evaluate(split) for split in projected}
        record = {"epoch": epoch, "train_loss": train_loss / max(1, len(batches)), **metrics}
        history.append(record)
        print(json.dumps(record), flush=True)
        validation = metrics["validation"]
        improved = (
            validation["accuracy"] > best_accuracy
            or (
                math.isclose(validation["accuracy"], best_accuracy)
                and validation["cross_entropy"] < best_loss
            )
        )
        if improved:
            best_accuracy = validation["accuracy"]
            best_loss = validation["cross_entropy"]
            best_epoch = epoch
            stale = 0
            save(args.output / "best_interaction.pt", epoch)
        else:
            stale += 1
            if stale >= args.patience:
                break

    best = torch.load(args.output / "best_interaction.pt", map_location=device, weights_only=False)
    residual.load_state_dict(best["interaction_residual"])
    final = {split: evaluate(split) for split in projected}
    summary = {
        "best_epoch": best_epoch,
        "baseline": history[0],
        "selected": final,
        "validation_tasks": validation_tasks,
        "counts": {
            "train": len(train_examples),
            "validation": len(validation_examples),
            "test": len(test_examples),
        },
        "args": {key: str(value) if isinstance(value, Path) else value for key, value in vars(args).items()},
    }
    (args.output / "history.json").write_text(json.dumps(history, indent=2))
    (args.output / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    main()
