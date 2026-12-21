from uuid import UUID

from vercel.queue.sync import subscribe

from .dispatch import TOPIC, process


@subscribe(topic=TOPIC, consumer_group="matching", retry_after=2, max_concurrency=10)
def match(payload: dict[str, str]) -> None:
    # Messages enqueued before the deadline tag was added are still valid.
    process(UUID(payload["order_id"]), expected_due=payload.get("due"))
