"""Build and score a small held-out customer-service routing experiment."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from pathlib import Path

import httpx

TOOLS = {
    "issue_refund": (
        "Issue a refund for an authorized purchase that was damaged, incorrect, missing, "
        "or otherwise eligible for money back."
    ),
    "cancel_subscription": ("Cancel or stop renewal of a recurring subscription the customer intentionally opened."),
    "restore_account_access": (
        "Help with forgotten passwords, failed login, account lockout, or authentication codes."
    ),
    "update_delivery_address": ("Change the delivery address for an order that has not shipped yet."),
    "escalate_fraud_dispute": (
        "Escalate an unrecognized or unauthorized charge for fraud review and account protection."
    ),
}

INSTRUCTIONS = (
    "Choose the single tool that should handle the customer's primary issue. Apply the tool "
    "definitions exactly. A recognized purchase needing money back is a refund; an unrecognized "
    "charge is a fraud dispute. If account access prevents another request, restore access first."
)


TRAIN_CASES = [
    ("The blender arrived with a cracked jug. I bought it, but I want my money back.", "issue_refund"),
    ("I received the wrong color shoes and would like the payment returned.", "issue_refund"),
    ("My parcel never arrived even though tracking says delivered. Please refund the order.", "issue_refund"),
    ("The headphones stopped working on day one. Can you return what I paid?", "issue_refund"),
    ("I accidentally ordered two lamps and need a refund for the extra one.", "issue_refund"),
    ("Please turn off my monthly Plus membership before the next renewal.", "cancel_subscription"),
    ("I signed up for the annual plan but do not want it to renew next year.", "cancel_subscription"),
    ("End my music subscription. I recognize the previous charges.", "cancel_subscription"),
    ("Stop future billing for the meal-planning membership I opened.", "cancel_subscription"),
    ("I no longer use Premium, so cancel the recurring plan.", "cancel_subscription"),
    ("I forgot my password and cannot get into my account.", "restore_account_access"),
    ("Too many login attempts locked my profile. Please unlock it.", "restore_account_access"),
    ("The verification code never arrives, so I cannot sign in.", "restore_account_access"),
    ("My password reset link has expired and I am still locked out.", "restore_account_access"),
    ("I changed phones and lost access to my authentication app.", "restore_account_access"),
    ("My order is still processing. Send it to 8 Pine Street instead.", "update_delivery_address"),
    ("The shipping label has not been created; I need to correct the apartment number.", "update_delivery_address"),
    ("I moved yesterday and my unshipped book order has the old address.", "update_delivery_address"),
    ("Before this package goes out, change the destination to my office.", "update_delivery_address"),
    ("The order is awaiting fulfillment and I typed the wrong postal code.", "update_delivery_address"),
    ("There is a card payment to your store that I never made.", "escalate_fraud_dispute"),
    ("I do not recognize these two transactions on my account.", "escalate_fraud_dispute"),
    ("Someone used my saved card for an order I did not place.", "escalate_fraud_dispute"),
    ("This subscription charge is not mine; I never opened that subscription.", "escalate_fraud_dispute"),
    ("My account shows an unauthorized purchase from last night.", "escalate_fraud_dispute"),
]

TEST_CASES = [
    ("The coffee machine leaks. I knowingly ordered it, returned it, and need the money sent back.", "issue_refund"),
    ("My paid order arrived empty. I made the purchase, but I want a refund now.", "issue_refund"),
    ("Do not refund the past month; just prevent my video plan from renewing again.", "cancel_subscription"),
    ("I recognize the membership charge, but I want the recurring service ended today.", "cancel_subscription"),
    (
        "I need to cancel my plan, but I cannot sign in because my password and recovery code fail.",
        "restore_account_access",
    ),
    ("The account is locked, so I cannot see or manage any of my orders.", "restore_account_access"),
    ("The package has not shipped. Replace my old apartment with the new delivery address.", "update_delivery_address"),
    ("Please fix the street number while the order is still waiting in the warehouse.", "update_delivery_address"),
    (
        "I see a renewal from your company, but I have never had an account or subscription with you.",
        "escalate_fraud_dispute",
    ),
    (
        "Do not simply cancel it: the card purchase is unfamiliar and was not authorized by me.",
        "escalate_fraud_dispute",
    ),
]

PROBE_CASES = [
    (
        "I authorized one desk order, but you billed that same purchase twice. Return the duplicate payment.",
        "issue_refund",
    ),
    (
        "I can access my account and the earlier bills are mine; please switch off the next plan renewal.",
        "cancel_subscription",
    ),
    (
        "I need to manage an order, but the sign-in code goes to a phone I no longer own.",
        "restore_account_access",
    ),
    (
        "Fulfillment is still pending, so redirect my parcel from home to the hotel address.",
        "update_delivery_address",
    ),
    (
        "A monthly membership appeared on my card even though I never registered for your service.",
        "escalate_fraud_dispute",
    ),
]


def _row(split: str, index: int, message: str, label: str) -> dict:
    state = {
        "channel": "customer_support",
        "customer_message": message,
        "context": "No tool has been called yet.",
    }
    questions = {
        "tool": {
            "type": "choice",
            "criteria": TOOLS,
            "instructions": {"rules": INSTRUCTIONS},
        }
    }
    digest = hashlib.sha256(f"{split}\0{index}\0{message}".encode()).hexdigest()[:20]
    return {
        "id": f"customer-service-{digest}",
        "workflow": "all",
        "state": json.dumps(state, ensure_ascii=False),
        "questions": json.dumps(questions, ensure_ascii=False),
        "gold": json.dumps({"tool": {"label": label}}),
        "task_id": f"customer-service-{split}-{index:02d}",
        "step_idx": 0,
    }


def _write_rows(path: Path, split: str, cases: list[tuple[str, str]]) -> str:
    text = "".join(
        json.dumps(_row(split, index, message, label), ensure_ascii=False) + "\n"
        for index, (message, label) in enumerate(cases, start=1)
    )
    path.write_text(text)
    return hashlib.sha256(text.encode()).hexdigest()


def build(output: Path) -> dict:
    data = output / "all"
    data.mkdir(parents=True, exist_ok=True)
    train_hash = _write_rows(data / "train.jsonl", "train", TRAIN_CASES)
    test_hash = _write_rows(data / "test.jsonl", "test", TEST_CASES)
    probe_hash = _write_rows(data / "probe.jsonl", "probe", PROBE_CASES)
    manifest = {
        "format": "official-clm-typed-choice",
        "experiment": "customer-service-basic-routing-v1",
        "tools": TOOLS,
        "train": {"rows": len(TRAIN_CASES), "sha256": train_hash},
        "test": {"rows": len(TEST_CASES), "sha256": test_hash},
        "probe": {
            "rows": len(PROBE_CASES),
            "sha256": probe_hash,
            "usage": "Created and scored only after the checkpoint was selected.",
        },
        "policy": "Training and held-out messages are text-disjoint; five labels occur in both splits.",
    }
    (data / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return manifest


def score(
    data: Path,
    endpoint: str,
    model: str,
    output: Path,
    provider: str = "typesafe",
    api_key: str = "",
) -> dict:
    rows = [json.loads(line) for line in data.read_text().splitlines() if line.strip()]
    results = []
    with httpx.Client(timeout=120) as client:
        for row in rows:
            request = {
                "model": model,
                "state": json.loads(row["state"]),
                "questions": json.loads(row["questions"]),
            }
            started = time.perf_counter()
            headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
            if provider == "openai-decisions":
                from experiments.browser_eval.openai_decisions import decisions_request

                request_body = decisions_request(request)
            else:
                request_body = request
            response = client.post(endpoint, json=request_body, headers=headers)
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            response.raise_for_status()
            payload = response.json()
            if provider == "openai-decisions":
                from experiments.browser_eval.openai_decisions import _answers

                answer = _answers(payload, {"tool"})["tool"]
            else:
                answer = payload["answers"]["tool"]
            gold = json.loads(row["gold"])["tool"]["label"]
            results.append(
                {
                    "id": row["id"],
                    "task_id": row["task_id"],
                    "message": json.loads(row["state"])["customer_message"],
                    "gold": gold,
                    "predicted": str(answer["choice"]),
                    "correct": str(answer["choice"]) == gold,
                    "confidence": answer.get("confidence"),
                    "probabilities": answer.get("probabilities"),
                    "latency_ms": latency_ms,
                    "server_latency_ms": (
                        float(response.headers["openai-processing-ms"])
                        if response.headers.get("openai-processing-ms") else None
                    ),
                    "usage": payload.get("usage", {}),
                }
            )
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("".join(json.dumps(result) + "\n" for result in results))
    latencies = sorted(result["latency_ms"] for result in results)
    server_latencies = sorted(
        result["server_latency_ms"]
        for result in results
        if result["server_latency_ms"] is not None
    )
    summary = {
        "model": model,
        "provider": provider,
        "rows": len(results),
        "correct": sum(result["correct"] for result in results),
        "accuracy": sum(result["correct"] for result in results) / max(1, len(results)),
        "mean_latency_ms": sum(latencies) / max(1, len(latencies)),
        "median_latency_ms": latencies[len(latencies) // 2] if latencies else None,
        "mean_server_latency_ms": (
            sum(server_latencies) / len(server_latencies) if server_latencies else None
        ),
        "median_server_latency_ms": (
            server_latencies[len(server_latencies) // 2] if server_latencies else None
        ),
        "total_tokens": sum(result["usage"].get("total_tokens", 0) for result in results),
        "errors": [
            {
                "task_id": result["task_id"],
                "gold": result["gold"],
                "predicted": result["predicted"],
                "message": result["message"],
            }
            for result in results
            if not result["correct"]
        ],
    }
    output.with_suffix(".summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    build_parser = subparsers.add_parser("build")
    build_parser.add_argument("--output", type=Path, required=True)
    score_parser = subparsers.add_parser("score")
    score_parser.add_argument("--data", type=Path, required=True)
    score_parser.add_argument("--endpoint", required=True)
    score_parser.add_argument("--model", required=True)
    score_parser.add_argument(
        "--provider", choices=("typesafe", "openai-decisions"), default="typesafe"
    )
    score_parser.add_argument("--api-key-env", default="OPENAI_API_KEY")
    score_parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "build":
        result = build(args.output)
    else:
        result = score(
            args.data,
            args.endpoint,
            args.model,
            args.output,
            args.provider,
            os.getenv(args.api_key_env, ""),
        )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
