"""EVREN router istemcisi (OpenAI uyumlu): sohbet + embedding."""
from __future__ import annotations
import asyncio
import json
import logging
import os
from typing import Any, Optional

import httpx

from . import config

log = logging.getLogger("bilgi.evren")

_client: Optional[httpx.AsyncClient] = None
# EVREN hesabının eşzamanlı istek sınırı (8, hesap genelinde paylaşımlı);
# altında kal + kullanıcıya pay bırak.
_sem = asyncio.Semaphore(int(os.getenv("EVREN_CONCURRENCY", "1")))


async def _post(path: str, payload: dict, attempts: int = 3) -> httpx.Response:
    """429/503'te kısa geri çekilme + tekrar. Yoğunlukta uzun beklemeyip hızlı
    pes eder (çağıran bir sonraki turda yeniden dener)."""
    delay = 1.5
    last: Optional[httpx.Response] = None
    for i in range(attempts):
        async with _sem:
            r = await client().post(path, json=payload)
        if r.status_code not in (429, 503):
            return r
        last = r
        if i < attempts - 1:
            await asyncio.sleep(delay)
            delay = min(delay * 1.6, 5.0)
    return last  # type: ignore


def client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(
            base_url=config.EVREN_BASE_URL,
            headers={"Authorization": f"Bearer {config.EVREN_TOKEN}"},
            # kısa okuma zaman aşımı: yoğun/asılı model isteği hızlı ölsün,
            # eşzamanlılık yuvasını bırakıp yedek modele düşülebilsin
            timeout=httpx.Timeout(float(os.getenv("EVREN_READ_TIMEOUT", "50")), connect=10.0),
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
    schema_mode: str = "json_schema",
) -> Any:
    """Yapılandırılmış JSON döndürür.

    schema_mode='json_schema' → strict şema (bazı modeller desteklemez).
    schema_mode='json_object' → sadece 'JSON dön' kısıtı; şekli prompt tarif eder
    (ör. evren-refuseless json_schema'da takılıyor).
    """
    if schema_mode == "json_object":
        rf: dict = {"type": "json_object"}
    else:
        rf = {"type": "json_schema", "json_schema": {"name": "schema", "schema": schema}}
    payload = {
        "model": model,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "response_format": rf,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
    }
    r = await _post("/chat/completions", payload)
    if r.status_code >= 400:
        raise EvrenError(f"{model} {r.status_code}: {r.text[:300]}")
    data = r.json()
    msg = data["choices"][0]["message"]
    content = msg.get("content")
    # bazı modeller içeriği 'content' yerine boş bırakıp başka alana koyabilir
    if not content:
        content = msg.get("reasoning_content") or ""
    if not content or not content.strip():
        raise EvrenError(f"{model}: boş yanıt")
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
    r = await _post("/embeddings", payload)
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
