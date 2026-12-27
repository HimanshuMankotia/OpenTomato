"""The model can select tools. It cannot provide an order ID, SQL, or answer text."""

import logging
import os
import re
import unicodedata
from collections import Counter
from math import log

import httpx

from .core import HOSTED, db
from .tracking import classify, snapshot

TOOLS = {
    "get_order_status": "Where is my order? Return the current payment, restaurant and dispatch states.",
    "get_current_eta": "When will it arrive? Read the latest GPS estimate and its freshness.",
    "classify_delivery_delay": "Why is my delivery late? Inspect timeline and dispatch evidence.",
    "get_rider_location": "Where is the rider or delivery partner? Get the last observed coordinates.",
    "get_order_timeline": "Show the history of changes and when an order reached a stage.",
}

# A small multinomial Naive Bayes intent model keeps selection available offline.
# The training texts contain no orders, delivery facts, coordinates, or replies.
EXAMPLES = {
    "get_order_status": "where is my order status food update track current stage has my food shipped where order payment accepted restaurant preparing",
    "get_rider_location": "where rider driver courier gps map position coordinates where is delivery partner show location near",
    "get_current_eta": "eta when will it arrive arrival estimated minutes how soon time remaining when expect reach doorstep",
    "classify_delivery_delay": "why late delay delayed why taking so long stuck slow held up behind schedule overdue not here yet what's wrong late reason order delayed order delay",
    "get_order_timeline": "history timeline show events changes list previous steps what happened when was accepted earlier progression",
}
COUNTS = {name: Counter(text.split()) for name, text in EXAMPLES.items()}
VOCAB = set().union(*COUNTS.values())


def local_intent(question):
    tokens = [
        t
        for t in re.findall(r"[a-z]+", question.casefold())
        if t in VOCAB and t not in {"my", "is", "it", "the"}
    ]

    def score(name):
        counts = COUNTS[name]
        return sum(log((counts[t] + 1) / (counts.total() + len(VOCAB))) for t in tokens)

    return max(COUNTS, key=score)


MULTILINGUAL = {
    "get_order_status": "status stage kitchen restaurant payment cooking ready progress paid accepted picked collected "
    "current update taken packed preparing confirmed "
    "haalaat abhi bana ban gaya hua taiyar mila accept rasoi khana order "
    "ऑर्डर स्थिति खाना बना तैयार भुगतान स्वीकार रसोई उठा मिला अभी",
    "get_rider_location": "where located locate nearby rider courier position map gps whereabouts driver "
    "distance far close coordinates cyclist "
    "rider driver partner banda bhaiya kahan kaha kidhar location paas dur door naksha"
    " राइडर सवार कूरियर कहाँ कहां किधर नज़दीक नक्शे नक्शा जगह लोकेशन पास दूर चालक",
    "get_current_eta": "arrival eta estimated time minutes arrive arrives soon reach expect until left remaining when will "
    "kab kitna kitni kitne waqt samay bacha lagega lagenge pahunchega aayega aega minute "
    "कब कितना कितनी कितने समय मिनट बजे आएगा पहुंचेगा पहुँचेगा लगेगा लगेगी बाकी पहुँचने",
    "classify_delivery_delay": "late delay delayed reason taking long behind wrong holding stuck overdue why "
    "keeping hold holdup slow "
    "kyun kyu kyon wajah deri der atka dikkat ruka late "
    "क्यों देर देरी रुका अटका वजह कारण दिक्कत विलंब इंतजार समस्या",
    "get_order_timeline": "timeline history events steps happened previous past changes change sequence earlier timestamps "
    "pehle history timeline updates kram pichle tha "
    "इतिहास पहले घटनाएं घटनाएँ क्रम चरण बदलाव पिछली था समयरेखा",
}


def _tokens(text):
    return re.findall(r"[a-z]+|[\u0900-\u0963]+", unicodedata.normalize("NFC", text).casefold())


_terms = {name: Counter(_tokens(phrase)) for name, phrase in MULTILINGUAL.items()}
_vocab = set().union(*_terms.values())
_delay = set(_tokens("why delay delayed late overdue kyu kyun kyon deri wajah क्यों वजह कारण देरी"))
_past = set(_tokens("did was were tha thi thein था थी थे"))
_history = set(_tokens("history timeline इतिहास समयरेखा"))


