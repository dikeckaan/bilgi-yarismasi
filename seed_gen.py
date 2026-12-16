"""Opus agent'larının ürettiği JSON dosyalarını havuza yükler.
  Dosyalar: /app/gen/<kategori>.json  (ya da <kategori>__<etiket>.json)
  Her öğe: {"difficulty","soru","secenekler":[4],"dogru":0-3,"aciklama","konu"}
  Çalıştır: docker exec bilgi-app python /app/seed_gen.py
"""
import asyncio
import glob
import json
import os
import sys

from bilgi import db, config, pool

GEN_DIR = os.getenv("GEN_DIR", "/app/gen")
DIFFS = set(config.DIFFICULTIES)


def _valid(it) -> bool:
    try:
        if not isinstance(it, dict):
            return False
        s = str(it.get("soru", "")).strip()
        ops = it.get("secenekler")
        d = it.get("dogru")
        if len(s) < 6:
            return False
        if not isinstance(ops, list) or len(ops) != 4:
            return False
        if any(not str(o).strip() for o in ops):
            return False
        if len(set(str(o).strip().lower() for o in ops)) != 4:
            return False
        if not isinstance(d, int) or d < 0 or d > 3:
            return False
        return True
    except Exception:
        return False


async def load_file(path: str) -> tuple[int, int]:
    base = os.path.basename(path)
    cat = base.split("__")[0].rsplit(".", 1)[0]
    if cat not in config.CATEGORY_KEYS:
        print(f"  ! bilinmeyen kategori, atlandı: {base} ({cat})")
        return 0, 0
    nsfw = cat in config.NSFW_CATEGORIES
    try:
        data = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        print(f"  ! {base} okunamadı: {e}")
        return 0, 0
    if isinstance(data, dict):
        data = data.get("sorular") or data.get("questions") or data.get("items") or []
    added = skipped = 0
    for it in data:
        if not _valid(it):
            skipped += 1
            continue
        diff = str(it.get("difficulty") or it.get("zorluk") or "kolay").strip().lower()
        if diff not in DIFFS:
            diff = "kolay"
        if nsfw:
            diff = "kolay"
        soru = str(it["soru"]).strip()
        h = pool._hash(soru)
        if await db.query_one("SELECT 1 FROM questions WHERE norm_hash=?", (h,)):
            skipped += 1
            continue
        qid = await db.execute(
            "INSERT OR IGNORE INTO questions(category,difficulty,subtopic,question,options,"
            "correct_index,explanation,norm_hash,embedding,model,status,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?, 'active', ?)",
            (cat, diff, str(it.get("konu", ""))[:80], soru,
             db.jdump([str(o).strip() for o in it["secenekler"]]), int(it["dogru"]),
             str(it.get("aciklama", ""))[:500], h, None, str(it.get("model", "opus-5.5")), db.now()),
        )
        if qid:
            added += 1
        else:
            skipped += 1
    print(f"  {base}: +{added} eklendi, {skipped} atlandı  -> {cat}/{diff if not nsfw else 'kolay'}")
    return added, skipped


async def main():
    await db.init()
    files = sorted(glob.glob(os.path.join(GEN_DIR, "*.json")))
    if not files:
        print(f"Dosya yok: {GEN_DIR}")
        return
    ta = ts = 0
    for p in files:
        a, s = await load_file(p)
        ta += a
        ts += s
    total = (await db.query_one("SELECT COUNT(*) n FROM questions"))["n"]
    print(f"\nTOPLAM: +{ta} eklendi, {ts} atlandı. Havuzdaki toplam soru: {total}")


if __name__ == "__main__":
    asyncio.run(main())
