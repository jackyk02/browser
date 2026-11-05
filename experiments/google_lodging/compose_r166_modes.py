"""Attach r166's fixed calendar/autocomplete adapters to a new base head."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import torch

MODE_CFG_KEYS = (
    "conditional_modes",
    "mode_questions",
    "conditional_adapter",
    "conditional_rank",
)


def compose(base_path: Path, r166_path: Path, output: Path) -> dict:
    base = torch.load(base_path, map_location="cpu", weights_only=False)
    r166 = torch.load(r166_path, map_location="cpu", weights_only=False)
    if not r166.get("mode_adapters"):
        raise ValueError("r166 checkpoint has no conditional mode adapters")
    cfg = dict(base["cfg"])
    cfg.update({key: r166["cfg"][key] for key in MODE_CFG_KEYS})
    cfg.update(
        {
            "base_checkpoint": str(base_path),
            "fixed_modes_checkpoint": str(r166_path),
            "mode_rebase_policy": "reuse_r166_low_rank_deltas_on_new_base",
        }
    )
    payload = {
        "state_head": base["state_head"],
        "action_head": base["action_head"],
        "logit_scale": base["logit_scale"],
        "cfg": cfg,
        "mode_adapters": r166["mode_adapters"],
        "mode_logit_scale": r166["mode_logit_scale"],
        "metrics": base.get("metrics", {}),
        "mode_metrics": r166.get("mode_metrics", {}),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    torch.save(payload, output)
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    summary = {
        "base_checkpoint": str(base_path),
        "fixed_modes_checkpoint": str(r166_path),
        "output": str(output),
        "sha256": digest,
        "conditional_modes": cfg["conditional_modes"],
        "mode_questions": cfg["mode_questions"],
    }
    output.with_name("compose_summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--r166", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(compose(args.base, args.r166, args.output), indent=2))


if __name__ == "__main__":
    main()
