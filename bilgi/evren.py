"""EVREN router istemcisi (OpenAI uyumlu): sohbet + embedding."""
from __future__ import annotations
import json
import logging
from typing import Any, Optional

import httpx

from . import config

log = logging.getLogger("bilgi.evren")

_client: Optional[httpx.AsyncClient] = None


def client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(
            base_url=config.EVREN_BASE_URL,
            headers={"Authorization": f"Bearer {config.EVREN_TOKEN}"},
            timeout=httpx.Timeout(120.0, connect=15.0),
        )
    return _client


async def close() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


class EvrenError(RuntimeError):
    pass


async def chat_json(
    model: str,
    system: str,
    user: str,
    schema: dict,
    temperature: float = 0.8,
    max_tokens: int = 4096,
) -> Any:
    """response_format=json_schema ile yapılandırılmış JSON döndürür."""
    payload = {
        "model": model,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "schema", "schema": schema},
        },
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    r = await client().post("/chat/completions", json=payload)
    if r.status_code >= 400:
        raise EvrenError(f"{model} {r.status_code}: {r.text[:300]}")
    data = r.json()
    content = data["choices"][0]["message"]["content"]
    used = r.headers.get("X-Router-Model", model)
    return _loads_lenient(content), used


def _loads_lenient(text: str) -> Any:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("```", 2)[1]
        if text.lstrip().lower().startswith("json"):
            text = text.lstrip()[4:]
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # ilk { ... son } aralığını dene
        i, j = text.find("{"), text.rfind("}")
        if i >= 0 and j > i:
            return json.loads(text[i : j + 1])
        raise


async def embed(texts: list[str]) -> list[list[float]]:
    payload = {"model": config.EMBED_MODEL, "input": texts}
    r = await client().post("/embeddings", json=payload)
    if r.status_code >= 400:
        raise EvrenError(f"embeddings {r.status_code}: {r.text[:200]}")
    data = r.json()
    return [d["embedding"] for d in data["data"]]


async def health() -> bool:
    try:
        r = await client().get("/models")
        return r.status_code < 400
    except Exception as e:  # noqa
        log.warning("EVREN health failed: %s", e)
        return False
