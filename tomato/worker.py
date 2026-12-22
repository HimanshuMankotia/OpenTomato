from uuid import UUID

from vercel.queue.sync import subscribe

from .dispatch import TOPIC, process


@subscribe(topic=TOPIC, consumer_group="matching", retry_after=2, max_concurrency=10)
def match(payload: dict[str, str]) -> None:
    # Immediate repair signals and older messages have no deadline tag.
    process(UUID(payload["order_id"]), expected_due=payload.get("due"))
