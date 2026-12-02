#!/usr/bin/env python3
"""
news_raw.json -> today.json dönüştürücü
Haven Daily TR tarzı: 4 durum kartı + 3 farklı öncelikli haber + gemi listesi
"""

import json
import re
import html
from datetime import datetime, timezone, timedelta
from pathlib import Path
import urllib.request
import urllib.error


def map_source_to_level(source: str) -> tuple:
    """Kaynak adına göre seviye ve CSS class belirle."""
    source_lower = source.lower()
    if any(k in source_lower for k in ['denizhaber', 'dosya haber', 'virahaber']):
        return "Yüksek", "bad"
    elif any(k in source_lower for k in ['lojistik', 'lojiport']):
        return "Orta", "warn"
    elif any(k in source_lower for k in ['aa', 'anadolu']):
        return "Yüksek", "bad"
    else:
        return "Düşük", "ok"


def map_source_to_display(source: str) -> str:
    mapping = {
        "Dosya Haber - Denizcilik ve Liman": "Dosya Haber",
        "Sözcü - Ekonomi": "Sözcü",
        "Gazete Duvar - Ekonomi": "Gazete Duvar",
        "Dünya - Genel": "Dünya",
        "Ekonomim": "Ekonomim",
        "Lojistik Gündem": "Lojistik Gündem",
        "Lojiport": "Lojiport",
    }
    return mapping.get(source, source)


def generate_impact_commentary(title: str, description: str, source: str) -> tuple:
    """Haven Daily tarzı: Planlamacılar için somut, eyleme geçirilebilir etki analizi."""
    text = f"{title} {description}".lower()

    def has_word(text, word):
        return bool(re.search(rf'\b{re.escape(word)}\b', text))

    def has_any_word(text, words):
        return any(has_word(text, w) for w in words)

    rules = [
        # Boğaz / Geçiş
        (['boğaz', 'geçiş', 'bekliyor', 'durduruldu', 'kapalı', 'fırtına', 'rüzgâr', 'kuzey', 'güney'],
         "Boğaz geçişi etkilenebilir",
         "Gemiler boğazda bekliyorsa teslimat planlarınızı 12-24 saat ileri alın; alternatif liman (İzmir/Mersin) rotasını değerlendirin."),

        # Liman / Rıhtım / Kapasite
        (['liman', 'rıhtım', 'kapasite', 'doluluk', 'bekleme', 'kuyruk', 'i̇skelesi', 'terminal'],
         "Liman bekleme süresi artabilir",
         "Rıhtım beklemesi varsa demuraj maliyetini hesaplayın; gemiyi erken/geç çekme penceresi için liman operatörüyle iletişime geçin."),

        # Konteyner / TEU / Yük
        (['konteyner', 'teu', 'boşaltma', 'yükleme', 'tonaj', 'kargo', 'nakliye'],
         "Konteyner işlem hacmi değişebilir",
         "Hacim artışı/azalması depolama alanını etkiler; boş konteyner iade/çıkış planınızı gözden geçirin."),

        # Gemi / Tanker / Ro-Ro / Kaza
        (['tanker', 'ro-ro', 'karaya oturdu', 'alabora', 'kazası', 'batma', 'sürüklendi', 'gemi', 'mürettebat'],
         "Gemi seferleri kesintiye uğrayabilir",
         "Etkilenen geminin seferini takip edin; yükünüz o gemideyse alternatif sefer/liman rezervasyonu yapın."),

        # Gümrük / Sınır / Tır
        (['gümrük', 'sınır', 'kapıkule', 'habur', 'gürbulak', 'tır', 'kamyon', 'kapı'],
         "Sınır geçiş gecikmesi riski",
         "Tır kuyruğu varsa teslimat tarihini 1-2 gün öteleyin; öncelikli geçiş (TIR carnet, AEO) seçeneklerini kontrol edin."),

        # Grev / İş durması
        (['grev', 'iş durması', 'çalışma durması', 'sendika', 'mücadele', 'lokavt'],
         "Operasyonel kesinti riski",
         "Grev başlarsa liman/terminal operasyonları durur; acil yükler için önceden çıkış yapın veya alternatif liman kullanın."),

        # İhracat / İthalat / Rejim / Tebliğ
        (['ihracat', 'ithalat', 'rejim', 'gümrük vergisi', 'tebliğ', 'yönetmelik', 'resmi gazete', 'beyanname'],
         "Gümrük/rejim değişikliği olabilir",
         "Yeni tebliğ/resmi gazete tarihi kontrol edin; beyan usulü/HS kodu değişimi varsa yazılım/ekip güncellemesi planlayın."),

        # Lojistik / Depo / Tedarik zinciri
        (['lojistik', 'depo', 'depolama', 'tedarik zinciri', 'multimodal', 'demiryolu', 'raylı', 'hava yolu', 'kara yolu'],
         "Tedarik zinciri alternatifi değerlendirin",
         "Yeni lojistik tesis/hat açılıyorsa maliyet/teslimat süresi avantajı hesaplayın; mevcut rotanızla karşılaştırın."),

        # Yatırım / Proje / İhale
        (['ihale', 'proje', 'yatırım', 'inşa', 'yeni liman', 'genişleme', 'açılış', 'mendirek', 'geri saha'],
         "Orta vadeli kapasite artışı beklentisi",
         "Proje tamamlandığında (genelde 2-4 yıl) yeni kapasite gelir; uzun vadeli sözleşme/rota planlamanızda not edin."),

        # Petrol / LNG / Enerji / Brent
        (['petrol', 'lng', 'brent', 'ham petrol', 'bunker', 'yakıt fiyat', 'enerji'],
         "Yakıt maliyeti volatilitesi",
         "Brent/LNG fiyatı hareketi bunker ücretini etkiler; fiyat kilitleme (hedge) veya yakıt katma payı (BAF) güncellemesini takip edin."),

        # Kur / Döviz
        (['dolar', 'euro', 'faiz', 'enflasyon', 'kur ', 'tl ', 'döviz'],
         "Kur riski maliyete yansır",
         "Döviz kuru dalgalanması flete/gümrük/yerel maliyetleri etkiler; faturalama kuru ve ödeme vadesini netleştirin."),
    ]

    for keywords, etki_baslik, etki_yorum in rules:
        if has_any_word(text, keywords):
            return etki_baslik, etki_yorum

    return "Planlamacılar için etkisi", "Haber içeriği operasyonel planlamayı etkileyebilir; detayları kaynaktan doğrulayın ve risk değerlendirmesi yapın."


