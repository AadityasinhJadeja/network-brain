"""Model access.

Claude API: only company names, job titles, and search queries are ever sent.
Ollama (local): anything that touches message content.
"""
from __future__ import annotations

import logging
from typing import TypeVar

import httpx
from pydantic import BaseModel

from .config import has_claude_key, load_settings, ollama_host

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)

FALLBACK_BETA = "server-side-fallback-2026-07-01"


class LLMUnavailable(RuntimeError):
    pass


def claude_available() -> bool:
    return has_claude_key()


def claude_parse(system: str, user: str, output_model: type[T], *, effort: str = "low",
                 max_tokens: int = 16000) -> T:
    """One structured call to Claude, validated by Pydantic. Raises LLMUnavailable if no key."""
    if not claude_available():
        raise LLMUnavailable("No ANTHROPIC_API_KEY set")
    import anthropic

    client = anthropic.Anthropic()
    model = load_settings()["models"]["claude"]
    kwargs = dict(model=model, max_tokens=max_tokens, system=system,
                  messages=[{"role": "user", "content": user}],
                  output_config={"effort": effort}, output_format=output_model)
    try:
        resp = client.beta.messages.parse(betas=[FALLBACK_BETA], fallbacks="default", **kwargs)
    except anthropic.BadRequestError as e:
        # Older accounts or proxies may reject the fallback beta. Retry once without it.
        if "fallback" not in str(e).lower():
            raise
        resp = client.beta.messages.parse(**kwargs)
    if resp.stop_reason == "refusal":
        raise LLMUnavailable("Claude declined this request")
    if resp.stop_reason == "max_tokens":
        raise LLMUnavailable("Claude output was cut off")
    if resp.parsed_output is None:
        raise LLMUnavailable("Claude returned no parseable output")
    return resp.parsed_output


# ---------------------------------------------------------------- local model (Ollama)

def ollama_available(timeout: float = 0.8) -> bool:
    try:
        r = httpx.get(f"{ollama_host()}/api/tags", timeout=timeout)
        return r.status_code == 200
    except httpx.HTTPError:
        return False


def ollama_generate(prompt: str, system: str = "", timeout: float = 120.0) -> str:
    model = load_settings()["models"]["ollama"]
    try:
        r = httpx.post(f"{ollama_host()}/api/generate", timeout=timeout,
                       json={"model": model, "prompt": prompt, "system": system, "stream": False,
                             "options": {"temperature": 0.4}})
        r.raise_for_status()
    except httpx.HTTPError as e:
        raise LLMUnavailable(f"Ollama call failed: {e}") from e
    return r.json().get("response", "").strip()


def claude_text(system: str, user: str, *, effort: str = "low", max_tokens: int = 4000) -> str:
    """Free-text Claude call. Used only for drafts when the privacy toggle allows it."""
    if not claude_available():
        raise LLMUnavailable("No ANTHROPIC_API_KEY set")
    import anthropic

    client = anthropic.Anthropic()
    model = load_settings()["models"]["claude"]
    kwargs = dict(model=model, max_tokens=max_tokens, system=system,
                  messages=[{"role": "user", "content": user}], output_config={"effort": effort})
    try:
        resp = client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **kwargs)
    except anthropic.BadRequestError as e:
        if "fallback" not in str(e).lower():
            raise
        resp = client.beta.messages.create(**kwargs)
    if resp.stop_reason == "refusal":
        raise LLMUnavailable("Claude declined this request")
    return "".join(b.text for b in resp.content if getattr(b, "type", "") == "text").strip()
