import secrets

import pytest

from tomato import core, support


def test_jwt_and_payment_keys_must_be_separate(monkeypatch):
    key = secrets.token_urlsafe(36)
    monkeypatch.setenv("JWT_SECRET", key)
    monkeypatch.setenv("WEBHOOK_SECRET", key)
    with pytest.raises(RuntimeError, match="separate secrets"):
        core.secret()
    monkeypatch.setenv("JWT_SECRET", "short")
    with pytest.raises(RuntimeError, match="32 characters"):
        core.secret()


def test_gateway_timeout_falls_back_without_logging_query(monkeypatch, caplog):
    def timeout(*args, **kwargs):
        raise support.httpx.ReadTimeout("No response")

    monkeypatch.setenv("AI_GATEWAY_API_KEY", "unused")
    monkeypatch.setenv("AI_MODEL", "unused")
    monkeypatch.setattr(support.httpx, "post", timeout)
    question = "Where is my rider?"
    assert support.route(question) == ("get_rider_location", "local_model")
    assert question not in caplog.text


@pytest.mark.parametrize(
    "question,tool",
    [
        ("Where is my order?", "get_order_status"),
        ("Why is it late?", "classify_delivery_delay"),
        ("Is my order delayed?", "classify_delivery_delay"),
        ("Where is my rider?", "get_rider_location"),
        ("When will my order arrive?", "get_current_eta"),
        ("Show previous events", "get_order_timeline"),
    ],
)
def test_local_intent(question, tool):
    assert support.local_intent(question) == tool


def test_gateway_cannot_inject_facts_or_tools(monkeypatch):
    class Response:
        def raise_for_status(self):
            return self

        def json(self):
            return {
                "choices": [
                    {
                        "message": {
                            "content": "Order delivered",
                            "tool_calls": [{"function": {"name": "arbitrary_sql"}}],
                        }
                    }
                ]
            }

    monkeypatch.setenv("AI_GATEWAY_API_KEY", "unused")
    monkeypatch.setenv("AI_MODEL", "unused")
    monkeypatch.setattr(support.httpx, "post", lambda *args, **kwargs: Response())
    assert support.route("Why is it late?") == ("classify_delivery_delay", "local_model")
