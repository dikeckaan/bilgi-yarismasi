# 🧠 Bilgi Yarışması

Arkadaşlarınla canlı oynayabileceğin Türkçe bilgi yarışması ve **Zortlama** blöf oyunu.
Tarayıcıda çalışır, telefona uygulama gibi kurulur (PWA).

## Özellikler

- **20 kategori × 3 zorluk:** Karışık ve **Adaptif** seçenekleri de var. Adaptif mod zorluğu performansına göre ayarlar.
  - Klasik soru havuzu ~9.700 soru: geniş kategorilerde en az 500, dar kategorilerde (başkentler, matematik, hukuk, Disney) en az 300.
  - **Argo (18+)** kategorisi Karışık, Adaptif, günlük yarışma ve odalara girmez. Yalnızca adıyla seçilince oynanır.
- **Soru sayısını sen seç:** tek kişilik oyunda, odada ve Zortlama'da 1, 5, 7, 14 ya da 21 soru/tur.
- **Oyun modları:**
  - **Hızlı Oyun** ve **Adaptif:** tek kişilik oynanır.
  - **Günün Yarışması:** herkes aynı 10 soruyu çözer, ayrı bir lider tablosu var.
  - **Canlı Oda:** Kahoot tarzı, WebSocket ile oynanır.
    - Oda kodları kolay okunan Türkçe kelimelerden oluşur (KIRPI, SIMIT…).
    - Herkes soruları aynı anda görür, oyun sonunda herkes odanın sıralamasını görür.
    - Odaya **bot** eklenebilir.
  - **Zortlama:** blöf modu, aşağıda anlatılıyor.
- **Puanlama:** doğru cevap + hız bonusu + seri çarpanı + zorluk çarpanı.
- **Profil, rozetler, lider tabloları:** tek oyunculu oyunlar kategoriye göre tüm zamanlar ve son 7 gün için sıralanır. Karışık oyunlar ve günlük yarışma ayrı listelenir.
- **Tekrar yok:** aynı soru aynı kişiye ikinci kez gelmez. Şıklar her oyuncuya farklı sırada gösterilir.
- **Şikâyet/karantina:** oyuncular hatalı soruyu bildirebilir. Belli sayıda şikâyet alan soru oyundan çıkar.

## 🤡 Zortlama (blöf modu)

Odada oynanan blöf oyunu. Az bilinen bir soru gelir, cevap şıkları görünmez.

1. **Yaz:** Herkes doğru cevap gibi görünecek **sahte bir cevap** uydurur.
   - Doğru cevabı ya da başka birinin yazdığı cevabı yazarsan kabul edilmez.
   - Büyük/küçük harf, "yaklaşık" gibi ekler ve "kırk" ile "40" farkı sayılmaz.
2. **Seç:** Sahte cevaplar gerçek cevapla karıştırılıp herkese gösterilir. Herkes gerçeği bulmaya çalışır.
3. **Sonuç:** Puan üç şekilde kazanılır:
   - Gerçeği bulursan puan alırsın.
   - Senin sahtene kanan her kişi için puan alırsın; o kişiyi **zortlamış** olursun.
   - Uydurduğun cevap tesadüfen gerçeğe denk gelirse ödül alırsın.

   Kanan kişi ekranda **"ZORT! Zortlatıldın!"** yazısını görür. Turun **zortçusu** ilan edilir.

- **Soru havuzu:** ~3.800 soru. Hepsi açık uçlu; "X mi Y mi" ya da evet/hayır gibi cevabı birkaç seçenekle sınırlı sorular yok.
- **Botlar:** Botlar da sahte cevap yazar ve oy verir. Her sorunun hazır, inandırıcı sahte cevapları var.

## 📲 Uygulama olarak kurma (PWA)

Site kurulabilir bir web uygulamasıdır. Kurulunca ana ekranda simgesi olur ve tam ekran açılır.

- **Android (Chrome):** Profil → **📲 Uygulama olarak yükle** → **Yükle**. Chrome bazen adres çubuğunda da kurmayı teklif eder.
- **iPhone/iPad (Safari):** **Paylaş** → **Ana Ekrana Ekle**.
- **Masaüstü (Chrome/Edge):** adres çubuğundaki yükleme simgesi.

Service worker (`static/sw.js`) uygulama kabuğunu önbelleğe alır, böylece uygulama hızlı açılır.

- **Önbelleğe alınmayanlar:** `/api/*` ve `/ws/*`. Oyun verisi ve canlı odalar her zaman sunucudan gelir.
- **Güncelleme:** Sayfa her açılışta önce ağdan istenir. Yeni sürüm yayınlanınca kurulu uygulama kendiliğinden güncellenir.

İlgili dosyalar:
- `static/manifest.webmanifest`
- `static/sw.js`
- `static/icons/`: 192 ve 512 piksel simgeler, maskable sürümleri ve `apple-touch-icon`.

## Soru ekleme (deploy gerekmez)

Sunucu `gen/` klasörünü 30 saniyede bir tarar. Buraya bırakılan JSON dosyaları otomatik olarak havuza eklenir; yeniden derleme ya da deploy gerekmez. Aynı soru iki kez eklenmez.

