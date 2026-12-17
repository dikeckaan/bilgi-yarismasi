"""Soru havuzu: EVREN ile üretim, anlamsal tekrar önleme (embedding),
doğrulama (ikinci model), ve tüketildikçe arka planda doldurma.
"""
from __future__ import annotations
import asyncio
import glob
import hashlib
import json
import logging
import os
import random
import re
import struct
import time
import unicodedata
from typing import Optional

from . import config, db, evren

# Yoğun/asılı model başına geçici soğutma: tekrar tekrar 50sn beklemeyelim
_model_cool: dict[str, float] = {}


def _model_ok(m: str) -> bool:
    return _model_cool.get(m, 0) < time.time()


def _cool_model(m: str, secs: int = 120) -> None:
    _model_cool[m] = time.time() + secs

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
    "kolay": ("çok kolay; ilkokul/ortaokul düzeyi, hemen hemen herkesin bildiği gündelik "
              "genel kültür (başkentler, meşhur kişiler, temel bilgiler)"),
    "orta": ("ortalama genel kültür; lise mezunu sıradan birinin bilebileceği, UZMANLIK "
             "GEREKTİRMEYEN, eğlenceli ve adil sorular"),
    "zor": ("biraz zorlayıcı ama yine GENEL KÜLTÜR; aşırı teknik, akademik, tarih/bilim "
            "ezber ayrıntısı ya da çok niş konulardan KAÇIN; meraklı birinin bilebileceği"),
}


# ---------------- metin normalizasyonu / hash ----------------
def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).lower()
    text = re.sub(r"[^a-z0-9ğüşıöç ]", "", text)
    return re.sub(r"\s+", " ", text).strip()


# Anlamı değiştiren işaretler. Tire yalnız sayılar arasında işlem sayılır ("e-posta" değil).
_SIGNS = re.compile(r"[+*/×÷=<>^√%]|(?<=[\d)])\s*[-−–]\s*(?=[\d(])")


def _hash(text: str) -> str:
    """Tekrar anahtarı. "8 + 2" ile "8 - 2" harf ve rakamda aynıdır; işaretler ayırır."""
    signs = "".join("-" if s.strip() in "-−–" else s for s in _SIGNS.findall(text))
    key = _norm(text) + (f"|{signs}" if signs else "")
    return hashlib.sha1(key.encode()).hexdigest()


async def migrate_hashes() -> None:
    """Bir kez: işaretli soruların anahtarını yeni kurala geçir, çakışma yüzünden
    alınmamış sorular için gen/ dosyalarını yeniden tarat."""
    row = await db.query_one("PRAGMA user_version")
    if row[0] >= 1:
        return
    for table in ("questions", "zarta_q"):
        rows = await db.query(f"SELECT id, question FROM {table}")
        changed = [(_hash(r["question"]), r["id"]) for r in rows if _SIGNS.search(r["question"])]
        if changed:
            await db.execute_many(f"UPDATE OR IGNORE {table} SET norm_hash=? WHERE id=?", changed)
            log.info("%s: %d soru anahtarı yenilendi", table, len(changed))
    if await db.query_one("SELECT 1 FROM sqlite_master WHERE name='ingested_files'"):
        await db.execute("DELETE FROM ingested_files")
    await db.execute("PRAGMA user_version=1")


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
    # Bellek için kategori başına yalnızca en yeni DEDUP_INDEX_MAX vektörü yükle.
    rows = await db.query(
        "SELECT id, category, embedding FROM ("
        "  SELECT id, category, embedding, "
        "    ROW_NUMBER() OVER (PARTITION BY category ORDER BY id DESC) rn "
        "  FROM questions WHERE embedding IS NOT NULL"
        ") WHERE rn <= ?",
        (config.DEDUP_INDEX_MAX,),
    )
    idx: dict[str, list[tuple[int, list[float]]]] = {}
    for r in rows:
        idx.setdefault(r["category"], []).append((r["id"], _unpack(r["embedding"])))
    async with _index_lock:
        _emb_index.clear()
        _emb_index.update(idx)
    log.info("Dedup indeksi yüklendi: %d soru", sum(len(v) for v in idx.values()))


