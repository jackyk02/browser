"""Evaluate linear blends of two CLM choice checkpoints without retraining.

This mirrors the official choice evaluator in ``CLM/train/finetune.py``.  It is
an experiment utility: it does not modify either checkpoint or the CLM source.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path


def parse_alphas(value: str) -> list[float]:
    """Parse a comma-separated interpolation grid in the closed unit interval."""
    result = [float(item.strip()) for item in value.split(",") if item.strip()]
    if not result or any(alpha < 0 or alpha > 1 for alpha in result):
        raise argparse.ArgumentTypeError("alphas must be comma-separated values from 0 to 1")
    return result


def _interpolate_state_dict(initial: dict, trained: dict, alpha: float) -> dict:
    if initial.keys() != trained.keys():
        raise ValueError("checkpoint state dictionaries have different keys")
    blended = {}
    for key in initial:
        left, right = initial[key], trained[key]
        if left.shape != right.shape:
            raise ValueError(f"checkpoint tensor shape differs for {key}")
        blended[key] = left + alpha * (right - left)
    return blended


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--clm-root",
        type=Path,
        default=Path("CLM"),
        help="Path to an external CLM checkout (default: ./CLM)",
    )
    parser.add_argument("--data", type=Path, required=True)
    parser.add_argument("--workflow", default="all")
    parser.add_argument("--initial", type=Path, required=True)
    parser.add_argument("--trained", type=Path, required=True)
    parser.add_argument("--alphas", type=parse_alphas, default=parse_alphas("0,0.1,0.25,0.5,0.75,1"))
    parser.add_argument("--embed-cache", type=Path, required=True)
    parser.add_argument("--embed-model", default="Qwen/Qwen3-8B")
    parser.add_argument("--max-len", type=int, default=8192)
    parser.add_argument("--batch", type=int, default=64)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--save-alpha", type=float)
    parser.add_argument("--save-checkpoint", type=Path)
    args = parser.parse_args()
    if (args.save_alpha is None) != (args.save_checkpoint is None):
        parser.error("--save-alpha and --save-checkpoint must be provided together")
    if args.save_alpha is not None and not 0 <= args.save_alpha <= 1:
        parser.error("--save-alpha must be between 0 and 1")

    import numpy as np
    import pyarrow.parquet as pq
    import torch
    import torch.nn.functional as F

    sys.path.insert(0, str(args.clm_root / "src"))
    sys.path.insert(0, str(args.clm_root / "preprocessing"))
    sys.path.insert(0, str(args.clm_root / "train"))
    import adapters  # noqa: PLC0415
    from clm.heads import make_head  # noqa: PLC0415

    files = sorted((args.data / args.workflow).glob("test*.parquet"))
    if not files:
        raise SystemExit(f"no test parquet in {args.data / args.workflow}")
    rows = [row for path in files for row in pq.read_table(path).to_pylist()]
    examples = list(adapters.typed_decision_examples(rows))
    task_for_group = {str(row["id"]): str(row.get("task_id") or row["id"]) for row in rows}

    cache_path = args.embed_cache / f"choice_{args.embed_model.replace('/', '_')}_{args.max_len}.npz"
    archive = np.load(cache_path)
    cache = dict(zip(archive["keys"].tolist(), archive["vecs"]))

    import hashlib  # noqa: PLC0415

    def embedding(text: str):
        key = hashlib.sha1(text.encode()).hexdigest()
        if key not in cache:
            raise KeyError(f"embedding cache is missing {key} for {text[:80]!r}")
        return cache[key]

    buckets = defaultdict(list)
    for example in examples:
        buckets[len(example.keys)].append(example)
    packed = []
    for bucket in buckets.values():
        q = torch.tensor(np.stack([embedding(e.state_text) for e in bucket]), dtype=torch.float32)
        c = torch.tensor(
            np.stack([[embedding(text) for text in e.candidates] for e in bucket]),
            dtype=torch.float32,
        )
        packed.append((
            q,
            c,
            torch.tensor([e.target for e in bucket]),
            torch.tensor([e.label for e in bucket]),
            [e.qid for e in bucket],
            [e.group for e in bucket],
        ))

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    initial = torch.load(args.initial, map_location="cpu", weights_only=False)
    trained = torch.load(args.trained, map_location="cpu", weights_only=False)
    cfg = dict(initial["cfg"])
    for key in ("width", "depth"):
        if cfg.get(key) != trained["cfg"].get(key):
            raise ValueError(f"checkpoint configuration differs for {key}")
    head_args = {
        "width": cfg["width"],
        "depth": cfg["depth"],
        "proj": cfg.get("projection_dim", 512),
        "activation": cfg.get("activation", "gelu"),
        "layernorm": cfg.get("layernorm", False),
        "residual": cfg.get("residual", False),
        "hidden": cfg.get("hidden_size", 4096),
    }

    def evaluate(alpha: float) -> dict:
        state_head = make_head(**head_args).to(device)
        action_head = make_head(**head_args).to(device)
        state_head.load_state_dict(_interpolate_state_dict(
            initial["state_head"], trained["state_head"], alpha,
        ))
        action_head.load_state_dict(_interpolate_state_dict(
            initial["action_head"], trained["action_head"], alpha,
        ))
        state_head.eval()
        action_head.eval()
        scale = torch.as_tensor(initial["logit_scale"]).float()
        scale += alpha * (torch.as_tensor(trained["logit_scale"]).float() - scale)
        scale = scale.exp().clamp(max=100).to(device)

        hits = count = 0
        cross_entropy = 0.0
        per_question = defaultdict(lambda: [0, 0])
        group_ok = defaultdict(lambda: True)
        with torch.no_grad():
            for query, candidates, target, label, question_ids, groups in packed:
                for start in range(0, len(query), args.batch):
                    stop = start + args.batch
                    q = query[start:stop].to(device)
                    c = candidates[start:stop].to(device)
                    zq = F.normalize(state_head(q), dim=-1)
                    zc = F.normalize(
                        action_head(c.reshape(-1, c.shape[-1])), dim=-1,
                    ).view(c.shape[0], c.shape[1], -1)
                    logits = scale * torch.einsum("bh,bkh->bk", zq, zc)
                    labels = label[start:stop].to(device)
                    targets = target[start:stop].to(device)
                    predictions = logits.argmax(-1)
                    correct = (predictions == labels).tolist()
                    cross_entropy += -(
                        targets * F.log_softmax(logits, -1)
                    ).sum(-1).sum().item()
                    hits += sum(correct)
                    count += len(correct)
                    for question_id, group, ok in zip(
                        question_ids[start:stop], groups[start:stop], correct,
                    ):
                        per_question[question_id][0] += ok
                        per_question[question_id][1] += 1
                        group_ok[group] = group_ok[group] and ok
        task_ok = defaultdict(lambda: True)
        for group, ok in group_ok.items():
            task = task_for_group[group]
            task_ok[task] = task_ok[task] and ok
        return {
            "alpha": alpha,
            "accuracy": hits / max(1, count),
            "soft_ce": cross_entropy / max(1, count),
            "questions": count,
            "row_exact": sum(group_ok.values()) / max(1, len(group_ok)),
            "task_exact": sum(task_ok.values()) / max(1, len(task_ok)),
            "per_question": {
                key: hits / total
                for key, (hits, total) in sorted(per_question.items())
            },
            "question_counts": {
                key: total for key, (_, total) in sorted(per_question.items())
            },
        }

    output = {
        "initial": str(args.initial),
        "trained": str(args.trained),
        "data": str(args.data),
        "results": [evaluate(alpha) for alpha in args.alphas],
    }
    if args.save_checkpoint is not None:
        alpha = args.save_alpha
        checkpoint = dict(initial)
        checkpoint["state_head"] = _interpolate_state_dict(
            initial["state_head"], trained["state_head"], alpha,
        )
        checkpoint["action_head"] = _interpolate_state_dict(
            initial["action_head"], trained["action_head"], alpha,
        )
        initial_scale = torch.as_tensor(initial["logit_scale"]).float()
        trained_scale = torch.as_tensor(trained["logit_scale"]).float()
        checkpoint["logit_scale"] = initial_scale + alpha * (trained_scale - initial_scale)
        checkpoint["blend"] = {
            "initial": str(args.initial),
            "trained": str(args.trained),
            "alpha": alpha,
        }
        args.save_checkpoint.parent.mkdir(parents=True, exist_ok=True)
        torch.save(checkpoint, args.save_checkpoint)
        output["saved_checkpoint"] = str(args.save_checkpoint)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, indent=2) + "\n")
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