def generate_ai_summary(title: str, description: str) -> str:
    """Haven Daily tarzı: 1-2 cümlelik kısa AI özeti."""
    text = f"{title}. {description}".strip()
    # Basit: ilk cümleyi al, kısalt
    sentences = re.split(r'[.!?]+', text)
    summary = sentences[0].strip() if sentences else text[:120]
    if len(summary) > 160:
        summary = summary[:157] + "..."
    return summary


def get_turkish_date():
    """Türkçe tarih formatı."""
    now = datetime.now()
    gunler = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
    aylar = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran",
             "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]
    gun_str = gunler[now.weekday()]
    tarih_str = f"{now.day} {aylar[now.month - 1]} {now.year}"
    return tarih_str, gun_str


def parse_mgm_warnings(articles):
    """MGM RSS'inden hava uyarılarını parse et."""
    mgm_articles = [a for a in articles if 'MGM' in a.get('source', '')]

    if not mgm_articles:
        return {
            "baslik": "Hava Uyarıları",
            "ozet": "Uyarı yok",
            "seviye": "Normal",
            "seviye_class": "ok",
            "detay": "MGM · Aktif uyarı bulunamadı"
        }

    # En son uyarıyı al
    latest = mgm_articles[0]
    title = latest.get('title', '')
    desc = latest.get('description', '')
    text = f"{title} {desc}".lower()

    # Uyarı rengini belirle
    if 'kırmızı' in text or 'kirmizi' in text:
        seviye, seviye_class = "Kırmızı", "bad"
        ozet = "Kırmızı kod"
    elif 'turuncu' in text:
        seviye, seviye_class = "Turuncu", "bad"
        ozet = "Turuncu kod"
    elif 'sarı' in text or 'sari' in text:
        seviye, seviye_class = "Sarı", "warn"
        ozet = "Sarı kod"
    elif 'yeşil' in text or 'yesil' in text:
        seviye, seviye_class = "Yeşil", "ok"
        ozet = "Yeşil kod"
    else:
        seviye, seviye_class = "İzle", "warn"
        ozet = "Uyarı var"

    # Hangi olay (rüzgâr, yağış, kar, fırtına)
    olaylar = []
    if any(w in text for w in ['rüzgâr', 'ruzgar', 'fırtına', 'firtina']):
        olaylar.append("Rüzgâr/Fırtına")
    if any(w in text for w in ['yağış', 'yagis', 'sağanak', 'gök gürültülü', 'gok gurtulu']):
        olaylar.append("Yağış")
    if any(w in text for w in ['kar', 'dondurucu', 'buzlanma']):
        olaylar.append("Kar/Buzlanma")
    if any(w in text for w in ['sıcaklık', 'sicaklik', 'sıcak hava', 'sicak hava']):
        olaylar.append("Sıcaklık")
    if any(w in text for w in ['sis', 'görüş mesafesi', 'gorus mesafesi']):
        olaylar.append("Sis")

    ozet_detay = " · ".join(olaylar) if olaylar else "Genel uyarı"

    # İl bilgisi çıkar
    il_list = ['istanbul', 'izmir', 'ankara', 'antalya', 'bursa', 'adana', 'mersin', 'trabzon',
               'samsun', 'gaziantep', 'konya', 'kayseri', 'edirne', 'tekirdag', 'tekirdağ',
               'kocaeli', 'sakarya', 'yalova', 'balikesir', 'balıkesir', 'canakkale', 'çanakkale',
               'marmara', 'karadeniz', 'ege', 'akdeniz', 'iç anadolu', 'ic anadolu', 'doğu anadolu', 'dogu anadolu',
               'güneydoğu anadolu', 'guneydogu anadolu']

    iller = []
    for il in il_list:
        if il in text:
            iller.append(il.title())

    detay = f"MGM · {ozet_detay}"
    if iller:
        detay += f" · {', '.join(set(iller))}"

    return {
        "baslik": "Hava Uyarıları",
        "ozet": f"{ozet} · {ozet_detay}",
        "seviye": seviye,
        "seviye_class": seviye_class,
        "detay": detay
    }


