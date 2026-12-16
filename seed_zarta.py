"""Zarta (blöf) soru tohumu: açık uçlu, kısa cevaplı, eğlenceli.
  docker exec bilgi-app python /app/seed_zarta.py"""
import asyncio
from bilgi import db, pool

# (kategori, soru, kısa_gerçek_cevap)
Z = [
 ("genel-kultur","Bir ahtapotun kaç tane kalbi vardır?","3"),
 ("genel-kultur","Dünyanın en küçük okyanusu hangisidir?","Arktik"),
 ("genel-kultur","Bir salyangozun kaç dişi olabilir (yaklaşık, binlerce)?","Binlerce"),
 ("genel-kultur","İnsan vücudundaki en güçlü kas hangisidir?","Çene (masseter)"),
 ("genel-kultur","Bal asla bozulur mu bozulmaz mı?","Bozulmaz"),
 ("yemek","Pizza margherita adını hangi kraliçeden alır?","Margherita"),
 ("yemek","Ketçap bir zamanlar ABD'de ne olarak satıldı?","İlaç"),
 ("yemek","Muz botanik olarak meyve mi sebze mi? (meyve türü)","Meyve (çilek-dut)"),
 ("yemek","Dünyanın en pahalı baharatı hangisidir?","Safran"),
 ("yemek","Çikolata ilk olarak nasıl tüketiliyordu?","İçecek"),
 ("doga","Bir grup kediye İngilizcede ne denir?","Clowder"),
 ("doga","Flamingolar neden pembedir? (yedikleri)","Karides/yosun"),
 ("doga","Deve hörgücünde ne depolar?","Yağ"),
 ("doga","Bir karınca kendi ağırlığının kaç katını taşıyabilir?","50 kat"),
 ("doga","Deniz yıldızının beyni var mı?","Yok"),
 ("doga","Yavru kanguruya ne denir?","Joey"),
 ("tarih","Kleopatra hangi piramitlere zaman olarak daha yakın yaşadı: inşası mı iPhone mu?","iPhone"),
 ("tarih","Eiffel Kulesi başta kaç yıllığına yapıldı (sökülmesi planlıydı)?","20 yıl"),
 ("tarih","Oxford Üniversitesi mi yoksa Aztek İmparatorluğu mu daha eski?","Oxford"),
 ("tarih","İlk bilgisayar 'bug'ı gerçek bir ne idi?","Güve"),
 ("cografya","Dünyada en çok gölü olan ülke hangisidir?","Kanada"),
 ("cografya","Sahra Çölü'nde bazen ne yağar?","Kar"),
 ("cografya","Vatikan bir şehir mi ülke mi?","Ülke"),
 ("cografya","Avustralya'da insandan çok ne vardır?","Kanguru/koyun"),
 ("cografya","Rusya kaç saat dilimine yayılır?","11"),
 ("bilim","Işık Güneş'ten Dünya'ya yaklaşık kaç dakikada gelir?","8 dakika"),
 ("bilim","Camın akışkan mı katı mı olduğu tartışılır; oda sıcaklığında nedir?","Katı"),
 ("bilim","Venüs'te bir gün mü yılı mı daha uzundur?","Gün"),
 ("bilim","İnsan vücudundaki en küçük kemik nerededir?","Kulakta"),
 ("bilim","Altın yıldızlarda nasıl oluşur?","Patlamalarda"),
 ("spor","Golf topunun üzerinde neden çukurlar var?","Daha uzağa gitsin"),
 ("spor","Basketbol potası yerden kaç metre yüksektedir?","3,05 m"),
 ("spor","Olimpiyat madalyaları tamamen altın mı?","Hayır"),
 ("muzik","Bir piyanoda kaç tuş vardır?","88"),
 ("muzik","Beethoven ünlü eserlerini yazarken ne kaybetti?","İşitme"),
 ("sinema-dizi","Hollywood tabelasında eskiden ne yazıyordu?","Hollywoodland"),
 ("sinema-dizi","İlk sesli sinema filminin adı neydi?","The Jazz Singer"),
 ("teknoloji","İlk tweet kim tarafından atıldı? (ad)","Jack Dorsey"),
 ("teknoloji","'Google' ismi hangi sayıdan esinlenir?","Googol"),
 ("teknoloji","QWERTY klavye neden bu düzende? (amaç)","Sıkışmayı önlemek"),
 ("turkiye","Türkiye'nin en kalabalık ikinci şehri hangisidir?","Ankara"),
 ("turkiye","Çay Türkiye'de en çok hangi şehirde yetişir?","Rize"),
 ("mitoloji","Yunan mitolojisinde kanatlı at kimdir?","Pegasus"),
 ("matematik","Bir dairenin çevresinin çapına oranı nedir?","Pi"),
]


async def main():
    await db.init()
    added = await pool.zarta_seed(Z)
    total = (await db.query_one("SELECT COUNT(*) n FROM zarta_q"))["n"]
    print(f"zarta eklendi={added} toplam={total}")


if __name__ == "__main__":
    asyncio.run(main())
