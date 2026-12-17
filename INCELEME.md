# EVREN inceleme raporu

17 Aralık 2026 · Başlangıç sürümü `4b9da35`. Önceki arayüz ve oyun akışı değişiklikleri bu sürümde bulunuyordu. `imgbot` dalındaki `3641269` değişikliğinden beş PNG alındı.

## Düzeltilen davranışlar

| Alan | Bulgu ve değişiklik | Kontrol |
| --- | --- | --- |
| Solo | Açıklama süresi sonraki sorunun hız puanından düşüyordu. Yeni istemci, Devam düğmesine basınca soruyu alıyor. Eski istemcinin yanıt biçimi korundu. | Python ve Chromium |
| Süre | Süre geçtikten sonra doğru şık hâlâ puan getirebiliyordu. Sunucu süreyi solo, klasik oda ve blöf aşamalarında denetliyor. | Solo sınır testi, oda kod incelemesi |
| Eşzamanlılık | Aynı oyun için iki yanıt iç içe işlenebiliyordu. Tek süreç içinde aynı oyunun işlemleri sıraya alındı. | Kod incelemesi |
| Günlük | Birden fazla oturum açılabiliyordu. Aynı gün tekrar başlatma mevcut oyuna dönüyor. Genel başlangıç uç noktası yalnız solo ve adaptif mod kabul ediyor. | Python |
| Gün değişimi | Yerel tarih ve UTC karışıyordu. Soru seçimi ve sonuç kaydı UTC kullanıyor. Gece yarısını geçen oyun başladığı güne yazılıyor. | Kod incelemesi |
| Soru havuzu | Az sayıda yeni soru kaldığında eski sorular yeni soruların yerini alabiliyordu. Artık yalnız eksik sayı tamamlanıyor. | Kod incelemesi |
| Bildirim | Aynı hesap aynı sorunun sayacını defalarca artırabiliyordu. Kullanıcı ve soru başına tek kayıt tutuluyor. Bağlantı hatasında istemci başarı göstermiyor. | Python |
| Giriş | E-posta modunda kullanıcı adıyla da giriş yapılabiliyordu. Sunucu mod denetimi eklendi. | Python |
| PIN | Oturum anahtarı değişince PIN doğrulaması bozuluyordu. Yeni kayıtlar ayrı tuz ve PBKDF2 kullanıyor. Eski kayıtlar başarılı girişte taşınıyor. | Anahtar değişimi testi |
| Kategoriler | Oda kurarken 18+ kategori seçilebiliyordu. İstemci listesi ve sunucu doğrulaması düzeltildi. Adaptif kısayoluna soru sayısı seçimi eklendi. | Python ve arayüz incelemesi |
| Canlı bağlantı | Değiştirilen soketten gelen eski mesajlar işlenebiliyordu. Zortlama oylamasına geri dönüşte soru ve kategori eksikti. | Kod incelemesi |
| Zortlama | Tur sonucu toplamı eksikti. Boş havuzda başlangıç ekranı takılabiliyordu. Sonuca toplam, hata akışına lobi yayını eklendi. | Botlu turda Tur 1/1 doğrulandı |
| PWA | Başarısız veya başka bir sayfaya ait yanıt ana sayfa önbelleğini değiştirebiliyordu. Yalnız başarılı kök sayfa güncelleniyor. | Kod incelemesi |
| Arayüz | Son yedi gün filtresi takvim haftası gibi etiketlenmişti. Podyumda metin taşıyordu. Hareket azaltma tercihinde konfeti çalışıyordu. | Chromium ve kod incelemesi |

## Kalan riskler ve sınırlar

- Eski PIN kayıtları için geçiş tamamlanana kadar mevcut BILGI_SECRET korunmalı. Önceden kaybolmuş anahtarla üretilen PIN'ler bu geçişle kurtarılamaz. PIN'siz kullanıcı adları kalıcı hesap sahipliği sağlamaz.
- Canlı odalar bellekte. Sunucu yeniden başlatılınca oda kaybolur. Birden fazla süreç için paylaşımlı oda ve eşzamanlılık yönetimi gerekir.
- Cevap sunucuda kaydedilip yanıt ağda kaybolursa tekrar deneme aynı sonucu geri vermeyebilir. Oyun, sayaç ve profil güncellemeleri tek SQLite işlemi içinde değil. Kesinti ve yük testleri gerekli.
- Günlük yarışmaya geri dönüşte önceki cevapların renkli noktaları yeniden oluşturulmuyor. Havuz tükenirse önceki oyunlardan soru tekrarı mümkün.
- Harici SMTP, EVREN, üretim dağıtımı, gerçek cihazlar, uygulama mağazaları ve tüm soru içeriklerinin doğruluğu sınanmadı. WebSocket oturum bilgilerini erişim günlüklerinden ayıklamak ve üretim öncesi giriş denemesi sınırlarını gözden geçirmek gerekiyor.

## Doğrulama

Depo kökünde `.venv/bin/python -m unittest discover -s tests` ile 10 ve `node --test tests/client.test.cjs` ile 2 test geçti. Chromium'da kullanıcı adıyla giriş, tek soruluk oyun sonu, çok sorulu oyunda ilerleme, profil, sıralama ve oda ekranları kontrol edildi. 320, 390, 844 ve 1280 piksel genişliklerinde sayfa taşması kontrol edildi. Klasik ve Zortlama odaları bir botla, kısa tur süreleriyle oynandı. Üç uzun adla podyum 320 ve 390 pikselde kontrol edildi.

## Tasarım ve mobil

Kupa çizimi uygulamaya özel SVG. [Nunito](https://www.npmjs.com/package/@fontsource-variable/nunito), [DM Sans](https://www.npmjs.com/package/@fontsource-variable/dm-sans) ve [Lucide](https://www.npmjs.com/package/lucide-static) npm üzerinden alındı. Lisanslar statik dosyalarla birlikte. İnternet üzerinden tasarım rehberi sayfalarına erişim doğrulanamadı.

[Android ve iOS kurulumu](mobile/README.md) için iki platform projesi yerelde üretildi ve Capacitor dosya eşitlemesi çalıştırıldı.
