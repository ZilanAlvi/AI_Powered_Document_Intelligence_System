from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass
from functools import lru_cache

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

logger = logging.getLogger(__name__)

PRIMARY_COOLDOWN_SECONDS = float(os.getenv("PRIMARY_COOLDOWN_SECONDS", "60"))
FALLBACK_TIMEOUT_SECONDS = float(os.getenv("FALLBACK_LLM_TIMEOUT", "90"))

_state = threading.local()
_cooldown_lock = threading.Lock()
_primary_down_until = 0.0


@dataclass
class Completion:
    content: str
    model: str
    fallback: bool
    raw: object = None


def primary_model(model: str | None = None) -> str | None:
    return model or os.getenv("LLM_MODEL")


def fallback_configured() -> bool:
    return bool(os.getenv("FALLBACK_LLM_API_KEY") and os.getenv("FALLBACK_LLM_MODEL"))


def fallback_model() -> str | None:
    return os.getenv("FALLBACK_LLM_MODEL") if fallback_configured() else None


def primary_client() -> OpenAI:
    from app.extraction.extractor import get_llm_client
    return get_llm_client()


@lru_cache(maxsize=1)
def fallback_client() -> OpenAI:
    return OpenAI(
        api_key=os.getenv("FALLBACK_LLM_API_KEY"),
        base_url=os.getenv("FALLBACK_LLM_BASE_URL") or None,
        timeout=FALLBACK_TIMEOUT_SECONDS,
        max_retries=2,
    )


def _primary_available() -> bool:
    return time.monotonic() >= _primary_down_until


def _mark_primary_down():
    global _primary_down_until
    with _cooldown_lock:
        _primary_down_until = time.monotonic() + PRIMARY_COOLDOWN_SECONDS


def _content(response) -> str:
    return (response.choices[0].message.content or "") if response.choices else ""


def complete(messages: list[dict], *, model: str | None = None, purpose: str = "llm",
             **kwargs) -> Completion:
    model = primary_model(model)
    primary_error: Exception | None = None

    if model and _primary_available():
        try:
            response = primary_client().chat.completions.create(model=model, messages=messages, **kwargs)
            result = Completion(_content(response), model, False, response)
            _state.last = result
            return result
        except Exception as exc:  # noqa: BLE001 - any provider failure triggers the fallback
            primary_error = exc
            if not fallback_configured():
                raise
            _mark_primary_down()
            logger.warning("Primary LLM (%s) failed for %s: %s; using the fallback %s.",
                           model, purpose, exc, fallback_model())
    elif not fallback_configured():
        raise RuntimeError("LLM_MODEL is not configured and there is no fallback.")
    else:
        logger.info("Primary LLM cooling down after a failure; %s goes to the fallback.", purpose)

    fallback = fallback_model()
    try:
        response = fallback_client().chat.completions.create(model=fallback, messages=messages, **kwargs)
    except Exception as exc:
        if primary_error is not None:
            raise RuntimeError(f"Primary LLM failed ({primary_error}); fallback {fallback} failed too ({exc}).") from exc
        raise
    result = Completion(_content(response), f"fallback:{fallback}", True, response)
    _state.last = result
    return result


def last_model() -> str | None:
    last = getattr(_state, "last", None)
    return last.model if last else None


def status() -> dict:
    remaining = max(0.0, _primary_down_until - time.monotonic())
    return {
        "primary": primary_model(),
        "fallback": fallback_model(),
        "primary_cooling_down_seconds": round(remaining, 1) if remaining else 0,
    }