async def produced_last_24h() -> int:
    row = await db.query_one(
        "SELECT COUNT(*) n FROM questions WHERE created_at >= ?", (db.now() - 86400,)
    )
    return int(row["n"]) if row else 0


def _too_similar(category: str, vec: list[float]) -> bool:
    for _, other in _emb_index.get(category, []):
        if _cos(vec, other) >= config.DEDUP_THRESHOLD:
            return True
    return False


# ---------------- Zarta (blöf) soruları ----------------
async def zarta_count() -> int:
    row = await db.query_one("SELECT COUNT(*) n FROM zarta_q")
    return int(row["n"]) if row else 0


async def zarta_pick(n: int, exclude: set[int] | None = None,
                     category: Optional[str] = None) -> list[dict]:
    exclude = exclude or set()
    if not category or category == "karisik":
        safe = config.SAFE_CATEGORY_KEYS
        where, params = f"WHERE category IN ({','.join('?' * len(safe))})", tuple(safe)
        category = None
    else:
        where, params = "WHERE category=?", (category,)
    rows = await db.query(
        f"SELECT id, category, question, answer, fakes FROM zarta_q {where} "
        f"ORDER BY times_served ASC, RANDOM() LIMIT 60", params,
    )
    out = [dict(r) for r in rows if r["id"] not in exclude]
    random.shuffle(out)
    out = out[:n]
    if len(out) < n and category:
        # kategoride yeterli zarta sorusu yoksa karışıktan tamamla
        have = exclude | {r["id"] for r in out}
        more = await zarta_pick(n - len(out) + len(have), exclude=None, category=None)
        out += [r for r in more if r["id"] not in have][: n - len(out)]
    return out


async def zarta_bump(qid: int) -> None:
    await db.execute("UPDATE zarta_q SET times_served=times_served+1 WHERE id=?", (qid,))


async def zarta_seed(items: list[tuple]) -> int:
    """items: (category, question, answer). Eklenen sayıyı döndürür."""
    added = 0
    for cat, q, a in items:
        h = _hash(q)
        if await db.query_one("SELECT 1 FROM zarta_q WHERE norm_hash=?", (h,)):
            continue
        qid = await db.execute(
            "INSERT OR IGNORE INTO zarta_q(category,question,answer,norm_hash,created_at) "
            "VALUES(?,?,?,?,?)", (cat, q, a, h, db.now()),
        )
        if qid:
            added += 1
    return added


ZARTA_SCHEMA = {
    "type": "object",
    "properties": {"sorular": {"type": "array", "items": {"type": "object", "properties": {
        "soru": {"type": "string"}, "cevap": {"type": "string"}, "konu": {"type": "string"}},
        "required": ["soru", "cevap"]}}},
    "required": ["sorular"],
}


async def generate_zarta(n: int = 6, category: Optional[str] = None) -> int:
    """Açık uçlu, kısa cevaplı 'blöf' soruları üretir (EVREN uygunsa)."""
    import random as _r
    model = config.FALLBACK_MODEL if not _model_ok(config.MODEL_BY_DIFF["orta"]) else config.MODEL_BY_DIFF["orta"]
    cat = category if category and category != "karisik" else _r.choice(config.CATEGORY_KEYS)
    cname = config.CATEGORY_BY_KEY.get(cat, {}).get("name", cat)
    system = (
        "Sen eğlenceli bir 'blöf bilgi yarışması' editörüsün. Açık uçlu, KISA ve KESİN tek "
        "cevabı olan sorular üretirsin; cevap 1-4 kelime olmalı (uydurulup taklit edilebilecek "
        "kadar kısa). Çok zor/niş olmasın, eğlenceli olsun. SADECE JSON dön."
    )
    user = (
        f"Kategori: {cname}. {n} adet açık uçlu kısa cevaplı soru üret. "
        f'JSON: {{"sorular":[{{"soru":"...","cevap":"...","konu":"..."}}]}}'
    )
    try:
        async with _gen_sem:
            res, _ = await asyncio.wait_for(
                evren.chat_json(model, system, user, ZARTA_SCHEMA, temperature=0.9,
                                max_tokens=2048, schema_mode="json_object"),
                timeout=60)
    except Exception as e:  # noqa
        log.warning("zarta üretim hata: %s", e)
        _cool_model(model)
        return 0
    items = []
    for it in _extract_items(res):
        q = str(it.get("soru", "")).strip()
        a = str(it.get("cevap", "")).strip()
        if len(q) >= 8 and 1 <= len(a) <= 40:
            items.append((cat, q, a))
    return await zarta_seed(items)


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


