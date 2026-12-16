"""Elle yazılmış soru tohumu (EVREN yoğunken). Konteyner içinde çalıştırılır:
  docker exec bilgi-app python /app/seed_manual.py
Aynı norm_hash yoluyla eklenir; embedding yok (worker sonra üretebilir)."""
import asyncio
from bilgi import db, pool

# (kategori, zorluk, soru, (şık0, şık1, şık2, şık3), dogru_index, açıklama)
Q = [
 # ---------------- Genel Kültür ----------------
 ("genel-kultur","kolay","Gökyüzü gündüz neden mavi görünür?",("Okyanusları yansıttığı için","Mavi ışığın atmosferde daha çok saçılması","Güneş mavi olduğu için","Ozon tabakası mavi olduğu için"),1,"Kısa dalga boylu mavi ışık atmosferde daha fazla saçılır (Rayleigh saçılması)."),
 ("genel-kultur","kolay","Bir yılda kaç mevsim vardır?",("2","3","4","5"),2,"İlkbahar, yaz, sonbahar ve kış olmak üzere dört mevsim."),
 ("genel-kultur","kolay","Trafikte kırmızı ışık ne anlama gelir?",("Dur","Geç","Hızlan","Yavaşla ama geç"),0,"Kırmızı ışık 'dur' demektir."),
 ("genel-kultur","orta","'Mona Lisa' tablosu hangi müzede sergilenir?",("Prado","Louvre","Uffizi","British Museum"),1,"Mona Lisa, Paris'teki Louvre Müzesi'ndedir."),
 ("genel-kultur","orta","Pusulanın kırmızı ucu genellikle hangi yönü gösterir?",("Güney","Doğu","Kuzey","Batı"),2,"Manyetik iğnenin işaretli ucu kuzeyi gösterir."),
 ("genel-kultur","orta","Bir futbol takımı sahada kaç oyuncuyla başlar?",("9","10","11","12"),2,"Kaleci dahil 11 oyuncu."),
 ("genel-kultur","zor","Nobel Ödülleri hangi ülkede (Barış hariç) törenle verilir?",("Norveç","İsveç","Danimarka","Finlandiya"),1,"Barış Ödülü Oslo'da, diğerleri Stockholm'de (İsveç) verilir."),
 ("genel-kultur","zor","'Rönesans' kelimesi hangi anlama gelir?",("Aydınlanma","Yeniden doğuş","Devrim","Keşif"),1,"Rönesans, Fransızca 'yeniden doğuş' demektir."),
 # ---------------- Tarih ----------------
 ("tarih","kolay","Türkiye Cumhuriyeti hangi yıl ilan edildi?",("1920","1923","1930","1938"),1,"29 Ekim 1923'te ilan edildi."),
 ("tarih","kolay","İstanbul'u fetheden Osmanlı padişahı kimdir?",("Yavuz Sultan Selim","Fatih Sultan Mehmet","Kanuni Sultan Süleyman","II. Beyazıt"),1,"1453'te İstanbul'u Fatih Sultan Mehmet fethetti."),
 ("tarih","kolay","Cumhuriyetin ilk cumhurbaşkanı kimdir?",("İsmet İnönü","Mustafa Kemal Atatürk","Celal Bayar","Fevzi Çakmak"),1,"İlk cumhurbaşkanı Mustafa Kemal Atatürk'tür."),
 ("tarih","orta","I. Dünya Savaşı hangi yıl başladı?",("1912","1914","1918","1920"),1,"1914'te başlayıp 1918'de bitti."),
 ("tarih","orta","Piramitleriyle ünlü antik uygarlık hangisidir?",("Mezopotamya","Mısır","Roma","Pers"),1,"Giza piramitleri Antik Mısır uygarlığına aittir."),
 ("tarih","orta","Kurtuluş Savaşı'nın başlangıcı sayılan olay nedir?",("Sakarya Savaşı","Atatürk'ün Samsun'a çıkışı","Lozan Antlaşması","Cumhuriyetin ilanı"),1,"19 Mayıs 1919'da Atatürk'ün Samsun'a çıkışı sembolik başlangıçtır."),
 ("tarih","zor","Fransız İhtilali hangi yıl başladı?",("1776","1789","1804","1815"),1,"1789'da başladı."),
 ("tarih","zor","Osmanlı Devleti'nin kurucusu kimdir?",("Ertuğrul Gazi","Osman Bey","Orhan Gazi","Alaeddin"),1,"Devlet adını kurucusu Osman Bey'den alır."),
 # ---------------- Bilim & Teknoloji ----------------
 ("bilim","kolay","Suyun kimyasal formülü nedir?",("CO2","H2O","O2","NaCl"),1,"Su, iki hidrojen bir oksijenden oluşur: H2O."),
 ("bilim","kolay","İnsan vücudunda kanı pompalayan organ hangisidir?",("Akciğer","Kalp","Karaciğer","Böbrek"),1,"Kalp, kanı vücuda pompalar."),
 ("bilim","kolay","Güneş sisteminde Güneş'e en yakın gezegen hangisidir?",("Venüs","Mars","Merkür","Dünya"),2,"En yakın gezegen Merkür'dür."),
 ("bilim","orta","Işık hızı yaklaşık olarak saniyede ne kadardır?",("3.000 km","30.000 km","300.000 km","3 milyon km"),2,"Yaklaşık 300.000 km/saniye."),
 ("bilim","orta","DNA'nın açılımındaki 'D' harfi neyi ifade eder?",("Dioksi","Deoksiribo","Dekarbon","Dipol"),1,"Deoksiribonükleik asit."),
 ("bilim","orta","Periyodik tabloda 'O' sembolü hangi elementtir?",("Altın","Oksijen","Osmiyum","Oganesson"),1,"O, oksijendir."),
 ("bilim","zor","Yerçekimi yasasını formüle eden bilim insanı kimdir?",("Einstein","Newton","Galileo","Kepler"),1,"Isaac Newton evrensel çekim yasasını formüle etti."),
 ("bilim","zor","Bir atomun çekirdeğinde hangi parçacıklar bulunur?",("Sadece elektron","Proton ve nötron","Sadece foton","Proton ve elektron"),1,"Çekirdekte proton ve nötron bulunur; elektronlar çevresinde döner."),
 # ---------------- Coğrafya ----------------
 ("cografya","kolay","Türkiye'nin başkenti neresidir?",("İstanbul","İzmir","Ankara","Bursa"),2,"Başkent Ankara'dır."),
 ("cografya","kolay","Dünyanın en büyük okyanusu hangisidir?",("Atlas","Hint","Pasifik","Arktik"),2,"Pasifik Okyanusu en büyüğüdür."),
 ("cografya","kolay","Nil Nehri hangi kıtadadır?",("Asya","Afrika","Avrupa","Amerika"),1,"Nil, Afrika'dadır."),
 ("cografya","orta","Japonya'nın başkenti neresidir?",("Osaka","Kyoto","Tokyo","Nagoya"),2,"Başkent Tokyo'dur."),
 ("cografya","orta","Dünyanın en yüksek dağı hangisidir?",("K2","Everest","Kilimanjaro","Ağrı"),1,"Everest, 8.849 m ile en yüksektir."),
 ("cografya","orta","Türkiye'nin en uzun nehri hangisidir?",("Fırat","Kızılırmak","Sakarya","Dicle"),1,"Kızılırmak, Türkiye sınırları içindeki en uzun nehirdir."),
 ("cografya","zor","Hangi ülkenin yüzölçümü dünyada en büyüktür?",("Kanada","Çin","Rusya","ABD"),2,"Rusya en geniş yüzölçümüne sahiptir."),
 ("cografya","zor","Atacama Çölü hangi kıtadadır?",("Afrika","Güney Amerika","Asya","Avustralya"),1,"Şili'deki Atacama, Güney Amerika'dadır."),
 # ---------------- Spor ----------------
 ("spor","kolay","Bir basketbol maçında sahadaki takım kaç oyuncudan oluşur?",("4","5","6","7"),1,"Her takım sahada 5 oyuncuyla oynar."),
 ("spor","kolay","Olimpiyat halkaları kaç tanedir?",("3","4","5","6"),2,"Beş kıtayı simgeleyen 5 halka vardır."),
 ("spor","kolay","Futbolda bir takım kaç gol atarsa 'hat-trick' olur?",("2","3","4","5"),1,"Bir oyuncunun tek maçta 3 gol atması."),
 ("spor","orta","Dünya Kupası futbol turnuvası kaç yılda bir düzenlenir?",("2","3","4","5"),2,"Her 4 yılda bir."),
 ("spor","orta","Tenis maçında '0' puan nasıl söylenir?",("Love","Deuce","Ace","Set"),0,"Sıfır puan 'love' olarak söylenir."),
 ("spor","orta","Formula 1'de yarış başında kullanılan ızgara düzenine ne denir?",("Pit","Grid","Box","Lap"),1,"Başlangıç dizilişine 'grid' denir."),
 ("spor","zor","Modern olimpiyat oyunları ilk kez hangi şehirde yapıldı (1896)?",("Paris","Atina","Londra","Roma"),1,"İlk modern olimpiyat 1896'da Atina'da yapıldı."),
 ("spor","zor","Satrançta oyunu bitiren 'şah mat' hangi dilden gelir?",("Latince","Farsça","Yunanca","İtalyanca"),1,"'Şah mat' Farsça kökenlidir (şah öldü/çaresiz)."),
 # ---------------- Sanat & Edebiyat ----------------
 ("sanat-edebiyat","kolay","'İnce Memed' romanının yazarı kimdir?",("Orhan Pamuk","Yaşar Kemal","Sabahattin Ali","Reşat Nuri"),1,"İnce Memed, Yaşar Kemal'in eseridir."),
 ("sanat-edebiyat","kolay","'Çalıkuşu' romanının yazarı kimdir?",("Reşat Nuri Güntekin","Halide Edib","Peyami Safa","Ahmet Hamdi"),0,"Çalıkuşu, Reşat Nuri Güntekin'indir."),
 ("sanat-edebiyat","orta","Nobel Edebiyat Ödülü alan ilk Türk yazar kimdir?",("Nâzım Hikmet","Orhan Pamuk","Yaşar Kemal","Aziz Nesin"),1,"2006'da Orhan Pamuk aldı."),
 ("sanat-edebiyat","orta","'Hamlet' oyununun yazarı kimdir?",("Shakespeare","Molière","Çehov","Ibsen"),0,"Hamlet, William Shakespeare'in eseridir."),
 ("sanat-edebiyat","orta","'Guernica' tablosu hangi ressama aittir?",("Dali","Picasso","Matisse","Van Gogh"),1,"Guernica, Pablo Picasso'nundur."),
 ("sanat-edebiyat","zor","'Suç ve Ceza' romanının yazarı kimdir?",("Tolstoy","Dostoyevski","Gogol","Turgenyev"),1,"Fyodor Dostoyevski'nin eseridir."),
 ("sanat-edebiyat","zor","'Kürk Mantolu Madonna' kimin romanıdır?",("Sabahattin Ali","Yakup Kadri","Oğuz Atay","Tanpınar"),0,"Sabahattin Ali'nin ünlü romanı."),
 # ---------------- Sinema & Dizi ----------------
 ("sinema-dizi","kolay","'Titanic' filminin yönetmeni kimdir?",("Steven Spielberg","James Cameron","Christopher Nolan","Ridley Scott"),1,"Titanic'i James Cameron yönetti."),
 ("sinema-dizi","kolay","Hangi karakter 'May the Force be with you' der?",("Harry Potter","Star Wars karakterleri","Batman","Iron Man"),1,"Bu replik Star Wars'a aittir."),
 ("sinema-dizi","orta","'Inception' ve 'Interstellar' filmlerinin yönetmeni kimdir?",("Tarantino","Nolan","Villeneuve","Fincher"),1,"İkisi de Christopher Nolan filmidir."),
 ("sinema-dizi","orta","'Breaking Bad' dizisinde başrol kimyager karakterin adı nedir?",("Jesse Pinkman","Walter White","Saul Goodman","Gus Fring"),1,"Walter White (Heisenberg)."),
 ("sinema-dizi","orta","Oscar ödülleri hangi ülkede verilir?",("İngiltere","Fransa","ABD","Kanada"),2,"Oscar'lar ABD'de (Los Angeles) verilir."),
 ("sinema-dizi","zor","'Parasite' filmi hangi ülkenin yapımıdır?",("Japonya","Güney Kore","Çin","Tayland"),1,"2019 yapımı Parasite Güney Kore filmidir."),
 ("sinema-dizi","zor","'Pulp Fiction' filminin yönetmeni kimdir?",("Scorsese","Tarantino","Coen Kardeşler","Lynch"),1,"Quentin Tarantino yönetti."),
 # ---------------- Müzik ----------------
 ("muzik","kolay","Bir oktavda kaç nota vardır (do-re-mi...)?",("5","6","7","8"),2,"Do, re, mi, fa, sol, la, si: 7 nota."),
 ("muzik","kolay","Gitarda genellikle kaç tel bulunur?",("4","5","6","7"),2,"Klasik/akustik gitarda 6 tel vardır."),
 ("muzik","orta","'Dokuzuncu Senfoni' ile ünlü, işitme engelli besteci kimdir?",("Mozart","Beethoven","Bach","Chopin"),1,"Ludwig van Beethoven."),
 ("muzik","orta","Piyano hangi çalgı ailesine girer?",("Üflemeli","Yaylı","Vurmalı/tuşlu","Telli-mızraplı"),2,"Tuşlara basınca çekiçler tele vurduğu için vurmalı-tuşlu sayılır."),
 ("muzik","orta","'Bohemian Rhapsody' hangi grubun şarkısıdır?",("The Beatles","Queen","Pink Floyd","Rolling Stones"),1,"Queen'in ünlü şarkısı."),
 ("muzik","zor","Türk klasik müziğinde bir 'makam' neyi ifade eder?",("Ritim kalıbı","Ezgi/dizi düzeni","Çalgı türü","Şarkı sözü"),1,"Makam, belirli dizi ve seyir düzenidir."),
 ("muzik","zor","Senfonik orkestrayı yöneten kişiye ne denir?",("Solist","Şef (orkestra şefi)","Virtüöz","Besteci"),1,"Orkestrayı orkestra şefi yönetir."),
 # ---------------- Türkiye ----------------
 ("turkiye","kolay","Türkiye'nin en kalabalık şehri hangisidir?",("Ankara","İstanbul","İzmir","Bursa"),1,"Nüfusça en büyük şehir İstanbul'dur."),
 ("turkiye","kolay","Türk bayrağında hangi iki şekil bulunur?",("Yıldız ve güneş","Ay ve yıldız","Ay ve güneş","Kılıç ve yıldız"),1,"Hilal (ay) ve yıldız."),
 ("turkiye","kolay","Boğaz(lar) hangi şehirde Asya ile Avrupa'yı ayırır?",("İzmir","İstanbul","Çanakkale","Antalya"),1,"İstanbul Boğazı iki kıtayı ayırır (Çanakkale de boğazdır ama şehir İstanbul)."),
 ("turkiye","orta","Pamukkale'nin bembeyaz travertenleri hangi ildedir?",("Denizli","Muğla","Antalya","Aydın"),0,"Pamukkale, Denizli'dedir."),
 ("turkiye","orta","Türkiye'nin en büyük gölü hangisidir?",("Tuz Gölü","Van Gölü","Beyşehir","Eğirdir"),1,"Van Gölü en büyük göldür."),
 ("turkiye","orta","Kapadokya peribacalarıyla ünlü il hangisidir?",("Kayseri","Nevşehir","Niğde","Aksaray"),1,"Peribacalarının merkezi Nevşehir'dir."),
 ("turkiye","zor","Türkiye'nin en yüksek dağı hangisidir?",("Erciyes","Ağrı Dağı","Kaçkar","Uludağ"),1,"Ağrı Dağı, 5.137 m ile en yüksektir."),
 ("turkiye","zor","Efes Antik Kenti hangi ildedir?",("Aydın","İzmir","Muğla","Manisa"),1,"Efes, İzmir (Selçuk) sınırlarındadır."),
 # ---------------- Dünya & Politika ----------------
 ("dunya","kolay","Birleşmiş Milletler'in kısaltması nedir?",("AB","BM","NATO","ABD"),1,"Birleşmiş Milletler: BM (UN)."),
 ("dunya","kolay","Euro hangi kıtanın ortak para birimidir?",("Asya","Avrupa","Afrika","Amerika"),1,"Euro, Avrupa Birliği'nin ortak para birimidir."),
 ("dunya","orta","ABD'nin başkenti neresidir?",("New York","Washington, D.C.","Los Angeles","Chicago"),1,"Başkent Washington, D.C."),
 ("dunya","orta","Avrupa Birliği'nin kurumlarının çoğu hangi şehirdedir?",("Paris","Brüksel","Berlin","Roma"),1,"AB'nin merkezi büyük ölçüde Brüksel'dedir."),
 ("dunya","orta","NATO ne tür bir örgüttür?",("Ekonomik","Askeri/savunma","Kültürel","Çevre"),1,"Kuzey Atlantik askeri savunma ittifakı."),
 ("dunya","zor","BM Güvenlik Konseyi'nin kaç daimi üyesi vardır?",("3","5","7","10"),1,"ABD, Rusya, Çin, İngiltere, Fransa: 5 daimi üye."),
 ("dunya","zor","Avustralya'nın başkenti neresidir?",("Sydney","Melbourne","Canberra","Perth"),2,"Başkent Canberra'dır (Sydney değil)."),
 # ---------------- Mitoloji & Din ----------------
 ("mitoloji","kolay","Yunan mitolojisinde tanrıların kralı kimdir?",("Poseidon","Zeus","Hades","Apollon"),1,"Zeus, Olympos'un baş tanrısıdır."),
 ("mitoloji","kolay","Denizlerin tanrısı Yunan mitolojisinde kimdir?",("Ares","Poseidon","Hermes","Kronos"),1,"Denizlerin tanrısı Poseidon'dur."),
 ("mitoloji","orta","Nordik mitolojisinde gök gürültüsü tanrısı kimdir?",("Odin","Thor","Loki","Freya"),1,"Çekiçli gök gürültüsü tanrısı Thor'dur."),
 ("mitoloji","orta","Mısır mitolojisinde ölüler diyarının tanrısı kimdir?",("Ra","Osiris","Horus","Anubis"),1,"Osiris, öbür dünyanın tanrısıdır."),
 ("mitoloji","orta","Yunan mitolojisinde aşk tanrıçası kimdir?",("Hera","Afrodit","Athena","Artemis"),1,"Aşk ve güzellik tanrıçası Afrodit'tir."),
 ("mitoloji","zor","Roma mitolojisinde Yunan tanrısı Zeus'un karşılığı kimdir?",("Mars","Jüpiter","Neptün","Satürn"),1,"Zeus'un Roma karşılığı Jüpiter'dir."),
 ("mitoloji","zor","Yunan mitolojisinde yeraltı/ölüler ülkesinin tanrısı kimdir?",("Hades","Hermes","Dionysos","Hephaistos"),0,"Yeraltının tanrısı Hades'tir."),
 # ---------------- Matematik & Mantık ----------------
 ("matematik","kolay","7 x 8 kaçtır?",("54","56","58","64"),1,"7 çarpı 8 eşittir 56."),
 ("matematik","kolay","Bir üçgenin iç açıları toplamı kaç derecedir?",("90","180","270","360"),1,"Üçgenin iç açıları toplamı 180°'dir."),
 ("matematik","kolay","12'nin yarısının 3 katı kaçtır?",("15","18","21","24"),1,"12/2=6, 6x3=18."),
 ("matematik","orta","Pi sayısı yaklaşık kaçtır?",("2,71","3,14","1,41","1,61"),1,"Pi ≈ 3,14159."),
 ("matematik","orta","Bir karenin bir kenarı 5 ise alanı kaçtır?",("10","20","25","15"),2,"Alan = kenar² = 25."),
 ("matematik","orta","Asal sayı olmayan hangisidir?",("2","9","7","11"),1,"9 = 3x3 olduğu için asal değildir."),
 ("matematik","zor","2'nin 10. kuvveti kaçtır?",("512","1000","1024","2048"),2,"2^10 = 1024."),
 ("matematik","zor","Bir sayının karekökü 9 ise kendisi kaçtır?",("18","72","81","99"),2,"√81 = 9 olduğundan sayı 81'dir."),
 # ---------------- Teknoloji & Yazılım ----------------
 ("teknoloji","kolay","'WWW' kısaltması neyin baş harfleridir?",("World Web Wide","World Wide Web","Wide Web World","Web Wide World"),1,"World Wide Web."),
 ("teknoloji","kolay","Bilgisayarın 'beyni' sayılan parça hangisidir?",("RAM","CPU (işlemci)","GPU","HDD"),1,"Merkezî işlem birimi (CPU)."),
 ("teknoloji","kolay","E-posta adreslerinde bulunan işaret hangisidir?",("#","@","&","%"),1,"'@' (et) işareti."),
 ("teknoloji","orta","HTML temel olarak ne için kullanılır?",("Veritabanı","Web sayfası yapısı","İşletim sistemi","Virüs"),1,"HTML, web sayfalarının yapısını tanımlar."),
 ("teknoloji","orta","Python nedir?",("İşletim sistemi","Programlama dili","Donanım","Tarayıcı"),1,"Python bir programlama dilidir."),
 ("teknoloji","orta","1 kilobayt yaklaşık kaç bayttır?",("10","100","1024","1.000.000"),2,"1 KB = 1024 bayt."),
 ("teknoloji","zor","'HTTP'nin sonundaki 's' (HTTPS) neyi ekler?",("Hız","Şifreleme/güvenlik","Depolama","Ses"),1,"HTTPS, şifreli güvenli bağlantı sağlar."),
 ("teknoloji","zor","Açık kaynak işletim sistemi çekirdeği hangisidir?",("Windows","Linux","macOS","iOS"),1,"Linux çekirdeği açık kaynaktır."),
 # ---------------- Yemek & Mutfak ----------------
 ("yemek","kolay","Mantı hangi ülkenin geleneksel yemeğidir?",("İtalya","Türkiye","Japonya","Meksika"),1,"Mantı, Türk mutfağının klasiğidir."),
 ("yemek","kolay","Pizza hangi ülkeden çıkmıştır?",("İspanya","İtalya","Yunanistan","Fransa"),1,"Pizza İtalya kökenlidir."),
 ("yemek","kolay","Türk kahvesi nasıl içilir?",("Çok şekerli zorunlu","Sade/az/orta/çok tercihe göre","Sütlü zorunlu","Soğuk"),1,"Şeker miktarı sade, az, orta, çok şeklinde tercihe bağlıdır."),
 ("yemek","orta","Baklavanın ana malzemesi olan ince hamura ne denir?",("Yufka","Erişte","Kadayıf","Bazlama"),0,"Baklava ince yufkalardan yapılır."),
 ("yemek","orta","Sushi hangi mutfağın yemeğidir?",("Çin","Japon","Kore","Tay"),1,"Sushi, Japon mutfağına aittir."),
 ("yemek","orta","Guacamole'nin ana malzemesi nedir?",("Domates","Avokado","Patates","Fasulye"),1,"Guacamole avokadodan yapılır."),
 ("yemek","zor","Adana kebabını Urfa kebabından ayıran temel özellik nedir?",("Urfa daha acılıdır","Adana acılı, Urfa acısızdır","İkisi aynıdır","Adana tavuktandır"),1,"Adana acılı, Urfa acısız olur."),
 ("yemek","zor","İskender kebap hangi şehirle özdeşleşmiştir?",("Gaziantep","Bursa","Konya","Adana"),1,"İskender, Bursa ile ünlüdür."),
 # ---------------- Doğa & Hayvanlar ----------------
 ("doga","kolay","Dünyanın en büyük hayvanı hangisidir?",("Afrika fili","Mavi balina","Zürafa","Timsah"),1,"Mavi balina yaşayan en büyük hayvandır."),
 ("doga","kolay","Arılar ne üretir?",("Süt","Bal","İpek","Yağ"),1,"Arılar bal üretir."),
 ("doga","kolay","Pandalar temel olarak neyle beslenir?",("Et","Bambu","Balık","Meyve"),1,"Dev pandalar çoğunlukla bambu yer."),
 ("doga","orta","Hangi hayvan dünyanın en hızlı kara hayvanıdır?",("Aslan","Çita","At","Antilop"),1,"Çita, kısa mesafede en hızlı kara hayvanıdır."),
 ("doga","orta","Kelebekler hangi evreden geçerek oluşur?",("Yumurta-yavru","Tırtıl-koza (metamorfoz)","Bölünme","Tomurcuk"),1,"Tırtıl, koza evresinden geçerek kelebeğe dönüşür."),
 ("doga","orta","Kutup ayıları ağırlıklı olarak nerede yaşar?",("Antarktika","Kuzey Kutbu (Arktik)","Çöller","Tropikler"),1,"Kutup ayıları Arktik'te yaşar (penguenlerle aynı yerde değil)."),
 ("doga","zor","Ahtapotun kaç kalbi vardır?",("1","2","3","4"),2,"Ahtapotun 3 kalbi vardır."),
 ("doga","zor","Hangi kuş uçamaz?",("Kartal","Penguen","Serçe","Martı"),1,"Penguenler uçamaz ama iyi yüzer."),
 # ---------------- Argo (temiz, komik) ----------------
 ("argo","kolay","'Armut piş ağzıma düş' deyimi ne anlatır?",("Çok çalışmak","Emek vermeden hazır beklemek","Meyve toplamak","Acele etmek"),1,"Hiç uğraşmadan her şeyin hazır gelmesini istemek."),
 ("argo","kolay","'İğneyle kuyu kazmak' ne demektir?",("Kolay iş","Çok zor ve sabır isteyen işi azar azar yapmak","Pes etmek","Hile yapmak"),1,"Küçük araçla çok büyük, zahmetli bir işi yapmaya çalışmak."),
 ("argo","kolay","'Pabucu dama atılmak' ne anlama gelir?",("Terfi etmek","Gözden düşmek, önemini yitirmek","Ayakkabı almak","Taşınmak"),1,"Eski değerini/itibarını kaybetmek."),
 ("argo","orta","'Etekleri zil çalmak' deyimi neyi anlatır?",("Çok korkmak","Çok sevinmek","Dans etmek","Üşümek"),1,"Aşırı sevinç ve heyecan duymak."),
 ("argo","orta","'Ağzı kulaklarına varmak' ne demektir?",("Kızmak","Çok sevinip gülmek","Bağırmak","Şaşırmak"),1,"Sevinçten yüzü gülmek."),
 ("argo","orta","'Dağ fare doğurdu' sözü neyi anlatır?",("Büyük beklentiden küçük sonuç","Büyük başarı","Tehlike","Şans"),0,"Çok büyütülen bir işten çok küçük sonuç çıkması."),
]


async def main():
    await db.init()
    added = 0
    skipped = 0
    for cat, diff, soru, opts, dogru, acik in Q:
        h = pool._hash(soru)
        exists = await db.query_one("SELECT 1 FROM questions WHERE norm_hash=?", (h,))
        if exists:
            skipped += 1
            continue
        qid = await db.execute(
            "INSERT OR IGNORE INTO questions(category,difficulty,subtopic,question,options,"
            "correct_index,explanation,norm_hash,embedding,model,status,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?, 'active', ?)",
            (cat, diff, "", soru, db.jdump(list(opts)), dogru, acik, h, None, "claude-seed", db.now()),
        )
        if qid:
            added += 1
        else:
            skipped += 1
    print(f"eklendi={added} atlandı={skipped} toplam_girdi={len(Q)}")


if __name__ == "__main__":
    asyncio.run(main())
