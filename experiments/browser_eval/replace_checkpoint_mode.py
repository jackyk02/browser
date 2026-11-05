#!/usr/bin/env python3
"""Replace one conditional CLM mode with an exact standalone checkpoint.

The output retains the base checkpoint and every unrelated conditional mode.
For the selected mode it stores the full learned projection delta between the
base policy and the standalone target.  This is lossless weight composition;
it does not introduce a rule-based action policy.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def replace_mode(
    base: dict,
    target: dict,
    *,
    mode: str,
    questions: list[str],
    base_name: str,
    target_name: str,
    torch,
) -> tuple[dict, dict]:
    for field in ("width", "depth", "projection_dim", "hidden_size"):
        if base["cfg"].get(field) != target["cfg"].get(field):
            raise ValueError(f"incompatible checkpoint field {field!r}")

    adapter = {}
    validation = {}
    for head_name in ("state_head", "action_head"):
        adapter[head_name] = {}
        validation[head_name] = {}
        for key, base_value in base[head_name].items():
            base_tensor = torch.as_tensor(base_value).float()
            target_tensor = torch.as_tensor(target[head_name][key]).float()
            delta = target_tensor - base_tensor
            adapter[head_name][key] = {"full": delta}
            validation[head_name][key] = float(
                (base_tensor + delta - target_tensor).abs().max()
            )

    modes = dict(base.get("mode_adapters", {}))
    modes[mode] = adapter
    scales = dict(base.get("mode_logit_scale", {}))
    scales[mode] = target["logit_scale"]
    mode_questions = dict(base.get("cfg", {}).get("mode_questions", {}))
    mode_questions[mode] = questions
    conditional_modes = list(
        dict.fromkeys([*base.get("cfg", {}).get("conditional_modes", []), mode])
    )

    output = {
        **base,
        "cfg": {
            **base["cfg"],
            "conditional_modes": conditional_modes,
            "mode_questions": mode_questions,
            "conditional_adapter": "linear_lora_or_full_delta",
            "mode_replacement": {
                "mode": mode,
                "base_checkpoint": base_name,
                "target_checkpoint": target_name,
            },
        },
        "mode_adapters": modes,
        "mode_logit_scale": scales,
        "mode_metrics": {
            **base.get("mode_metrics", {}),
            mode: target.get("metrics", {}),
        },
    }
    summary = {
        "mode": mode,
        "questions": questions,
        "base_checkpoint": base_name,
        "target_checkpoint": target_name,
        "max_effective_tensor_error": max(
            error for head in validation.values() for error in head.values()
        ),
    }
    return output, summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-checkpoint", type=Path, required=True)
    parser.add_argument("--target-checkpoint", type=Path, required=True)
    parser.add_argument("--mode", required=True)
    parser.add_argument("--question", action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    import torch

    base = torch.load(args.base_checkpoint, map_location="cpu", weights_only=False)
    target = torch.load(args.target_checkpoint, map_location="cpu", weights_only=False)
    output, summary = replace_mode(
        base,
        target,
        mode=args.mode,
        questions=args.question,
        base_name=str(args.base_checkpoint),
        target_name=str(args.target_checkpoint),
        torch=torch,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    torch.save(output, args.output)
    summary["output"] = str(args.output)
    summary["bytes"] = args.output.stat().st_size
    args.output.with_suffix(".json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
