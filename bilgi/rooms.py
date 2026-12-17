"""Canlı çok oyunculu odalar (Kahoot tarzı), WebSocket üzerinden.

Ekip arkadaşları bir oda kodu etrafında aynı soruları eşzamanlı yanıtlar,
oyun sonunda odanın sıralamasını görür.
"""
from __future__ import annotations
import asyncio
import json
import logging
import math
import random
import re
import secrets
import string
import time
from dataclasses import dataclass, field
from typing import Optional

from fastapi import WebSocket

from . import config, db, pool, game, wordcodes

log = logging.getLogger("bilgi.rooms")

# --- Zarta cevap eşleştirme: "KIRK"=="kırk", "%70"=="Yaklaşık %70", "sekiz"=="8" ---
_Z_FILLER = {"yaklasik", "yaklaşık", "civari", "civarı", "kadar", "tam", "olarak", "ortalama"}
_Z_NUMWORDS = {"sifir": "0", "bir": "1", "iki": "2", "uc": "3", "dort": "4", "bes": "5", "alti": "6",
               "yedi": "7", "sekiz": "8", "dokuz": "9", "on": "10", "yirmi": "20", "otuz": "30",
               "kirk": "40", "elli": "50", "altmis": "60", "yetmis": "70", "seksen": "80",
               "doksan": "90", "yuz": "100", "bin": "1000"}


def _zkey(s: str) -> str:
    import unicodedata
    s = str(s or "").replace("İ", "i").replace("I", "i").lower().replace("ı", "i")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    toks = [t for t in s.split() if t not in _Z_FILLER]
    if len(toks) == 1 and toks[0] in _Z_NUMWORDS:
        toks = [_Z_NUMWORDS[toks[0]]]
    return " ".join(toks)


def zarta_same(a: str, b: str) -> bool:
    """İki zarta cevabı aynı mı? (büyük/küçük, Türkçe I, dolgu kelime, sayı eşdeğeri)"""
    ka, kb = _zkey(a), _zkey(b)
    if not ka or not kb:
        return False
    if ka == kb:
        return True
    da, db_ = re.sub(r"\D", "", ka), re.sub(r"\D", "", kb)
    return bool(da) and da == db_


@dataclass
class Player:
    uid: int
    nickname: str
    avatar: str
    ws: Optional[WebSocket] = None
    score: int = 0
    streak: int = 0
    answered: bool = False
    last_choice: int = -1
    last_correct: bool = False
    last_time: float = 999.0
    last_points: int = 0
    connected: bool = True
    is_bot: bool = False
    skill: float = 0.6   # bot: doğru bilme olasılığı tabanı
    # zarta
    fake: str = ""
    voted: int = -1


@dataclass
class Room:
    code: str
    host_uid: int
    category: Optional[str]
    difficulty: Optional[str]
    count: int
    mode: str = "klasik"  # klasik | zarta
    players: dict[int, Player] = field(default_factory=dict)
    state: str = "lobby"  # lobby | playing | ended
    qids: list[int] = field(default_factory=list)
    idx: int = -1
    q_started: float = 0.0
    cur_correct: int = 0       # bu soruda GÖSTERİLEN sıradaki doğru indeks (karışık)
    task: Optional[asyncio.Task] = None
    standings: list[dict] = field(default_factory=list)
    empty_since: float = 0.0  # herkesin düştüğü an (grace süresi için)
    host_task: Optional[asyncio.Task] = None
    # zarta durumu
    z_phase: str = ""            # write | vote | result
    z_screen: dict = field(default_factory=dict)
    z_question: dict = field(default_factory=dict)
    z_options: list = field(default_factory=list)   # [{id,text}]
    z_real_oid: int = -1
    z_owners: dict = field(default_factory=dict)     # oid -> [uid]
    z_total: int = 0


def bot_delay(seconds: int, maximum: float) -> float:
    # Çok kısa özel sürelerde bile botlar son saniyeyi beklemesin.
    upper = min(maximum, seconds * 0.65)
    return random.uniform(upper * 0.35, upper)


