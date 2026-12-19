"""Use the same frozen catalog and classifiers as verification.inference."""

import json
import os
from pathlib import Path

from review_annotation import annotate


def api_assignments(prediction):
    def identifier(value):
        return None if value is None else str(value)

    return [
        {"fragment_id": item["fragment_id"], "topic_id": identifier(item["topic_id"]),
         "complaint_id": identifier(item["complaint_id"])}
        for item in prediction["fragments"]
    ]


class Models:
    def __init__(self):
        import torch
        from review_annotation.model import RuModernBertSentiment
        from review_topics.quality_cli import configured_embedder

        torch.set_num_threads(int(os.environ.get("ML_THREADS", "4")))
        catalog = Path(__file__).resolve().parents[1] / "review_topics" / "catalog_v1.json"
        self.catalog = json.loads(catalog.read_text(encoding="utf-8"))
        self.classify = RuModernBertSentiment(str(Path(os.environ["SENTIMENT_ENCODER"]).resolve(strict=True)))
        self.encoder = configured_embedder(
            self.catalog, local_encoder=str(Path(os.environ["TOPIC_ENCODER"]).resolve(strict=True))
        )

    def fragments(self, review):
        return annotate(review, self.classify)

    def assignments(self, review_id, fragments):
        from review_topics.quality_cli import infer

        # The API orders IDs lexicographically (-10 before -2). Topic inference
        # uses the previous fragment as context, so restore source order.
        ordered = sorted(fragments, key=lambda item: item["start"])
        prediction, = infer(self.catalog, self.encoder, [review_id], ordered)
        return api_assignments(prediction)
