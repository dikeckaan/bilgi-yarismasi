"""E-posta OTP girişi + imzalı oturum çerezi."""
from __future__ import annotations
import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import random
import re
import secrets
import smtplib
import ssl
import time
from email.message import EmailMessage
from typing import Optional

from . import config, db

log = logging.getLogger("bilgi.auth")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
USERNAME_RE = re.compile(r"^[\wğüşıöçĞÜŞİÖÇ .\-]{2,24}$", re.UNICODE)


# ---------------- oturum tokenı (stateless HMAC) ----------------
def _b64e(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def make_token(user_id: int, email: str, guest: bool = False) -> str:
    payload = {"uid": user_id, "email": email, "exp": int(time.time()) + config.SESSION_TTL}
    if guest:  # PIN'siz hesaba yalnız adıyla girildi: sahipliği kanıtlanmadı, PIN koyamaz
        payload["guest"] = 1
    body = _b64e(json.dumps(payload, separators=(",", ":")).encode())
    sig = hmac.new(config.SECRET.encode(), body.encode(), hashlib.sha256).digest()
    return f"{body}.{_b64e(sig)}"


def verify_token(token: str) -> Optional[dict]:
    try:
        body, sig = token.split(".", 1)
        expect = hmac.new(config.SECRET.encode(), body.encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(_b64d(sig), expect):
            return None
        payload = json.loads(_b64d(body))
        if payload.get("exp", 0) < time.time():
            return None
        return payload
    except Exception:
        return None


# ---------------- deneme sınırı (bellekte; tek süreç) ----------------
class Limiter:
    """Pencere içinde anahtar başına en çok `limit` olay."""
    def __init__(self, limit: int, window: int) -> None:
        self.limit, self.window = limit, window
        self.hits: dict[str, list[float]] = {}

    def _recent(self, key: str) -> list[float]:
        edge = time.monotonic() - self.window
        recent = [t for t in self.hits.get(key, ()) if t > edge]
        if recent:
            self.hits[key] = recent
        else:
            self.hits.pop(key, None)
        return recent

    def blocked(self, key: str) -> bool:
        return len(self._recent(key)) >= self.limit

    def add(self, key: str) -> None:
        if len(self.hits) > 5000:
            for old in list(self.hits):
                self._recent(old)
        self.hits.setdefault(key, []).append(time.monotonic())

    def clear(self, key: str) -> None:
        self.hits.pop(key, None)


pin_fail_client = Limiter(5, 900)     # aynı hesap + aynı adres
pin_fail_account = Limiter(40, 3600)  # aynı hesap, bütün adresler
login_client = Limiter(80, 600)       # aynı adresten bütün girişler (ortak ofis adresi için geniş)
otp_client = Limiter(5, 900)
TOO_MANY = "Çok fazla deneme. Biraz sonra tekrar deneyin."


# ---------------- OTP ----------------
def _hash_code(email: str, code: str) -> str:
    return hashlib.sha256(f"{email}:{code}:{config.SECRET}".encode()).hexdigest()


def email_allowed(email: str) -> bool:
    email = email.lower()
    if config.ALLOW_EMAILS and email in config.ALLOW_EMAILS:
        return True
    if config.ALLOW_DOMAINS and email.split("@")[-1] in config.ALLOW_DOMAINS:
        return True
    return not config.ALLOW_EMAILS and not config.ALLOW_DOMAINS


async def request_otp(email: str, client: str = "") -> dict:
    email = email.strip().lower()
    if not EMAIL_RE.match(email):
        return {"ok": False, "error": "Geçersiz e-posta adresi."}
    if not email_allowed(email):
        return {"ok": False, "error": "Bu e-posta ile girişe izin verilmiyor."}

    row = await db.query_one("SELECT sent_at FROM otps WHERE email=?", (email,))
    if row and db.now() - row["sent_at"] < 45:
        return {"ok": False, "error": "Lütfen biraz bekleyip tekrar deneyin."}

    if otp_client.blocked(client):
        return {"ok": False, "error": TOO_MANY}
    otp_client.add(client)
    code = f"{secrets.randbelow(1_000_000):06d}"
    await db.execute(
        "INSERT INTO otps(email,code_hash,expires_at,attempts,sent_at) VALUES(?,?,?,0,?) "
        "ON CONFLICT(email) DO UPDATE SET code_hash=excluded.code_hash,"
        "expires_at=excluded.expires_at,attempts=0,sent_at=excluded.sent_at",
        (email, _hash_code(email, code), db.now() + 600, db.now()),
    )
    sent = await asyncio.to_thread(_send_email, email, code)
    resp = {"ok": True}
    if not sent and config.DEV_SHOW_OTP:
        log.warning("DEV OTP for %s = %s", email, code)
        resp["dev_code"] = code
    elif not sent:
        return {"ok": False, "error": "E-posta gönderilemedi. Yöneticiye bildirin."}
    return resp


async def verify_otp(email: str, code: str) -> dict:
    email = email.strip().lower()
    code = re.sub(r"\D", "", code or "")
    row = await db.query_one("SELECT * FROM otps WHERE email=?", (email,))
    if not row:
        return {"ok": False, "error": "Önce kod isteyin."}
    if row["attempts"] >= 6:
        return {"ok": False, "error": "Çok fazla deneme. Yeni kod isteyin."}
    if row["expires_at"] < db.now():
        return {"ok": False, "error": "Kodun süresi doldu. Yeni kod isteyin."}
    if not hmac.compare_digest(row["code_hash"], _hash_code(email, code)):
        await db.execute("UPDATE otps SET attempts=attempts+1 WHERE email=?", (email,))
        return {"ok": False, "error": "Kod hatalı."}

    await db.execute("DELETE FROM otps WHERE email=?", (email,))
    user = await _get_or_create_user(email)
    token = make_token(user["id"], email)
    return {"ok": True, "token": token, "user": {
        "id": user["id"], "email": email, "nickname": user["nickname"], "avatar": user["avatar"]}}


async def _hash_pin(pin: str, salt: str = "") -> str:
    # PIN oturum imza anahtarının ömründen bağımsızdır.
    salt = salt or os.urandom(16).hex()
    digest = await asyncio.to_thread(hashlib.pbkdf2_hmac, "sha256", pin.encode(),
                                     bytes.fromhex(salt), 600_000)
    return f"v2:{salt}:{digest.hex()}"


async def _pin_matches(pin: str, stored: str) -> bool:
    if stored.startswith("v2:"):
        candidate = await _hash_pin(pin, stored.split(":")[1])
    else:
        candidate = hashlib.sha256(f"pin:{pin}:{config.SECRET}".encode()).hexdigest()
    return hmac.compare_digest(stored, candidate)


_login_locks = [asyncio.Lock() for _ in range(128)]


def login_ident(username: str) -> str:
    """Hesap anahtarı. "İ".lower() görünmez bir birleşik nokta bırakır; atılmazsa İrem ≠ irem olur."""
    name = re.sub(r"\s+", " ", (username or "").strip())
    return "user:" + name.lower().replace("\u0307", "")


async def login_username(username: str, pin: str = "", client: str = "") -> dict:
    username = re.sub(r"\s+", " ", (username or "").strip())
    if login_client.blocked(client):
        return {"ok": False, "error": TOO_MANY}
    login_client.add(client)
    async with _login_locks[hash(login_ident(username)) % len(_login_locks)]:
        return await _login_username(username, pin, client)


async def set_pin(session: dict, pin: str) -> dict:
    """Oturumu açık kullanıcı PIN koyar. Var olan PIN buradan değiştirilemez."""
    if not re.fullmatch(r"[0-9]{4,8}", pin or ""):
        return {"ok": False, "error": "PIN 4-8 rakam olmalı."}
    if session.get("guest"):
        return {"ok": False, "error": "PIN yalnız hesabın ilk açıldığı cihazdan konabilir."}
    row = await db.query_one("SELECT pin_hash FROM users WHERE id=?", (session["uid"],))
    if not row:
        return {"ok": False, "error": "Hesap bulunamadı."}
    if row["pin_hash"]:
        return {"ok": False, "error": "Bu hesabın zaten PIN'i var."}
    await db.execute("UPDATE users SET pin_hash=? WHERE id=? AND pin_hash IS NULL",
                     (await _hash_pin(pin), session["uid"]))
    return {"ok": True}


async def _login_username(username: str, pin: str, client: str) -> dict:
    """Kullanıcı adıyla giriş. İsteğe bağlı PIN ile isim korunur."""
    pin = (pin or "").strip()
    if not USERNAME_RE.match(username):
        return {"ok": False, "error": "Kullanıcı adı 2-24 karakter olmalı (harf, rakam, boşluk)."}
    if pin and not re.fullmatch(r"[0-9]{4,8}", pin):
        return {"ok": False, "error": "PIN 4-8 rakam olmalı."}
    ident = login_ident(username)
    guest = False
    row = await db.query_one("SELECT * FROM users WHERE email=?", (ident,))

    if row:
        if row["pin_hash"]:
            if not pin:
                return {"ok": False, "need_pin": True, "error": "Bu isim PIN ile korumalı. PIN gir."}
            key = f"{ident}|{client}"
            if pin_fail_client.blocked(key) or pin_fail_account.blocked(ident):
                return {"ok": False, "need_pin": True, "error": TOO_MANY}
            if not await _pin_matches(pin, row["pin_hash"]):
                pin_fail_client.add(key)
                pin_fail_account.add(ident)
                return {"ok": False, "need_pin": True, "error": "PIN hatalı."}
            pin_fail_client.clear(key)
        elif pin:
            # Adı bilen herkes PIN koyup hesabı sahiplenemesin.
            return {"ok": False, "error": "Bu isim PIN'siz açılmış. PIN'siz gir; PIN'i hesabın "
                                          "ilk açıldığı cihazda profilden koyabilirsin."}
        else:
            guest = True
        if pin and not row["pin_hash"].startswith("v2:"):
            await db.execute("UPDATE users SET pin_hash=? WHERE id=?", (await _hash_pin(pin), row["id"]))
        await db.execute("UPDATE users SET last_login=? WHERE id=?", (db.now(), row["id"]))
        user = dict(row)
    else:
        avatar = random.choice(["🙂", "😎", "🦊", "🐼", "🦉", "🐯", "🦁", "🐵", "🐸",
                                "🐙", "🦄", "🐲", "🤖", "👾", "🎩", "🧙", "🦸", "🐺", "🦅", "🐬"])
        uid = await db.execute(
            "INSERT INTO users(email,nickname,avatar,pin_hash,created_at,last_login) "
            "VALUES(?,?,?,?,?,?)",
            (ident, username, avatar, await _hash_pin(pin) if pin else None, db.now(), db.now()),
        )
        row = await db.query_one("SELECT * FROM users WHERE id=?", (uid,))
        user = dict(row)

    token = make_token(user["id"], user["email"], guest)
    return {"ok": True, "token": token, "user": {
        "id": user["id"], "email": user["email"], "nickname": user["nickname"],
        "avatar": user["avatar"]}}


async def _get_or_create_user(email: str) -> dict:
    row = await db.query_one("SELECT * FROM users WHERE email=?", (email,))
    if row:
        await db.execute("UPDATE users SET last_login=? WHERE id=?", (db.now(), row["id"]))
        return dict(row)
    nickname = email.split("@")[0][:24]
    avatar = random.choice(["🙂", "😎", "🦊", "🐼", "🦉", "🐯", "🦁", "🐵", "🐸",
                            "🐙", "🦄", "🐲", "🤖", "👾", "🎩", "🧙", "🦸", "🐺", "🦅", "🐬"])
    uid = await db.execute(
        "INSERT INTO users(email,nickname,avatar,created_at,last_login) VALUES(?,?,?,?,?)",
        (email, nickname, avatar, db.now(), db.now()),
    )
    row = await db.query_one("SELECT * FROM users WHERE id=?", (uid,))
    return dict(row)


# ---------------- SMTP ----------------
def _send_email(to_email: str, code: str) -> bool:
    if not config.SMTP_USER or not config.SMTP_PASS:
        return False
    msg = EmailMessage()
    msg["Subject"] = f"{code} — EVREN Bilgi Yarışması giriş kodu"
    msg["From"] = f"{config.SMTP_FROM_NAME} <{config.SMTP_FROM}>"
    msg["To"] = to_email
    msg.set_content(
        f"Giriş kodun: {code}\n\nBu kod 10 dakika geçerlidir.\n"
        f"Giriş yapmadıysan bu e-postayı yok say.\n\n{config.PUBLIC_URL}"
    )
    msg.add_alternative(_email_html(code), subtype="html")
    try:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE  # self-signed mailserver sertifikası için
        if config.SMTP_PORT == 465:
            with smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORT, context=ctx, timeout=20) as s:
                s.login(config.SMTP_USER, config.SMTP_PASS)
                s.send_message(msg)
        else:
            with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=20) as s:
                if config.SMTP_STARTTLS:
                    s.starttls(context=ctx)
                s.login(config.SMTP_USER, config.SMTP_PASS)
                s.send_message(msg)
        return True
    except Exception as e:  # noqa
        log.error("SMTP gönderim hatası: %s", e)
        return False


