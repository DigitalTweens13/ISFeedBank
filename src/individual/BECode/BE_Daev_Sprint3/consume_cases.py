"""Run one local BG batch. Use the same ISFEED_DB as the API and dispatcher."""

import argparse
import logging
from time import monotonic

from app.workflow import monitor
from case_processing import InvalidEventError
from case_processing.memory import RecordingNotifyPort
from message_broker.core import MessageValidationError
from message_broker.project_contracts import SchemaValidation, configure_project_contracts
from message_broker.rabbitmq import build_rabbit_broker
from review_api.bg_adapter import (MissingRegistration, UnsupportedEvent, assignment_attempts,
                                   handle_registered)
from review_api.event_failures import audit, fingerprint, record_failure
from review_api.store import default_store

PRIMARY = "cases.events"
DLQ = PRIMARY + ".dlq"


def consume_one(channel, validation, store, notifications, *, queue=PRIMARY):
    delivery = channel.basic_get(queue)
    if delivery is None:
        return None
    started = monotonic()
    try:
        return process_delivery(delivery, channel, validation, store, notifications, queue, started)
    except (InvalidEventError, MessageValidationError):
        raise  # The primary queue was already rejected without requeue.
    except Exception as exc:
        # The channel owner closes it before trying again. An ACK failure is
        # ambiguous, so never retry the side effect in this callback.
        audit(queue, "unconfirmed", delivery.body.get("case_id"), reason=type(exc).__name__,
              error=True, elapsed_ms=(monotonic() - started) * 1000)
        raise


def process_delivery(delivery, channel, validation, store, notifications, queue, started):
    event = delivery.body
    cid = event.get("case_id")
    limit = assignment_attempts()
    result = None
    try:
        validation.validate(delivery.message)
        result = handle_registered(store, event, notifications, queue=queue)
    except (InvalidEventError, MessageValidationError) as exc:
        if isinstance(exc, MissingRegistration):
            reason, key = "missing", exc.key
        else:
            if isinstance(exc, MessageValidationError):
                reason = "invalid_json" if "_invalid_json" in event else "invalid_schema"
            elif isinstance(exc, UnsupportedEvent):
                reason = "unsupported"
            else:
                reason = "mismatch"
            key = fingerprint(event)
        failure = record_failure(store, key, cid, queue, reason, limit)
        audit(queue, failure["result"], cid, reason=reason, attempt=failure["attempts"], key=key,
              error=True, elapsed_ms=(monotonic() - started) * 1000)
        if queue == PRIMARY and reason != "missing":
            channel.basic_nack(delivery.delivery_tag, requeue=False)
            raise
    # The assignment, durable retry or terminal decision has committed. If the
    # channel dies now, the case and failure keys make redelivery idempotent.
    channel.basic_ack(delivery.delivery_tag)
    return delivery, result


def consume_batch(channel, validation, store, notifications, *, queue=PRIMARY, limit=100):
    for _ in range(limit):
        try:
            if consume_one(channel, validation, store, notifications, queue=queue) is None:
                break
        except (InvalidEventError, MessageValidationError):
            # Already quarantined and rejected without requeue.
            continue


def consume_dlq(channel, validation, store, notifications, *, limit=25):
    consume_batch(channel, validation, store, notifications, queue=DLQ, limit=limit)


def main():
    logging.basicConfig()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recover-only", action="store_true", help="Run one DB and SLA sweep without AMQP")
    args = parser.parse_args()
    store = default_store()
    notifications = RecordingNotifyPort()
    if args.recover_only:
        monitor(store, notifications)
        print("Local notification records:", len(notifications.sent))
        return
    broker = configure_project_contracts(build_rabbit_broker())
    validation = SchemaValidation("cases.events")
    try:
        broker.setup()
        channel = broker.connect("background_worker").channel()
        consume_batch(channel, validation, store, notifications)
        consume_dlq(channel, validation, store, notifications)
        monitor(store, notifications)
        print("Local notification records:", len(notifications.sent))
    finally:
        broker.shutdown()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        logging.error("BG batch failed (%s)", type(exc).__name__)
        raise SystemExit(1) from None
