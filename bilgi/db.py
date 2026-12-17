"""SQLite veri katmanı (WAL, thread havuzunda çalışır)."""
from __future__ import annotations
import sqlite3
import asyncio
import json
import time
from typing import Any, Optional

from . import config

_conn: Optional[sqlite3.Connection] = None
# Tek bağlantı thread'ler arası eşzamanlı kullanılamaz; tüm erişimi serile.
_lock = asyncio.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT UNIQUE NOT NULL,
    nickname TEXT NOT NULL,
    avatar TEXT DEFAULT '🙂',
    pin_hash TEXT,
    created_at REAL NOT NULL,
    last_login REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS otps (
    email TEXT PRIMARY KEY,
    code_hash TEXT NOT NULL,
    expires_at REAL NOT NULL,
    attempts INTEGER DEFAULT 0,
    sent_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS questions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category TEXT NOT NULL,
    difficulty TEXT NOT NULL,
    subtopic TEXT DEFAULT '',
    question TEXT NOT NULL,
    options TEXT NOT NULL,          -- JSON list[str]
    correct_index INTEGER NOT NULL,
    explanation TEXT DEFAULT '',
    norm_hash TEXT NOT NULL,
    embedding BLOB,
    model TEXT DEFAULT '',
    status TEXT DEFAULT 'active',    -- active | quarantined
    flags INTEGER DEFAULT 0,
    times_served INTEGER DEFAULT 0,
    correct_count INTEGER DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_q_bucket ON questions(category, difficulty, status);
CREATE UNIQUE INDEX IF NOT EXISTS idx_q_hash ON questions(norm_hash);

CREATE TABLE IF NOT EXISTS question_reports (
    user_id INTEGER NOT NULL,
    question_id INTEGER NOT NULL,
    PRIMARY KEY (user_id, question_id)
);
CREATE TRIGGER IF NOT EXISTS count_question_report AFTER INSERT ON question_reports
BEGIN
    UPDATE questions SET flags=flags+1 WHERE id=NEW.question_id;
END;
CREATE TABLE IF NOT EXISTS seen (
    user_id INTEGER NOT NULL,
    question_id INTEGER NOT NULL,
    seen_at REAL NOT NULL,
    PRIMARY KEY (user_id, question_id)
);
CREATE TABLE IF NOT EXISTS games (
    id TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    mode TEXT NOT NULL,
    category TEXT,
    difficulty TEXT,
    question_ids TEXT NOT NULL,      -- JSON list[int]
    idx INTEGER DEFAULT 0,
    issued_at REAL,
    score INTEGER DEFAULT 0,
    correct INTEGER DEFAULT 0,
    streak INTEGER DEFAULT 0,
    best_streak INTEGER DEFAULT 0,
    finished INTEGER DEFAULT 0,
    created_at REAL NOT NULL,
    cur_diff TEXT
);
CREATE TABLE IF NOT EXISTS daily (
    day TEXT PRIMARY KEY,
    question_ids TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS daily_results (
    day TEXT NOT NULL,
    user_id INTEGER NOT NULL,
    score INTEGER NOT NULL,
    correct INTEGER NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY (day, user_id)
);
CREATE INDEX IF NOT EXISTS idx_games_user ON games(user_id, finished);

CREATE TABLE IF NOT EXISTS zarta_q (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category TEXT NOT NULL,
    question TEXT NOT NULL,       -- açık uçlu soru
    answer TEXT NOT NULL,         -- gerçek (kısa) cevap
    norm_hash TEXT NOT NULL,
    times_served INTEGER DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_zq_hash ON zarta_q(norm_hash);
"""


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(config.DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.executescript(SCHEMA)
    # göç: eski db'lere pin_hash ekle
    cols = {r[1] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
    if "pin_hash" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN pin_hash TEXT")
        conn.commit()
    # göç: zarta sorularına botların kullanacağı hazır sahte şıklar (JSON liste)
    zcols = {r[1] for r in conn.execute("PRAGMA table_info(zarta_q)").fetchall()}
    if "fakes" not in zcols:
        conn.execute("ALTER TABLE zarta_q ADD COLUMN fakes TEXT")
        conn.commit()
    # göç: oyuncunun seçtiği soru sayısı (adaptif modda sabit dizi olmadığı için gerekli)
    gcols = {r[1] for r in conn.execute("PRAGMA table_info(games)").fetchall()}
    if "total" not in gcols:
        conn.execute("ALTER TABLE games ADD COLUMN total INTEGER")
        conn.commit()
    return conn


async def init() -> None:
    global _conn
    _conn = await asyncio.to_thread(_connect)


def conn() -> sqlite3.Connection:
    assert _conn is not None, "db not initialised"
    return _conn


# ---- yardımcı eşzamanlı sarmalayıcılar ----
def _q(sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    cur = conn().execute(sql, params)
    return cur.fetchall()


def _q1(sql: str, params: tuple = ()) -> Optional[sqlite3.Row]:
    cur = conn().execute(sql, params)
    return cur.fetchone()


def _exec(sql: str, params: tuple = ()) -> int:
    c = conn()
    cur = c.execute(sql, params)
    c.commit()
    return cur.lastrowid


async def query(sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    async with _lock:
        return await asyncio.to_thread(_q, sql, params)


async def query_one(sql: str, params: tuple = ()) -> Optional[sqlite3.Row]:
    async with _lock:
        return await asyncio.to_thread(_q1, sql, params)


async def execute(sql: str, params: tuple = ()) -> int:
    async with _lock:
        return await asyncio.to_thread(_exec, sql, params)


async def execute_many(sql: str, rows: list[tuple]) -> None:
    def run():
        c = conn()
        c.executemany(sql, rows)
        c.commit()
    async with _lock:
        await asyncio.to_thread(run)


def now() -> float:
    return time.time()


def jdump(x: Any) -> str:
    return json.dumps(x, ensure_ascii=False)
