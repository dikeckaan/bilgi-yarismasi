"""Soru havuzu: EVREN ile üretim, anlamsal tekrar önleme (embedding),
doğrulama (ikinci model), ve tüketildikçe arka planda doldurma.
"""
from __future__ import annotations
import asyncio
import hashlib
import logging
import re
import struct
import unicodedata
from typing import Optional

from . import config, db, evren

log = logging.getLogger("bilgi.pool")

# kategori -> [(qid, vektör(list[float]))] bellek içi indeks (dedup için)
_emb_index: dict[str, list[tuple[int, list[float]]]] = {}
_index_lock = asyncio.Lock()
_gen_sem = asyncio.Semaphore(config.GEN_CONCURRENCY)
_bucket_locks: dict[str, asyncio.Lock] = {}

QUESTION_SCHEMA = {
    "type": "object",
    "properties": {
        "sorular": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "soru": {"type": "string"},
                    "secenekler": {"type": "array", "items": {"type": "string"},
                                   "minItems": 4, "maxItems": 4},
                    "dogru": {"type": "integer", "minimum": 0, "maximum": 3},
                    "aciklama": {"type": "string"},
                    "konu": {"type": "string"},
                },
                "required": ["soru", "secenekler", "dogru", "aciklama", "konu"],
            },
        }
    },
    "required": ["sorular"],
}

VERIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "dogru_mu": {"type": "boolean"},
        "dogru_indeks": {"type": "integer", "minimum": 0, "maximum": 3},
        "tek_cevap": {"type": "boolean"},
        "net": {"type": "boolean"},
    },
    "required": ["dogru_mu", "dogru_indeks", "tek_cevap", "net"],
}

DIFF_DESC = {
    "kolay": "ortaokul seviyesinde, çoğu kişinin bilebileceği temel sorular",
    "orta": "lise/üniversite seviyesinde, biraz düşündüren sorular",
    "zor": "uzmanlık ve ince ayrıntı gerektiren, çoğu kişinin zorlanacağı sorular",
}


