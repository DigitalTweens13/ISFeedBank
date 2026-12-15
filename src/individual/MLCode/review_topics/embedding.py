"""Embedding adapters used by the CLI and the local benchmark."""

import numpy as np

DEFAULT_MODEL = "deepvk/USER2-base"


class Embedder:
    def __init__(self, model=DEFAULT_MODEL, *, max_length=256, revision=None, dtype=None):
        from transformers import AutoModel, AutoTokenizer

        self.key = f"mean-pooling:{model}:{max_length}"
        self.tokenizer = AutoTokenizer.from_pretrained(model, revision=revision)
        self.model = AutoModel.from_pretrained(model, revision=revision).eval()
        if dtype:
            import torch

            self.model.to(getattr(torch, dtype))
        self.dim = self.model.config.hidden_size
        self.max_length = max_length

    def __call__(self, texts):
        import torch

        if not texts:
            return np.empty((0, self.dim), dtype=np.float32)
        vectors = []
        # Sort by length to limit padding, then restore input order.
        order = sorted(range(len(texts)), key=lambda index: len(texts[index]))
        with torch.inference_mode():
            for offset in range(0, len(order), 16):
                indices = order[offset:offset + 16]
                tokens = self.tokenizer(
                    [texts[index] for index in indices], padding=True, truncation=True,
                    max_length=self.max_length, return_tensors="pt",
                )
                hidden = self.model(**tokens).last_hidden_state
                mask = tokens["attention_mask"].unsqueeze(-1)
                average = (hidden.float() * mask).sum(1) / mask.sum(1)
                vectors.append(torch.nn.functional.normalize(average, dim=1).numpy())
        return np.concatenate(vectors)[np.argsort(order)]
