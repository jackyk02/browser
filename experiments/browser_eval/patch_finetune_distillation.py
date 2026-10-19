"""Create a CLM trainer variant that preserves selected initial-head outputs."""

from __future__ import annotations

import argparse
from pathlib import Path


def patch_source(source: str) -> str:
    """Add choice-question distillation using exact official-source anchors."""
    setup_anchor = '''    params = list(sh.parameters()) + list(ah.parameters()) + [logit_scale]
'''
    setup_replacement = '''    preserve_questions = {
        item.strip() for item in args.preserve_questions.split(",") if item.strip()
    }
    if preserve_questions and args.loss != "softce":
        raise ValueError("--preserve-questions currently requires --loss softce")
    teacher_logits = []
    preserve_masks = []
    with torch.no_grad():
        for query, candidates, _, _, question_ids, _ in data["train"]:
            teacher_logits.append(logits(query, candidates).detach().cpu())
            preserve_masks.append(torch.tensor([
                question_id in preserve_questions for question_id in question_ids
            ]))

    params = list(sh.parameters()) + list(ah.parameters()) + [logit_scale]
'''
    train_anchor = '''            else:
                q, c, tgt, lab, _, _ = data["train"][bi]
                loss = loss_of(
                    logits(q[idx], c[idx]),
                    tgt[idx].to(device),
                    lab[idx].to(device),
                )
'''
    train_replacement = '''            else:
                q, c, tgt, lab, _, _ = data["train"][bi]
                current_logits = logits(q[idx], c[idx])
                loss = loss_of(
                    current_logits,
                    tgt[idx].to(device),
                    lab[idx].to(device),
                )
                preserve = preserve_masks[bi][idx].to(device)
                if preserve.any() and args.preserve_weight:
                    teacher = F.softmax(
                        teacher_logits[bi][idx].to(device)[preserve], dim=-1
                    )
                    distillation = -(
                        teacher * F.log_softmax(current_logits[preserve], dim=-1)
                    ).sum(-1).mean()
                    loss = loss + args.preserve_weight * distillation
'''
    cli_anchor = '''    ch.add_argument("--targets", choices=["soft", "hard"], default="soft",
'''
    cli_replacement = '''    ch.add_argument("--preserve-questions", default="",
                    help="choice: comma-separated question IDs whose initial outputs are anchors")
    ch.add_argument("--preserve-weight", type=float, default=0.0,
                    help="choice: cross-entropy weight for initial-output preservation")
''' + cli_anchor
    validation_anchor = '''    if args.epochs < 1 or args.patience < 1:
        ap.error("--epochs and --patience must be positive")
'''
    validation_replacement = validation_anchor + '''    if args.preserve_weight < 0:
        ap.error("--preserve-weight must be non-negative")
'''
    cfg_anchor = '''                        "init_ckpt": os.path.basename(args.init_ckpt) if args.init_ckpt else None},
'''
    cfg_replacement = '''                        "init_ckpt": os.path.basename(args.init_ckpt)
                        if args.init_ckpt else None,
                        "preserve_questions": sorted(preserve_questions),
                        "preserve_weight": args.preserve_weight},
'''

    patched = source
    for anchor, replacement in (
        (setup_anchor, setup_replacement),
        (train_anchor, train_replacement),
        (cli_anchor, cli_replacement),
        (validation_anchor, validation_replacement),
        (cfg_anchor, cfg_replacement),
    ):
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
