"""Embedding interface, beside ``ai.core.llm`` (brief 355): the only way text is turned into vectors.

No provider is wired in. A service registers one with :func:`set_embedder_factory`; until then :func:`get_embedder`
returns None and search works by words alone. Every call goes through the company "AI off" switch.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Callable, Mapping, Optional, Protocol

from ai.core import switch


@dataclass
class EmbedResult:
    vectors: list[list[float]]
    input_tokens: int = 0
    model: str = ""


class Embedder(Protocol):
    model: str
    min_similarity: float      # cosine below this is not a match; it belongs to the model, not to the search

    def embed(self, texts: list[str]) -> EmbedResult: ...


class GuardedEmbedder:
    """Reads the company's switch before every call, so nothing is sent once AI is off."""

    def __init__(self, inner: Embedder):
        self.inner = inner

    @property
    def model(self) -> str:
        return self.inner.model

    @property
    def min_similarity(self) -> float:
        return self.inner.min_similarity

    def embed(self, texts: list[str]) -> EmbedResult:
        switch.ensure_on()
        return self.inner.embed(texts)


_factory: Optional[Callable[[], Embedder]] = None


def set_embedder_factory(factory: Optional[Callable[[], Embedder]]) -> None:
    global _factory
    _factory = factory


def get_embedder() -> Optional[GuardedEmbedder]:
    """The configured provider behind the switch, or None: not configured, or AI is off for this company."""
    if _factory is None or switch.is_off():
        return None
    return GuardedEmbedder(_factory())


class FakeEmbedder:
    """For tests: hashed bag of words. ``meanings`` maps a word to the word it means. No network."""

    model = "fake-embed-1"
    DIM = 512

    def __init__(self, meanings: Optional[Mapping[str, str]] = None, min_similarity: float = 0.35):
        self.meanings = dict(meanings or {})
        self.min_similarity = min_similarity
        self.texts: list[str] = []

    def _vector(self, text: str) -> list[float]:
        v = [0.0] * self.DIM
        for word in re.findall(r"\w{3,}", text.lower()):
            word = self.meanings.get(word, word)
            v[int.from_bytes(hashlib.sha256(word.encode()).digest()[:4], "big") % self.DIM] += 1.0
        return v

    def embed(self, texts: list[str]) -> EmbedResult:
        self.texts += texts
        return EmbedResult([self._vector(t) for t in texts], sum(len(t.split()) for t in texts), self.model)


__all__ = ["EmbedResult", "Embedder", "FakeEmbedder", "GuardedEmbedder", "get_embedder", "set_embedder_factory"]
