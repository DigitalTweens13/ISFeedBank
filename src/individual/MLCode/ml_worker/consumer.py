"""Resume from durable API state. Pika operations stay on the connection thread."""

import logging
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import datetime

from message_broker.core import MessageValidationError
from message_broker.project_contracts import SchemaValidation

logger = logging.getLogger(__name__)


class InvalidTask(Exception):
    """Retrying the same message will not fix this input."""


def request(client, method, path, **kwargs):
    response = client.request(method, path, **kwargs)
    response.raise_for_status()
    return response.json()


def analyze(client, models, task):
    job_id = task["review_id"]
    path = f"jobs/{job_id}"
    job = request(client, "GET", path)
    review = request(client, "GET", path + "/review")
    if (review["review_id"] != job_id or review["text"] != task["text"]
            or review["rating"] != task["rating"]
            or datetime.fromisoformat(review["published_at"]) != datetime.fromisoformat(task["published_at"])):
        raise InvalidTask("Stored review differs from the event")
    assignments = None
    if job["status"] == "queued":
        fragments, assignments = models.predict(review)
        job = request(client, "PUT", path + "/fragments", json=fragments)
    if job["status"] == "awaiting_topics":
        if assignments is None:
            fragments = request(client, "GET", path + "/fragments")
            assignments = models.resume(review, fragments)
        job = request(client, "PUT", path + "/assignments", json=assignments)
    if job["status"] != "completed":
        raise InvalidTask("Job cannot be processed")
    return request(client, "GET", path + "/case-events")


def handle(channel, delivery, *, validation, analyze_task, client):
    try:
        validation.validate(delivery.message)
        task = delivery.body
        logger.info("message_id=%s review_id=%s redelivered=%s",
                    delivery.message.message_id, task["review_id"], delivery.redelivered)
        events = analyze_task(task)
    except (MessageValidationError, InvalidTask) as exc:
        # The schema validator's message may include the review text.
        logger.warning("Rejected message_id=%s reason=%s",
                       delivery.message.message_id, type(exc).__name__)
        channel.basic_nack(delivery.delivery_tag, requeue=False)
        return

    for event in events:
        if event["review_id"] != task["review_id"]:
            raise ValueError("Unexpected review in case outbox")
        channel.basic_publish("cases.events", event)  # DQ waits for publisher confirm.
        request(client, "PUT", f"jobs/{task['review_id']}/case-events/{event['case_id']}/published")
    logger.info("completed review_id=%s events=%d", task["review_id"], len(events))
    # DQ AckAfterProcessing acknowledges only after a successful return.
    # Exceptions cause bounded retries and then reviews.labeling.dlq.


def consume(connection, client, models):
    channel = connection.channel()
    validation = SchemaValidation("reviews.labeling")
    with ThreadPoolExecutor(max_workers=1) as pool:
        def analyze_task(task):
            future = pool.submit(analyze, client, models, task)
            # A long CPU inference must not starve RabbitMQ heartbeats.
            while not wait([future], timeout=1).done:
                connection.raw.process_data_events(time_limit=0)
            return future.result()

        def process(ch, delivery):
            handle(ch, delivery, validation=validation, analyze_task=analyze_task, client=client)

        channel.basic_qos(1)
        channel.basic_consume("reviews.labeling", process)
        channel.start_consuming()
