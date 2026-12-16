"""Oda kodu kelime havuzu: ASCII (Türkçe özel karakter yok), 4-8 harf,
telaffuzu kolay, temiz kelimeler. Kod olarak rastgele seçilir; aynı anda açık
odalar arasında benzersizlik yeterli olduğundan birkaç yüz kelime fazlasıyla yeter.
"""

WORDS = [
    # hayvanlar
    "ASLAN", "KAPLAN", "KARTAL", "LEYLEK", "BALINA", "YUNUS", "TAVSAN", "KOPEK",
    "KELEBEK", "KARINCA", "YILAN", "TIMSAH", "ZURAFA", "MAYMUN", "PANDA", "KOALA",
    "TILKI", "GEYIK", "CEYLAN", "ZEBRA", "PORSUK", "SANSAR", "BAYKUS", "KUMRU",
    "SERCE", "KARGA", "MARTI", "PELIKAN", "KUNDUZ", "HOROZ", "TAVUK", "ORDEK",
    "HINDI", "KOYUN", "INEK", "ATMACA", "SAHIN", "DOGAN", "PUMA", "JAGUAR",
    "LEOPAR", "AKREP", "MERCAN", "KURT", "AYI", "DEVE", "ZEBRA", "KIRPI",
    "SINCAP", "GELINCIK", "SAMUR", "VASAK", "BIZON", "MANDA", "CEYLAN",
    # meyve-sebze
    "ELMA", "ARMUT", "KIRAZ", "VISNE", "KAVUN", "KARPUZ", "UZUM", "INCIR",
    "LIMON", "PORTAKAL", "CILEK", "ERIK", "SEFTALI", "KAYISI", "AVOKADO", "KIVI",
    "MANGO", "ANANAS", "DOMATES", "BIBER", "PATATES", "HAVUC", "SOGAN", "MISIR",
    "BEZELYE", "ISPANAK", "MARUL", "TURP", "KABAK", "BAMYA", "ENGINAR", "PIRASA",
    # doga
    "DENIZ", "BULUT", "YAGMUR", "RUZGAR", "GUNES", "YILDIZ", "DALGA", "NEHIR",
    "ORMAN", "CICEK", "YAPRAK", "TOPRAK", "VADI", "TEPE", "KAYA", "KUMSAL",
    "SAHIL", "ADA", "MAGARA", "SELALE", "VOLKAN", "BUZUL", "SIMSEK", "KASIRGA",
    "PINAR", "COLYOL", "GOLET", "YAMAC", "ZIRVE", "DERE", "COMLEK",
    # yiyecek
    "SIMIT", "DOLMA", "KEBAP", "PILAV", "CORBA", "BAKLAVA", "LOKUM", "AYRAN",
    "KAHVE", "BOREK", "MANTI", "KOFTE", "MENEMEN", "PIDE", "LAHMACUN", "GOZLEME",
    "SUTLAC", "HELVA", "TURSU", "PEKMEZ", "TARHANA", "KUMPIR", "MAKARNA", "SALEP",
    "POGACA", "ACMA", "KURABIYE", "REVANI",
    # eşya-yolculuk
    "ROKET", "GEMI", "UCAK", "TREN", "VAPUR", "KAYIK", "BALON", "ANAHTAR",
    "KITAP", "KALEM", "DEFTER", "CANTA", "SAPKA", "AYNA", "LAMBA", "FENER",
    "PUSULA", "HARITA", "CADIR", "KULE", "KOPRU", "KALE", "SARAY", "BAYRAK",
    "DAVUL", "ZURNA", "GITAR", "KEMAN", "FLUT", "PIYANO", "TAMBUR", "NEY",
    # gokyuzu-uzay
    "GEZEGEN", "METEOR", "GALAKSI", "UZAY", "ROBOT", "KOMET", "NEBULA", "SATURN",
    "MARS", "VENUS", "JUPITER", "PLUTON", "NEPTUN", "URANUS",
    # renkler-nesneler
    "YAKUT", "ZUMRUT", "SAFIR", "INCI", "ELMAS", "ALTIN", "GUMUS", "BRONZ",
    "MERMER", "KRISTAL", "AMBER", "FIRUZE", "LACIVERT", "TURKUAZ", "PEMBE", "MOR",
    # kavramlar
    "SIHIR", "EFSANE", "MASAL", "DESTAN", "KAHRAMAN", "HAZINE", "TILSIM", "KADER",
    "RUYA", "UMUT", "ZAFER", "GALIP", "USTAD", "DEHA", "BILGE", "CESUR",
]

# benzersiz + güvenli (4-8 harf, sadece A-Z) olanları tut
WORDS = sorted({w for w in WORDS if 4 <= len(w) <= 8 and w.isalpha() and w.isascii() and w.isupper()})
