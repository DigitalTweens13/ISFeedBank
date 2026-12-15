"""Catalog fitting, topic assignment and discovery on annotated fragments."""

from dataclasses import dataclass, replace
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np

from cluster_assigner import ClusterAssigner, ClusterCatalog, CosineCentroidStrategy
from cluster_assigner.strategies import l2_normalize

from .clustering import cluster


@dataclass(frozen=True)
class Group:
    id: int
    centroid: list[float]
    examples: list[dict]
    support: int
    topic_id: int | None = None

    @property
    def name(self):
        return self.examples[0]["text"]


@dataclass(frozen=True)
class Catalog:
    encoder: str
    topics: tuple[Group, ...]
    complaints: tuple[Group, ...]
    topic_threshold: float
    complaint_threshold: float

    @classmethod
    def load(cls, path):
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        for key in ("topics", "complaints"):
            data[key] = tuple(Group(**entry) for entry in data[key])
        return cls(**data)

    def save(self, path):
        from dataclasses import asdict

        path = Path(path)
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as output:
            temporary = Path(output.name)
            try:
                json.dump(asdict(self), output, ensure_ascii=False, indent=2)
                output.close()
                temporary.replace(path)
            finally:
                temporary.unlink(missing_ok=True)


def _matrix(vectors, fragments):
    vectors = np.asarray(vectors, dtype=np.float32)
    if (vectors.ndim != 2 or vectors.shape[0] != len(fragments)
            or not np.isfinite(vectors).all()
            or np.any(np.linalg.norm(vectors, axis=1) == 0)):
        raise ValueError("Expected one finite nonzero vector per fragment")
    return l2_normalize(vectors)


def _assign(vectors, groups, threshold):
    if not groups:
        return [None] * len(vectors)
    catalog = ClusterCatalog(
        tuple(group.id for group in groups),
        tuple(group.name for group in groups),
        np.array([group.centroid for group in groups], dtype=np.float32),
    )
    assigner = ClusterAssigner(CosineCentroidStrategy(catalog), catalog, threshold)
    return [result.cluster_id for result in assigner.assign(vectors)]


def _groups(fragments, vectors, centers, first_id, *, topic_id=None, min_reviews=1):
    scores = vectors @ centers.T
    labels = scores.argmax(axis=1)
    groups = []
    for index, center in enumerate(centers):
        members = np.flatnonzero(labels == index)
        ranked = members[np.argsort(-scores[members, index], kind="stable")]
        by_review = {}
        for row in ranked:
            fragment = fragments[row]
            by_review.setdefault(fragment["review_id"], fragment)
        if len(by_review) < min_reviews:
            continue
        examples = [
            {key: fragment[key] for key in ("review_id", "fragment_id", "text")}
            for fragment in list(by_review.values())[:3]
        ]
        groups.append(Group(first_id + len(groups), center.tolist(), examples,
                            len(members), topic_id))
    return tuple(groups)


def _complaints(fragments, vectors, labels, topics, first_id, method, max_groups):
    complaints = ()
    for topic in topics:
        indices = [i for i, (fragment, label) in enumerate(zip(fragments, labels))
                   if label == topic.id and fragment["sentiment"] == "negative"]
        if not indices:
            continue
        subset = vectors[indices]
        k = min(max_groups, max(1, len(indices) // 5))
        centers = cluster(subset, k, method)
        complaints += _groups([fragments[i] for i in indices], subset, centers,
                              first_id + len(complaints), topic_id=topic.id)
    return complaints


def fit(fragments, vectors, encoder, *, topic_count, method="kmeans",
        topic_threshold=0.45, complaint_threshold=0.55, complaint_count=4):
    vectors = _matrix(vectors, fragments)
    if complaint_count < 1 or any(
        not -1 <= value <= 1 for value in (topic_threshold, complaint_threshold)
    ):
        raise ValueError("Invalid complaint count or similarity threshold")
    topics = _groups(fragments, vectors, cluster(vectors, topic_count, method), 1)
    labels = _assign(vectors, topics, topic_threshold)
    complaints = _complaints(fragments, vectors, labels, topics, 1, method, complaint_count)
    return Catalog(encoder, topics, complaints, topic_threshold, complaint_threshold)


def assign(catalog, fragments, vectors, encoder):
    if encoder != catalog.encoder:
        raise ValueError("Catalog was built with a different encoder")
    vectors = _matrix(vectors, fragments)
    topics = _assign(vectors, catalog.topics, catalog.topic_threshold)
    complaints = [None] * len(fragments)
    for topic_id in {topic for topic in topics if topic is not None}:
        indices = [i for i, (fragment, topic) in enumerate(zip(fragments, topics))
                   if topic == topic_id and fragment["sentiment"] == "negative"]
        groups = [group for group in catalog.complaints if group.topic_id == topic_id]
        for index, complaint in zip(
            indices, _assign(vectors[indices], groups, catalog.complaint_threshold)
        ):
            complaints[index] = complaint
    return [
        {"fragment_id": fragment["fragment_id"], "topic_id": topic, "complaint_id": complaint}
        for fragment, topic, complaint in zip(fragments, topics, complaints)
    ]


def discover(catalog, fragments, vectors, encoder, *, candidates, min_reviews=3,
             min_cohesion=0.60, method="kmeans", complaint_count=4):
    """Append coherent new topics supported by distinct reviews among current outliers."""
    if (candidates < 1 or min_reviews < 2 or complaint_count < 1
            or not -1 <= min_cohesion <= 1):
        raise ValueError("Invalid discovery parameters")
    vectors = _matrix(vectors, fragments)
    existing = assign(catalog, fragments, vectors, encoder)
    indices = [i for i, item in enumerate(existing) if item["topic_id"] is None]
    if len(indices) < min_reviews:
        return catalog
    subset = vectors[indices]
    outliers = [fragments[i] for i in indices]
    k = min(candidates, len(indices) // min_reviews)
    centers = cluster(subset, k, method)
    similarity = subset @ centers.T
    labels = similarity.argmax(axis=1)
    first_id = max((group.id for group in catalog.topics), default=0) + 1
    topics = ()
    for i, center in enumerate(centers):
        qualifying = np.flatnonzero(
            (labels == i) & (similarity[:, i] >= max(min_cohesion, catalog.topic_threshold))
        )
        if len(qualifying) < min_reviews:
            continue
        if _assign(center[None, :], catalog.topics + topics, catalog.topic_threshold)[0] is not None:
            continue
        topics += _groups([outliers[j] for j in qualifying], subset[qualifying],
                          center[None, :], first_id + len(topics), min_reviews=min_reviews)
    if not topics:
        return catalog
    updated = replace(catalog, topics=catalog.topics + topics)
    labels = _assign(subset, updated.topics, catalog.topic_threshold)
    first_complaint = max((group.id for group in catalog.complaints), default=0) + 1
    complaints = _complaints(outliers, subset, labels, topics, first_complaint, method,
                             complaint_count)
    return replace(updated, complaints=catalog.complaints + complaints)
