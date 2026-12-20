"""One local BG batch. Use the same ISFEED_DB as the API and dispatcher."""

import argparse
import logging

from app.workflow import monitor
from case_processing import InvalidEventError
from case_processing.memory import RecordingNotifyPort
from message_broker.connection_handler import AckAfterProcessing
from message_broker.core import MessageValidationError
from message_broker.project_contracts import SchemaValidation, configure_project_contracts
from message_broker.rabbitmq import build_rabbit_broker
from review_api.bg_adapter import assignment_attempts, handle_registered
from review_api.store import default_store


def consume_one(channel, validation, store, notifications):
    delivery = channel.basic_get("cases.events")
    if delivery is None:
        return None
    try:
        validation.validate(delivery.message)
        result = handle_registered(store, delivery.body, notifications)
    except (InvalidEventError, MessageValidationError):
        channel.basic_nack(delivery.delivery_tag, requeue=False)
        raise
    except Exception as exc:
        # basic_get has no callback retry wrapper. Use DQ's bounded policy here
        # too, without logging a review, a SQL exception or a delivery payload.
        AckAfterProcessing(assignment_attempts()).on_failed(channel, delivery, RuntimeError(type(exc).__name__))
        raise
    # ACK failures after commit are safe: only the winning transaction notifies.
    channel.basic_ack(delivery.delivery_tag)
    return delivery, result


def consume_batch(channel, validation, store, notifications):
    for _ in range(100):
        try:
            if consume_one(channel, validation, store, notifications) is None:
                break
        except (InvalidEventError, MessageValidationError) as exc:
            # Already rejected without requeue. Validation errors may contain the payload.
            logging.warning("Rejected cases.events delivery (%s)", type(exc).__name__)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recover-only", action="store_true", help="Run one DB and SLA sweep without AMQP")
    args = parser.parse_args()
    store = default_store()
    notifications = RecordingNotifyPort()
    if args.recover_only:
        monitor(store, notifications)
        print("Recovered:", len(notifications.sent))
        return
    broker = configure_project_contracts(build_rabbit_broker())
    validation = SchemaValidation("cases.events")
    try:
        broker.setup()
        channel = broker.connect("background_worker").channel()
        consume_batch(channel, validation, store, notifications)
        monitor(store, notifications)
        print("Assigned:", len(notifications.sent), "(local notifications only)")
    finally:
        broker.shutdown()


if __name__ == "__main__":
    main()
