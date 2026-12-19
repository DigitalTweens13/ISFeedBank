"""Frozen classifiers with legacy inference for unfinished pre-upgrade jobs."""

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


class LegacyModels:
    def __init__(self):
        import torch
        from review_annotation.model import RuModernBertSentiment
        from review_topics.quality_cli import configured_embedder

        torch.set_num_threads(int(os.environ.get("ML_THREADS", "4")))
        self.catalog_path = Path(__file__).resolve().parents[1] / "review_topics" / "catalog_v1.json"
        self.catalog = json.loads(self.catalog_path.read_text(encoding="utf-8"))
        self.classify = RuModernBertSentiment(str(Path(os.environ["SENTIMENT_ENCODER"]).resolve(strict=True)))
        self.encoder = configured_embedder(
            self.catalog, local_encoder=str(Path(os.environ["TOPIC_ENCODER"]).resolve(strict=True))
        )

    def predict(self, review):
        fragments = self.fragments(review)
        return fragments, self.assignments(review["review_id"], fragments)

    def fragments(self, review):
        return annotate(review, self.classify)

    def assignments(self, review_id, fragments):
        from review_topics.quality_cli import infer

        # The API orders IDs lexicographically (-10 before -2). Topic inference
        # uses the previous fragment as context, so restore source order.
        ordered = sorted(fragments, key=lambda item: item["start"])
        prediction, = infer(self.catalog, self.encoder, [review_id], ordered)
        return api_assignments(prediction)


class ContextModels(LegacyModels):
    """Original contextual inference for comparison and resuming :ctx: jobs."""

    def __init__(self):
        super().__init__()
        from review_annotation.candidate import ContextSentiment
        from .context import Context

        self.context = Context(self.encoder, self.catalog, self.catalog_path)
        self.local = ContextSentiment(self.classify)

    def predict(self, review):
        return self._predict(review, scoped=False)

    def _predict(self, review, *, scoped):
        from review_topics.quality import complaint_for
        from review_topics.taxonomy import ADMIN

        text, rid = review["text"], review["review_id"]
        windows, pairs = self.context.extract(text, self.local)
        if scoped:
            from .scope import refine
            pairs = refine(pairs, windows)
        version = "ctx2" if scoped else "ctx"
        evidence = {}
        for topic, pair in sorted(pairs.items()):
            quote = pair["quote"]
            start = pair.get("start", -1)
            if start < 0 or not text.startswith(quote, start):
                start = text.index(quote)
            key = start, start + len(quote), pair["sentiment"]
            evidence.setdefault(key, []).append(topic)

        # Keep unassigned source spans for audit, without duplicating citations
        # shared between topics or inserting extra rows inside larger quotes.
        selected = tuple(evidence)
        for w in windows:
            if not any(a <= w["start"] and w["end"] <= b for a, b, _ in selected):
                # Preserve additional explicit evidence when it cannot change
                # the verified outcome (e.g. praise before a failed transfer).
                topics = [t for t in sorted(w["explicit"]) if t in pairs
                          and pairs[t]["sentiment"] == "negative" and w["sentiment"] == "positive"]
                evidence[w["start"], w["end"], w["sentiment"]] = topics or [None]
        fragments, links = [], []
        for i, ((a, b, label), topics) in enumerate(sorted(evidence.items()), 1):
            fid = f"{rid}:{version}:{i:06}"
            quote = text[a:b]
            fragments.append(dict(review_id=rid, fragment_id=fid, start=a, end=b, text=quote, sentiment=label))
            for topic in topics:
                complaint = None
                if topic is not None and label == "negative":
                    candidates = [c for c in self.catalog["complaints"] if c["topic_id"] == topic]
                    # 1003 describes an ATM failure, not a refusal at a cash desk.
                    if topic == 104 and "банкомат" not in quote.lower():
                        candidates = [c for c in candidates if c["id"] != 1003]
                    if candidates:
                        vector = next((w["vector"] for w in windows if (w["start"], w["end"]) == (a, b)), None)
                        if vector is None:
                            vector = self.encoder([quote])[0]
                        clean = ADMIN.split(quote, maxsplit=1)[0].strip()
                        complaint = complaint_for(self.catalog, candidates, clean, vector)
                links.append(dict(fragment_id=fid, topic_id=topic, complaint_id=complaint))
        return fragments, api_assignments({"fragments": links})


class Models(ContextModels):
    def predict(self, review):
        return self._predict(review, scoped=True)

    def resume(self, review, saved):
        rid = review["review_id"]
        if not saved:
            return []
        if any(f["fragment_id"].startswith(f"{rid}:ctx2:") for f in saved):
            fragments, assignments = self.predict(review)
        elif any(f["fragment_id"].startswith(f"{rid}:ctx:") for f in saved):
            fragments, assignments = super().predict(review)
        else:
            return self.assignments(rid, saved)
        if sorted(saved, key=lambda f: f["fragment_id"]) != fragments:
            raise ValueError("Stored fragments differ from the current inference")
        return assignments
