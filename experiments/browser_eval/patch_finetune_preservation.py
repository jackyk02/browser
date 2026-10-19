"""Create an auditable head-freezing variant of the official CLM trainer."""

from __future__ import annotations

import argparse
from pathlib import Path


def patch_source(source: str) -> str:
    """Add a choice-only ``--train-heads`` option using exact source anchors."""
    load_anchor = '''    if ck:
        sh.load_state_dict(ck["state_head"]); ah.load_state_dict(ck["action_head"])
        with torch.no_grad():
            logit_scale.copy_(torch.as_tensor(ck["logit_scale"]).float().to(device))
        print(f"[choice] warm start {args.init_ckpt} {cfg}", flush=True)
'''
    load_replacement = load_anchor + '''
    if args.train_heads == "state":
        for parameter in ah.parameters():
            parameter.requires_grad_(False)
        logit_scale.requires_grad_(False)
    elif args.train_heads == "action":
        for parameter in sh.parameters():
            parameter.requires_grad_(False)
        logit_scale.requires_grad_(False)
'''
    params_anchor = '''    params = list(sh.parameters()) + list(ah.parameters()) + [logit_scale]
'''
    params_replacement = '''    params = [
        parameter
        for parameter in (*sh.parameters(), *ah.parameters(), logit_scale)
        if parameter.requires_grad
    ]
'''
    cli_anchor = '''    ch.add_argument("--targets", choices=["soft", "hard"], default="soft",
'''
    cli_replacement = '''    ch.add_argument("--train-heads", choices=["both", "state", "action"], default="both",
                    help="choice: optimize both projection heads, or freeze one side")
''' + cli_anchor
    cfg_anchor = '''                        "init_ckpt": os.path.basename(args.init_ckpt) if args.init_ckpt else None},
'''
    cfg_replacement = '''                        "init_ckpt": os.path.basename(args.init_ckpt)
                        if args.init_ckpt else None,
                        "train_heads": args.train_heads},
'''

    replacements = (
        (load_anchor, load_replacement),
        (params_anchor, params_replacement),
        (cli_anchor, cli_replacement),
        (cfg_anchor, cfg_replacement),
    )
    patched = source
    for anchor, replacement in replacements:
        if patched.count(anchor) != 1:
            raise ValueError(f"Expected exactly one official trainer anchor, found {patched.count(anchor)}")
        patched = patched.replace(anchor, replacement)
    return patched


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(patch_source(args.source.read_text()))
    print(args.output)


if __name__ == "__main__":
    main()
