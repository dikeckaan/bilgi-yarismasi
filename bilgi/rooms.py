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

from . import config, db, pool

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
    connected: bool = True


@dataclass
class Room:
    code: str
    host_uid: int
    category: Optional[str]
    difficulty: Optional[str]
    count: int
    players: dict[int, Player] = field(default_factory=dict)
    state: str = "lobby"  # lobby | playing | ended
    qids: list[int] = field(default_factory=list)
    idx: int = -1
    q_started: float = 0.0
    task: Optional[asyncio.Task] = None


class RoomManager:
    def __init__(self) -> None:
        self.rooms: dict[str, Room] = {}

    def _new_code(self) -> str:
        while True:
            code = "".join(random.choices(string.ascii_uppercase.replace("O", "").replace("I", ""), k=4))
            if code not in self.rooms:
                return code

    def create(self, host_uid: int, category, difficulty, count) -> Room:
        code = self._new_code()
        room = Room(code=code, host_uid=host_uid, category=category,
                    difficulty=difficulty, count=count or config.QUIZ_LEN)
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
        return [{"uid": p.uid, "nickname": p.nickname, "avatar": p.avatar,
                 "score": p.score, "rank": i + 1} for i, p in enumerate(ps)]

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
        room.qids = await self._prepare_questions(room)
        if len(room.qids) < 1:
            await self.broadcast(room, {"type": "error",
                                        "message": "Yeterli soru yok, birazdan tekrar deneyin."})
            pool.wake()
            return
        room.state = "playing"
        room.idx = -1
        for p in room.players.values():
            p.score = 0
            p.streak = 0
        room.task = asyncio.create_task(self._run(room))

    async def _run(self, room: Room) -> None:
        try:
            await self.broadcast(room, {"type": "starting", "in": 3})
            await asyncio.sleep(3)
            for i, qid in enumerate(room.qids):
                room.idx = i
                q = await db.query_one("SELECT * FROM questions WHERE id=?", (qid,))
                cat = config.CATEGORY_BY_KEY.get(q["category"], {})
                for p in room.players.values():
                    p.answered = False
                    p.last_choice = -1
                    p.last_correct = False
                room.q_started = time.time()
                await self.broadcast(room, {
                    "type": "question", "index": i, "total": len(room.qids),
                    "seconds": config.QUESTION_SECONDS,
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
                # günce
                correct_index = q["correct_index"]
                for p in room.players.values():
                    if p.answered and p.last_correct:
                        pass
                await db.execute(
                    "UPDATE questions SET times_served=times_served+1 WHERE id=?", (qid,))
                await self.broadcast(room, {
                    "type": "reveal", "index": i,
                    "correct_index": correct_index,
                    "explanation": q["explanation"],
                    "standings": self.standings(room),
                    "answers": {str(p.uid): p.last_choice for p in room.players.values()},
                })
                await asyncio.sleep(4)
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
        if is_correct:
            p.streak += 1
            base = 100
            tb = max(0, int((config.QUESTION_SECONDS - elapsed) / config.QUESTION_SECONDS * 100))
            sb = min(p.streak - 1, 5) * 20
            mult = config.DIFF_MULT.get(q["difficulty"], 1.0)
            p.score += int((base + tb + sb) * mult)
        else:
            p.streak = 0
        # kaç kişi cevapladı bilgisini yayınla
        active = [pp for pp in room.players.values() if pp.connected]
        await self.broadcast(room, {
            "type": "answered",
            "count": sum(1 for pp in active if pp.answered),
            "total": len(active),
        })

    def cleanup(self) -> None:
        now = time.time()
        for code in list(self.rooms):
            r = self.rooms[code]
            alive = any(p.connected for p in r.players.values())
            if not alive and (now - r.q_started > 300 or r.state == "lobby"):
                if r.task:
                    r.task.cancel()
                self.rooms.pop(code, None)


manager = RoomManager()
