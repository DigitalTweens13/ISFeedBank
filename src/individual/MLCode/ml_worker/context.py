"""Score source spans in review context, then verify selected evidence locally."""

import hashlib
import json
from pathlib import Path
import re

import numpy as np
import torch

from review_annotation import LABELS, spans
from review_annotation.acceptance import PRIORITY
from review_topics.taxonomy import ADMIN, evidence

from .accounts import account_rules
from .cash import find_candidates
from .polarity import FAILURE, NO_WAIT, reconcile
from .service import service_rules

WAIT = re.compile(r"\b(?:отделени|офис|очеред)\w*[^.!?]{0,60}\bпришлось ждать\b", re.I)
FAST_TRANSFER = re.compile(r"\bперевод\w*\s+(?:прош[её]л|дош[её]л)\s+(?:быстро|мгновенно|сразу)\b", re.I)
FEE = re.compile(r"\bкомисси\w*\b", re.I)


class Context:
    def __init__(self, encoder, catalog, catalog_path):
        self.encoder = encoder
        self.catalog = catalog
        subjects = [t for t in catalog["topics"] if "centroid" in t]
        self.ids = [t["id"] for t in subjects]
        self.centers = np.asarray([t["centroid"] for t in subjects], dtype=np.float32)
        self.centers /= np.linalg.norm(self.centers, axis=1, keepdims=True)
        self.descriptions = encoder([f'{t["name"]}. {t["description"]}' for t in subjects])
        ref = json.loads(Path(__file__).with_name("sentiment_reference.json").read_text())
        self.sentiment = np.asarray(ref["vectors"], dtype=np.float32)
        if (ref["catalog_sha256"] != hashlib.sha256(catalog_path.read_bytes()).hexdigest()
                or tuple(ref["labels"]) != LABELS or self.sentiment.shape != (len(LABELS), encoder.dim)
                or not np.allclose(np.linalg.norm(self.sentiment, axis=1), 1)):
            raise ValueError("Incompatible sentiment references")

    @torch.inference_mode()
    def vectors(self, text, bounds):
        tokens = self.encoder.tokenizer(text, return_offsets_mapping=True, return_tensors="pt")
        offsets = tokens.pop("offset_mapping")[0].numpy()
        # Bound quadratic attention on long reviews. The catalog encoder batches
        # and truncates each source span independently in this fallback.
        if len(offsets) > min(2048, self.encoder.model.config.max_position_embeddings):
            return self.encoder([text[a:b] for a, b in bounds])
        hidden = self.encoder.model(**tokens).last_hidden_state[0]
        values = []
        for start, end in bounds:
            take = (offsets[:, 1] > start) & (offsets[:, 0] < end) & (offsets[:, 1] > offsets[:, 0])
            if not take.any():
                return self.encoder([text[a:b] for a, b in bounds])
            values.append(hidden[take].float().mean(0))
        return torch.nn.functional.normalize(torch.stack(values), dim=1).numpy()

    def extract(self, text, classify):
        bounds = [(a, b) for a, b in spans(text) if any(c.isalnum() for c in text[a:b])]
        if not bounds:
            return [], {}
        vectors = self.vectors(text, bounds)
        centers = vectors @ self.centers.T
        descriptions = vectors @ self.descriptions.T
        ranking = 0.8 * centers + 0.2 * descriptions
        sentiments = vectors @ self.sentiment.T
        other = self.catalog["other_topic_id"]
        windows, best, pairs = [], {}, {}
        previous = set()
        for i, (start, end) in enumerate(bounds):
            quote = text[start:end]
            explicit = evidence(quote)
            if WAIT.search(quote) or NO_WAIT.search(quote) and re.search(r"отделени|офис|очеред", quote, re.I):
                explicit.add(109)
            if not explicit and previous == {101} and FEE.search(quote):
                explicit.add(101)
            previous = explicit
            routes = {t: ranking[i, j] for j, t in enumerate(self.ids) if t in explicit or (
                not explicit and len(quote.split()) >= 4 and centers[i, j] >= self.catalog["topic_threshold"])}
            label = LABELS[int(sentiments[i].argmax())]
            if FAILURE.search(quote):
                label = "negative"
            elif FAST_TRANSFER.search(quote) or NO_WAIT.search(quote):
                label = "positive"
            window = dict(explicit=explicit, start=start, end=end, quote=quote, sentiment=label, vector=vectors[i],
                          account_score=descriptions[i, self.ids.index(106)])
            windows.append(window)
            for topic, score in (routes or {other: sentiments[i].max()}).items():
                rank = (PRIORITY[label], bool(FAILURE.search(quote)), score)
                if topic not in best or rank > best[topic]:
                    best[topic] = rank
                    pairs[topic] = dict(window, topic_id=topic)
        if len(pairs) > 1:
            pairs.pop(other, None)

        # One RuModernBERT pass over unique evidence, including the three
        # closest account spans and short windows around a cash refusal.
        account = sorted((w for w in windows if not ADMIN.search(w["quote"])),
                         key=lambda w: -w["account_score"])[:3]
        cash = find_candidates(text, windows) if 104 not in pairs else []
        quotes = list(dict.fromkeys(w["quote"] for w in [*pairs.values(), *account, *cash]))
        local = dict(zip(quotes, classify(quotes), strict=True))
        for pair in pairs.values():
            q = pair["quote"]
            pair["sentiment"] = reconcile(q, pair["sentiment"], local[q])
        polarity = {(w["start"], w["end"]): w["sentiment"] for w in windows}
        account_rules(text, pairs, [dict(w, sentiment=local[w["quote"]]) for w in account], polarity)
        service_rules(text, pairs, polarity)
        for w in cash:
            if local[w["quote"]] == "negative":
                pairs.pop(other, None)
                pairs[104] = dict(w, topic_id=104, sentiment="negative")
                break
        return windows, pairs