class RoomManager:
    def __init__(self) -> None:
        self.rooms: dict[str, Room] = {}

    def _new_code(self) -> str:
        # telaffuzu kolay, Türkçe özel karakter içermeyen kelime havuzundan
        pool = [w for w in wordcodes.WORDS if w not in self.rooms]
        if pool:
            return random.choice(pool)
        # havuz tükendiyse (çok fazla aktif oda) kelime + sayı
        while True:
            code = random.choice(wordcodes.WORDS) + str(random.randint(2, 99))
            if code not in self.rooms:
                return code

    def create(self, host_uid: int, category, difficulty, count, mode="klasik") -> Room:
        self.cleanup()
        code = self._new_code()
        room = Room(code=code, host_uid=host_uid, category=category,
                    difficulty=difficulty, count=config.pick_count(count), mode=mode)
        self.rooms[code] = room
        pool.wake()
        return room

    def get(self, code: str) -> Optional[Room]:
        return self.rooms.get(code.upper())

    # ---------------- botlar ----------------
    BOT_NAMES = ["Zeki Bot", "Bilgiç Banu", "Profesör Pat", "Hızlı Hasan", "Ukala Umut",
                 "Çılgın Çiğdem", "Kurnaz Kerem", "Afacan Ayşe", "Deli Dumrul", "Megabyte Mert",
                 "Terminatör Taner", "Fısıltı Feyza", "Blöfçü Burak", "Şanslı Şebnem", "Atmasyon Atıf",
                 "Robo Rıza", "Dâhi Derya", "Palavra Pelin", "Keskin Kaya", "Düşün Dilara"]
    BOT_AVATARS = ["🤖", "👾", "🦾", "🧠", "🐱‍💻", "🤡", "🎓", "🦉", "🐙", "🧙"]

    def add_bot(self, room: Room) -> Optional["Player"]:
        bots = [p for p in room.players.values() if p.is_bot]
        if len(bots) >= 8 or len(room.players) >= 12:
            return None
        used = {p.nickname for p in room.players.values()}
        names = [n for n in self.BOT_NAMES if n not in used] or self.BOT_NAMES
        uid = min([p.uid for p in room.players.values() if p.is_bot] + [0]) - 1
        bot = Player(uid=uid, nickname=random.choice(names),
                     avatar=random.choice(self.BOT_AVATARS),
                     is_bot=True, skill=round(random.uniform(0.45, 0.82), 2))
        room.players[uid] = bot
        return bot

    def remove_bot(self, room: Room) -> bool:
        bots = [p for p in room.players.values() if p.is_bot]
        if not bots:
            return False
        victim = max(bots, key=lambda p: p.uid)  # en son eklenen (uid'si en büyük, 0'a yakın)
        del room.players[victim.uid]
        return True

    def _bot_choice(self, correct: int, skill: float, difficulty: str) -> int:
        """Bot doğru şıkkı seçer mi? Zorluğa göre ayarlı olasılık."""
        adj = {"kolay": 0.12, "orta": 0.0, "zor": -0.15}.get(difficulty, 0.0)
        p = max(0.1, min(0.95, skill + adj))
        if random.random() < p:
            return correct
        return random.choice([i for i in range(4) if i != correct])

    def _schedule_bot_answers(self, room: Room, idx: int, correct: int,
                              difficulty: str, seconds: int) -> None:
        for p in list(room.players.values()):
            if not p.is_bot:
                continue
            delay = bot_delay(seconds, 5)
            asyncio.create_task(self._bot_answer_later(room, p.uid, idx, correct, difficulty, delay))

    async def _bot_answer_later(self, room: Room, uid: int, idx: int,
                                correct: int, difficulty: str, delay: float) -> None:
        try:
            await asyncio.sleep(delay)
            if room.state != "playing" or room.idx != idx:
                return
            p = room.players.get(uid)
            if not p or p.answered:
                return
            await self.submit(room, uid, self._bot_choice(correct, p.skill, difficulty))
        except asyncio.CancelledError:
            pass
        except Exception:  # noqa
            log.exception("bot cevap hatası")

    # --- zarta botları ---
    _BOT_FILLERS = ["Bilmiyorum valla", "Mavi", "Patates", "Kırk iki", "Atmasyon",
                    "Yok öyle bir şey", "Pes", "Hiçbiri", "Efsane", "Gizli"]

    def _schedule_bot_fakes(self, room: Room, idx: int, realn: str, botpool: list) -> None:
        for p in list(room.players.values()):
            if not p.is_bot:
                continue
            delay = bot_delay(config.ZARTA_WRITE_SECONDS, 4)
            asyncio.create_task(self._bot_fake_later(room, p.uid, idx, realn, botpool, delay))

    async def _bot_fake_later(self, room: Room, uid: int, idx: int, realn: str,
                              botpool: list, delay: float) -> None:
        try:
            await asyncio.sleep(delay)
            if room.mode != "zarta" or room.z_phase != "write" or room.idx != idx:
                return
            p = room.players.get(uid)
            if not p or p.fake:
                return
            # önce bu soruya özel hazır inandırıcı şıklar; yetmezse diğer cevaplar/dolgu
            own = []
            try:
                own = json.loads((room.z_question or {}).get("fakes") or "[]")
            except Exception:  # noqa
                own = []
            random.shuffle(own)
            rest = list(botpool) + self._BOT_FILLERS
            random.shuffle(rest)
            cands = own + rest
            used = {_zkey(pp.fake) for pp in room.players.values() if pp.fake}
            real_ans = (room.z_question or {}).get("answer", "")
            for c in cands:
                cn = _zkey(c)
                if not cn or zarta_same(c, real_ans) or cn in used:
                    continue
                p.fake = str(c)[:80]
                break
            if not p.fake:
                return
            act = [pp for pp in room.players.values() if pp.connected]
            await self.broadcast(room, {"type": "z_progress", "phase": "write",
                "count": sum(1 for pp in act if pp.fake), "total": len(act)})
        except Exception:  # noqa
            log.exception("bot sahte cevap hatası")

    def _schedule_bot_votes(self, room: Room, idx: int, real_oid: int) -> None:
        for p in list(room.players.values()):
            if not p.is_bot:
                continue
            delay = bot_delay(config.ZARTA_VOTE_SECONDS, 3)
            asyncio.create_task(self._bot_vote_later(room, p.uid, idx, real_oid, delay))

    async def _bot_vote_later(self, room: Room, uid: int, idx: int,
                              real_oid: int, delay: float) -> None:
        try:
            await asyncio.sleep(delay)
            if room.mode != "zarta" or room.z_phase != "vote" or room.idx != idx:
                return
            p = room.players.get(uid)
            if not p or p.voted >= 0:
                return
            own = -1
            for oid, us in room.z_owners.items():
                if uid in us:
                    own = oid
                    break
            choices = [o["id"] for o in room.z_options if o["id"] != own]
            if not choices:
                return
            if random.random() < max(0.15, min(0.9, p.skill)) and real_oid in choices:
                pick = real_oid
            else:
                wrong = [c for c in choices if c != real_oid] or choices
                pick = random.choice(wrong)
            p.voted = pick
            act = [pp for pp in room.players.values() if pp.connected]
            await self.broadcast(room, {"type": "z_progress", "phase": "vote",
                "count": sum(1 for pp in act if pp.voted >= 0), "total": len(act)})
        except Exception:  # noqa
            log.exception("bot oy hatası")

    async def broadcast(self, room: Room, msg: dict) -> None:
        dead = []
        for p in list(room.players.values()):
            if p.ws is None:
                continue
            try:
                await p.ws.send_text(json.dumps(msg, ensure_ascii=False))
            except Exception:
                dead.append(p.uid)
        for uid in dead:
            if uid in room.players:
                room.players[uid].connected = False
                room.players[uid].ws = None

    def lobby_state(self, room: Room) -> dict:
        return {
            "type": "lobby",
            "code": room.code,
            "state": room.state,
            "host": room.host_uid,
            "mode": room.mode,
            "category": room.category,
            "difficulty": room.difficulty,
            "count": room.count,
            "players": [
                {"uid": p.uid, "nickname": p.nickname, "avatar": p.avatar,
                 "score": p.score, "connected": p.connected, "is_bot": p.is_bot}
                for p in room.players.values()
            ],
        }

    @staticmethod
    def final_standings(room: Room) -> list[dict]:
        rows = []
        previous = None
        rank = 0
        for index, player in enumerate(sorted(room.players.values(), key=lambda p: -p.score), 1):
            if player.score != previous:
                rank = index
                previous = player.score
            rows.append({"uid": player.uid, "nickname": player.nickname,
                         "avatar": player.avatar, "points": player.score, "rank": rank})
        return rows

    async def finish(self, room: Room) -> None:
        room.state = "ended"
        room.standings = self.final_standings(room)
        for player in list(room.players.values()):
            if player.ws is None:
                continue
            try:
                await player.ws.send_json({"type": "end", "score": player.score, "standings": room.standings})
            except Exception:
                log.debug("Oyun sonu iletilemedi", exc_info=True)

    async def _prepare_questions(self, room: Room) -> list[int]:
        cats = ([room.category] if room.category and room.category != "karisik"
                else config.SAFE_CATEGORY_KEYS)
        # 18+ sorular tek zorlukta tutulur; tek kişilik oyundaki gibi süzgeç uygulama
        diffs = ([room.difficulty] if room.difficulty in config.DIFFICULTIES
                 and room.category not in config.NSFW_CATEGORIES
                 else config.DIFFICULTIES)
        pc = ",".join("?" * len(cats))
        pd = ",".join("?" * len(diffs))
        rows = await db.query(
            f"SELECT id FROM questions WHERE status='active' AND category IN ({pc}) "
            f"AND difficulty IN ({pd}) ORDER BY times_served ASC, RANDOM() LIMIT ?",
            (*cats, *diffs, room.count * 3),
        )
        ids = [r["id"] for r in rows]
        random.shuffle(ids)
        pinned = self._take_pin(room.category)
        if pinned is not None:
            ids = [pinned] + [i for i in ids if i != pinned]
        return ids[: room.count]

    @staticmethod
    def _take_pin(category) -> Optional[int]:
        """data/pin_first.json {"kategori": soru_id} (klasik) veya
        {"zortlama:kategori": zarta_q id}: o kategoride açılan ilk odanın ilk sorusu
        bu olur; kullanılınca kayıt silinir (tek seferlik)."""
        path = config.DATA_DIR / "pin_first.json"
        try:
            pins = json.loads(path.read_text(encoding="utf-8"))
            qid = pins.pop(category, None)
            if qid is None:
                return None
            if pins:
                path.write_text(json.dumps(pins), encoding="utf-8")
            else:
                path.unlink()
            return int(qid)
        except FileNotFoundError:
            return None
        except Exception:
            log.warning("pin_first.json okunamadı", exc_info=True)
            return None

    async def start(self, room: Room) -> None:
        if room.state == "playing":
            return
        room.state = "playing"
        room.idx = -1
        room.z_phase = ""
        room.q_started = 0.0
        for p in room.players.values():
            p.score = 0
            p.streak = 0
        if room.mode == "zarta":
            room.task = asyncio.create_task(self._run_zarta(room))
            return
        room.qids = await self._prepare_questions(room)
        if len(room.qids) < 1:
            room.state = "lobby"
            await self.broadcast(room, {"type": "error",
                                        "message": "Yeterli soru yok, birazdan tekrar deneyin."})
            pool.wake()
            return
        room.task = asyncio.create_task(self._run(room))

    async def _run(self, room: Room) -> None:
        try:
            await self.broadcast(room, {"type": "starting", "in": 3})
            await asyncio.sleep(3)
            for i, qid in enumerate(room.qids):
                room.idx = i
                is_last = (i == len(room.qids) - 1)
                q = await db.query_one("SELECT * FROM questions WHERE id=?", (qid,))
                cat = config.CATEGORY_BY_KEY.get(q["category"], {})
                for p in room.players.values():
                    p.answered = False
                    p.last_choice = -1
                    p.last_correct = False
                    p.last_time = 999.0
                    p.last_points = 0
                # şıkları herkese karışık göster (oda+soru bazında sabit sıra)
                shown, shown_correct, _ = game.shuffle_for(
                    json.loads(q["options"]), q["correct_index"], f"{room.code}|{q['id']}|{i}")
                seconds = config.question_seconds(q["difficulty"])
                room.cur_correct = shown_correct
                room.q_started = time.time()
                await self.broadcast(room, {
                    "type": "question", "index": i, "total": len(room.qids),
                    "seconds": seconds,
                    "double": is_last and len(room.qids) > 1,
                    "question": {
                        "id": q["id"], "question": q["question"],
                        "options": shown,
                        "category_name": cat.get("name", q["category"]),
                        "category_icon": cat.get("icon", "❓"),
                        "difficulty": q["difficulty"],
                    },
                })
                # botlar da cevaplasın
                self._schedule_bot_answers(room, i, shown_correct,
                                           q["difficulty"], seconds)
                # cevapları bekle (süre dolana ya da herkes cevaplayana kadar)
                deadline = room.q_started + seconds
                while time.time() < deadline:
                    await asyncio.sleep(0.3)
                    active = [p for p in room.players.values() if p.connected]
                    if active and all(p.answered for p in active):
                        break
                room.q_started = 0.0  # açıklama sırasında cevap alma
                correct_index = room.cur_correct   # gösterilen karışık sıradaki doğru
                await db.execute(
                    "UPDATE questions SET times_served=times_served+1 WHERE id=?", (qid,))
                # en hızlı doğru cevaplayan
                correct_players = [p for p in room.players.values() if p.answered and p.last_correct]
                fastest = min(correct_players, key=lambda p: p.last_time, default=None)
                reveal = {
                    "type": "reveal", "index": i,
                    "correct_index": correct_index,
                    "explanation": q["explanation"],
                    "answers": {str(p.uid): p.last_choice for p in room.players.values()},
                    "gained": {str(p.uid): p.last_points for p in room.players.values()},
                }
                if fastest is not None:
                    reveal["fastest"] = {"uid": fastest.uid, "nickname": fastest.nickname,
                                         "avatar": fastest.avatar, "secs": round(fastest.last_time, 1)}
                await self.broadcast(room, reveal)
                await asyncio.sleep(4.5)
            await self.finish(room)
        except asyncio.CancelledError:
            pass
        except Exception as e:  # noqa
            log.exception("oda akış hatası: %s", e)
            await self._abort(room)

    async def _abort(self, room: Room) -> None:
        """Akış hata verirse oda 'playing' durumunda asılı kalmasın."""
        room.state = "lobby"
        room.z_phase = ""
        await self.broadcast(room, {"type": "error",
                                    "message": "Oyun beklenmedik biçimde durdu, yeniden başlatabilirsiniz."})
        await self.broadcast(room, self.lobby_state(room))

    async def submit(self, room: Room, uid: int, choice: int) -> None:
        if room.mode != "klasik" or room.state != "playing" or room.idx < 0:
            return
        p = room.players.get(uid)
        if not p or p.answered:
            return
        qid = room.qids[room.idx]
        q = await db.query_one("SELECT * FROM questions WHERE id=?", (qid,))
        elapsed = time.time() - room.q_started
        if (room.state != "playing" or room.qids[room.idx] != qid or
                p.answered or elapsed > config.question_seconds(q["difficulty"])):
            return
        is_correct = (choice == room.cur_correct)   # karışık sıradaki doğru
        p.answered = True
        p.last_choice = choice
        p.last_correct = is_correct
        p.last_time = elapsed
        mult = 2.0 if (room.idx == len(room.qids) - 1 and len(room.qids) > 1) else 1.0
        if is_correct:
            p.streak += 1
            sc = game.score_answer(True, elapsed, q["difficulty"], p.streak, mult)
            p.last_points = sc["total"]
            p.score += sc["total"]
        else:
            p.streak = 0
            p.last_points = 0
        # kaç kişi cevapladı bilgisini yayınla
        active = [pp for pp in room.players.values() if pp.connected]
        await self.broadcast(room, {
            "type": "answered",
            "count": sum(1 for pp in active if pp.answered),
            "total": len(active),
        })

    # ============================================================
    #  ZARTA (blöf) modu
    # ============================================================
    async def _run_zarta(self, room: Room) -> None:
        try:
            await self.broadcast(room, {"type": "starting", "in": 3})
            await asyncio.sleep(3)
            picks = await pool.zarta_pick(room.count, category=room.category)
            pinned = self._take_pin(f"zortlama:{room.category}")
            if pinned is not None and picks:
                row = await db.query_one(
                    "SELECT id, category, question, answer, fakes FROM zarta_q WHERE id=?", (pinned,))
                if row:
                    picks = [dict(row)] + [x for x in picks if x["id"] != pinned]
                    picks = picks[: room.count]
            if not picks:
                room.state = "lobby"
                await self.broadcast(room, {"type": "error",
                    "message": "Zortlama sorusu bulunamadı, birazdan tekrar deneyin."})
                await self.broadcast(room, self.lobby_state(room))
                return
            room.z_total = len(picks)
            botpool = [str(x.get("answer", "")) for x in picks]  # botların sahte cevap kaynağı
            for i, q in enumerate(picks):
                room.idx = i
                await pool.zarta_bump(q["id"])
                for p in room.players.values():
                    p.fake = ""; p.voted = -1; p.answered = False; p.last_points = 0
                room.z_question = q
                cat = config.CATEGORY_BY_KEY.get(q["category"], {})
                # --- 1) SAHTE CEVAP YAZMA ---
                room.z_phase = "write"; room.q_started = time.time()
                await self.broadcast(room, {
                    "type": "z_write", "index": i, "total": room.z_total,
                    "seconds": config.ZARTA_WRITE_SECONDS, "question": q["question"],
                    "category_name": cat.get("name", q["category"]),
                    "category_icon": cat.get("icon", "❓")})
                self._schedule_bot_fakes(room, i, pool._norm(q["answer"]), botpool)
                dl = room.q_started + config.ZARTA_WRITE_SECONDS
                while time.time() < dl:
                    await asyncio.sleep(0.3)
                    act = [p for p in room.players.values() if p.connected]
                    if act and all(p.fake for p in act):
                        break
                # --- şıkları kur ---
                options, owners, seen, matched = [], {}, {}, []
                for p in room.players.values():
                    f = (p.fake or "").strip()
                    if not f:
                        continue
                    fn = _zkey(f)
                    if zarta_same(f, q["answer"]):   # gerçeğe denk gelen sahte -> puan
                        matched.append(p.uid); continue
                    if fn in seen:
                        owners[seen[fn]].append(p.uid)
                    else:
                        oid = len(options); seen[fn] = oid
                        options.append({"id": oid, "text": f}); owners[oid] = [p.uid]
                real_oid = len(options)
                options.append({"id": real_oid, "text": q["answer"]})
                # Kimlikler karıştırılmış sıradan gelir: eklenme sırası gerçek cevabı ele verirdi.
                random.shuffle(options)
                new_id = {o["id"]: n for n, o in enumerate(options)}
                options = [{"id": n, "text": o["text"]} for n, o in enumerate(options)]
                owners = {new_id[oid]: uids for oid, uids in owners.items()}
                real_oid = new_id[real_oid]
                room.z_real_oid = real_oid; room.z_owners = owners
                room.z_options = options
                for uid in matched:
                    pp = room.players.get(uid)
                    if pp:
                        pp.score += config.ZARTA_PTS_MATCH; pp.last_points += config.ZARTA_PTS_MATCH
                # --- 2) OYLAMA (kişiye özel; kendi şıkkını işaretle) ---
                room.z_phase = "vote"; room.q_started = time.time()
                await self._zarta_send_vote(room)
                self._schedule_bot_votes(room, i, real_oid)
                dl = room.q_started + config.ZARTA_VOTE_SECONDS
                while time.time() < dl:
                    await asyncio.sleep(0.3)
                    act = [p for p in room.players.values() if p.connected]
                    if act and all(p.voted >= 0 for p in act):
                        break
                # --- 3) PUANLAMA ---
                gained: dict = {}
                for p in room.players.values():
                    o = p.voted
                    if o is None or o < 0:
                        continue
                    if o == real_oid:
                        p.score += config.ZARTA_PTS_TRUTH; p.last_points += config.ZARTA_PTS_TRUTH
                        gained[p.uid] = gained.get(p.uid, 0) + config.ZARTA_PTS_TRUTH
                    else:
                        for ouid in owners.get(o, []):
                            op = room.players.get(ouid)
                            if op:
                                op.score += config.ZARTA_PTS_FOOL; op.last_points += config.ZARTA_PTS_FOOL
                            gained[ouid] = gained.get(ouid, 0) + config.ZARTA_PTS_FOOL
                for uid in matched:
                    gained[uid] = gained.get(uid, 0) + config.ZARTA_PTS_MATCH

                # --- 4) SONUÇ ---
                nick = lambda u: (room.players[u].nickname if u in room.players else "?")
                voters: dict = {}
                for p in room.players.values():
                    if p.voted is not None and p.voted >= 0:
                        voters.setdefault(p.voted, []).append(
                            {"nickname": p.nickname, "avatar": p.avatar, "uid": p.uid})
                def owner_objs(oid):
                    out = []
                    for u in owners.get(oid, []):
                        pp = room.players.get(u)
                        out.append({"nickname": nick(u), "uid": u,
                                    "avatar": pp.avatar if pp else "❓"})
                    return out
                opts_out = [{
                    "id": o["id"], "text": o["text"], "is_real": o["id"] == real_oid,
                    "owners": owner_objs(o["id"]),
                    "voters": voters.get(o["id"], []),
                } for o in options]
                room.z_phase = "result"
                room.z_screen = {
                    "type": "z_result", "index": i, "total": room.z_total, "real": q["answer"],
                    "real_oid": real_oid, "options": opts_out,
                    "matched": [{"nickname": nick(u), "uid": u,
                                 "avatar": room.players[u].avatar if u in room.players else "❓"}
                                for u in matched],
                    "gained": {str(k): v for k, v in gained.items()},
                }
                await self.broadcast(room, room.z_screen)
                await asyncio.sleep(6)
            await self.finish(room)
        except asyncio.CancelledError:
            pass
        except Exception as e:  # noqa
            log.exception("zarta akış hatası: %s", e)
            await self._abort(room)

    async def _zarta_send_vote(self, room: Room) -> None:
        base = {"type": "z_vote", "index": room.idx, "total": room.z_total,
                "seconds": config.ZARTA_VOTE_SECONDS,
                "options": [{"id": o["id"], "text": o["text"]} for o in room.z_options]}
        for p in list(room.players.values()):
            if p.ws is None:
                continue
            own = -1
            for oid, us in room.z_owners.items():
                if p.uid in us:
                    own = oid; break
            msg = dict(base); msg["own_oid"] = own
            try:
                await p.ws.send_text(json.dumps(msg, ensure_ascii=False))
            except Exception:
                pass

    async def submit_fake(self, room: Room, uid: int, text: str) -> None:
        if (room.mode != "zarta" or room.z_phase != "write" or
                time.time() - room.q_started > config.ZARTA_WRITE_SECONDS):
            return
        p = room.players.get(uid)
        if not p:
            return
        val = str(text or "").strip()[:80]

        async def _reject(reason: str):
            if p.ws is not None:
                try:
                    await p.ws.send_text(json.dumps(
                        {"type": "z_reject", "reason": reason}, ensure_ascii=False))
                except Exception:
                    pass

        if len(val) < 1:
            return await _reject("Önce bir cevap yaz.")
        fn = _zkey(val)
        # doğru cevaba eşitse kabul etme (KIRK=kırk, %70=Yaklaşık %70, sekiz=8)
        if zarta_same(val, room.z_question.get("answer", "")):
            return await _reject("Bu zaten doğru cevap 😏 Kandıracak başka bir şey yaz.")
        # başka biri aynı cevabı yazmışsa kabul etme
        for pp in room.players.values():
            if pp.uid != uid and pp.fake and _zkey(pp.fake) == fn:
                return await _reject("Bu cevabı başkası yazmış, farklı bir blöf bul.")
        p.fake = val
        if p.ws is not None:
            try:
                await p.ws.send_text(json.dumps({"type": "z_fake_ok"}, ensure_ascii=False))
            except Exception:
                pass
        act = [pp for pp in room.players.values() if pp.connected]
        await self.broadcast(room, {"type": "z_progress", "phase": "write",
            "count": sum(1 for pp in act if pp.fake), "total": len(act)})

    async def submit_vote(self, room: Room, uid: int, oid: int) -> None:
        if (room.mode != "zarta" or room.z_phase != "vote" or
                time.time() - room.q_started > config.ZARTA_VOTE_SECONDS):
            return
        p = room.players.get(uid)
        if not p or p.voted >= 0:
            return
        if uid in room.z_owners.get(oid, []):      # kendi şıkkına oy veremez
            return
        if not any(o["id"] == oid for o in room.z_options):
            return
        p.voted = oid
        act = [pp for pp in room.players.values() if pp.connected]
        await self.broadcast(room, {"type": "z_progress", "phase": "vote",
            "count": sum(1 for pp in act if pp.voted >= 0), "total": len(act)})

    async def send_resume(self, ws: WebSocket, room: Room, uid: int) -> None:
        """Yeniden bağlanan oyuncuyu oyunun o anki durumuna geri koyar."""
        try:
            if room.mode == "zarta" and room.state == "playing" and room.z_phase:
                p = room.players.get(uid)
                if room.z_phase == "result":
                    await ws.send_text(json.dumps(room.z_screen, ensure_ascii=False))
                    return
                q = room.z_question
                cat = config.CATEGORY_BY_KEY.get(q.get("category", ""), {})
                remaining = max(0, math.ceil((config.ZARTA_WRITE_SECONDS if room.z_phase == "write"
                                        else config.ZARTA_VOTE_SECONDS) - (time.time() - room.q_started)))
                if room.z_phase == "write":
                    msg = {"type": "z_write", "index": room.idx, "total": room.z_total,
                           "seconds": remaining, "resume": True, "question": q.get("question", ""),
                           "category_name": cat.get("name", ""), "category_icon": cat.get("icon", "❓")}
                    if p and p.fake:
                        msg["your_fake"] = p.fake
                    await ws.send_text(json.dumps(msg, ensure_ascii=False))
                elif room.z_phase == "vote":
                    own = -1
                    for oid, us in room.z_owners.items():
                        if uid in us:
                            own = oid; break
                    msg = {"type": "z_vote", "index": room.idx, "total": room.z_total,
                           "seconds": remaining, "resume": True, "own_oid": own,
                           "question": q.get("question", ""), "category_name": cat.get("name", ""),
                           "category_icon": cat.get("icon", "❓"),
                           "options": [{"id": o["id"], "text": o["text"]} for o in room.z_options]}
                    if p and p.voted >= 0:
                        msg["your_vote"] = p.voted
                    await ws.send_text(json.dumps(msg, ensure_ascii=False))
                return
            if room.state == "playing" and 0 <= room.idx < len(room.qids):
                qid = room.qids[room.idx]
                q = await db.query_one("SELECT * FROM questions WHERE id=?", (qid,))
                cat = config.CATEGORY_BY_KEY.get(q["category"], {})
                remaining = max(0, math.ceil(config.question_seconds(q["difficulty"]) - (time.time() - room.q_started)))
                p = room.players.get(uid)
                shown, _, _ = game.shuffle_for(
                    json.loads(q["options"]), q["correct_index"],
                    f"{room.code}|{q['id']}|{room.idx}")
                msg = {
                    "type": "question", "index": room.idx, "total": len(room.qids),
                    "seconds": remaining, "resume": True,
                    "double": (room.idx == len(room.qids) - 1 and len(room.qids) > 1),
                    "score": p.score if p else 0,
                    "question": {
                        "id": q["id"], "question": q["question"],
                        "options": shown,
                        "category_name": cat.get("name", q["category"]),
                        "category_icon": cat.get("icon", "❓"),
                        "difficulty": q["difficulty"],
                    },
                }
                if p and p.answered:
                    msg["your_choice"] = p.last_choice
                await ws.send_text(json.dumps(msg, ensure_ascii=False))
            elif room.state == "ended":
                await ws.send_json({"type": "end", "score": room.players[uid].score,
                                    "standings": room.standings})
        except Exception as e:  # noqa
            log.debug("resume hata: %s", e)

    HOST_GRACE = 20

    def watch_host(self, room: Room) -> None:
        """Kurucu ayrıldıysa kısa bir süre bekle, dönmezse odayı bağlı bir oyuncuya devret."""
        host = room.players.get(room.host_uid)
        if host is None or host.connected:
            return
        task = asyncio.create_task(self._hand_over(room, room.host_uid))
        room.host_task = task  # referans tutulmazsa görev çöpe gidebilir

    async def _hand_over(self, room: Room, uid: int) -> None:
        await asyncio.sleep(self.HOST_GRACE)
        host = room.players.get(uid)
        if room.host_uid != uid or (host and host.connected):
            return
        heir = next((p for p in room.players.values() if p.connected and not p.is_bot), None)
        if heir:
            room.host_uid = heir.uid
            if room.state != "playing":
                await self.broadcast(room, self.lobby_state(room))

    async def cleanup_loop(self) -> None:
        while True:
            await asyncio.sleep(60)
            self.cleanup()

    def cleanup(self) -> None:
        # Yeniden bağlanmaya izin vermek için oda boşalınca hemen silinmez;
        # herkes GRACE saniye boyunca bağlı değilse silinir.
        now = time.time()
        GRACE = 180
        for code in list(self.rooms):
            r = self.rooms[code]
            alive = any(p.connected and not p.is_bot for p in r.players.values())
            if alive:
                r.empty_since = 0.0
                continue
            if r.empty_since == 0.0:
                r.empty_since = now
            if now - r.empty_since > GRACE:
                if r.task:
                    r.task.cancel()
                self.rooms.pop(code, None)


manager = RoomManager()
