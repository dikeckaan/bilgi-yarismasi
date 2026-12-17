# EVREN mobil uygulaması

Capacitor 8 ve Node.js 22+ kullanılır. Web arayüzü paketin içindedir. Giriş, sorular, puan ve odalar çevrimiçi FastAPI sunucusuna bağlıdır. Web sürümünde aynı kaynak kullanılır. Mobil sürüm HTTPS ve WSS ile bağlanır. WebView kaynakları Android için `https://localhost`, iOS için `capacitor://localhost` olarak sınırlandırılmıştır.

## İlk kurulum

Depo kökünde başlayın. İlk üretimde yalnız ihtiyaç duyduğunuz platformları ekleyebilirsiniz.

```sh
cd mobile
npm ci
npm run prepare:web
npx cap add android
npx cap add ios
npm run sync
```

Varsayılan sunucu depodaki `https://bilgi.kaandikec.com` adresidir. Test ortamında güncel API sürümünü çalıştırın ve örneğin `BILGI_API_URL=https://test.example.org npm run sync` ile adresi değiştirin. Adres kullanıcıların görebildiği pakete yazılır. Gizli değer koymayın.

Web değişikliklerinden sonra `npm run sync` çalıştırın. Android Studio ve Android SDK kurulu makinede `npx cap open android` ile projeyi açıp cihaz seçin. iOS için macOS ve Xcode üzerinde `npx cap open ios` kullanın. Geliştirici takımını seçin ve simülatörde veya cihazda çalıştırın.

`www`, `android` ve `ios` şimdilik üretilmiş yerel çıktılardır. Yerel platform kodu eklenirse android ve ios klasörlerini sürüm kontrolüne alın. Web kaynaklarını yalnız bilgi/static altında düzenleyin.

## Yayın öncesi

- Geçici uygulama kimliği `com.kaandikec.bilgi` için sahipliği doğrulayın. İkonları ve açılış ekranını platformlara uygun üretin.
- Gerçek cihazda klavye, çentik, geri hareketi, arka plandan dönüş, bağlantı değişimi ve oda davetlerini sınayın. Davetler şimdilik web bağlantısıdır.
- Oturum verileri için Keychain ve Android Keystore entegrasyonunu, hesap silmeyi, gizlilik bildirimlerini ve 18+ içerik politikasını tamamlayın.
- İmzalama ve mağaza gönderimi ayrı adımlardır. Bu kurulumda APK, AAB veya IPA üretilmedi.
