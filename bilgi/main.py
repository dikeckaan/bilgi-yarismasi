"""FastAPI uygulaması: kimlik, oyun, havuz, canlı oda, statik arayüz."""
from __future__ import annotations
import asyncio
import json
import logging
from typing import Optional, Literal
from fastapi.middleware.cors import CORSMiddleware

import hashlib
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect, Depends, HTTPException
from fastapi.responses import JSONResponse, FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config, db, evren, auth, pool, game
from .rooms import manager

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("bilgi")

app = FastAPI(title="EVREN Bilgi Yarışması", docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def _security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault("Content-Security-Policy", "frame-ancestors 'none'; base-uri 'self'; object-src 'none'")
    if config.PUBLIC_URL.startswith("https"):
        resp.headers.setdefault("Strict-Transport-Security", "max-age=15552000")
    return resp


app.add_middleware(
    CORSMiddleware,
    allow_origins=["capacitor://localhost", "https://localhost"],
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type"],
)


def _asset_version() -> str:
    h = hashlib.sha1()
    for name in ("index.html", "app.js", "audio.js", "styles.css", "cup.svg"):
        p = config.STATIC_DIR / name
        try:
            st = p.stat()
            h.update(f"{name}:{st.st_mtime_ns}:{st.st_size}".encode())
        except OSError:
            pass
    return h.hexdigest()[:10]


ASSET_V = _asset_version()


# ----------------- yaşam döngüsü -----------------
@app.on_event("startup")
async def _startup():
    await db.init()
    await pool.migrate_hashes()
    ok = await evren.health()
    log.info("EVREN router erişilebilir: %s (%s)", ok, config.EVREN_BASE_URL)
    await pool.start_worker()
    app.state.tasks = [asyncio.create_task(pool.seed_initial()),
                       asyncio.create_task(manager.cleanup_loop())]


@app.on_event("shutdown")
async def _shutdown():
    for task in app.state.tasks:
        task.cancel()
    await evren.close()


# ----------------- kimlik yardımcıları -----------------
def _token_from(request: Request) -> Optional[str]:
    auth_h = request.headers.get("Authorization", "")
    if auth_h.startswith("Bearer "):
        return auth_h[7:]
    return request.cookies.get("bilgi_token")


def _client(request: Request) -> str:
    # Uygulamaya yalnız Cloudflare tünelinden ulaşılır; başlığı Cloudflare yazar.
    return request.headers.get("CF-Connecting-IP") or (request.client.host if request.client else "")


def _need_email_mode() -> None:
    if config.AUTH_MODE != "email":
        raise HTTPException(403, "E-posta ile giriş kapalı.")


async def current_user(request: Request) -> dict:
    tok = _token_from(request)
    payload = auth.verify_token(tok) if tok else None
    if not payload:
        raise HTTPException(status_code=401, detail="Giriş gerekli")
    return payload


# ----------------- modeller -----------------
class EmailIn(BaseModel):
    email: str


class VerifyIn(BaseModel):
    email: str
    code: str


class UsernameIn(BaseModel):
    username: str
    pin: Optional[str] = ""


class PinIn(BaseModel):
    pin: str


class StartIn(BaseModel):
    mode: Literal["solo", "adaptif"] = "solo"
    category: Optional[str] = None
    difficulty: Optional[str] = None
    count: Optional[int] = None


class AnswerIn(BaseModel):
    game_id: str
    question_id: int
    choice: int
    defer_next: bool = False


class NextIn(BaseModel):
    game_id: str
    index: int


class ProfileIn(BaseModel):
    nickname: Optional[str] = None
    avatar: Optional[str] = None


class FlagIn(BaseModel):
    question_id: int


class RoomIn(BaseModel):
    category: Optional[str] = None
    difficulty: Optional[str] = None
    count: Optional[int] = None
    mode: Optional[str] = "klasik"


# ----------------- kimlik uçları -----------------
@app.get("/api/config")
async def app_config():
    return {"auth_mode": config.AUTH_MODE}


@app.post("/api/auth/username")
async def auth_username(body: UsernameIn, request: Request):
    if config.AUTH_MODE == "email":
        raise HTTPException(403, "E-posta ile giriş gerekli.")
    res = await auth.login_username(body.username, body.pin or "", _client(request))
    if not res.get("ok"):
        return JSONResponse(res, status_code=400)
    resp = JSONResponse(res)
    resp.set_cookie("bilgi_token", res["token"], max_age=config.SESSION_TTL,
                    httponly=True, samesite="lax", secure=config.PUBLIC_URL.startswith("https"))
    return resp


@app.post("/api/auth/request")
async def auth_request(body: EmailIn, request: Request):
    _need_email_mode()
    return JSONResponse(await auth.request_otp(body.email, _client(request)))


@app.post("/api/auth/verify")
async def auth_verify(body: VerifyIn):
    _need_email_mode()
    res = await auth.verify_otp(body.email, body.code)
    if not res.get("ok"):
        return JSONResponse(res, status_code=400)
    resp = JSONResponse(res)
    resp.set_cookie("bilgi_token", res["token"], max_age=config.SESSION_TTL,
                    httponly=True, samesite="lax", secure=config.PUBLIC_URL.startswith("https"))
    return resp


@app.post("/api/auth/logout")
async def auth_logout():
    resp = JSONResponse({"ok": True})
    resp.delete_cookie("bilgi_token")
    return resp


@app.get("/api/me")
async def me(user: dict = Depends(current_user)):
    return await _own_profile(user)


async def _own_profile(user: dict) -> dict:
    data = await game.profile(user["uid"])
    if not data:
        raise HTTPException(401, "Giriş gerekli")
    data["can_set_pin"] = (config.AUTH_MODE != "email" and not data["has_pin"]
                           and not user.get("guest"))
    return data


@app.post("/api/me/pin")
async def me_pin(body: PinIn, user: dict = Depends(current_user)):
    res = await auth.set_pin(user, body.pin)
    return JSONResponse(res, status_code=200 if res["ok"] else 400)


@app.post("/api/me")
async def me_update(body: ProfileIn, user: dict = Depends(current_user)):
    if body.nickname:
        nn = body.nickname.strip()[:24]
        if nn:
            await db.execute("UPDATE users SET nickname=? WHERE id=?", (nn, user["uid"]))
    if body.avatar:
        await db.execute("UPDATE users SET avatar=? WHERE id=?", (body.avatar.strip()[:4], user["uid"]))
    return await _own_profile(user)


# ----------------- meta -----------------
@app.get("/api/categories")
async def categories():
    cnt = await pool.counts()
    out = []
    for c in config.CATEGORIES:
        total = sum(cnt.get(c["key"], {}).values())
        out.append({**c, "available": total})
    return {"categories": out, "difficulties": config.DIFFICULTIES, "room_nsfw": config.ROOM_NSFW}


@app.get("/api/pool/stats")
async def pool_stats():
    cnt = await pool.counts()
    total = sum(sum(d.values()) for d in cnt.values())
    produced = await pool.produced_last_24h()
    per_cat = {c["key"]: sum(cnt.get(c["key"], {}).values()) for c in config.CATEGORIES}
    return {
        "total": total,
        "by_bucket": cnt,
        "per_category": per_cat,
        "category_target": config.CATEGORY_TARGET,
        "daily_budget": config.DAILY_BUDGET,
        "produced_24h": produced,
    }


# ----------------- solo oyun -----------------
@app.post("/api/quiz/start")
async def quiz_start(body: StartIn, user: dict = Depends(current_user)):
    res = await game.start_game(user["uid"], body.mode, body.category,
                                body.difficulty, body.count)
    if not res.get("ok"):
        return JSONResponse(res, status_code=409)
    return res


@app.post("/api/quiz/answer")
async def quiz_answer(body: AnswerIn, user: dict = Depends(current_user)):
    res = await game.answer(user["uid"], body.game_id, body.question_id, body.choice, body.defer_next)
    if not res.get("ok"):
        return JSONResponse(res, status_code=400)
    return res


@app.post("/api/quiz/next")
async def quiz_next(body: NextIn, user: dict = Depends(current_user)):
    return await game.issue_next(user["uid"], body.game_id, body.index)


@app.post("/api/quiz/flag")
async def quiz_flag(body: FlagIn, user: dict = Depends(current_user)):
    seen = await db.query_one("SELECT 1 FROM seen WHERE user_id=? AND question_id=?",
                              (user["uid"], body.question_id))
    if not seen:
        raise HTTPException(400, "Yalnız cevapladığın soruları bildirebilirsin.")
    await db.execute("INSERT OR IGNORE INTO question_reports(user_id,question_id) VALUES(?,?)",
                     (user["uid"], body.question_id))
    await db.execute(
        "UPDATE questions SET status='quarantined' WHERE id=? AND flags>=?",
        (body.question_id, config.FLAG_QUARANTINE),
    )
    pool.wake()
    return {"ok": True}


# ----------------- günün sorusu -----------------
_daily_lock = asyncio.Lock()


@app.post("/api/daily/start")
async def daily_start(user: dict = Depends(current_user)):
    async with _daily_lock:
        return await _start_or_resume_daily(user)


async def _start_or_resume_daily(user):
    done = await db.query_one(
        "SELECT 1 FROM daily_results WHERE day=date('now','+3 hours') AND user_id=?", (user["uid"],))
    if done:
        return JSONResponse({"ok": False, "error": "Bugünkü soruları zaten çözdün."}, status_code=409)
    pending = await db.query_one(
        "SELECT * FROM games WHERE user_id=? AND mode='gunluk' AND finished=0 "
        "AND date(created_at,'unixepoch','+3 hours')=date('now','+3 hours') ORDER BY created_at DESC LIMIT 1",
        (user["uid"],))
    if pending:
        result = await game.issue_next(user["uid"], pending["id"], pending["idx"])
        return {**result, "game_id": pending["id"], "index": pending["idx"],
                "total": len(json.loads(pending["question_ids"])), "score": pending["score"],
                "streak": pending["streak"]}
    ids = await game.daily_set()
    if not ids:
        return JSONResponse({"ok": False, "error": "Havuz hazırlanıyor, birazdan dene."}, status_code=409)
    import secrets as _s, time as _t
    gid = _s.token_urlsafe(9)
    await db.execute(
        "INSERT INTO games(id,user_id,mode,category,difficulty,question_ids,idx,issued_at,created_at,cur_diff) "
        "VALUES(?,?,?,?,?,?,0,?,?,?)",
        (gid, user["uid"], "gunluk", None, None, db.jdump(ids), _t.time(), _t.time(), "orta"),
    )
    q = await game._question_public(ids[0], seed=f"{gid}|{ids[0]}")
    return {"ok": True, "game_id": gid, "total": len(ids), "index": 0, "question": q}


@app.get("/api/daily/leaderboard")
async def daily_lb():
    rows = await db.query(
        "SELECT u.nickname, u.avatar, r.score, r.correct FROM daily_results r "
        "JOIN users u ON u.id=r.user_id WHERE r.day=date('now','+3 hours') ORDER BY r.score DESC LIMIT 20")
    return {"results": [dict(r) for r in rows]}


# ----------------- lider tablosu / profil -----------------
@app.get("/api/leaderboard")
async def lb(scope: Literal["all", "week"] = "all", category: str = "karisik"):
    if category != "karisik" and category not in config.CATEGORY_BY_KEY:
        raise HTTPException(400, "Geçersiz kategori.")
    return {"leaderboard": await game.leaderboard(scope, category=category)}


@app.get("/api/profile/{uid}")
async def profile(uid: int, _: dict = Depends(current_user)):
    data = await game.profile(uid)
    if not data:
        raise HTTPException(404, "Oyuncu bulunamadı.")
    for private in ("email", "has_pin"):  # giriş adı ve korumasızlık bilgisi yalnız sahibine
        data.pop(private)
    return data


# ----------------- canlı oda -----------------
@app.post("/api/room/create")
async def room_create(body: RoomIn, user: dict = Depends(current_user)):
    if not config.ROOM_NSFW and body.category in config.NSFW_CATEGORIES:
        return JSONResponse({"ok": False, "error": "Bu kategori odalarda oynanamaz."}, status_code=400)
    mode = body.mode if body.mode in ("klasik", "zarta") else "klasik"
    room = manager.create(user["uid"], body.category, body.difficulty, body.count, mode=mode)
    return {"ok": True, "code": room.code, "mode": mode}


@app.get("/api/room/{code}")
async def room_info(code: str, _: dict = Depends(current_user)):
    room = manager.get(code)
    if not room:
        raise HTTPException(status_code=404, detail="Oda yok")
    return manager.lobby_state(room)


@app.websocket("/ws/room/{code}")
async def room_ws(ws: WebSocket, code: str):
    await ws.accept()
    # Jeton URL'de taşınmaz (erişim kayıtlarına düşmesin): çerez ya da bağlantı
    # açılınca gelen ilk {"type":"auth","token":...} mesajı. ?token= yalnızca
    # önbellekteki eski istemciler için geriye uyumluluk.
    token = ws.query_params.get("token") or ws.cookies.get("bilgi_token", "")
    if not (token and auth.verify_token(token)):
        token = ""
        try:
            first = json.loads(await asyncio.wait_for(ws.receive_text(), timeout=10))
            if isinstance(first, dict) and first.get("type") == "auth":
                token = str(first.get("token") or "")
        except Exception:
            token = ""
    payload = auth.verify_token(token) if token else None
    if not payload:
        await ws.close(code=4001)
        return
    room = manager.get(code)
    if not room:
        await ws.close(code=4004)
        return
    uid = payload["uid"]
    urow = await db.query_one("SELECT nickname, avatar FROM users WHERE id=?", (uid,))
    if not urow:
        await ws.close(code=4001)
        return
    from .rooms import Player
    if uid in room.players:
        room.players[uid].ws = ws
        room.players[uid].connected = True
    else:
        room.players[uid] = Player(uid=uid, nickname=urow["nickname"],
                                    avatar=urow["avatar"], ws=ws)
    await manager.broadcast(room, manager.lobby_state(room))
    await manager.send_resume(ws, room, uid)  # yeniden bağlananı oyunun içine al
    try:
        while True:
            raw = await ws.receive_text()
            if room.players[uid].ws is not ws:
                break
            msg = json.loads(raw)
            t = msg.get("type")
            if t == "start" and uid == room.host_uid:
                await manager.start(room)
            elif t == "add_bot" and uid == room.host_uid and room.state == "lobby":
                manager.add_bot(room)
                await manager.broadcast(room, manager.lobby_state(room))
            elif t == "remove_bot" and uid == room.host_uid and room.state == "lobby":
                manager.remove_bot(room)
                await manager.broadcast(room, manager.lobby_state(room))
            elif t == "answer":
                await manager.submit(room, uid, int(msg.get("choice", -1)))
            elif t == "z_fake":
                await manager.submit_fake(room, uid, str(msg.get("text", "")))
            elif t == "z_vote":
                await manager.submit_vote(room, uid, int(msg.get("oid", -1)))
            elif t == "ping":
                await ws.send_text(json.dumps({"type": "pong"}))
    except WebSocketDisconnect:
        pass
    except Exception as e:  # noqa
        log.debug("ws hata: %s", e)
    finally:
        if uid in room.players and room.players[uid].ws is ws:
            room.players[uid].connected = False
            room.players[uid].ws = None
        try:
            await manager.broadcast(room, manager.lobby_state(room))
        except Exception:
            pass
        manager.cleanup()
        manager.watch_host(room)


# ----------------- statik arayüz -----------------
@app.get("/")
async def index():
    html = (config.STATIC_DIR / "index.html").read_text(encoding="utf-8")
    html = html.replace("__V__", ASSET_V)
    return HTMLResponse(html, headers={"Cache-Control": "no-cache, must-revalidate"})


@app.get("/healthz")
async def healthz():
    return {"ok": True}


app.mount("/", StaticFiles(directory=str(config.STATIC_DIR), html=True), name="static")
