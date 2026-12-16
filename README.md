# 🧠 EVREN Bilgi Yarışması

Ekip arkadaşlarıyla oynanan, **EVREN LLM** ile soru üreten web tabanlı bilgi yarışması.
Giriş e-posta OTP ile (docker-mailserver), sorular arka planda sürekli üretilir ve
anlamsal olarak tekrar etmeyecek şekilde optimize edilir.

## Özellikler

- **E-posta ile giriş** — herkes kendi e-postasına gelen 6 haneli kodla girer (SMTP: mailserver).
- **15 kategori × 3 zorluk** + Karışık + **Adaptif** (zorluk performansına göre uyarlanır).
- **Soru havuzu (önden hazır + tüketildikçe arkada üretim):**
  - Zorluğa göre model seçimi: kolay→`qwen3.8-flash-next`, orta→`deepseek-v4.1-flash`, zor→`glm-5.3`.
  - **Anlamsal tekrar önleme:** her soru `qwen3-embedding-8b` ile vektörleştirilir; kosinüs
    benzerliği eşiği aşan sorular havuza alınmaz (yakın tekrarları da eler).
  - **İkinci-model doğrulaması:** üretilen her soru ayrı bir modelce denetlenir
    (doğru şık, tek cevaplılık, netlik); geçmeyen atılır.
  - **Düşük/yüksek su seviyesi:** her kova `LOW_WATER` altına inince arka plan işçisi
    `HIGH_WATER`'a kadar doldurur. Oyun sırasında havuz azalınca üretim tetiklenir.
  - **Kullanıcı bazlı tekrar önleme:** aynı soru aynı kişiye tekrar gelmez; az servis
    edilmiş sorular öne alınır.
  - **Şikayet/karantina:** oyuncu hatalı soruyu bildirir, N şikayette soru devre dışı kalır.
- **Oyun modları:** Hızlı Oyun, Adaptif, Günün Sorusu (herkes aynı 10 soru + lider tablosu),
  **Canlı Çok Oyunculu Oda** (Kahoot tarzı, WebSocket; oda kodu, eşzamanlı sorular, canlı
  sıralama, podyum).
- **Puanlama:** doğru + hız bonusu + seri çarpanı + zorluk çarpanı.
- **Profil & rozetler, lider tabloları** (tüm zamanlar / hafta / günün).
- Koyu temalı, animasyonlu, mobil uyumlu arayüz (çerçevesiz vanilla JS).

## Mimari

```
Tarayıcı ── /api/* (REST) + /ws/room/* (WebSocket) ──► FastAPI (bilgi.main:app)
                                                         │
                         SQLite (data/bilgi.db)  ◄───────┤  kullanıcı, skor, soru havuzu, embedding
                                                         │
                         EVREN router (OpenAI uyumlu) ◄──┘  üretim + doğrulama + embedding
                         docker-mailserver (SMTP) ◄──────┘  giriş kodu e-postası
```

Dosyalar: `bilgi/config.py` ayarlar · `db.py` SQLite · `evren.py` router istemcisi ·
`auth.py` OTP+oturum · `pool.py` üretim/dedup/işçi · `game.py` oyun mantığı ·
`rooms.py` canlı oda · `main.py` API · `static/` arayüz.

## Çalıştırma (geliştirme, host üzerinde)

```bash
cp .env.example .env    # EVREN_TOKEN (evren-army ARMY_TOKEN) ve BILGI_SECRET doldur
./run-dev.sh            # http://127.0.0.1:8077
```
`DEV_SHOW_OTP=1` iken e-posta gönderilemezse giriş kodu yanıtta/log'da görünür.

## Yayın (Docker + mevcut Cloudflare tüneli)

```bash
cp .env.example .env    # SMTP_USER/PASS (bilgi@freeinternet.us.kg), PUBLIC_URL, BILGI_SECRET
docker compose up -d --build
```
- Uygulama `127.0.0.1:8080`'de. EVREN'e erişim için compose, `evren-army_edge` dış ağına
  bağlanır (`EVREN_BASE_URL=http://router:8790/v1`). Ağ adını `docker network ls` ile doğrula.
- `bilgi.kaandikec.com` için mevcut bir Cloudflare tüneline ingress + DNS CNAME eklenir
  (deploy adımı ayrıca yapılır).

## Önemli ortam değişkenleri

| Değişken | Açıklama |
|---|---|
| `EVREN_BASE_URL` | router kökü (`/v1`) |
| `EVREN_TOKEN` | evren-army `ARMY_TOKEN` |
| `BILGI_SECRET` | oturum imzası (uzun rastgele) |
| `SMTP_*` | giriş kodu e-postası |
| `ALLOW_EMAILS` / `ALLOW_DOMAINS` | boş = herkes girebilir |
| `LOW_WATER`/`HIGH_WATER`/`GEN_BATCH`/`VERIFY_ENABLED` | havuz ayarları |
