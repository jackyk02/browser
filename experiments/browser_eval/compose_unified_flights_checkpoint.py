#!/usr/bin/env python3
"""Compose one Flights checkpoint without changing any learned policy.

The selected mixed-ticket checkpoint supplies the ordinary Flights base plus
its calendar/autocomplete modes.  A later constraint checkpoint supplies the
effective constraint modes.  Because conditional CLM modes are deltas relative
to their checkpoint's base projection, copying their factors directly onto a
different base would change their behavior.  This utility materializes each
source mode and stores its exact full delta relative to the selected base.

The result is one checkpoint and one served endpoint.  It is a composition of
already learned weights, not a rule-based router or a new fine-tuning run.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def _factor_delta(factor, torch):
    if factor is None:
        return None
    if "full" in factor:
        return torch.as_tensor(factor["full"]).float()
    return torch.as_tensor(factor["b"]).float() @ torch.as_tensor(
        factor["a"]
    ).float()


def _effective_state(checkpoint: dict, mode: str, head_name: str, torch) -> dict:
    adapter = checkpoint["mode_adapters"][mode][head_name]
    effective = {}
    for key, value in checkpoint[head_name].items():
        base = torch.as_tensor(value).float()
        delta = _factor_delta(adapter.get(key), torch)
        effective[key] = base if delta is None else base + delta
    return effective


def _full_rebased_adapter(base: dict, source: dict, mode: str, torch) -> dict:
    result = {}
    for head_name in ("state_head", "action_head"):
        effective = _effective_state(source, mode, head_name, torch)
        result[head_name] = {
            key: {
                "full": (
                    effective[key] - torch.as_tensor(base[head_name][key]).float()
                )
            }
            for key in base[head_name]
        }
    return result


def _materialized_from_composed(
    checkpoint: dict, mode: str, head_name: str, torch
) -> dict:
    return _effective_state(checkpoint, mode, head_name, torch)


def compose(
    base: dict,
    source: dict,
    *,
    retain_modes: list[str],
    source_modes: list[str],
    base_name: str,
    source_name: str,
    torch,
) -> tuple[dict, dict]:
    missing_base = [mode for mode in retain_modes if mode not in base.get("mode_adapters", {})]
    missing_source = [mode for mode in source_modes if mode not in source.get("mode_adapters", {})]
    if missing_base or missing_source:
        raise ValueError(
            f"missing modes: base={missing_base or 'none'}, source={missing_source or 'none'}"
        )

    adapters = {
        mode: base["mode_adapters"][mode]
        for mode in retain_modes
    }
    scales = {
        mode: base["mode_logit_scale"][mode]
        for mode in retain_modes
    }
    base_questions = base.get("cfg", {}).get("mode_questions", {})
    source_questions = source.get("cfg", {}).get("mode_questions", {})
    questions = {
        mode: list(base_questions[mode])
        for mode in retain_modes
    }

    for mode in source_modes:
        adapters[mode] = _full_rebased_adapter(base, source, mode, torch)
        scales[mode] = source["mode_logit_scale"][mode]
        questions[mode] = list(source_questions[mode])

    output = {
        "state_head": base["state_head"],
        "action_head": base["action_head"],
        "logit_scale": base["logit_scale"],
        "cfg": {
            **base["cfg"],
            "conditional_modes": [*retain_modes, *source_modes],
            "mode_questions": questions,
            "conditional_adapter": "linear_lora_or_full_delta",
            "base_checkpoint": base_name,
            "composed_source_checkpoint": source_name,
        },
        "mode_adapters": adapters,
        "mode_logit_scale": scales,
        "metrics": base.get("metrics", {}),
        "mode_metrics": {
            **{
                mode: base.get("mode_metrics", {}).get(mode, {})
                for mode in retain_modes
            },
            **{
                mode: source.get("mode_metrics", {}).get(mode, {})
                for mode in source_modes
            },
        },
    }

    validation = {}
    for mode in source_modes:
        validation[mode] = {}
        for head_name in ("state_head", "action_head"):
            expected = _effective_state(source, mode, head_name, torch)
            observed = _materialized_from_composed(output, mode, head_name, torch)
            validation[mode][head_name] = max(
                float((expected[key] - observed[key]).abs().max())
                for key in expected
            )
    return output, validation


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-checkpoint", type=Path, required=True)
    parser.add_argument("--source-checkpoint", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--retain-mode",
        action="append",
        default=[],
        help="Mode copied unchanged from the base checkpoint; repeat as needed",
    )
    parser.add_argument(
        "--source-mode",
        action="append",
        default=[],
        help="Source mode rebased exactly onto the selected base; repeat as needed",
    )
    args = parser.parse_args()

    import torch

    base = torch.load(args.base_checkpoint, map_location="cpu", weights_only=False)
    source = torch.load(args.source_checkpoint, map_location="cpu", weights_only=False)
    output, validation = compose(
        base,
        source,
        retain_modes=args.retain_mode,
        source_modes=args.source_mode,
        base_name=str(args.base_checkpoint),
        source_name=str(args.source_checkpoint),
        torch=torch,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    torch.save(output, args.output)
    summary = {
        "base_checkpoint": str(args.base_checkpoint),
        "source_checkpoint": str(args.source_checkpoint),
        "output": str(args.output),
        "retained_base_modes": args.retain_mode,
        "rebased_source_modes": args.source_mode,
        "max_effective_tensor_error": validation,
        "bytes": args.output.stat().st_size,
    }
    args.output.with_suffix(".json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