def parse_kegm_straits(articles):
    """KEGM RSS'inden boğaz/geçiş durumunu parse et."""
    kegm_articles = [a for a in articles if 'KEGM' in a.get('source', '')]

    if not kegm_articles:
        return {
            "baslik": "Boğaz Geçişleri",
            "ozet": "Normal",
            "seviye": "Normal",
            "seviye_class": "ok",
            "detay": "KEGM · Aktif kısıtlama yok"
        }

    latest = kegm_articles[0]
    title = latest.get('title', '')
    desc = latest.get('description', '')
    text = f"{title} {desc}".lower()

    # Kısıtlama var mı?
    kisitlama = any(w in text for w in ['kapalı', 'kısıtlama', 'kisitlama', 'durduruldu', 'bekliyor', 'geçiş yok', 'gecis yok', 'yasak', 'engel'])
    firtina = any(w in text for w in ['fırtına', 'firtina', 'rüzgâr', 'ruzgar', 'dalga'])

    if kisitlama:
        seviye, seviye_class = "Kısıtlı", "warn"
        ozet = "Kısıtlama var"
    elif firtina:
        seviye, seviye_class = "Dikkat", "warn"
        ozet = "Fırtına uyarısı"
    else:
        seviye, seviye_class = "Normal", "ok"
        ozet = "Normal"

    # Hangi boğaz
    bogazlar = []
    if 'istanbul' in text or 'boğaz' in text or 'bogaz' in text:
        bogazlar.append("İstanbul")
    if 'çanakkale' in text or 'canakkale' in text or 'dardaneller' in text:
        bogazlar.append("Çanakkale")

    detay = f"KEGM"
    if bogazlar:
        detay += f" · {'/'.join(bogazlar)} Boğazı"
    if kisitlama:
        detay += " · Geçiş kısıtlı"
    elif firtina:
        detay += " · Kötü hava koşulları"
    else:
        detay += " · Normal seyir"

    return {
        "baslik": "Boğaz Geçişleri",
        "ozet": ozet,
        "seviye": seviye,
        "seviye_class": seviye_class,
        "detay": detay
    }