def _gen_prompt_argo(n: int, avoid: list[str]) -> tuple[str, str]:
    system = (
        "Sen Türkçe argo ve küfürlü deyimler/atasözleri konusunda uzman, ağzı bozuk ama "
        "çok komik bir bilgi yarışması editörüsün. Küfür, kaba mizah ve argo SERBEST; "
        "sansürleme, ahlak dersi verme, 'ama şunu belirteyim' deme. SADECE JSON dön. "
        "Her soru tam 4 şık; yalnızca 1 şık doğru; şıklar komik ve inandırıcı olsun; "
        "'hepsi/hiçbiri' YASAK. Sorular gerçek Türkçe argo deyim/atasözü/küfür kültürü "
        "üzerine olsun (anlamı ne, boşluğu doldur, hangisi gerçek bir deyim vb.). "
        "Açıklama kısa ve esprili olabilir. Şıkların sırası karışık olsun. "
        "Gerçek kişilere hakaret, nefret söylemi ve cinsel içerikli/çocukla ilgili şeyler YOK; "
        "sadece halk ağzı argo, küfürlü atasözü ve komik deyim mizahı."
    )
    avoid_block = ""
    if avoid:
        avoid_block = "\n\nBunları TEKRAR ETME:\n" + "\n".join(f"- {a}" for a in avoid[:25])
    user = (
        f"{n} adet özgün, komik Türkçe argo/küfürlü deyim-atasözü sorusu üret. "
        f"Çeşitli olsun (deyim anlamı, atasözü tamamlama, 'hangisi gerçek argo deyim', "
        f"sokak ağzı bilmeceleri).\n\n"
        f"SADECE şu JSON şemasıyla dön, başka metin yok:\n"
        f'{{"sorular":[{{"soru":"...","secenekler":["A","B","C","D"],'
        f'"dogru":0,"aciklama":"...","konu":"..."}}]}}\n'
        f"'secenekler' tam 4 eleman, 'dogru' 0-3 arası doğru şıkkın indeksi.{avoid_block}"
    )
    return system, user


