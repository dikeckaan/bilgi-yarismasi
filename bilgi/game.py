"""Oyun mantığı: soru seçimi, puanlama, adaptif zorluk, günün sorusu, lider tablosu."""
from __future__ import annotations
import asyncio
import datetime as dt
import json
import logging
import random
import secrets
from typing import Optional

from . import config, db, pool

log = logging.getLogger("bilgi.game")


# ---------------- soru seçimi ----------------
async def pick_questions(user_id: int, category: Optional[str], difficulty: Optional[str],
                         count: int, exclude: Optional[set[int]] = None) -> list[int]:
    """Kullanıcının görmediği, az servis edilmiş sorulardan seçer."""
    exclude = exclude or set()
    cats = [category] if category and category != "karisik" else config.SAFE_CATEGORY_KEYS
    # argo/18+ tek kovada (kolay) tutulur → zorluk filtresi uygulama
    if category and category in config.NSFW_CATEGORIES:
        diffs = config.DIFFICULTIES
    else:
        diffs = [difficulty] if difficulty and difficulty in config.DIFFICULTIES else config.DIFFICULTIES
    placeholders_c = ",".join("?" * len(cats))
    placeholders_d = ",".join("?" * len(diffs))
    rows = await db.query(
        f"SELECT q.id FROM questions q "
        f"WHERE q.status='active' AND q.category IN ({placeholders_c}) "
        f"AND q.difficulty IN ({placeholders_d}) "
        f"AND q.id NOT IN (SELECT question_id FROM seen WHERE user_id=?) "
        f"ORDER BY q.times_served ASC, RANDOM() LIMIT ?",
        (*cats, *diffs, user_id, count * 4),
    )
    ids = [r["id"] for r in rows if r["id"] not in exclude]

    if len(ids) < count:  # görülmüş sorular yalnızca eksik kalan yerleri doldursun
        rows2 = await db.query(
            f"SELECT q.id FROM questions q "
            f"WHERE q.status='active' AND q.category IN ({placeholders_c}) "
            f"AND q.difficulty IN ({placeholders_d}) "
            f"ORDER BY q.times_served ASC, RANDOM() LIMIT ?",
            (*cats, *diffs, count * 4),
        )
        for r in rows2:
            if r["id"] not in ids and r["id"] not in exclude:
                ids.append(r["id"])
                if len(ids) == count:
                    break
    random.shuffle(ids)
    # havuz azsa doldurmayı tetikle
    if category and category != "karisik" and difficulty in config.DIFFICULTIES:
        if len(ids) < config.LOW_WATER:
            pool.wake()
    return ids[:count]


async def _pick_one(user_id: int, category: Optional[str], difficulty: str,
                    exclude: set[int]) -> Optional[int]:
    ids = await pick_questions(user_id, category, difficulty, 1, exclude)
    return ids[0] if ids else None


# ---------------- oyun yaşam döngüsü ----------------
async def start_game(user_id: int, mode: str, category: Optional[str],
                     difficulty: Optional[str], count: int = None) -> dict:
    count = config.pick_count(count)
    adaptive = (mode == "adaptif") or (difficulty == "adaptif")
    gid = secrets.token_urlsafe(9)

    if adaptive:
        # ilk soru orta; sonrakiler performansa göre seçilir
        first = await _pick_one(user_id, category, "orta", set())
        qids = [first] if first else []
        start_diff = "orta"
    else:
        qids = await pick_questions(user_id, category, difficulty, count)
        start_diff = difficulty if difficulty in config.DIFFICULTIES else "orta"

    if not qids:
        return {"ok": False, "error": "Bu kategoride henüz yeterli soru yok, birazdan tekrar dene."}

    await db.execute(
        "INSERT INTO games(id,user_id,mode,category,difficulty,question_ids,idx,issued_at,"
        "created_at,cur_diff,total) VALUES(?,?,?,?,?,?,0,?,?,?,?)",
        (gid, user_id, mode, category, difficulty, db.jdump(qids), db.now(), db.now(), start_diff,
         count),
    )
    q = await _question_public(qids[0], seed=f"{gid}|{qids[0]}")
    total = count if adaptive else len(qids)
    return {"ok": True, "game_id": gid, "total": total, "index": 0,
            "question": q, "adaptive": adaptive}