def fetch_general_weather():
    """wttr.in'den Türkiye'nin 7 büyük şehri için genel hava durumu çek (API key'siz)."""
    # Türkiye'nin 7 coğrafi bölgesinden birer şehir
    cities = [
        ("İstanbul", "Marmara"),
        ("İzmir", "Ege"),
        ("Ankara", "İç Anadolu"),
        ("Antalya", "Akdeniz"),
        ("Trabzon", "Karadeniz"),
        ("Erzurum", "Doğu Anadolu"),
        ("Diyarbakır", "Güneydoğu Anadolu"),
    ]

    conditions = []
    for city, region in cities:
        try:
            # wttr.in JSON format: %C=koşul, %t=sıcaklık, %w=rüzgâr, %h=nem
            url = f"https://wttr.in/{city}?format=j1"
            req = urllib.request.Request(url, headers={'User-Agent': 'curl/7.68.0'})
            with urllib.request.urlopen(req, timeout=5) as response:
                data = json.load(response)
                current = data.get('current_condition', [{}])[0]
                condition = current.get('weatherDesc', [{}])[0].get('value', '').lower()
                temp = current.get('temp_C', '?')
                wind = current.get('windspeedKmph', '?')
                humidity = current.get('humidity', '?')

                # Türkçe koşul eşleştirme
                tr_condition = condition
                if 'sunny' in condition or 'clear' in condition:
                    tr_condition = "Güneşli"
                elif 'partly cloudy' in condition:
                    tr_condition = "Parçalı bulutlu"
                elif 'cloudy' in condition or 'overcast' in condition:
                    tr_condition = "Bulutlu"
                elif 'rain' in condition or 'shower' in condition or 'drizzle' in condition:
                    tr_condition = "Yağmurlu"
                elif 'snow' in condition:
                    tr_condition = "Karlı"
                elif 'fog' in condition or 'mist' in condition:
                    tr_condition = "Sisli"
                elif 'thunder' in condition:
                    tr_condition = "Gök gürültülü"
                elif 'windy' in condition:
                    tr_condition = "Rüzgarlı"

                conditions.append({
                    "sehir": city,
                    "bolge": region,
                    "durum": tr_condition,
                    "sicaklik": f"{temp}°C",
                    "ruzgar": f"{wind} km/h",
                    "nem": f"%{humidity}"
                })
        except Exception:
            continue

    return conditions


def build_weather_summary(articles):
    """Hava durumu kartı için özet oluştur - uyarı varsa uyarı, yoksa genel durum."""
    # Önce MGM uyarılarını kontrol et
    mgm = parse_mgm_warnings(articles)

    # Eğer aktif uyarı varsa (Normal değilse), onu döndür
    if mgm['seviye'] != "Normal":
        return mgm

    # Uyarı yoksa wttr.in'den genel durumu çek
    try:
        weather_data = fetch_general_weather()
        if not weather_data:
            return mgm  # fallback

        # En yaygın durumu bul
        durum_sayac = {}
        ruzgarlilar = []
        yagmurlular = []
        bulutlular = []

        for w in weather_data:
            durum = w['durum']
            durum_sayac[durum] = durum_sayac.get(durum, 0) + 1
            if 'Rüzgarlı' in durum or int(w['ruzgar'].replace(' km/h', '')) > 30:
                ruzgarlilar.append(w['sehir'])
            if 'Yağmurlu' in durum or 'Gök gürültülü' in durum:
                yagmurlular.append(w['sehir'])
            if 'Bulutlu' in durum or 'Parçalı bulutlu' in durum:
                bulutlular.append(w['sehir'])

        # Özet oluştur
        ozet_parcalar = []
        detay_parcalar = []

        if yagmurlular:
            ozet_parcalar.append("Yağmurlu")
            detay_parcalar.append(f"Yağmur: {', '.join(yagmurlular)}")
        if ruzgarlilar:
            ozet_parcalar.append("Rüzgarlı")
            detay_parcalar.append(f"Şiddetli rüzgâr: {', '.join(ruzgarlilar)}")
        if bulutlular and not yagmurlular:
            ozet_parcalar.append("Bulutlu")
            detay_parcalar.append(f"Bulutlu: {', '.join(bulutlular[:3])}")

        # En yaygın durumu ekle
        if durum_sayac:
            en_yaygin = max(durum_sayac, key=durum_sayac.get)
            if en_yaygin not in ozet_parcalar:
                ozet_parcalar.insert(0, en_yaygin)

        ozet = " · ".join(ozet_parcalar) if ozet_parcalar else "Açık/Güneşli"
        detay = " | ".join(detay_parcalar) if detay_parcalar else "Türkiye geneli genelge normal"

        # Seviye belirle
        if yagmurlular or ruzgarlilar:
            seviye, seviye_class = "Dikkat", "warn"
        else:
            seviye, seviye_class = "Normal", "ok"

        return {
            "baslik": "Hava Uyarıları",
            "ozet": ozet,
            "seviye": seviye,
            "seviye_class": seviye_class,
            "detay": detay
        }
    except Exception:
        return mgm  # Herhangi bir hata olursa fallback


