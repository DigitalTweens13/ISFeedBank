"""One local BG batch. Use the same ISFEED_DB as the API and dispatcher."""

from case_processing import InvalidEventError
from case_processing.memory import RecordingNotifyPort
from message_broker.core import MessageValidationError
from message_broker.project_contracts import SchemaValidation, configure_project_contracts
from message_broker.rabbitmq import build_rabbit_broker
from review_api.bg_adapter import handle_registered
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
    # If SQLite fails, close without ACK so RabbitMQ can redeliver the event.
    channel.basic_ack(delivery.delivery_tag)
    return delivery, result


def main():
    store = default_store()
    broker = configure_project_contracts(build_rabbit_broker())
    notifications = RecordingNotifyPort()
    validation = SchemaValidation("cases.events")
    try:
        broker.setup()
        channel = broker.connect("background_worker").channel()
        for _ in range(100):
            if consume_one(channel, validation, store, notifications) is None:
                break
        print("Assigned:", len(notifications.sent), "(local notifications only)")
    finally:
        broker.shutdown()


if __name__ == "__main__":
    main()