def shuffle_for(options: list, correct_index: int, seed: str):
    """Şıkları deterministik biçimde karıştırır (aynı seed -> aynı sıra).
    Döndürür: (gösterilecek şıklar, gösterilen doğru indeks, sıra)."""
    order = list(range(len(options)))
    random.Random(seed).shuffle(order)
    shown = [options[i] for i in order]
    shown_correct = order.index(correct_index) if 0 <= correct_index < len(options) else 0
    return shown, shown_correct, order


async def _question_public(qid: int, seed: Optional[str] = None) -> dict:
    r = await db.query_one("SELECT * FROM questions WHERE id=?", (qid,))
    cat = config.CATEGORY_BY_KEY.get(r["category"], {})
    opts = json.loads(r["options"])
    if seed:
        opts, _, _ = shuffle_for(opts, r["correct_index"], seed)
    return {
        "id": r["id"],
        "category": r["category"],
        "category_name": cat.get("name", r["category"]),
        "category_icon": cat.get("icon", "❓"),
        "difficulty": r["difficulty"],
        "question": r["question"],
        "options": opts,
        "seconds": config.question_seconds(r["difficulty"]),
    }


def score_answer(correct: bool, elapsed: float, difficulty: str,
                 streak_now: int, mult: float = 1.0) -> dict:
    """Puan dökümü. Hız bonusu baskın: anında doğru ~3x, son saniye ~1x.
    streak_now: bu doğru dahil üst üste doğru sayısı (1,2,3...).
    mult: ekstra çarpan (ör. odada son soru 2x)."""
    if not correct:
        return {"total": 0, "base": 0, "speed": 0, "streak": 0}
    limit = config.question_seconds(difficulty)
    frac = max(0.0, 1.0 - elapsed / limit)
    base = 100
    speed = round(200 * frac)                     # 0..200 (erken bilene daha çok)
    streak_bonus = min(max(streak_now - 1, 0), 6) * 30
    dm = config.DIFF_MULT.get(difficulty, 1.0)
    total = int(round((base + speed) * dm * mult)) + streak_bonus
    return {"total": total, "base": int(round(base * dm * mult)),
            "speed": int(round(speed * dm * mult)), "streak": streak_bonus}


# Odalar gibi tek uygulama sürecinde çalışır. Aynı oyunun iki isteğini sırala.
_turn_locks = [asyncio.Lock() for _ in range(128)]


async def issue_next(user_id: int, game_id: str, index: int) -> dict:
    async with _turn_locks[hash(game_id) % len(_turn_locks)]:
        g = await db.query_one(
            "SELECT * FROM games WHERE id=? AND user_id=? AND idx=? AND finished=0",
            (game_id, user_id, index))
        if not g or index < 0:
            return {"ok": False, "error": "Soru bulunamadı."}
        qid = json.loads(g["question_ids"])[index]
        question = await _question_public(qid, seed=f"{game_id}|{qid}")
        issued = g["issued_at"]
        if issued is None:
            issued = db.now()
            await db.execute("UPDATE games SET issued_at=? WHERE id=?", (issued, game_id))
        question["seconds"] = max(0, question["seconds"] - int(db.now() - issued))
        return {"ok": True, "question": question}


async def answer(user_id: int, game_id: str, question_id: int, choice: int,
                 defer_next: bool = False) -> dict:
    async with _turn_locks[hash(game_id) % len(_turn_locks)]:
        return await _answer(user_id, game_id, question_id, choice, defer_next)


