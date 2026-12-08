from __future__ import annotations

import logging
import math
import os
import threading
import time
from functools import lru_cache

from dotenv import load_dotenv


load_dotenv()

logger = logging.getLogger(__name__)

EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "gemini-embedding-2")
EMBEDDING_DIM = int(os.getenv("EMBEDDING_DIM", "768"))

BATCH_SIZE = 100
MAX_ATTEMPTS = 4


_client_lock = threading.Lock()


@lru_cache(maxsize=1)
def _create_client():
    from google import genai

    api_key = os.getenv("EMBEDDING_API_KEY") or os.getenv("LLM_API_KEY")

    if not api_key:
        raise RuntimeError(
            "No embedding API key: set EMBEDDING_API_KEY or LLM_API_KEY in .env."
        )

    return genai.Client(api_key=api_key)


def _client():
    with _client_lock:
        return _create_client()


def _normalize(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(value * value for value in vector))
    return [value / norm for value in vector] if norm else vector


def _embed(texts: list[str], task_type: str) -> list[list[float]]:
    from google.genai import types

    config = types.EmbedContentConfig(
        task_type=task_type,
        output_dimensionality=EMBEDDING_DIM,
    )

    vectors: list[list[float]] = []

    for start in range(0, len(texts), BATCH_SIZE):
        batch = texts[start:start + BATCH_SIZE]

        contents = [types.Content(parts=[types.Part(text=text)]) for text in batch]

        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                result = _client().models.embed_content(
                    model=EMBEDDING_MODEL,
                    contents=contents,
                    config=config,
                )
                break
            except Exception as exc:
                message = str(exc).lower()
                retryable = any(
                    token in message
                    for token in ("429", "rate", "quota", "resource_exhausted", "503", "unavailable")
                )

                if not retryable or attempt == MAX_ATTEMPTS:
                    raise RuntimeError(
                        f"Gemini embedding failed ({EMBEDDING_MODEL}): {exc}"
                    ) from exc

                wait = 2 ** (attempt - 1)
                logger.warning(
                    "Gemini embedding rate-limited; retrying in %ss (%d/%d).",
                    wait, attempt, MAX_ATTEMPTS,
                )
                time.sleep(wait)

        if len(result.embeddings) != len(batch):
            raise RuntimeError(
                f"Gemini returned {len(result.embeddings)} embeddings for "
                f"{len(batch)} texts ({EMBEDDING_MODEL})."
            )

        for embedding in result.embeddings:
            values = list(embedding.values)

            if len(values) != EMBEDDING_DIM:
                raise RuntimeError(
                    f"Expected {EMBEDDING_DIM}-dimension embeddings, "
                    f"got {len(values)} from {EMBEDDING_MODEL}."
                )

            vectors.append(_normalize(values))

    return vectors


def get_embedding_dim() -> int:
    return EMBEDDING_DIM


def embed_texts(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []

    return _embed(texts, "RETRIEVAL_DOCUMENT")


def embed_query(query: str) -> list[float]:
    return _embed([query], "RETRIEVAL_QUERY")[0]


def to_pgvector(vector: list[float]) -> str:
    return "[" + ",".join(f"{value:.7g}" for value in vector) + "]"
