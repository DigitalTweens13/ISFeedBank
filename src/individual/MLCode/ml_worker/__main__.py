import logging
import os

import httpx
from message_broker.project_contracts import configure_project_contracts
from message_broker.rabbitmq import build_rabbit_broker

from .consumer import consume
from .models import Models


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    logging.getLogger("pika").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    models = Models()
    broker = configure_project_contracts(build_rabbit_broker())
    base = os.environ.get("ISFEED_API", "http://127.0.0.1:8000/api/v1")
    try:
        broker.setup()
        with httpx.Client(base_url=base, timeout=15, trust_env=False) as client:
            consume(broker.connect("labeling_worker"), client, models)
    except KeyboardInterrupt:
        pass
    finally:
        broker.shutdown()


if __name__ == "__main__":
    main()