async def _answer(user_id: int, game_id: str, question_id: int, choice: int,
                  defer_next: bool) -> dict:
    g = await db.query_one("SELECT * FROM games WHERE id=? AND user_id=?", (game_id, user_id))
    if not g:
        return {"ok": False, "error": "Oyun bulunamadı."}
    if g["finished"]:
        return {"ok": False, "error": "Oyun bitti."}
    qids = json.loads(g["question_ids"])
    idx = g["idx"]
    if g["issued_at"] is None or idx >= len(qids) or qids[idx] != question_id:
        return {"ok": False, "error": "Sıra dışı cevap."}

    q = await db.query_one("SELECT * FROM questions WHERE id=?", (question_id,))
    correct_index = q["correct_index"]
    # kullanıcı şıkları karışık gördü; aynı seed ile gösterilen doğru indeksi bul
    _, shown_correct, _ = shuffle_for(json.loads(q["options"]), correct_index, f"{game_id}|{question_id}")
    elapsed = max(0, db.now() - g["issued_at"])
    is_correct = choice == shown_correct and elapsed <= config.question_seconds(q["difficulty"])
    difficulty = q["difficulty"]
    streak = g["streak"] + 1 if is_correct else 0
    sc = score_answer(is_correct, elapsed, difficulty, streak)
    delta = sc["total"]

    new_score = g["score"] + delta
    new_correct = g["correct"] + (1 if is_correct else 0)
    best_streak = max(g["best_streak"], streak)

    await db.execute(
        "UPDATE games SET score=?,correct=?,streak=?,best_streak=? WHERE id=?",
        (new_score, new_correct, streak, best_streak, game_id),
    )
    await db.execute(
        "INSERT OR IGNORE INTO seen(user_id,question_id,seen_at) VALUES(?,?,?)",
        (user_id, question_id, db.now()),
    )
    await db.execute(
        "UPDATE questions SET times_served=times_served+1, correct_count=correct_count+? WHERE id=?",
        (1 if is_correct else 0, question_id),
    )

    adaptive = (g["mode"] == "adaptif") or (g["difficulty"] == "adaptif")
    total = len(qids) if not adaptive else (g["total"] or config.QUIZ_LEN)

    # bir sonraki soru
    next_q = None
    finished = False
    next_index = idx + 1

    if adaptive:
        if next_index >= total:
            finished = True
        else:
            # zorluğu ayarla
            cur = g["cur_diff"] or "orta"
            order = ["kolay", "orta", "zor"]
            ci = order.index(cur)
            ci = min(2, ci + 1) if is_correct else max(0, ci - 1)
            nd = order[ci]
            seen_ids = set(qids)
            nid = await _pick_one(user_id, g["category"], nd, seen_ids)
            if nid is None:  # o zorlukta kalmadıysa herhangi birinden
                nid = await _pick_one(user_id, g["category"], None, seen_ids)
            if nid is None:
                finished = True
            else:
                qids.append(nid)
                await db.execute(
                    "UPDATE games SET question_ids=?, idx=?, issued_at=?, cur_diff=? WHERE id=?",
                    (db.jdump(qids), next_index, None if defer_next else db.now(), nd, game_id),
                )
                next_q = None if defer_next else await _question_public(nid, seed=f"{game_id}|{nid}")
    else:
        if next_index >= len(qids):
            finished = True
        else:
            await db.execute(
                "UPDATE games SET idx=?, issued_at=? WHERE id=?",
                (next_index, None if defer_next else db.now(), game_id),
            )
            nid2 = qids[next_index]
            next_q = None if defer_next else await _question_public(nid2, seed=f"{game_id}|{nid2}")

    result = {
        "ok": True,
        "correct": is_correct,
        "correct_index": shown_correct,
        "explanation": q["explanation"],
        "score_delta": delta,
        "breakdown": sc,
        "total_score": new_score,
        "streak": streak,
        "index": next_index,
        "total": total,
        "finished": finished,
    }
    if next_q:
        result["question"] = next_q
    if finished:
        await db.execute("UPDATE games SET finished=1 WHERE id=?", (game_id,))
        if g["mode"] == "gunluk":
            await db.execute(
                "INSERT OR IGNORE INTO daily_results(day,user_id,score,correct,created_at) "
                "VALUES(date(?, 'unixepoch','+3 hours'),?,?,?,?)",
                (g["created_at"], user_id, new_score, new_correct, db.now()),
            )
        result["summary"] = {
            "score": new_score, "correct": new_correct,
            "total": idx + 1, "best_streak": best_streak,
        }
    return result


# ---------------- günün sorusu ----------------
async def daily_set() -> list[int]:
    day = dt.datetime.now(dt.timezone(dt.timedelta(hours=3))).date().isoformat()  # Türkiye günü
    row = await db.query_one("SELECT question_ids FROM daily WHERE day=?", (day,))
    if row:
        return json.loads(row["question_ids"])
    # günü tohumdan sabit seç (herkes aynı 10 soru)
    rnd = random.Random(day)
    rows = await db.query(
        f"SELECT id FROM questions WHERE status='active' AND category IN "
        f"({','.join('?' * len(config.SAFE_CATEGORY_KEYS))}) ORDER BY id",
        tuple(config.SAFE_CATEGORY_KEYS),
    )
    ids = [r["id"] for r in rows]
    if len(ids) < config.QUIZ_LEN:
        return []
    chosen = rnd.sample(ids, config.QUIZ_LEN)
    await db.execute("INSERT OR IGNORE INTO daily(day,question_ids) VALUES(?,?)",
                     (day, db.jdump(chosen)))
    return chosen