def _email_html(code: str) -> str:
    return f"""<!doctype html><html><body style="margin:0;background:#0b1020;font-family:system-ui,-apple-system,Segoe UI,Roboto,sans-serif">
<table width="100%" cellpadding="0" cellspacing="0"><tr><td align="center" style="padding:32px 16px">
<table width="440" cellpadding="0" cellspacing="0" style="background:#141a33;border-radius:20px;overflow:hidden;border:1px solid #273157">
<tr><td style="padding:28px 32px;background:linear-gradient(135deg,#6366f1,#a855f7);color:#fff">
<div style="font-size:22px;font-weight:800">🧠 EVREN Bilgi Yarışması</div></td></tr>
<tr><td style="padding:32px;color:#cdd3ee">
<p style="margin:0 0 8px;font-size:15px">Giriş kodun:</p>
<div style="font-size:40px;font-weight:800;letter-spacing:10px;color:#fff;background:#0b1020;border-radius:14px;padding:18px;text-align:center;border:1px solid #273157">{code}</div>
<p style="margin:18px 0 0;font-size:13px;color:#8b93b8">Kod 10 dakika geçerlidir. Bu girişi sen başlatmadıysan e-postayı yok sayabilirsin.</p>
</td></tr></table></td></tr></table></body></html>"""
