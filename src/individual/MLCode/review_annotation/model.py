"""RuModernBERT encoder with a linear ridge classifier on frozen embeddings."""

import json
import re
from pathlib import Path
from typing import cast

import torch
from transformers import AutoModel, AutoTokenizer

from . import LABELS, Sentiment

DEFAULT_MODEL = "deepvk/RuModernBERT-small"
MODEL_VERSION = "rumodernbert-small-ridge-rules-v2"
_FLAGS = re.IGNORECASE
_NO_PROBLEM = re.compile(
    r"\b(?:без\s+(?:проблем|задержек|нареканий)|"
    r"(?:проблем|задержек|нареканий)\b[^.!?]{0,32}\bне было|"
    r"ничего лишнего не навязыва\w*)\b", _FLAGS,
)
_EXPLICIT_COMPLAINT = re.compile(
    r"\b(?:не (?:закрыл\w*|начислил\w*|вернул\w*|дош[её]л\w*|работает)|"
    r"(?:заявку|плат[её]ж|перевод) отклонили|"
    r"списали лишн\w*|верните (?:деньги|средства)|"
    r"слива\w* информаци\w*|пришлось ждать)\b", _FLAGS,
)
_PRAISE = re.compile(
    r"\b(?:понравил\w*|спасибо|благодар\w*|"
    r"удобн(?:ый|ое|ая|о)|вовремя|точно в срок|"
    r"быстро\s+(?:поменял\w*|оформи\w*|реши\w*)|помог\w*\s+(?:сохранить|установить|активировать))\b",
    _FLAGS,
)
_FACT = re.compile(
    r"^(?:нужен был\b|\d[\d.]*\s+была плановая дата\b|"
    r"(?:сделал\w*|оформил\w*) заявку\b|карту привез\w*\b|"
    r"не было возможности\b|проинформировал\w*\s+про\b)", _FLAGS,
)
_UNEXPECTED_COST = re.compile(
    r"\b(?:комисси[яию]|плат[аыу]|тариф\w*)\b[^.!?]{0,60}"
    r"\b(?:выше|больше)\s+(?:ожидаем\w*|обещанн\w*)\b",
    re.IGNORECASE,
)


class RuModernBertSentiment:
    def __init__(self, encoder: str = DEFAULT_MODEL) -> None:
        self.tokenizer = AutoTokenizer.from_pretrained(encoder)
        self.encoder = AutoModel.from_pretrained(encoder).eval()
        examples = json.loads(Path(__file__).with_name("seed.json").read_text(
            encoding="utf-8"
        ))
        features = self._encode([text for label in LABELS for text in examples[label]])
        targets = torch.tensor(
            [index for index, label in enumerate(LABELS) for _ in examples[label]]
        )
        targets = torch.nn.functional.one_hot(targets, num_classes=len(LABELS)).float()
        self.center = features.mean(dim=0)
        self.prior = targets.mean(dim=0)
        centered = features - self.center
        gram = centered @ centered.T + 0.1 * torch.eye(len(centered))
        self.weights = centered.T @ torch.linalg.solve(gram, targets - self.prior)

    @torch.inference_mode()
    def _encode(self, texts: list[str]) -> torch.Tensor:
        chunks = []
        for offset in range(0, len(texts), 16):
            tokens = self.tokenizer(
                texts[offset:offset + 16], padding=True, truncation=True,
                max_length=512, return_tensors="pt",
            )
            hidden = self.encoder(**tokens).last_hidden_state
            mask = tokens["attention_mask"].unsqueeze(-1)
            mean = (hidden * mask).sum(dim=1) / mask.sum(dim=1)
            chunks.append(torch.nn.functional.normalize(mean, dim=1))
        return torch.cat(chunks)

    def predict_baseline(self, texts: list[str]) -> list[Sentiment]:
        if not texts:
            return []
        logits = (self._encode(texts) - self.center) @ self.weights + self.prior
        return [
            "negative" if _UNEXPECTED_COST.search(text) else cast(Sentiment, LABELS[index])
            for text, index in zip(texts, logits.argmax(dim=1).tolist())
        ]


    def __call__(self, texts: list[str]) -> list[Sentiment]:
        labels = self.predict_baseline(texts)
        for index, text in enumerate(texts):
            if _EXPLICIT_COMPLAINT.search(text):
                labels[index] = "negative"
            elif _NO_PROBLEM.search(text):
                labels[index] = "positive"
            elif _PRAISE.search(text) and not re.search(
                r"\bне\s+(?:понравил\w*|очень\s+удобн\w*)\b|\bнеудобн", text, _FLAGS
            ):
                labels[index] = "positive"
            elif _FACT.search(text):
                labels[index] = "neutral"
        return labels
