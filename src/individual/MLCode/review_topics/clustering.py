"""Spherical clustering of normalized fragment embeddings."""

import numpy as np

from cluster_assigner.strategies import l2_normalize


def cluster(vectors, k, method="kmeans", seed=42):
    if not 1 <= k <= len(vectors):
        raise ValueError("k must be between 1 and the number of vectors")
    if method not in ("kmeans", "emeans"):
        raise ValueError(f"Unknown clustering method: {method}")
    vectors = l2_normalize(vectors)
    if k == 1:
        return l2_normalize(vectors.mean(axis=0, keepdims=True))
    rng = np.random.default_rng(seed)
    centers = vectors[rng.choice(len(vectors), k, replace=False)]
    if method == "emeans":
        import torch
        from faiss.contrib.e_means import Emeans

        model = Emeans(vectors.shape[1], k, spherical=True, seed=seed,
                       capture_assignments=False)
        trained, _ = model.train(torch.from_numpy(vectors), torch.from_numpy(centers))
        return l2_normalize(trained.cpu().numpy())
    previous = None
    for _ in range(50):
        scores = vectors @ centers.T
        labels = scores.argmax(axis=1)
        if np.array_equal(previous, labels):
            break
        counts = np.bincount(labels, minlength=k)
        sums = np.zeros_like(centers)
        np.add.at(sums, labels, vectors)
        empty = counts == 0
        if empty.any():
            worst = np.argsort(scores.max(axis=1), kind="stable")[:empty.sum()]
            sums[empty] = vectors[worst]
        centers = l2_normalize(sums)
        previous = labels
    return centers
