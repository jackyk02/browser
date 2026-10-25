#!/usr/bin/env python3
"""Compress the difference between two CLM heads into a conditional LoRA.

The base path is unchanged.  When ``mode`` is active, every linear layer uses
``W_base + B @ A`` plus the exact target bias/LayerNorm parameters.  This lets
one checkpoint retain a general policy exactly while adding a compact policy
mode for a specialized request format.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import random
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import torch
import torch.nn.functional as F


def _load_clm(clm_root: Path):
    sys.path.insert(0, str(clm_root / "src"))
    sys.path.insert(0, str(clm_root / "train"))
    import adapters  # type: ignore[import-not-found]
    from clm.heads import make_head  # type: ignore[import-not-found]

    return adapters, make_head


def _rows(data: Path, split: str, workflow: str) -> list[dict]:
    import pyarrow.parquet as pq

    files = sorted(
        path
        for path in glob.glob(str(data / workflow / "*.parquet"))
        if os.path.basename(path).startswith(split)
    )
    if not files:
        raise ValueError(f"no {split!r} parquet files under {data / workflow}")
    result: list[dict] = []
    for path in files:
        result.extend(pq.read_table(path).to_pylist())
    return result


def _cache(path: Path) -> dict[str, np.ndarray]:
    payload = np.load(path)
    return dict(zip(payload["keys"].tolist(), payload["vecs"], strict=True))


def _key(text: str) -> str:
    import hashlib

    return hashlib.sha1(text.encode()).hexdigest()


def _head(checkpoint: dict, name: str, make_head):
    cfg = checkpoint["cfg"]
    head = make_head(
        cfg["width"],
        cfg["depth"],
        cfg.get("projection_dim", 512),
        cfg.get("activation", "gelu"),
        cfg.get("layernorm", False),
        cfg.get("residual", False),
        cfg.get("hidden_size", 4096),
    )
    head.load_state_dict(checkpoint[name])
    head.eval()
    return head


def _factor_delta(base: torch.Tensor, target: torch.Tensor, max_rank: int):
    delta = (target.float() - base.float()).cpu()
    if delta.ndim != 2:
        return {"full": delta}
    q = min(max_rank, min(delta.shape))
    # Low-rank SVD is substantially cheaper than a full decomposition for the
    # 4096x1536 input matrices and is deterministic under this seed.
    torch.manual_seed(0)
    u, s, v = torch.svd_lowrank(delta, q=q, niter=4)
    return {"u": u, "s": s, "v": v, "shape": list(delta.shape)}


def _reconstruct(base: torch.Tensor, factor: dict, rank: int) -> torch.Tensor:
    if "full" in factor:
        return base.float() + factor["full"]
    k = min(rank, len(factor["s"]))
    delta = (factor["u"][:, :k] * factor["s"][:k]) @ factor["v"][:, :k].T
    return base.float() + delta


def _compressed_adapter(factors: dict, rank: int) -> dict:
    result = {}
    for head_name, head_factors in factors.items():
        result[head_name] = {}
        for key, factor in head_factors.items():
            if "full" in factor:
                result[head_name][key] = {"full": factor["full"].half()}
                continue
            k = min(rank, len(factor["s"]))
            # Store delta as B @ A.  Split singular values evenly for stable
            # inference and possible later fine-tuning.
            root = factor["s"][:k].sqrt()
            result[head_name][key] = {
                "b": (factor["u"][:, :k] * root).half(),
                "a": (root[:, None] * factor["v"][:, :k].T).half(),
            }
    return result


@torch.no_grad()
def _evaluate(examples, vectors, state_head, action_head, scale: float, batch: int):
    buckets = defaultdict(list)
    for example in examples:
        buckets[len(example.keys)].append(example)
    correct = total = 0
    per = defaultdict(lambda: [0, 0])
    for candidates_count, group in buckets.items():
        for start in range(0, len(group), batch):
            rows = group[start : start + batch]
            queries = torch.tensor(
                np.stack([vectors[_key(row.state_text)] for row in rows]), dtype=torch.float32
            )
            candidates = torch.tensor(
                np.stack(
                    [
                        [vectors[_key(text)] for text in row.candidates]
                        for row in rows
                    ]
                ),
                dtype=torch.float32,
            )
            zq = F.normalize(state_head(queries), dim=-1)
            zc = F.normalize(
                action_head(candidates.reshape(-1, candidates.shape[-1])), dim=-1
            ).view(len(rows), candidates_count, -1)
            predictions = (scale * torch.einsum("bd,bkd->bk", zq, zc)).argmax(-1).tolist()
            for row, prediction in zip(rows, predictions, strict=True):
                hit = int(prediction == row.label)
                correct += hit
                total += 1
                per[row.qid][0] += hit
                per[row.qid][1] += 1
    return {
        "accuracy": correct / max(1, total),
        "count": total,
        "per_question": {
            key: {"accuracy": hits / count, "count": count}
            for key, (hits, count) in sorted(per.items())
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clm-root", type=Path, required=True)
    parser.add_argument("--base-checkpoint", type=Path, required=True)
    parser.add_argument("--target-checkpoint", type=Path, required=True)
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--embedding-cache", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--workflow", default="all")
    parser.add_argument("--mode", default="calendar")
    parser.add_argument(
        "--question-id",
        action="append",
        help=(
            "Question ID routed through this mode. Repeat for multiple IDs. "
            "The calendar default remains calendar_stage + click_target."
        ),
    )
    parser.add_argument("--ranks", default="16,32,64,128,256,512")
    parser.add_argument("--max-rank", type=int, default=512)
    parser.add_argument("--batch", type=int, default=128)
    parser.add_argument("--seed", type=int, default=104)
    args = parser.parse_args()

    adapters, make_head = _load_clm(args.clm_root)
    base = torch.load(args.base_checkpoint, map_location="cpu", weights_only=False)
    target = torch.load(args.target_checkpoint, map_location="cpu", weights_only=False)
    for key in ("width", "depth", "projection_dim", "hidden_size"):
        if base["cfg"].get(key) != target["cfg"].get(key):
            raise ValueError(f"incompatible checkpoint field {key!r}")

    train_rows = _rows(args.data, "train", args.workflow)
    test_rows = _rows(args.data, "test", args.workflow)
    ids = sorted({row["id"] for row in train_rows})
    random.Random(args.seed).shuffle(ids)
    val_ids = set(ids[: max(1, round(0.1 * len(ids)))])
    splits = {
        "val": [row for row in train_rows if row["id"] in val_ids],
        "test": test_rows,
    }
    mode_questions = args.question_id or ["calendar_stage", "click_target"]
    examples = {
        split: [
            example
            for example in adapters.typed_decision_examples(rows)
            if example.qid in mode_questions
        ]
        for split, rows in splits.items()
    }
    vectors = _cache(args.embedding_cache)
    missing = {
        _key(text)
        for split in examples.values()
        for example in split
        for text in (example.state_text, *example.candidates)
        if _key(text) not in vectors
    }
    if missing:
        raise ValueError(f"embedding cache is missing {len(missing)} required texts")

    factors = {}
    for head_name in ("state_head", "action_head"):
        factors[head_name] = {
            key: _factor_delta(base[head_name][key], target[head_name][key], args.max_rank)
            for key in base[head_name]
        }

    ranks = sorted({int(value) for value in args.ranks.split(",")})
    results = []
    for rank in ranks:
        reconstructed = {}
        for head_name in ("state_head", "action_head"):
            state = {
                key: _reconstruct(base[head_name][key], factors[head_name][key], rank)
                for key in base[head_name]
            }
            head = _head(base, head_name, make_head)
            head.load_state_dict(state)
            reconstructed[head_name] = head
        scale = float(torch.as_tensor(target["logit_scale"]).float().exp().clamp(max=100.0))
        metrics = {
            split: _evaluate(
                rows,
                vectors,
                reconstructed["state_head"],
                reconstructed["action_head"],
                scale,
                args.batch,
            )
            for split, rows in examples.items()
        }
        adapter = _compressed_adapter(factors, rank)
        params = sum(
            value.numel()
            for head in adapter.values()
            for factor in head.values()
            for value in factor.values()
            if isinstance(value, torch.Tensor)
        )
        result = {"rank": rank, "adapter_parameters": params, **metrics}
        results.append(result)
        print(json.dumps(result), flush=True)

    # Select from validation only.  When validation ties, keep the smallest
    # adapter rather than using the held-out test set to choose a rank.
    best = max(
        results,
        key=lambda item: (item["val"]["accuracy"], -item["adapter_parameters"]),
    )
    rank = best["rank"]
    existing_modes = dict(base.get("mode_adapters", {}))
    existing_modes[args.mode] = _compressed_adapter(factors, rank)
    existing_scales = dict(base.get("mode_logit_scale", {}))
    existing_scales[args.mode] = target["logit_scale"]
    existing_questions = dict(base.get("cfg", {}).get("mode_questions", {}))
    existing_questions[args.mode] = mode_questions
    conditional_modes = list(dict.fromkeys([
        *base.get("cfg", {}).get("conditional_modes", []),
        args.mode,
    ]))
    output = {
        "state_head": base["state_head"],
        "action_head": base["action_head"],
        "logit_scale": base["logit_scale"],
        "cfg": {
            **base["cfg"],
            "conditional_modes": conditional_modes,
            "mode_questions": existing_questions,
            "conditional_adapter": "linear_lora",
            "conditional_rank": rank,
            "base_checkpoint": str(args.base_checkpoint),
            "target_checkpoint": str(args.target_checkpoint),
        },
        "mode_adapters": existing_modes,
        "mode_logit_scale": existing_scales,
        "metrics": base.get("metrics", {}),
        "mode_metrics": {
            **base.get("mode_metrics", {}),
            args.mode: best,
        },
    }
    args.out_dir.mkdir(parents=True, exist_ok=True)
    torch.save(output, args.out_dir / "best_head.pt")
    manifest = {
        "base_checkpoint": str(args.base_checkpoint),
        "target_checkpoint": str(args.target_checkpoint),
        "data": str(args.data),
        "embedding_cache": str(args.embedding_cache),
        "mode": args.mode,
        "question_ids": mode_questions,
        "best": best,
        "sweep": results,
    }
    (args.out_dir / "summary.json").write_text(json.dumps(manifest, indent=2))
    print(f"saved {args.out_dir / 'best_head.pt'}", flush=True)


if __name__ == "__main__":
    main()
