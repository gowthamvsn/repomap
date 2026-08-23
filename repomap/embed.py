"""Embeddings via Mistral's codestral-embed model."""

from __future__ import annotations

import os

import numpy as np
from mistralai.client import Mistral

from repomap.parse import Symbol

MODEL = "codestral-embed"
BATCH_SIZE = 64
MAX_CHARS = 2000


def _client() -> Mistral:
    api_key = os.environ.get("MISTRAL_API_KEY")
    if not api_key:
        raise RuntimeError("MISTRAL_API_KEY is not set")
    return Mistral(api_key=api_key)


def _symbol_text(sym: Symbol) -> str:
    return f"# {sym.file}:{sym.name}\n{sym.source[:MAX_CHARS]}"


def embed_symbols(symbols: list[Symbol]) -> np.ndarray:
    if not symbols:
        return np.zeros((0, 0), dtype=np.float32)

    client = _client()
    vectors: list[list[float]] = []

    for i in range(0, len(symbols), BATCH_SIZE):
        batch = symbols[i : i + BATCH_SIZE]
        texts = [_symbol_text(s) for s in batch]
        response = client.embeddings.create(model=MODEL, inputs=texts)
        vectors.extend(d.embedding for d in response.data)

    return np.array(vectors, dtype=np.float32)


def embed_query(text: str) -> np.ndarray:
    client = _client()
    response = client.embeddings.create(model=MODEL, inputs=[text])
    return np.array(response.data[0].embedding, dtype=np.float32)