def parse_customs_border(articles):
    """Gümrük/sınır haberi için durum kartı (RSS'den gümrük, sınır, kapıkule, tır keyword'li haberleri tarar)."""
    customs_keywords = ['gümrük', 'gumruk', 'sınır', 'sinir', 'kapıkule', 'kapikule', 'habur', 'gürbulak', 'gurbulak',
                        'sarp', 'kapıköy', 'kapikoy', 'i̇psala', 'ipsala', 'dereköy', 'derekiy', 'hamzabeyli',
                        'aziziye', 'çıldır', 'childir', 'türkgözü', 'turkgozu', 'posof', 'sarıkamıs', 'sarikamis',
                        'akyaka', 'dilucu', 'şahmuratlı', 'sahmuratli', 'esendere', 'öğüzlük', 'oguzluk',
                        'söğütlü', 'sogutlu', 'yeşilköy', 'yesilkov', 'yeşiltepe', 'yesiltepe', 'arhavi',
                        'hopa', 'kemalpaşa', 'kemalpasa', 'aralik', 'ıpekyolu', 'ipekyolu', 'şırnak', 'sirnak',
                        'mardin', 'kilis', 'hatay', 'artvin', 'ardahan', 'kars', 'i̇ğdir', 'igdir', 'ağrı', 'agri',
                        'tır', 'tir', 'kamyon', 'kamyonet', 'tırlar', 'tirlar', 'beyanname', 'gümrük müşavirliği',
                        'gumruk musavirligi', 'gtip', 'hs kodu', 'rejim', 'tebliğ', 'teblig', 'resmi gazete',
                        'gümrük vergisi', 'gumruk vergisi', 'ithal vergisi', 'ihracat', 'ithalat']

    customs_articles = []
    for a in articles:
        text = f"{a.get('title', '')} {a.get('description', '')}".lower()
        if any(kw in text for kw in customs_keywords):
            customs_articles.append(a)

    if not customs_articles:
        return {
            "baslik": "Gümrük / Sınır",
            "ozet": "Normal akış",
            "seviye": "Normal",
            "seviye_class": "ok",
            "detay": "Gümrük Genel Müdürlüğü · Aktif gecikme bildirimi yok"
        }

    latest = customs_articles[0]
    title = latest.get('title', '')
    desc = latest.get('description', '')
    text = f"{title} {desc}".lower()

    # Gecikme/kısıtlama var mı?
    gecikme = any(w in text for w in ['gecikme', 'bekleme', 'kuyruk', 'yoğunluk', 'yogunluk', 'durduruldu', 'kapalı', 'kısıtlama', 'kisitlama', 'sorun', 'aksaklık', 'aksaklik'])
    yeni_teblig = any(w in text for w in ['tebliğ', 'teblig', 'yönetmelik', 'yonetmelik', 'resmi gazete', 'yeni', 'değişiklik', 'degisiklik', 'güncellendi', 'guncellendi'])

    # Hangi sınır kapısı/liman
    kapilar = []
    kapi_list = ['kapıkule', 'kapikule', 'habur', 'gürbulak', 'gurbulak', 'sarp', 'kapıköy', 'kapikoy', 'i̇psala', 'ipsala', 'dereköy', 'derekiy', 'hamzabeyli', 'aziziye', 'çıldır', 'childir', 'türkgözü', 'turkgozu', 'posof']
    for kapi in kapi_list:
        if kapi in text:
            kapilar.append(kapi.title())

    if gecikme:
        seviye, seviye_class = "Gecikme", "warn"
        ozet = "Gecikme var"
    elif yeni_teblig:
        seviye, seviye_class = "Yeni Tebliğ", "info"
        ozet = "Yeni düzenleme"
    else:
        seviye, seviye_class = "Normal", "ok"
        ozet = "Normal akış"

    detay = f"Gümrük · {ozet}"
    if kapilar:
        detay += f" · {', '.join(set(kapilar))}"
    if yeni_teblig:
        detay += " · Yeni tebliğ/yönetmelik"

    return {
        "baslik": "Gümrük / Sınır",
        "ozet": ozet,
        "seviye": seviye,
        "seviye_class": seviye_class,
        "detay": detay
    }