| Dosya | Biçim |
|---|---|
| `gen/<kategori>__<etiket>.json` | Klasik: `[{"soru", "secenekler": [4 şık], "dogru": 0-3, "zorluk", "aciklama", "konu"}]` |
| `gen/zarta/<kategori>__<etiket>.json` | Zortlama: `[{"soru", "cevap", "sahte": [≥3 sahte cevap], "konu"}]` |

- Kategori dosya adının `__` öncesindeki kısmından okunur. Örnek: `tarih__r3a.json`.
- Klasik sorularda doğru şıkkın yeri önemsizdir; şıklar sunucuda her oyuncu için karıştırılır.
- Dosyayı önce başka bir yerde hazırlayıp sonra `mv` ile taşı. Yarım yazılmış bir dosya taranırsa eksik içe alınır.

## Mimari

```
Tarayıcı / PWA ── /api/* (REST) + /ws/room/* (WebSocket) ──► FastAPI (bilgi.main:app)
                                                              │
                          SQLite (data/bilgi.db)  ◄───────────┤  kullanıcı, skor, soru havuzları
                          gen/*.json (salt okunur)  ──────────┤  dinamik soru içe alma
                          OpenAI uyumlu LLM router (ops.) ◄───┤  soru üretimi + doğrulama + embedding
                          SMTP (ops.) ◄───────────────────────┘  e-posta ile giriş kodu
```

Dosyalar:

| Dosya | İçerik |
|---|---|
| `bilgi/config.py` | ayarlar |
| `db.py` | SQLite |
| `auth.py` | giriş ve oturum |
| `pool.py` | soru havuzu, tekrar önleme, `gen/` içe alma |
| `game.py` | tek kişilik oyun |
| `rooms.py` | canlı oda, Zortlama, botlar |
| `wordcodes.py` | oda kodu kelimeleri |
| `main.py` | API |
| `static/` | arayüz ve PWA dosyaları |

## Çalıştırma (geliştirme)

```bash
cp .env.example .env    # en azından BILGI_SECRET'i uzun rastgele bir değerle doldur
./run-dev.sh            # http://127.0.0.1:8077
```

Giriş yöntemi `AUTH_MODE` ile seçilir:
- `username` (varsayılan): kullanıcı adı + PIN.
- `email`: e-postaya 6 haneli kod gelir. `DEV_SHOW_OTP=1` iken e-posta gönderilemezse kod log'a yazılır.

## Yayın (Coolify)

`master` dalı Coolify'da git kaynaklı bir uygulamadır (Dockerfile). Sunucu her gece 02:00'de (Türkiye) yeni commit varsa kurar; sağlık kontrolü (`/healthz`) tutmazsa önceki sürüme döner. Sunucudaki klasörde kod düzenlenmez.

- Uygulama konteynerde `:8080`'de çalışır, host'a port açmaz; dışarıya Cloudflare tüneliyle çıkar.
- `/data` (veritabanı) ve `gen/` sunucudaki klasörlerden bağlanır; ortam değişkenleri Coolify'dadır.

## Önemli ortam değişkenleri

| Değişken | Açıklama |
|---|---|
| `BILGI_SECRET` | Oturum imzası, uzun ve rastgele olmalı. **Mutlaka ayarla.** Ayarlanmazsa her açılışta rastgele bir anahtar üretilir ve oturumlar düşer. |
| `AUTH_MODE` | `username` veya `email` |
| `ROOM_NSFW` | `1` (varsayılan): 18+ kategoriler odalarda seçilebilir; `0`: kapalı |
| `SMTP_*` | E-posta ile giriş kodu (`AUTH_MODE=email` için) |
| `EVREN_BASE_URL` / `EVREN_TOKEN` | İsteğe bağlı OpenAI uyumlu LLM router (arka planda soru üretimi) |
| `POOL_EVREN_WORKER` | `0` olursa arka plan üretimi kapanır, sorular yalnızca `gen/`'den gelir |
| `ALLOW_EMAILS` / `ALLOW_DOMAINS` | Boş bırakılırsa herkes girebilir |
| `QUESTION_SECONDS` | Üst sınır (varsayılan 30 sn). Kolay 15, orta 20, zor 30 sn. |
| `ZARTA_WRITE_SECONDS` / `ZARTA_VOTE_SECONDS` | Zortlama yazma ve seçme süreleri (20 ve 12 sn) |
| `ZARTA_PTS_TRUTH` / `ZARTA_PTS_FOOL` / `ZARTA_PTS_MATCH` | Zortlama puanları |

## Geliştirme belgeleri

- [İnceleme ve test raporu](INCELEME.md)
- [Android ve iOS kurulumu](mobile/README.md)


## Unutulan kullanıcı adı PIN’i (sunucu yöneticisi)

Hesap sahibini doğruladıktan sonra uygulamanın çalıştığı sunucuda,
girişte kullanılan kullanıcı adıyla çalıştırın:

```sh
docker exec -it "$(docker ps -qf name=wt72pdluixnuzmejrjdxghoa)" python -m bilgi.reset_pin "Kullanıcı Adı"
```

Yeni PIN iki kez, ekranda görünmeden sorulur. Komut yeni hesap açmaz, PIN
korumasını kaldırmaz, profil ve puanları silmez. Açık oturumları kapatmaz.
PIN’i komut satırına veya sohbete yazmayın.