# ---------------- metin normalizasyonu / hash ----------------
def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).lower()
    text = re.sub(r"[^a-z0-9ğüşıöç ]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def _hash(text: str) -> str:
    return hashlib.sha1(_norm(text).encode()).hexdigest()


def _pack(vec: list[float]) -> bytes:
    return struct.pack(f"{len(vec)}f", *vec)


def _unpack(blob: bytes) -> list[float]:
    return list(struct.unpack(f"{len(blob) // 4}f", blob))


def _cos(a: list[float], b: list[float]) -> float:
    s = sa = sb = 0.0
    for x, y in zip(a, b):
        s += x * y
        sa += x * x
        sb += y * y
    if sa == 0 or sb == 0:
        return 0.0
    return s / ((sa ** 0.5) * (sb ** 0.5))


# ---------------- bellek indeksi ----------------
async def load_index() -> None:
    rows = await db.query(
        "SELECT id, category, embedding FROM questions WHERE embedding IS NOT NULL"
    )
    idx: dict[str, list[tuple[int, list[float]]]] = {}
    for r in rows:
        idx.setdefault(r["category"], []).append((r["id"], _unpack(r["embedding"])))
    async with _index_lock:
        _emb_index.clear()
        _emb_index.update(idx)
    log.info("Dedup indeksi yüklendi: %d soru", sum(len(v) for v in idx.values()))


def _too_similar(category: str, vec: list[float]) -> bool:
    for _, other in _emb_index.get(category, []):
        if _cos(vec, other) >= config.DEDUP_THRESHOLD:
            return True
    return False


# ---------------- sayım ----------------
async def bucket_count(category: str, difficulty: str) -> int:
    row = await db.query_one(
        "SELECT COUNT(*) c FROM questions WHERE category=? AND difficulty=? AND status='active'",
        (category, difficulty),
    )
    return row["c"] if row else 0


async def counts() -> dict:
    rows = await db.query(
        "SELECT category, difficulty, COUNT(*) c FROM questions "
        "WHERE status='active' GROUP BY category, difficulty"
    )
    out: dict[str, dict[str, int]] = {}
    for r in rows:
        out.setdefault(r["category"], {})[r["difficulty"]] = r["c"]
    return out


# ---------------- üretim ----------------
async def _existing_stems(category: str, difficulty: str, limit: int = 25) -> list[str]:
    rows = await db.query(
        "SELECT question FROM questions WHERE category=? AND difficulty=? "
        "ORDER BY RANDOM() LIMIT ?",
        (category, difficulty, limit),
    )
    return [r["question"] for r in rows]


def _gen_prompt(category: str, difficulty: str, n: int, avoid: list[str]) -> tuple[str, str]:
    cat = config.CATEGORY_BY_KEY[category]["name"]
    system = (
        "Sen Türkiye'nin en iyi bilgi yarışması editörüsün. Türkçe, doğru, güncel ve "
        "ilgi çekici çoktan seçmeli sorular üretirsin. SADECE JSON dönersin; markdown yok. "
        "Kurallar: her soru tam 4 şık; yalnızca 1 şık kesin doğru; şıklar birbirinden farklı "
        "ve hepsi inandırıcı (çeldirici) olmalı; 'hiçbiri' / 'hepsi' / 'yukarıdakilerin tümü' "
        "gibi şıklar YASAK; soru tek ve kesin yanıtlı olmalı; tartışmalı/öznel konulardan kaçın; "
        "açıklama 1-2 cümle, doğru cevabı gerekçelendirsin. Şıkların sırası karışık olsun "
        "(doğru şık hep aynı yerde olmasın)."
    )
    avoid_block = ""
    if avoid:
        joined = "\n".join(f"- {a}" for a in avoid[:25])
        avoid_block = (
            "\n\nAşağıdaki sorular HAVUZDA ZATEN VAR. Bunları ve çok benzerlerini ("
            "aynı olgu/aynı cevap) TEKRAR ETME, farklı alt konulara geç:\n" + joined
        )
    user = (
        f"Kategori: {cat}\nZorluk: {difficulty} ({DIFF_DESC[difficulty]})\n"
        f"{n} adet özgün soru üret. Alt konuları çeşitlendir; aynı kişi/olay/kavram etrafında "
        f"yığılma. 'konu' alanına sorunun alt başlığını yaz. 'dogru' şıkkın 0-3 arası indeksidir."
        f"{avoid_block}"
    )
    return system, user


def _valid_item(it: dict) -> bool:
    opts = it.get("secenekler")
    if not isinstance(opts, list) or len(opts) != 4:
        return False
    if len({_norm(str(o)) for o in opts}) != 4:
        return False
    if any(not str(o).strip() for o in opts):
        return False
    d = it.get("dogru")
    if not isinstance(d, int) or not (0 <= d <= 3):
        return False
    q = str(it.get("soru", "")).strip()
    if len(q) < 8:
        return False
    low = " ".join(str(o).lower() for o in opts)
    if any(b in low for b in ("hiçbiri", "hepsi", "yukarıdaki")):
        return False
    return True


async def _verify(item: dict, category: str) -> Optional[int]:
    """İkinci modelle doğrula. Doğru indeksi döndürür ya da None (reddet)."""
    if not config.VERIFY_ENABLED:
        return item["dogru"]
    opts = "\n".join(f"{i}: {o}" for i, o in enumerate(item["secenekler"]))
    user = (
        f"Soru: {item['soru']}\nŞıklar:\n{opts}\n\n"
        "Bu çoktan seçmeli sorunun TEK ve kesin doğru şıkkının indeksini belirle. "
        "dogru_mu: soru olgusal ve çözülebilir mi? tek_cevap: yalnızca bir şık mı doğru? "
        "net: soru belirsizlik içermiyor mu?"
    )
    try:
        res, _ = await evren.chat_json(
            config.VERIFY_MODEL,
            "Sen titiz bir bilgi yarışması denetçisisin. Sadece JSON dön.",
            user, VERIFY_SCHEMA, temperature=0.0, max_tokens=512,
        )
    except Exception as e:  # noqa
        log.debug("verify hata: %s", e)
        return item["dogru"]  # doğrulayıcı çökerse orijinali kabul et
    if not (res.get("dogru_mu") and res.get("tek_cevap") and res.get("net")):
        return None
    di = res.get("dogru_indeks")
    if not isinstance(di, int) or not (0 <= di <= 3):
        return None
    return di


async def generate(category: str, difficulty: str, n: int) -> int:
    """Bir kova için n'e kadar soru üretip havuza ekler. Eklenen sayıyı döndürür."""
    model = config.MODEL_BY_DIFF[difficulty]
    avoid = await _existing_stems(category, difficulty)
    system, user = _gen_prompt(category, difficulty, n, avoid)
    async with _gen_sem:
        try:
            res, used = await evren.chat_json(
                model, system, user, QUESTION_SCHEMA,
                temperature=0.9, max_tokens=4096,
            )
        except Exception as e:  # noqa
            log.warning("üretim hata %s/%s: %s", category, difficulty, e)
            return 0

    items = [it for it in res.get("sorular", []) if _valid_item(it)]
    if not items:
        return 0

    # embedding'leri toplu al
    try:
        vecs = await evren.embed([it["soru"] for it in items])
    except Exception as e:  # noqa
        log.warning("embedding hata: %s", e)
        vecs = [None] * len(items)

    added = 0
    for it, vec in zip(items, vecs):
        h = _hash(it["soru"])
        # exact dup
        exists = await db.query_one("SELECT 1 FROM questions WHERE norm_hash=?", (h,))
        if exists:
            continue
        # semantic dup
        if vec is not None:
            async with _index_lock:
                if _too_similar(category, vec):
                    continue
        # doğrula
        correct = await _verify(it, category)
        if correct is None:
            continue
        qid = await db.execute(
            "INSERT OR IGNORE INTO questions(category,difficulty,subtopic,question,options,"
            "correct_index,explanation,norm_hash,embedding,model,status,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?, 'active', ?)",
            (category, difficulty, str(it.get("konu", ""))[:80], it["soru"],
             db.jdump(it["secenekler"]), correct, str(it.get("aciklama", ""))[:500],
             h, _pack(vec) if vec is not None else None, used, db.now()),
        )
        if qid and vec is not None:
            async with _index_lock:
                _emb_index.setdefault(category, []).append((qid, vec))
        if qid:
            added += 1
    if added:
        log.info("Havuz +%d  %s/%s (model=%s)", added, category, difficulty, used)
    return added


async def ensure_bucket(category: str, difficulty: str, target: int) -> None:
    key = f"{category}/{difficulty}"
    lock = _bucket_locks.setdefault(key, asyncio.Lock())
    if lock.locked():
        return
    async with lock:
        tries = 0
        while await bucket_count(category, difficulty) < target and tries < 6:
            got = await generate(category, difficulty, config.GEN_BATCH)
            tries += 1
            if got == 0:
                break


# ---------------- arka plan işçisi ----------------
_worker_task: Optional[asyncio.Task] = None
_wake = asyncio.Event()


def wake() -> None:
    _wake.set()


async def _worker() -> None:
    log.info("Havuz işçisi başladı")
    while True:
        try:
            cnt = await counts()
            jobs = []
            for cat in config.CATEGORY_KEYS:
                for diff in config.DIFFICULTIES:
                    have = cnt.get(cat, {}).get(diff, 0)
                    if have < config.LOW_WATER:
                        jobs.append((cat, diff))
            # en boş kovalar önce
            jobs.sort(key=lambda cd: cnt.get(cd[0], {}).get(cd[1], 0))
            if jobs:
                await asyncio.gather(
                    *[ensure_bucket(c, d, config.HIGH_WATER) for c, d in jobs[:6]]
                )
        except Exception as e:  # noqa
            log.exception("işçi hatası: %s", e)
        try:
            await asyncio.wait_for(_wake.wait(), timeout=30)
        except asyncio.TimeoutError:
            pass
        _wake.clear()


async def start_worker() -> None:
    global _worker_task
    await load_index()
    _worker_task = asyncio.create_task(_worker())


async def seed_initial() -> None:
    """İlk açılışta hızlı bir tohum: her kategoride 'kolay' birkaç soru."""
    cnt = await counts()
    total = sum(sum(d.values()) for d in cnt.values())
    if total >= len(config.CATEGORY_KEYS):  # zaten tohumlanmış
        return
    log.info("İlk tohum üretiliyor...")
    # önce birkaç popüler kategoriyi oynanabilir hale getir
    first = ["genel-kultur", "tarih", "bilim", "cografya", "spor", "sinema-dizi"]
    await asyncio.gather(*[generate(c, "kolay", config.GEN_BATCH) for c in first])
    wake()