def multilingual_intent(question):
    tokens = _tokens(question)
    terms = set(tokens)
    # A bag of words misses tense and the difference between asking how
    # long something will take and asking why it is late. Resolve explicit
    # intent cues before scoring the remaining ambiguous requests.
    if terms & _delay:
        return "classify_delivery_delay"
    when = terms & {"when", "kab", "कब"}
    if terms & _past and (when or terms & {"time", "waqt", "samay", "समय", "बजे"}):
        return "get_order_timeline"
    # Hindi reduplication asks for a list of what happened.
    enumerate_events = terms & {"hua", "हुआ"} and any(
        a == b and a in {"kya", "क्या"} for a, b in zip(tokens, tokens[1:])
    )
    if terms & _history or enumerate_events:
        return "get_order_timeline"
    if when or (terms & {"kitni", "kitna", "कितनी", "कितना"} and terms & {"der", "देर"}):
        return "get_current_eta"
    words = [word for word in tokens if word in _vocab]
    # "My order" identifies the subject across all five intents. Let more
    # specific evidence take precedence over generic order tracking.
    generic = {"order", "खाना", "ऑर्डर", "khana"}
    where = {"where", "kahan", "kaha", "kidhar", "कहाँ", "कहां", "किधर"}
    if generic.intersection(words):
        # “कहाँ तक” asks how far someone has travelled.
        ignore = generic if terms & {"tak", "तक"} else generic | where
        words = [w for w in words if w not in ignore]
        if not words:
            return "get_order_status"

    def score(name):
        counts = _terms[name]
        denominator = counts.total() + len(_vocab)
        return sum(log((counts[word] + 1) / denominator) for word in words)

    if not words:
        return local_intent(question)
    return max(_terms, key=score)


def route(question):
    model = os.getenv("AI_MODEL", "local")
    if model == "local":
        return multilingual_intent(question), "local_model"
    try:
        key = os.getenv("AI_GATEWAY_API_KEY")
        if HOSTED and not key:
            from vercel.oidc import get_vercel_oidc_token_sync

            key = get_vercel_oidc_token_sync()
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
    except Exception as exc:
        # No user text or credentials in application logs.
        code = type(exc).__name__
        if isinstance(exc, httpx.HTTPStatusError):
            try:
                code = str(exc.response.json().get("error", {}).get("code", ""))[:60]
            except (ValueError, AttributeError):
                code = str(exc.response.status_code)
        logging.getLogger(__name__).warning("Gateway unavailable (%s), using local intent model", code)
    return multilingual_intent(question), "local_model"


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


class OrderTools:
    """Only an authorized order can become a tool context. No model-provided identifiers."""

    def __init__(self, c, user, oid):
        self.view, self.record = snapshot(c, user, oid)

    def get_order_status(self):
        return self.view["status"]

    def get_current_eta(self):
        return self.view["eta_seconds"]

    def get_rider_location(self):
        return self.view["rider_location"]

    def get_order_timeline(self):
        return self.view["timeline"]

    def classify_delivery_delay(self):
        return classify(self.view, self.record)


def answer(user, oid, question):
    selected, mode = route(question)
    with db() as c:
        context = OrderTools(c, user, oid)
        s = context.view
        # One authorized snapshot across every tool prevents contradictory statements mid-transition.
        handlers = {name: getattr(context, name) for name in TOOLS}
        plan = [
            selected,
            "get_order_status",
            "get_current_eta",
            "get_rider_location",
            "classify_delivery_delay",
        ]
        if selected == "classify_delivery_delay":
            plan.append("get_order_timeline")
        calls = list(dict.fromkeys(plan))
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
    loc = facts["get_rider_location"]
    if s["batch"] and s["stop_number"] == 2:
        parts.append("Your rider has one scheduled stop before yours.")
        extra = context.record["extra_seconds"]
        if extra is not None:
            parts.append(
                f"Your ETA includes about {(extra + 59) // 60} extra min for this route."
                if extra
                else "The current estimate includes no extra wait."
            )
    if selected == "get_rider_location":
        parts.append(
            f"Last rider fix at {loc['lat']:.5f}, {loc['lng']:.5f}."
            if loc
            else "There is no current rider fix."
        )
    if selected == "get_order_timeline":
        parts.append(
            "Recent events include "
            + ", ".join(e["event"].lower().replace("_", " ") for e in facts["get_order_timeline"][-4:])
            + "."
        )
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
        rider_location=loc,
    )