# ---------------- lider tablosu & profil ----------------
async def leaderboard(scope: str = "all", limit: int = 20, category: str = "karisik") -> list[dict]:
    where = "WHERE g.finished=1 AND g.mode IN ('solo','adaptif')"
    params = []
    if category == "karisik":
        where += " AND (g.category IS NULL OR g.category IN ('','karisik'))"
    else:
        where += " AND g.category=?"
        params.append(category)
    if scope == "week":
        where += " AND g.created_at >= ?"
        params.append(db.now() - 7 * 86400)
    rows = await db.query(
        f"SELECT u.id, u.nickname, u.avatar, SUM(g.score) pts, COUNT(*) games, "
        f"SUM(g.correct) corr, SUM(json_array_length(g.question_ids)) tot "
        f"FROM games g JOIN users u ON u.id=g.user_id {where} "
        f"GROUP BY u.id ORDER BY pts DESC, u.id LIMIT ?", (*params, limit),
    )
    out = []
    for i, r in enumerate(rows):
        acc = round(100 * (r["corr"] or 0) / (r["tot"] or 1))
        out.append({"rank": i + 1, "nickname": r["nickname"], "avatar": r["avatar"],
                    "points": r["pts"] or 0, "games": r["games"], "accuracy": acc})
    return out


async def profile(user_id: int) -> dict:
    u = await db.query_one("SELECT * FROM users WHERE id=?", (user_id,))
    if not u:
        return {}
    agg = await db.query_one(
        "SELECT COUNT(*) games, COALESCE(SUM(score),0) pts, COALESCE(SUM(correct),0) corr, "
        "COALESCE(SUM(json_array_length(question_ids)),0) tot, COALESCE(MAX(best_streak),0) bs "
        "FROM games WHERE user_id=? AND finished=1", (user_id,),
    )
    bycat = await db.query(
        "SELECT category, COUNT(*) n, COALESCE(SUM(correct),0) corr, "
        "COALESCE(SUM(json_array_length(question_ids)),0) tot FROM games "
        "WHERE user_id=? AND finished=1 AND category IS NOT NULL GROUP BY category", (user_id,),
    )
    # sıralama
    rank_row = await db.query_one(
        "SELECT COUNT(*)+1 r FROM (SELECT user_id, SUM(score) s FROM games WHERE finished=1 AND mode IN ('solo','adaptif') "
        "GROUP BY user_id HAVING s > (SELECT COALESCE(SUM(score),0) FROM games "
        "WHERE finished=1 AND mode IN ('solo','adaptif') AND user_id=?))", (user_id,),
    )
    cats = {}
    for r in bycat:
        cats[r["category"]] = {
            "name": config.CATEGORY_BY_KEY.get(r["category"], {}).get("name", r["category"]),
            "icon": config.CATEGORY_BY_KEY.get(r["category"], {}).get("icon", "❓"),
            "games": r["n"],
            "accuracy": round(100 * (r["corr"] or 0) / (r["tot"] or 1)),
        }
    return {
        "id": u["id"], "nickname": u["nickname"], "avatar": u["avatar"], "email": u["email"],
        "has_pin": bool(u["pin_hash"]),
        "games": agg["games"], "points": agg["pts"],
        "accuracy": round(100 * (agg["corr"] or 0) / (agg["tot"] or 1)),
        "best_streak": agg["bs"], "rank": rank_row["r"] if rank_row else None,
        "categories": cats,
        "badges": _badges(agg, cats),
    }


def _badges(agg, cats) -> list[dict]:
    b = []
    if agg["games"] >= 1:
        b.append({"icon": "🎮", "name": "İlk Oyun"})
    if agg["games"] >= 10:
        b.append({"icon": "🔥", "name": "Düzenli Oyuncu"})
    if agg["pts"] >= 5000:
        b.append({"icon": "💎", "name": "5K Kulübü"})
    if agg["bs"] >= 5:
        b.append({"icon": "⚡", "name": "5'li Seri"})
    if agg["bs"] >= 10:
        b.append({"icon": "🌟", "name": "10'lu Seri"})
    if any(c["accuracy"] >= 80 and c["games"] >= 3 for c in cats.values()):
        b.append({"icon": "🎯", "name": "Keskin Nişancı"})
    return b
