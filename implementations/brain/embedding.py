"""Deterministic local embeddings for memory retrieval.

No model, no network, no new dependency: text becomes a hashed bag of word and
character n-gram features, so ``проверки`` still matches ``проверка`` and a
misspelling still lands near its word. That is morphological similarity, not
meaning: two synonyms with different letters stay far apart, and the ranking is
documented as such. Feature hashing uses ``blake2b`` rather than ``hash()`` so
the same text gives the same vector in every process and every run.
"""
from __future__ import annotations

import hashlib
import math
import re

_WORD = re.compile(r"[0-9a-zA-Zа-яА-ЯёЁ_]{2,}")
_NGRAM_SIZES = (3, 4, 5)
MAX_TEXT_CHARS = 20_000


def tokens(text: str) -> list[str]:
    """Lowercase word tokens, at least two characters, in order."""
    return [token.lower() for token in _WORD.findall(str(text or "")[:MAX_TEXT_CHARS])]


def features(text: str) -> list[str]:
    """Word features plus padded character n-grams of each word."""
    words = tokens(text)
    found: list[str] = [f"w:{word}" for word in words]
    for word in words:
        padded = f"^{word}$"
        for size in _NGRAM_SIZES:
            if len(padded) <= size:
                continue
            for start in range(len(padded) - size + 1):
                found.append(f"c:{padded[start:start + size]}")
    return found


def _bucket(feature: str, dims: int) -> int:
    digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
    return int.from_bytes(digest, "big") % dims


def embed(text: str, dims: int = 4096) -> dict[int, float]:
    """L2-normalised sparse vector: ``{bucket: weight}``."""
    if not 64 <= int(dims) <= 1_000_000:
        raise ValueError("dims must be between 64 and 1000000")
    counts: dict[int, float] = {}
    for feature in features(text):
        bucket = _bucket(feature, int(dims))
        counts[bucket] = counts.get(bucket, 0.0) + 1.0
    weights = {bucket: 1.0 + math.log(count) for bucket, count in counts.items()}
    norm = math.sqrt(sum(weight * weight for weight in weights.values()))
    if norm == 0.0:
        return {}
    return {bucket: weight / norm for bucket, weight in weights.items()}


def cosine(left: dict[int, float], right: dict[int, float]) -> float:
    """Cosine similarity of two sparse vectors, ``0.0`` when either is empty."""
    if not left or not right:
        return 0.0
    if len(left) > len(right):
        left, right = right, left
    dot = sum(weight * right.get(bucket, 0.0) for bucket, weight in left.items())
    return max(0.0, min(1.0, dot))


def lexical_overlap(query_tokens: set[str], content: str) -> float:
    """Share of query words that appear in the content."""
    if not query_tokens:
        return 0.0
    haystack = str(content or "").lower()
    hits = sum(1 for token in query_tokens if token in haystack)
    return hits / len(query_tokens)


def hybrid_score(query: str, content: str, query_tokens: set[str] | None = None,
                 query_vector: dict[int, float] | None = None,
                 lexical_weight: float = 0.6) -> float:
    """Blend exact word overlap with character-level similarity."""
    if not 0.0 <= float(lexical_weight) <= 1.0:
        raise ValueError("lexical_weight must be between 0 and 1")
    words = {token.lower() for token in tokens(query)} if query_tokens is None \
        else query_tokens
    if query_vector is None:
        query_vector = embed(query)
    lexical = lexical_overlap(words, content)
    similar = cosine(query_vector, embed(content))
    weight = float(lexical_weight)
    return weight * lexical + (1.0 - weight) * similar
