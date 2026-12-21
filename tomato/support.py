"""The model can select tools. It cannot provide an order ID, SQL, or answer text."""

import os

import httpx

from .core import HOSTED, db
from .tracking import classify, snapshot

TOOLS = {
    "get_order_status": "Where is my order? Return the current payment, restaurant and dispatch states.",
    "get_current_eta": "When will it arrive? Read the latest GPS estimate and its freshness.",
    "classify_delivery_delay": "Why is my delivery late? Inspect timeline and dispatch evidence.",
}


def route(question):
    try:
        key = os.getenv("AI_GATEWAY_API_KEY")
        if HOSTED and not key:
            from vercel.oidc import get_vercel_oidc_token_sync

            key = get_vercel_oidc_token_sync()
        model = os.getenv("AI_MODEL")
        if key and model:
            res = httpx.post(
                "https://ai-gateway.vercel.sh/v1/chat/completions",
                timeout=4,
                headers={"Authorization": "Bearer " + key},
                json={
                    "model": model,
                    "messages": [
                        {
                            "role": "system",
                            "content": "Select the best order tool. Use the delay tool for any delay, reason or lateness question.",
                        },
                        {"role": "user", "content": question},
                    ],
                    "tool_choice": "required",
                    "tools": [
                        {
                            "type": "function",
                            "function": {
                                "name": k,
                                "description": v,
                                "parameters": {
                                    "type": "object",
                                    "properties": {},
                                    "additionalProperties": False,
                                },
                            },
                        }
                        for k, v in TOOLS.items()
                    ],
                },
            )
            name = res.raise_for_status().json()["choices"][0]["message"]["tool_calls"][0]["function"][
                "name"
            ]
            if name in TOOLS:
                return name, "ai_gateway"
    except Exception:
        # Credentials, limits, invalid model output and timeouts cannot hide order data.
        pass
    q = question.casefold()
    if any(w in q for w in ("why", "delay", "late", "slow", "stuck", "long")):
        return "classify_delivery_delay", "rules"
    return (
        "get_current_eta" if any(w in q for w in ("eta", "when", "arrive")) else "get_order_status"
    ), "rules"


REASONS = {
    "PAYMENT_PENDING": "Payment hasn't been confirmed yet.",
    "RESTAURANT_DELAY": "Preparation has exceeded the restaurant's estimate.",
    "RIDER_OFFLINE": "The rider hasn't sent a location in the last minute.",
    "RIDER_SHORTAGE": "The last dispatch search found no eligible rider nearby.",
    "OFFER_TIMEOUT": "A rider offer timed out. Dispatch is searching again.",
    "PICKUP_DELAY": "Pickup is still unconfirmed more than ten minutes after assignment.",
    "DELIVERY_DELAY": "The trip is taking longer than the distance estimate. The cause is unknown.",
    "NONE": "This order is closed.",
    "UNKNOWN": "There is no confirmed reason for a delay yet.",
}


def answer(user, oid, question):
    selected, mode = route(question)
    with db() as c:
        s, o = snapshot(c, user, oid)
        # One authorized snapshot across every tool prevents contradictory statements mid-transition.
        handlers = {
            "get_order_status": lambda: s["status"],
            "get_current_eta": lambda: s["eta_seconds"],
            "classify_delivery_delay": lambda: classify(s, o),
        }
        calls = list(dict.fromkeys([selected, *handlers]))
        facts = {name: handlers[name]() for name in calls}
    status = facts["get_order_status"]
    reason = facts["classify_delivery_delay"]
    eta = facts["get_current_eta"]
    ready = {
        "SEARCHING": "We're looking for a rider.",
        "OFFERED": "A rider has an offer and hasn't confirmed yet.",
        "ASSIGNED": "Your rider is assigned. Pickup is pending.",
    }
    words = {
        "PLACED": "Your order is placed.",
        "ACCEPTED": "The restaurant accepted your order.",
        "READY": "Your food is ready. " + ready.get(s["dispatch_status"], ""),
        "PICKED_UP": "Your rider has picked up your food.",
        "DELIVERED": "Your order was delivered.",
        "CANCELLED": "Your order was cancelled.",
    }
    parts = [words[status]]
    if reason not in ("NONE", "UNKNOWN") or selected == "classify_delivery_delay":
        parts.append(REASONS[reason])
    if status not in ("DELIVERED", "CANCELLED"):
        parts.append(f"Estimated arrival in {(eta + 59) // 60} min." if eta else "No reliable ETA yet.")
    return dict(
        answer=" ".join(parts),
        status=status,
        eta_seconds=eta,
        delay_reason=reason,
        tools_used=calls,
        selected_tool=selected,
        router=mode,
        order_id=oid,
        rider_location=s["rider_location"],
    )
