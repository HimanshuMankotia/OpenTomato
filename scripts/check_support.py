"""Measure the local tool router over the authenticated support API."""

import argparse
import json
import math
import statistics
import time
from collections import Counter
from pathlib import Path
from uuid import uuid4

import httpx

BANK = Path(__file__).resolve().parents[1] / "tests/data/support_100.json"
HOLDOUT = BANK.with_name("support_holdout.json")


def cases_for(bank):
    cases = [
        (intent, language, question)
        for intent, languages in json.loads(bank.read_text(encoding="utf-8")).items()
        for language, questions in languages.items()
        for question in questions
    ]
    assert len(cases) == len({question.casefold() for _, _, question in cases})
    return cases


def check(client, near, bank=BANK):
    cases = cases_for(bank)
    assert len(cases) == (45 if bank == HOLDOUT else 100)
    correct = Counter()
    durations = []

    def post(path, body, headers=None):
        response = client.post(path, json=body, headers=headers)
        if not response.is_success:
            raise RuntimeError(f"{path} returned HTTP {response.status_code}")
        return response.json()

    fleet = post("/api/eval/actors", {"near": near, "customers": 10, "restaurants": 1, "riders": 0})
    for index, (intent, language, question) in enumerate(cases):
        if index % 10 == 0:
            auth = {"Authorization": "Bearer " + fleet["customers"][index // 10]["token"]}
            order = post(
                "/api/orders",
                {"restaurant_id": fleet["restaurants"][0]["id"], "total": 100, "delivery": near},
                auth | {"Idempotency-Key": str(uuid4())},
            )
        start = time.perf_counter()
        reply = post("/api/support/ask", {"order_id": order["id"], "question": question}, auth)
        durations.append((time.perf_counter() - start) * 1000)
        assert reply["router"] == "local_model" and reply["order_id"] == order["id"]
        assert reply["status"] == "PLACED" and reply["delay_reason"] == "PAYMENT_PENDING"
        assert reply["rider_location"] is None and reply["eta_seconds"] is None
        assert reply["selected_tool"] in reply["tools_used"]
        selected = reply["selected_tool"] == intent
        correct[language] += selected
        if question in {"Where is my order?", "Why is it late?"}:
            assert selected
    return {
        "questions": len(cases),
        "correct": dict(correct),
        "total_correct": sum(correct.values()),
        "p50_ms": round(statistics.median(durations), 3),
        "p95_ms": round(sorted(durations)[math.ceil(0.95 * len(durations)) - 1], 3),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True)
    parser.add_argument("--lat", type=float, required=True)
    parser.add_argument("--lng", type=float, required=True)
    parser.add_argument("--holdout", action="store_true", help="Use the separate 45-question set")
    args = parser.parse_args()
    with httpx.Client(
        base_url=args.url, timeout=10, limits=httpx.Limits(max_keepalive_connections=0)
    ) as client:
        result = check(client, {"lat": args.lat, "lng": args.lng}, HOLDOUT if args.holdout else BANK)
    print(json.dumps(result, indent=2))
    verify_scores(result)


def verify_scores(result):
    if result["questions"] == 100:
        assert result["correct"] == {"en": 40, "hi": 30, "hinglish": 30}
    else:
        assert result["questions"] == 45
        assert all(result["correct"][lang] >= 14 for lang in ("en", "hi", "hinglish"))


if __name__ == "__main__":
    main()