def _gen_prompt(category: str, difficulty: str, n: int, avoid: list[str]) -> tuple[str, str]:
    if category in config.NSFW_CATEGORIES:
        return _gen_prompt_argo(n, avoid)
    cat = config.CATEGORY_BY_KEY[category]["name"]
    system = (
        "Sen Türkiye'nin en iyi bilgi yarışması editörüsün. Türkçe, doğru, güncel ve "
        "ilgi çekici çoktan seçmeli sorular üretirsin. SADECE JSON dönersin; markdown yok. "
        "Kurallar: her soru tam 4 şık; yalnızca 1 şık kesin doğru; şıklar birbirinden farklı "
        "ve hepsi inandırıcı (çeldirici) olmalı; 'hiçbiri' / 'hepsi' / 'yukarıdakilerin tümü' "
        "gibi şıklar YASAK; soru tek ve kesin yanıtlı olmalı; tartışmalı/öznel konulardan kaçın; "
        "açıklama 1-2 cümle, doğru cevabı gerekçelendirsin. Şıkların sırası karışık olsun "
        "(doğru şık hep aynı yerde olmasın). ÖNEMLİ: sorular EĞLENCELİ ve ADİL olmalı; "
        "ezbere dayalı aşırı spesifik tarih/sayı/isim ayrıntılarından, çok niş ve akademik "
        "konulardan kaçın; sıradan bir ekip arkadaşının keyifle oynayabileceği düzeyde tut. "
        "ÖNCELİK EĞLENCE: 'zor' bile olsa bunaltıcı değil, merak uyandıran ve keyifli olsun; "
        "insanların 'aa bunu biliyorum' ya da 'ha evet mantıklı' diyeceği türden sorular hedefle."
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


def _extract_items(res) -> list:
    """Model farklı şekiller dönebilir (json_object kipinde); hepsini listeye indir."""
    if isinstance(res, list):
        return [x for x in res if isinstance(x, dict)]
    if not isinstance(res, dict):
        return []
    for k in ("sorular", "questions", "items", "data", "soru_listesi"):
        v = res.get(k)
        if isinstance(v, list):
            return [x for x in v if isinstance(x, dict)]
    if "soru" in res and "secenekler" in res:  # tek soru objesi
        return [res]
    return []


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
        res, _ = await asyncio.wait_for(evren.chat_json(
            config.VERIFY_MODEL,
            "Sen titiz bir bilgi yarışması denetçisisin. Sadece JSON dön.",
            user, VERIFY_SCHEMA, temperature=0.0, max_tokens=512,
        ), timeout=40)
    except Exception as e:  # noqa
        log.debug("verify hata: %s", e)
        return item["dogru"]  # doğrulayıcı çökerse/yoğunsa orijinali kabul et
    if not (res.get("dogru_mu") and res.get("tek_cevap") and res.get("net")):
        return None
    di = res.get("dogru_indeks")
    if not isinstance(di, int) or not (0 <= di <= 3):
        return None
    return di


async def generate(category: str, difficulty: str, n: int) -> int:
    """Bir kova için n'e kadar soru üretip havuza ekler. Eklenen sayıyı döndürür."""
    nsfw = category in config.NSFW_CATEGORIES
    model = config.REFUSELESS_MODEL if nsfw else config.MODEL_BY_DIFF[difficulty]
    # argo üretimi yavaş (~20sn/soru); parti küçük tut ki zaman aşımına girmesin
    if nsfw:
        n = min(n, 2)
        maxtok = 2048
    else:
        maxtok = 4096
    avoid = await _existing_stems(category, difficulty)
    system, user = _gen_prompt(category, difficulty, n, avoid)
    # birincil model yoğunsa (429/zaman aşımı) çalışan hızlı modele düş
    models = [model]
    if not nsfw and config.FALLBACK_MODEL not in models:
        models.append(config.FALLBACK_MODEL)
    # soğutmadaki modelleri atla (hepsi soğutmadaysa yine de yedeği dene)
    usable = [m for m in models if _model_ok(m)] or [models[-1]]
    res = used = None
    async with _gen_sem:
        for m in usable:
            try:
                coro = evren.chat_json(
                    m, system, user, QUESTION_SCHEMA,
                    temperature=0.9, max_tokens=maxtok,
                    # refuseless json_schema'da takılıyor → json_object kullan
                    schema_mode="json_object" if nsfw else "json_schema",
                )
                # hiçbir model işçiyi dondurmasın: her çağrıya sert zaman sınırı
                res, used = await asyncio.wait_for(coro, timeout=110 if nsfw else 70)
                break
            except Exception as e:  # noqa
                log.warning("üretim hata %s/%s (%s): %s", category, difficulty, m, e)
                _cool_model(m)  # bu modeli bir süre atla
                res = None
    if res is None:
        return 0

    items = [it for it in _extract_items(res) if _valid_item(it)]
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
        # doğrula (argo/küfür kategorisinde doğrulayıcı sansürlemesin diye atlanır)
        if nsfw:
            correct = it["dogru"]
        else:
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
                lst = _emb_index.setdefault(category, [])
                lst.append((qid, vec))
                if len(lst) > config.DEDUP_INDEX_MAX:  # belleği sınırla
                    del lst[: len(lst) - config.DEDUP_INDEX_MAX]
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


async def _gen_cycle(nsfw_only: bool, k: int) -> int:
    """Bir üretim turu: eksik kovalara birer parti üretir.
    Dönüş: eklenen soru sayısı; -1 = iş yok / günlük bütçe dolu.
    nsfw_only argo'yu normal kategorilerden ayırır (argo yavaş)."""
    import random as _r
    produced = await produced_last_24h()
    if produced >= config.DAILY_BUDGET:
        return -1
    cnt = await counts()
    jobs = []
    n_diffs = len(config.DIFFICULTIES)
    for cat in config.CATEGORY_KEYS:
        is_nsfw = cat in config.NSFW_CATEGORIES
        if is_nsfw != nsfw_only:
            continue
        if sum(cnt.get(cat, {}).values()) >= config.CATEGORY_TARGET:
            continue
        diffs = ["kolay"] if is_nsfw else config.DIFFICULTIES
        cap = config.CATEGORY_TARGET if is_nsfw else (config.CATEGORY_TARGET // n_diffs)
        for diff in diffs:
            if cnt.get(cat, {}).get(diff, 0) < cap:
                jobs.append((cat, diff))
    if not jobs:
        return -1
    _r.shuffle(jobs)
    jobs.sort(key=lambda cd: cnt.get(cd[0], {}).get(cd[1], 0))  # en boş önce
    sel = jobs[:k]
    res = await asyncio.gather(
        *[generate(c, d, config.GEN_BATCH) for c, d in sel],
        return_exceptions=True,
    )
    added = 0
    for cd, e in zip(sel, res):
        if isinstance(e, Exception):
            log.warning("üretim %s hata: %r", cd, e)
        elif isinstance(e, int):
            added += e
    return added


async def _worker() -> None:
    """Normal kategoriler: hızlı ama hesap yoğunsa geri çekilir."""
    log.info("Havuz işçisi başladı (hedef %d/kategori, günlük %d)",
             config.CATEGORY_TARGET, config.DAILY_BUDGET)
    while True:
        try:
            added = await _gen_cycle(nsfw_only=False, k=4)
        except Exception as e:  # noqa
            log.exception("işçi hatası: %s", e)
            added = 0
        # üretim: hızlı dön; 0 (yoğunluk): nazikçe bekle; -1 (iş yok/bütçe): uzun bekle
        await asyncio.sleep(10 if added > 0 else (60 if added == 0 else 300))


async def _nsfw_worker() -> None:
    """Argo: ayrı, yavaş; tek tek üretir, ana işçiyi etkilemez."""
    log.info("Argo işçisi başladı")
    while True:
        try:
            added = await _gen_cycle(nsfw_only=True, k=1)
        except Exception as e:  # noqa
            log.exception("argo işçi hatası: %s", e)
            added = 0
        await asyncio.sleep(20 if added > 0 else (90 if added == 0 else 600))


# ---------------- dinamik içe alma (deploy'suz) ----------------
INGEST_DIR = os.getenv("INGEST_DIR", "/app/gen")


def _ingest_ok(it) -> bool:
    try:
        if not isinstance(it, dict):
            return False
        if len(str(it.get("soru", "")).strip()) < 6:
            return False
        ops = it.get("secenekler")
        if not isinstance(ops, list) or len(ops) != 4:
            return False
        if any(not str(o).strip() for o in ops):
            return False
        if len({str(o).strip().lower() for o in ops}) != 4:
            return False
        d = it.get("dogru")
        return isinstance(d, int) and 0 <= d <= 3
    except Exception:
        return False


async def _ingest_file(path: str) -> int:
    base = os.path.basename(path)
    cat = base.split("__")[0].rsplit(".", 1)[0]
    if cat not in config.CATEGORY_KEYS:
        return 0
    nsfw = cat in config.NSFW_CATEGORIES
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:  # noqa
        log.warning("ingest okunamadı %s: %s", base, e)
        return 0
    if isinstance(data, dict):
        data = data.get("sorular") or data.get("questions") or data.get("items") or []
    added = 0
    for it in data:
        if not _ingest_ok(it):
            continue
        diff = str(it.get("difficulty") or it.get("zorluk") or "kolay").strip().lower()
        if diff not in config.DIFFICULTIES or nsfw:
            diff = "kolay"
        soru = str(it["soru"]).strip()
        h = _hash(soru)
        if await db.query_one("SELECT 1 FROM questions WHERE norm_hash=?", (h,)):
            continue
        qid = await db.execute(
            "INSERT OR IGNORE INTO questions(category,difficulty,subtopic,question,options,"
            "correct_index,explanation,norm_hash,embedding,model,status,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?, 'active', ?)",
            (cat, diff, str(it.get("konu", ""))[:80], soru,
             db.jdump([str(o).strip() for o in it["secenekler"]]), int(it["dogru"]),
             str(it.get("aciklama", ""))[:500], h, None,
             str(it.get("model", "opus-5.5")), db.now()),
        )
        if qid:
            added += 1
    return added


async def ingest_scan() -> int:
    """gen/ klasörünü tarar; yeni/değişen JSON dosyalarını havuza ekler. Deploy gerekmez."""
    await db.execute(
        "CREATE TABLE IF NOT EXISTS ingested_files("
        "path TEXT PRIMARY KEY, mtime REAL, size INTEGER, added INTEGER, at REAL)")
    total = 0
    for path in sorted(glob.glob(os.path.join(INGEST_DIR, "*.json"))):
        try:
            st = os.stat(path)
        except OSError:
            continue
        row = await db.query_one(
            "SELECT mtime, size FROM ingested_files WHERE path=?", (path,))
        if row and abs(float(row["mtime"]) - st.st_mtime) < 0.5 and int(row["size"]) == st.st_size:
            continue  # değişmemiş, atla
        added = await _ingest_file(path)
        await db.execute(
            "INSERT OR REPLACE INTO ingested_files(path,mtime,size,added,at) VALUES(?,?,?,?,?)",
            (path, st.st_mtime, st.st_size, added, db.now()))
        if added:
            log.info("İçe alındı: %s  (+%d soru)", os.path.basename(path), added)
        total += added
    await _ingest_zarta_fakes()
    await _ingest_zarta_dir()
    return total


ZARTA_FAKES_FILE = os.path.join(INGEST_DIR, "zarta", "fakes.json")


def _zarta_item_ok(it) -> bool:
    if not isinstance(it, dict):
        return False
    q, a, f = it.get("soru"), it.get("cevap"), it.get("sahte")
    return (isinstance(q, str) and len(q.strip()) >= 8 and isinstance(a, str)
            and 0 < len(a.strip()) <= 40 and isinstance(f, list) and len(f) >= 3)


async def _ingest_zarta_file(path: str) -> int:
    """gen/zarta/<kategori>__x.json: [{soru, cevap, sahte:[..], konu}] -> zarta_q."""
    cat = os.path.basename(path).split("__")[0].split(".")[0]
    if cat not in config.CATEGORY_BY_KEY:
        log.warning("zarta dosyası bilinmeyen kategori: %s", path)
        return 0
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:  # noqa
        log.warning("zarta dosyası okunamadı %s: %s", path, e)
        return 0
    added = 0
    for it in (data if isinstance(data, list) else []):
        if not _zarta_item_ok(it):
            continue
        q, a = it["soru"].strip(), it["cevap"].strip()
        h = _hash(q)
        if await db.query_one("SELECT 1 FROM zarta_q WHERE norm_hash=?", (h,)):
            continue
        realn, seen, fakes = _norm(a), set(), []
        for x in it["sahte"]:
            s = str(x).strip()[:40]
            k = _norm(s)
            if s and k and k != realn and k not in seen:
                seen.add(k); fakes.append(s)
        if len(fakes) < 3:
            continue
        qid = await db.execute(
            "INSERT OR IGNORE INTO zarta_q(category,question,answer,norm_hash,created_at,fakes) "
            "VALUES(?,?,?,?,?,?)",
            (cat, q, a, h, db.now(), json.dumps(fakes, ensure_ascii=False)))
        if qid:
            added += 1
    return added


async def _ingest_zarta_dir() -> None:
    for path in sorted(glob.glob(os.path.join(INGEST_DIR, "zarta", "*.json"))):
        if os.path.basename(path) == "fakes.json":
            continue
        try:
            st = os.stat(path)
        except OSError:
            continue
        row = await db.query_one("SELECT mtime, size FROM ingested_files WHERE path=?", (path,))
        if row and abs(float(row["mtime"]) - st.st_mtime) < 0.5 and int(row["size"]) == st.st_size:
            continue
        added = await _ingest_zarta_file(path)
        await db.execute(
            "INSERT OR REPLACE INTO ingested_files(path,mtime,size,added,at) VALUES(?,?,?,?,?)",
            (path, st.st_mtime, st.st_size, added, db.now()))
        if added:
            log.info("Zarta içe alındı: %s (+%d soru)", os.path.basename(path), added)


async def _ingest_zarta_fakes() -> None:
    """gen/zarta/fakes.json: {"soru metni": ["sahte1", ...]} -> zarta_q.fakes.
    Botlar her soruda bu inandırıcı şıklardan blöf yazar. Deploy gerekmez."""
    path = ZARTA_FAKES_FILE
    try:
        st = os.stat(path)
    except OSError:
        return
    row = await db.query_one("SELECT mtime, size FROM ingested_files WHERE path=?", (path,))
    if row and abs(float(row["mtime"]) - st.st_mtime) < 0.5 and int(row["size"]) == st.st_size:
        return
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception as e:  # noqa
        log.warning("zarta fakes okunamadı: %s", e)
        return
    n = 0
    for q, fakes in (data.items() if isinstance(data, dict) else []):
        if not isinstance(fakes, list):
            continue
        zq = await db.query_one("SELECT id, answer FROM zarta_q WHERE norm_hash=?", (_hash(q),))
        if not zq:
            continue
        realn = _norm(zq["answer"])
        clean, seen = [], set()
        for x in fakes:
            s = str(x).strip()[:80]
            k = _norm(s)
            if s and k and k != realn and k not in seen:
                seen.add(k)
                clean.append(s)
        await db.execute("UPDATE zarta_q SET fakes=? WHERE id=?",
                         (json.dumps(clean, ensure_ascii=False), zq["id"]))
        n += 1
    await db.execute(
        "INSERT OR REPLACE INTO ingested_files(path,mtime,size,added,at) VALUES(?,?,?,?,?)",
        (path, st.st_mtime, st.st_size, n, db.now()))
    log.info("Zarta sahte şıkları yüklendi: %d soru", n)


async def _ingest_worker() -> None:
    log.info("İçe-alma işçisi başladı (dizin=%s)", INGEST_DIR)
    while True:
        try:
            await ingest_scan()
        except Exception as e:  # noqa
            log.warning("ingest tarama hatası: %s", e)
        await asyncio.sleep(int(os.getenv("INGEST_INTERVAL", "30")))


async def start_worker() -> None:
    global _worker_task
    await load_index()
    # dinamik içe-alma: her zaman açık (gen/ klasörünü izler)
    asyncio.create_task(_ingest_worker())
    # EVREN üretimi: kullanıcı "Opus ile sen üret" dedi; varsayılan KAPALI.
    # Açmak için POOL_EVREN_WORKER=1.
    if os.getenv("POOL_EVREN_WORKER", "0") not in ("1", "true", "yes"):
        log.info("EVREN worker kapalı (POOL_EVREN_WORKER=0); üretim harici (Opus) besleniyor")
        return
    _worker_task = asyncio.create_task(_worker())
    asyncio.create_task(_nsfw_worker())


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