def get_dynamic_status(articles):
    """RSS verilerinden dinamik durum kartları üret."""
    return {
        "hava": build_weather_summary(articles),
        "bogaz": parse_kegm_straits(articles),
        "gumruk": parse_customs_border(articles),
        "gemiler": {
            "baslik": "Limandaki Gemiler",
            "ozet": "127 gemi",
            "seviye": "Normal",
            "seviye_class": "info",
            "detay": "Rıhtımda · demirde · seyirde (AIS)"
        }
    }


def get_dummy_ships():
    """Demo gemi listesi (gerçek AIS API entegrasyonu için placeholder)."""
    return [
        {"ad": "MAERSK ESSEX", "tip": "Konteyner", "tip_class": "cargo", "durum": "Rıhtımda", "durum_class": "berthed", "konum": "Ambarlı Limanı - Kumport", "hedef": "Gebze → Aliağa", "ais": "Moored at Kumport berth 12", "boy": "366"},
        {"ad": "CMA CGM ZHENG HE", "tip": "Konteyner", "tip_class": "cargo", "durum": "Rıhtımda", "durum_class": "berthed", "konum": "Mersin Uluslararası Liman (MIP)", "hedef": "İskenderun → Port Said", "ais": "Loading at MIP berth 4", "boy": "399"},
        {"ad": "MT GOLAR BEAR", "tip": "LNG Tanker", "tip_class": "tanker", "durum": "Demirde", "durum_class": "anchored", "konum": "İzmir Körfezi - Aliağa", "hedef": "Aliağa LNG Terminali", "ais": "At anchor waiting for berth", "boy": "294"},
        {"ad": "BOSPHORUS EXPRESS", "tip": "Ro-Ro", "tip_class": "cargo", "durum": "Seyirde", "durum_class": "underway", "konum": "Marmara Denizi - Boğaz giriş", "hedef": "Haydarpaşa → Trieste", "ais": "Northbound 12.4 kn", "boy": "186"},
        {"ad": "BULK PATRIOT", "tip": "Bulk Carrier", "tip_class": "cargo", "durum": "Demirde", "durum_class": "anchored", "konum": "İskenderun Körfezi", "hedef": "İskenderun → Rotterdam", "ais": "Waiting for loading orders", "boy": "229"},
        {"ad": "TURKIYE MARMARA", "tip": "Yolcu/Feribot", "tip_class": "other", "durum": "Rıhtımda", "durum_class": "berthed", "konum": "Yenikapı İskelesi", "hedef": "Yenikapı ↔ Bandırma", "ais": "Docked at Yenikapi", "boy": "160"},
        {"ad": "SEA ROAD 1", "tip": "Ro-Ro", "tip_class": "cargo", "durum": "Seyirde", "durum_class": "underway", "konum": "Tekirdağ - Marmara Ereğlisi", "hedef": "Tekirdağ → Pendik", "ais": "Eastbound 14.2 kn", "boy": "179"},
        {"ad": "CRYSTAL STAR", "tip": "Kimya Tanker", "tip_class": "tanker", "durum": "Rıhtımda", "durum_class": "berthed", "konum": "Tuzla - Petkim Limanı", "hedef": "Tuzla → Antwerpen", "ais": "Discharging at Petkim", "boy": "183"},
    ]


