"""Run once from BECode with DQCode on PYTHONPATH. Repeat via scheduler."""
from review_api.store import default_store
from review_api.outbox import dispatch
from message_broker.rabbitmq import build_rabbit_broker
from message_broker.project_contracts import configure_project_contracts

if __name__ == "__main__":
    broker = configure_project_contracts(build_rabbit_broker())
    try:
        broker.setup()
        channel = broker.connect("api_backend").channel()
        print("Published:", dispatch(default_store(), lambda event: channel.basic_publish("reviews.labeling", event)))
    finally:
        broker.shutdown()
