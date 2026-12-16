"""Canlı çok oyunculu odalar (Kahoot tarzı), WebSocket üzerinden.

Ekip arkadaşları bir oda kodu etrafında aynı soruları eşzamanlı yanıtlar,
her tur sonunda canlı sıralama görünür, sonunda podyum gelir.
"""
from __future__ import annotations
import asyncio
import json
import logging
import random
import secrets
import string
import time
from dataclasses import dataclass, field
from typing import Optional

from fastapi import WebSocket

from . import config, db, pool, game

log = logging.getLogger("bilgi.rooms")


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
    task: Optional[asyncio.Task] = None
    prev_ranks: dict = field(default_factory=dict)  # uid -> önceki sıra (delta için)
    empty_since: float = 0.0  # herkesin düştüğü an (grace süresi için)
    # zarta durumu
    z_phase: str = ""            # write | vote | result
    z_question: dict = field(default_factory=dict)
    z_options: list = field(default_factory=list)   # [{id,text}]
    z_real_oid: int = -1
    z_owners: dict = field(default_factory=dict)     # oid -> [uid]
    z_total: int = 0


class RoomManager:
    def __init__(self) -> None:
        self.rooms: dict[str, Room] = {}

    def _new_code(self) -> str:
        while True:
            code = "".join(random.choices(string.ascii_uppercase.replace("O", "").replace("I", ""), k=4))
            if code not in self.rooms:
                return code

    def create(self, host_uid: int, category, difficulty, count, mode="klasik") -> Room:
        code = self._new_code()
        room = Room(code=code, host_uid=host_uid, category=category,
                    difficulty=difficulty, count=count or config.QUIZ_LEN, mode=mode)
        self.rooms[code] = room
        pool.wake()
        return room

    def get(self, code: str) -> Optional[Room]:
        return self.rooms.get(code.upper())

    async def broadcast(self, room: Room, msg: dict) -> None:
        dead = []
        for p in room.players.values():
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
                 "score": p.score, "connected": p.connected}
                for p in room.players.values()
            ],
        }

    def standings(self, room: Room) -> list[dict]:
        ps = sorted(room.players.values(), key=lambda p: p.score, reverse=True)
        out = []
        for i, p in enumerate(ps):
            rank = i + 1
            prev = room.prev_ranks.get(p.uid)
            delta = (prev - rank) if prev is not None else 0  # + = yükseldi
            out.append({"uid": p.uid, "nickname": p.nickname, "avatar": p.avatar,
                        "score": p.score, "rank": rank, "delta": delta,
                        "last_points": p.last_points})
        return out

    async def _prepare_questions(self, room: Room) -> list[int]:
        cats = ([room.category] if room.category and room.category != "karisik"
                else config.CATEGORY_KEYS)
        diffs = ([room.difficulty] if room.difficulty in config.DIFFICULTIES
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
        return ids[: room.count]

    async def start(self, room: Room) -> None:
        if room.state == "playing":
            return
        room.state = "playing"
        room.idx = -1
        room.prev_ranks = {}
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
                room.q_started = time.time()
                await self.broadcast(room, {
                    "type": "question", "index": i, "total": len(room.qids),
                    "seconds": config.QUESTION_SECONDS,
                    "double": is_last and len(room.qids) > 1,
                    "question": {
                        "id": q["id"], "question": q["question"],
                        "options": json.loads(q["options"]),
                        "category_name": cat.get("name", q["category"]),
                        "category_icon": cat.get("icon", "❓"),
                        "difficulty": q["difficulty"],
                    },
                })
                # cevapları bekle (süre dolana ya da herkes cevaplayana kadar)
                deadline = room.q_started + config.QUESTION_SECONDS
                while time.time() < deadline:
                    await asyncio.sleep(0.3)
                    active = [p for p in room.players.values() if p.connected]
                    if active and all(p.answered for p in active):
                        break
                correct_index = q["correct_index"]
                await db.execute(
                    "UPDATE questions SET times_served=times_served+1 WHERE id=?", (qid,))
                # en hızlı doğru cevaplayan
                correct_players = [p for p in room.players.values() if p.answered and p.last_correct]
                fastest = min(correct_players, key=lambda p: p.last_time, default=None)
                reveal = {
                    "type": "reveal", "index": i,
                    "correct_index": correct_index,
                    "explanation": q["explanation"],
                    "standings": self.standings(room),
                    "answers": {str(p.uid): p.last_choice for p in room.players.values()},
                    "gained": {str(p.uid): p.last_points for p in room.players.values()},
                }
                if fastest is not None:
                    reveal["fastest"] = {"uid": fastest.uid, "nickname": fastest.nickname,
                                         "avatar": fastest.avatar, "secs": round(fastest.last_time, 1)}
                await self.broadcast(room, reveal)
                # sonraki tur için sıraları kaydet (delta hesaplansın)
                room.prev_ranks = {s["uid"]: s["rank"] for s in self.standings(room)}
                await asyncio.sleep(4.5)
            room.state = "ended"
            await self.broadcast(room, {"type": "end", "podium": self.standings(room)})
        except asyncio.CancelledError:
            pass
        except Exception as e:  # noqa
            log.exception("oda akış hatası: %s", e)

    async def submit(self, room: Room, uid: int, choice: int) -> None:
        if room.state != "playing" or room.idx < 0:
            return
        p = room.players.get(uid)
        if not p or p.answered:
            return
        qid = room.qids[room.idx]
        q = await db.query_one("SELECT * FROM questions WHERE id=?", (qid,))
        elapsed = time.time() - room.q_started
        is_correct = (choice == q["correct_index"])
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
            picks = await pool.zarta_pick(config.ZARTA_ROUNDS, category=room.category)
            if not picks:
                room.state = "lobby"
                await self.broadcast(room, {"type": "error",
                    "message": "Zarta sorusu bulunamadı, birazdan tekrar deneyin."})
                return
            room.z_total = len(picks)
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
                dl = room.q_started + config.ZARTA_WRITE_SECONDS
                while time.time() < dl:
                    await asyncio.sleep(0.3)
                    act = [p for p in room.players.values() if p.connected]
                    if act and all(p.fake for p in act):
                        break
                # --- şıkları kur ---
                realn = pool._norm(q["answer"])
                options, owners, seen, matched = [], {}, {}, []
                for p in room.players.values():
                    f = (p.fake or "").strip()
                    if not f:
                        continue
                    fn = pool._norm(f)
                    if fn == realn:          # gerçeğe denk gelen sahte -> puan
                        matched.append(p.uid); continue
                    if fn in seen:
                        owners[seen[fn]].append(p.uid)
                    else:
                        oid = len(options); seen[fn] = oid
                        options.append({"id": oid, "text": f}); owners[oid] = [p.uid]
                real_oid = len(options)
                options.append({"id": real_oid, "text": q["answer"]})
                room.z_real_oid = real_oid; room.z_owners = owners
                random.shuffle(options)
                room.z_options = options
                for uid in matched:
                    pp = room.players.get(uid)
                    if pp:
                        pp.score += config.ZARTA_PTS_MATCH; pp.last_points += config.ZARTA_PTS_MATCH
                # --- 2) OYLAMA (kişiye özel; kendi şıkkını işaretle) ---
                room.z_phase = "vote"; room.q_started = time.time()
                await self._zarta_send_vote(room)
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
                room.z_phase = "result"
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
                await self.broadcast(room, {
                    "type": "z_result", "index": i, "real": q["answer"],
                    "real_oid": real_oid, "options": opts_out,
                    "matched": [{"nickname": nick(u), "uid": u,
                                 "avatar": room.players[u].avatar if u in room.players else "❓"}
                                for u in matched],
                    "gained": {str(k): v for k, v in gained.items()},
                    "standings": self.standings(room)})
                room.prev_ranks = {s["uid"]: s["rank"] for s in self.standings(room)}
                await asyncio.sleep(7)
            room.state = "ended"
            await self.broadcast(room, {"type": "end", "podium": self.standings(room)})
        except asyncio.CancelledError:
            pass
        except Exception as e:  # noqa
            log.exception("zarta akış hatası: %s", e)

    async def _zarta_send_vote(self, room: Room) -> None:
        base = {"type": "z_vote", "index": room.idx, "total": room.z_total,
                "seconds": config.ZARTA_VOTE_SECONDS,
                "options": [{"id": o["id"], "text": o["text"]} for o in room.z_options]}
        for p in room.players.values():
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
        if room.mode != "zarta" or room.z_phase != "write":
            return
        p = room.players.get(uid)
        if not p:
            return
        p.fake = str(text or "").strip()[:80]
        act = [pp for pp in room.players.values() if pp.connected]
        await self.broadcast(room, {"type": "z_progress", "phase": "write",
            "count": sum(1 for pp in act if pp.fake), "total": len(act)})

    async def submit_vote(self, room: Room, uid: int, oid: int) -> None:
        if room.mode != "zarta" or room.z_phase != "vote":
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
                q = room.z_question
                cat = config.CATEGORY_BY_KEY.get(q.get("category", ""), {})
                remaining = max(2, int((config.ZARTA_WRITE_SECONDS if room.z_phase == "write"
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
                           "options": [{"id": o["id"], "text": o["text"]} for o in room.z_options]}
                    if p and p.voted >= 0:
                        msg["your_vote"] = p.voted
                    await ws.send_text(json.dumps(msg, ensure_ascii=False))
                return
            if room.state == "playing" and 0 <= room.idx < len(room.qids):
                qid = room.qids[room.idx]
                q = await db.query_one("SELECT * FROM questions WHERE id=?", (qid,))
                cat = config.CATEGORY_BY_KEY.get(q["category"], {})
                remaining = max(2, int(config.QUESTION_SECONDS - (time.time() - room.q_started)))
                p = room.players.get(uid)
                msg = {
                    "type": "question", "index": room.idx, "total": len(room.qids),
                    "seconds": remaining, "resume": True,
                    "double": (room.idx == len(room.qids) - 1 and len(room.qids) > 1),
                    "standings": self.standings(room),
                    "question": {
                        "id": q["id"], "question": q["question"],
                        "options": json.loads(q["options"]),
                        "category_name": cat.get("name", q["category"]),
                        "category_icon": cat.get("icon", "❓"),
                        "difficulty": q["difficulty"],
                    },
                }
                if p and p.answered:
                    msg["your_choice"] = p.last_choice
                await ws.send_text(json.dumps(msg, ensure_ascii=False))
            elif room.state == "ended":
                await ws.send_text(json.dumps({"type": "end", "podium": self.standings(room)},
                                              ensure_ascii=False))
        except Exception as e:  # noqa
            log.debug("resume hata: %s", e)

    def cleanup(self) -> None:
        # Yeniden bağlanmaya izin vermek için oda boşalınca hemen silinmez;
        # herkes GRACE saniye boyunca bağlı değilse silinir.
        now = time.time()
        GRACE = 180
        for code in list(self.rooms):
            r = self.rooms[code]
            alive = any(p.connected for p in r.players.values())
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