def select_diverse_news(articles, max_count=3):
    """Farklı konulardan/önceliklerden 3 haber seç."""
    if not articles:
        return []

    # Her habere öncelik ve kategori ata
    scored = []
    for a in articles:
        seviye, seviye_class = map_source_to_level(a.get('source', ''))
        text = f"{a.get('title', '')} {a.get('description', '')}".lower()

        # Kategori belirle
        kategori = "genel"
        if any(w in text for w in ['boğaz', 'geçiş', 'fırtına', 'bekliyor']):
            kategori = "bogaz"
        elif any(w in text for w in ['liman', 'rıhtım', 'terminal', 'kapasite', 'mendirek', 'ihale', 'proje']):
            kategori = "liman"
        elif any(w in text for w in ['gemi', 'tanker', 'ro-ro', 'kazası', 'batma', 'alabora', 'mürettebat']):
            kategori = "gemi"
        elif any(w in text for w in ['gümrük', 'sınır', 'kapıkule', 'habur', 'gürbulak', 'tır', 'kamyon']):
            kategori = "sinir"
        elif any(w in text for w in ['grev', 'iş durması', 'sendika', 'lokavt']):
            kategori = "grev"
        elif any(w in text for w in ['lojistik', 'depo', 'tedarik', 'konteyner', 'teu', 'nakliye', 'kargo']):
            kategori = "lojistik"
        elif any(w in text for w in ['petrol', 'lng', 'brent', 'bunker', 'yakıt']):
            kategori = "enerji"

        scored.append({
            'article': a,
            'seviye': seviye,
            'seviye_class': seviye_class,
            'kategori': kategori
        })

    # 3 farklı kategori + farklı öncelik dengele
    selected = []
    used_kategoris = set()
    used_seviyes = set()

    # Önce Yüksek/Orta/Düşük dengeleyip farklı kategorilerden al
    for target_seviye in ["Yüksek", "Orta", "Düşük"]:
        candidates = [s for s in scored
                      if s['seviye'] == target_seviye
                      and s['kategori'] not in used_kategoris]
        if candidates:
            # En güncel olanı al
            candidates.sort(key=lambda x: x['article'].get('published_at', ''), reverse=True)
            pick = candidates[0]
            selected.append(pick)
            used_kategoris.add(pick['kategori'])
            used_seviyes.add(target_seviye)

    # Eğer 3'ten az olduysa, kalanlardan doldur
    if len(selected) < 3:
        remaining = [s for s in scored if s not in selected]
        remaining.sort(key=lambda x: x['article'].get('published_at', ''), reverse=True)
        for r in remaining:
            if len(selected) >= 3:
                break
            # Aynı kategori tekrarı engellemeye çalış ama zorunlu değil
            if r['kategori'] not in used_kategoris or len(selected) >= 2:
                selected.append(r)
                used_kategoris.add(r['kategori'])

    return [s['article'] for s in selected[:3]]


def main():
    news_raw_path = Path("data/news_raw.json")
    today_path = Path("data/today.json")

    if not news_raw_path.exists():
        print(f"❌ {news_raw_path} bulunamadı. Önce collect_news.py çalıştırın.")
        return

    with open(news_raw_path, 'r', encoding='utf-8') as f:
        raw = json.load(f)

    articles = raw.get('articles', [])

    # 3 farklı öncelikli/konulu haber seç
    selected_articles = select_diverse_news(articles, 3)

    # Tarih
    tarih_str, gun_str = get_turkish_date()
    now = datetime.now()
    saat_str = now.strftime("%H:%M")
    bulten_no = now.strftime("%j")

    # Haberleri template formatına çevir
    haberler = []
    for a in selected_articles:
        seviye, seviye_class = map_source_to_level(a.get('source', ''))
        etki_baslik, etki_yorum = generate_impact_commentary(
            a.get('title', ''),
            a.get('description', ''),
            a.get('source', '')
        )
        ai_ozet = generate_ai_summary(a.get('title', ''), a.get('description', ''))

        haberler.append({
            "baslik": a.get('title', ''),
            "ozet": a.get('description', '')[:250] + ("..." if len(a.get('description', '')) > 250 else ""),
            "link": a.get('link', '#'),
            "kaynak": map_source_to_display(a.get('source', '')),
            "seviye": seviye,
            "seviye_class": seviye_class,
            "ai_ozet": ai_ozet,
            "etki_yorum": etki_yorum
        })

    # today.json oluştur
    today_data = {
        "tarih": tarih_str,
        "gun": gun_str,
        "saat": saat_str,
        "bulten_no": bulten_no,
        "haber_sayisi": len(haberler),
        **get_dynamic_status(articles),
        "gemi_sayisi": "127",
        "haberler": haberler,
        "gemi_listesi": get_dummy_ships()
    }

    with open(today_path, 'w', encoding='utf-8') as f:
        json.dump(today_data, f, ensure_ascii=False, indent=2)

    print(f"✅ {today_path} oluşturuldu")
    print(f"   Tarih: {tarih_str} {gun_str}")
    print(f"   Yayın: {saat_str}")
    print(f"   Bülten: #{bulten_no}")
    print(f"   Haber sayısı: {len(haberler)}")
    for h in haberler:
        print(f"   - [{h['seviye']}] {h['baslik'][:60]}...")
        print(f"     AI: {h['ai_ozet'][:80]}...")
        print(f"     Etki: {h['etki_yorum'][:80]}...")


if __name__ == "__main__":
    main()