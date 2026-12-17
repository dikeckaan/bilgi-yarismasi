"""Yapılandırma: ortam değişkenleri + sabitler."""
from __future__ import annotations
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
DATA_DIR = Path(os.getenv("BILGI_DATA_DIR", BASE_DIR.parent / "data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "bilgi.db"

# --- EVREN router (OpenAI uyumlu) ---
EVREN_BASE_URL = os.getenv("EVREN_BASE_URL", "http://127.0.0.1:8790/v1").rstrip("/")
EVREN_TOKEN = os.getenv("EVREN_TOKEN", os.getenv("ARMY_TOKEN", ""))

# --- Oturum imzası ---
# Oturum token'larını imzalayan anahtar. Herkesin bildiği bir varsayılan OLMAMALI (repo public):
# ayarlanmamışsa her açılışta rastgele üretilir (oturumlar yeniden başlatmada düşer → .env'de ayarla).
SECRET = os.getenv("BILGI_SECRET") or __import__("secrets").token_urlsafe(32)
SESSION_TTL = 60 * 60 * 24 * 30  # 30 gün

# --- E-posta (SMTP) ---
SMTP_HOST = os.getenv("SMTP_HOST", "127.0.0.1")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")  # ör. bilgi@freeinternet.us.kg
SMTP_PASS = os.getenv("SMTP_PASS", "")
SMTP_FROM = os.getenv("SMTP_FROM", SMTP_USER or "bilgi@freeinternet.us.kg")
SMTP_FROM_NAME = os.getenv("SMTP_FROM_NAME", "EVREN Bilgi Yarışması")
SMTP_STARTTLS = os.getenv("SMTP_STARTTLS", "1") == "1"
# E-posta gönderilemiyorsa (geliştirme) kodu log'a yaz:
DEV_SHOW_OTP = os.getenv("DEV_SHOW_OTP", "0") == "1"

PUBLIC_URL = os.getenv("PUBLIC_URL", "https://bilgi.kaandikec.com").rstrip("/")

# Giriş yöntemi: "username" (kullanıcı adı + isteğe bağlı PIN) ya da "email" (OTP).
AUTH_MODE = os.getenv("AUTH_MODE", "username").strip().lower()

# --- Erişim (herkes girebilir; isteğe bağlı kısıtlama) ---
# Virgülle ayrılmış e-posta allowlist; boşsa herkese açık.
ALLOW_EMAILS = {e.strip().lower() for e in os.getenv("ALLOW_EMAILS", "").split(",") if e.strip()}
# Virgülle ayrılmış domain allowlist; boşsa her domain.
ALLOW_DOMAINS = {d.strip().lower().lstrip("@") for d in os.getenv("ALLOW_DOMAINS", "").split(",") if d.strip()}

# --- Soru havuzu modelleri ---
MODEL_BY_DIFF = {
    "kolay": os.getenv("MODEL_KOLAY", "qwen3.8-flash-next"),
    "orta": os.getenv("MODEL_ORTA", "deepseek-v4.1-flash"),
    # router'ın kalite profili: önce glm-5.3, doluysa otomatik yedeğe düşer
    "zor": os.getenv("MODEL_ZOR", "evren-router-quality"),
}
VERIFY_MODEL = os.getenv("VERIFY_MODEL", "deepseek-v4.1-flash")
EMBED_MODEL = os.getenv("EMBED_MODEL", "qwen3-embedding-8b")
VERIFY_ENABLED = os.getenv("VERIFY_ENABLED", "1") == "1"

# --- Havuz hedefleri ---
LOW_WATER = int(os.getenv("LOW_WATER", "12"))    # bu sayının altına inince üret
HIGH_WATER = int(os.getenv("HIGH_WATER", "40"))  # bu sayıya kadar doldur
SEED_PER_BUCKET = int(os.getenv("SEED_PER_BUCKET", "8"))  # ilk tohum (arka planda)
GEN_BATCH = int(os.getenv("GEN_BATCH", "6"))     # tek çağrıda istenen soru sayısı
GEN_CONCURRENCY = int(os.getenv("GEN_CONCURRENCY", "2"))
DEDUP_THRESHOLD = float(os.getenv("DEDUP_THRESHOLD", "0.86"))
FLAG_QUARANTINE = int(os.getenv("FLAG_QUARANTINE", "3"))  # kaç şikayette karantina
# Büyük hedef: her kategoride CATEGORY_TARGET soru; günde DAILY_BUDGET üretim.
# "Hunharca" üretim: yüksek tavan. ~20 kategori × 2000 ≈ 40.000 soru.
# (Pratik sınır; bundan fazlası ORDER BY RANDOM() sorgularını yavaşlatır.)
CATEGORY_TARGET = int(os.getenv("CATEGORY_TARGET", "2000"))
DAILY_BUDGET = int(os.getenv("DAILY_BUDGET", "8000"))
# Bellek sınırı: dedup için kategori başına en fazla bu kadar vektör tutulur.
DEDUP_INDEX_MAX = int(os.getenv("DEDUP_INDEX_MAX", "1500"))

# --- Oyun ---
QUIZ_LEN = int(os.getenv("QUIZ_LEN", "10"))   # günlük yarışma (herkese aynı set)
# Oyuncunun seçebileceği soru/tur sayıları (tek kişilik, klasik oda, Zarta)
COUNT_CHOICES = [1, 5, 7, 14, 21]
COUNT_DEFAULT = 7


def pick_count(n) -> int:
    """İstemciden gelen sayıyı izinli seçeneklere sabitler."""
    try:
        n = int(n)
    except (TypeError, ValueError):
        return COUNT_DEFAULT
    return n if n in COUNT_CHOICES else COUNT_DEFAULT


# Eski kurulumlardaki daha kısa süre sınırını koru.
QUESTION_SECONDS = max(1, int(os.getenv("QUESTION_SECONDS", "30")))
QUESTION_LIMITS = {"kolay": 15, "orta": 20, "zor": 30}


def question_seconds(difficulty: str) -> int:
    return min(QUESTION_SECONDS, QUESTION_LIMITS.get(difficulty, QUESTION_LIMITS["orta"]))


# --- Zarta (blöf) modu ---
ZARTA_ROUNDS = int(os.getenv("ZARTA_ROUNDS", "6"))          # eski sabit; artık oda count'u kullanılır
ZARTA_WRITE_SECONDS = max(1, int(os.getenv("ZARTA_WRITE_SECONDS", "20")))   # sahte cevap yazma
ZARTA_VOTE_SECONDS = max(1, int(os.getenv("ZARTA_VOTE_SECONDS", "12")))     # oylama
ZARTA_PTS_TRUTH = int(os.getenv("ZARTA_PTS_TRUTH", "1000"))         # gerçeği bulmak
ZARTA_PTS_FOOL = int(os.getenv("ZARTA_PTS_FOOL", "500"))            # kandırmak (kişi başı)
ZARTA_PTS_MATCH = int(os.getenv("ZARTA_PTS_MATCH", "1000"))         # sahten gerçeğe denk gelirse

# Kategoriler birleştirildi (duplike yok). Mevcut anahtarlar korunur (eski sorular
# kaybolmasın), bazı görünen adlar yenilendi; 4 yeni anahtar eklendi.
CATEGORIES = [
    {"key": "genel-kultur", "name": "Genel Kültür", "icon": "🧠", "color": "#6366f1"},
    {"key": "atasozu", "name": "Atasözleri & Deyimler", "icon": "📜", "color": "#d97706"},
    {"key": "cografya", "name": "Coğrafya", "icon": "🌍", "color": "#10b981"},
    {"key": "baskentler", "name": "Başkentler", "icon": "🏙️", "color": "#0ea5e9"},
    {"key": "tarih", "name": "Tarih", "icon": "🏛️", "color": "#b45309"},
    {"key": "bilim", "name": "Bilim", "icon": "🔬", "color": "#06b6d4"},
    {"key": "teknoloji", "name": "Teknoloji & İnternet", "icon": "💻", "color": "#3b82f6"},
    {"key": "doga", "name": "Hayvanlar Âlemi & Doğa", "icon": "🦁", "color": "#84cc16"},
    {"key": "yemek", "name": "Yeme-İçme & Mutfak", "icon": "🍽️", "color": "#f97316"},
    {"key": "sinema-dizi", "name": "Filmler & Diziler", "icon": "🎬", "color": "#8b5cf6"},
    {"key": "disney", "name": "Disney", "icon": "🏰", "color": "#e11d8f"},
    {"key": "muzik", "name": "Müzik", "icon": "🎵", "color": "#f43f5e"},
    {"key": "spor", "name": "Spor", "icon": "⚽", "color": "#22c55e"},
    {"key": "sanat-edebiyat", "name": "Sanat & Edebiyat", "icon": "🎨", "color": "#ec4899"},
    {"key": "hukuk", "name": "Hukuk", "icon": "⚖️", "color": "#64748b"},
    {"key": "turkiye", "name": "Türkiye", "icon": "🇹🇷", "color": "#ef4444"},
    {"key": "dunya", "name": "Dünya & Politika", "icon": "🗺️", "color": "#14b8a6"},
    {"key": "mitoloji", "name": "Mitoloji & Din", "icon": "⚡", "color": "#a855f7"},
    {"key": "matematik", "name": "Matematik & Mantık", "icon": "🔢", "color": "#f59e0b"},
    {"key": "argo", "name": "Atasözleri & Deyimler (18+)", "icon": "🤬", "color": "#be123c", "nsfw": True},
]
# 18+ / küfürlü kategori: evren-refuseless ile üretilir, doğrulayıcı atlanır.
NSFW_CATEGORIES = {"argo"}
# 18+ kategoriler odalarda seçilebilsin mi? (ROOM_NSFW=0 ile kapatılır)
ROOM_NSFW = os.getenv("ROOM_NSFW", "1").strip().lower() not in ("0", "false", "no", "off", "")
REFUSELESS_MODEL = os.getenv("REFUSELESS_MODEL", "evren-refuseless")
# Premium model yoğunsa (429/zaman aşımı) düşülecek hızlı/çalışan model
FALLBACK_MODEL = os.getenv("FALLBACK_MODEL", "qwen3.8-flash-next")
NSFW_TARGET = int(os.getenv("NSFW_TARGET", "15"))   # argo yavaş; havuzu küçük tut
CATEGORY_KEYS = [c["key"] for c in CATEGORIES]
# "karışık" modlar yalnız bunlardan seçer: 18+ kategori sadece açıkça seçilince gelir
SAFE_CATEGORY_KEYS = [k for k in CATEGORY_KEYS if k not in NSFW_CATEGORIES]
CATEGORY_BY_KEY = {c["key"]: c for c in CATEGORIES}
DIFFICULTIES = ["kolay", "orta", "zor"]
DIFF_MULT = {"kolay": 1.0, "orta": 1.5, "zor": 2.0}
