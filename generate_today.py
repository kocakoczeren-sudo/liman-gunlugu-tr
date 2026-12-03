#!/usr/bin/env python3
"""
news_raw.json -> today.json dönüştürücü
Haven Daily TR tarzı: 4 durum kartı + 3 farklı öncelikli haber + gemi listesi
"""

import json
import re
import html
import os
import sys
import argparse
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
import urllib.request
import urllib.error


def call_nvidia_nim(prompt: str, system_prompt: str = "", max_tokens: int = 300, temperature: float = 0.3) -> str:
    """NVIDIA NIM API'sini çağırarak AI yanıtı al.

    NVIDIA_API_KEY ortam değişkeni gereklidir.
    Model: meta/llama-3.1-8b-instruct (veya mevcut NIM model)
    """
    api_key = os.getenv("NVIDIA_API_KEY")
    if not api_key:
        return None

    # NVIDIA NIM endpoint (self-hosted veya NVIDIA cloud)
    # Varsayılan: NVIDIA API catalog endpoint
    url = "https://integrate.api.nvidia.com/v1/chat/completions"

    payload = {
        "model": "meta/llama-3.1-8b-instruct",
        "messages": [],
        "max_tokens": max_tokens,
        "temperature": temperature,
        "top_p": 0.9,
        "stream": False
    }

    if system_prompt:
        payload["messages"].append({"role": "system", "content": system_prompt})
    payload["messages"].append({"role": "user", "content": prompt})

    data = json.dumps(payload).encode('utf-8')
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            'Authorization': f'Bearer {api_key}',
            'Content-Type': 'application/json',
            'Accept': 'application/json'
        },
        method='POST'
    )

    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            result = json.load(response)
            choices = result.get('choices', [])
            if choices:
                content = choices[0].get('message', {}).get('content', '').strip()
                return content
    except urllib.error.HTTPError as e:
        if e.code == 401:
            print(f"  ❌ NVIDIA NIM API key geçersiz (401)")
        elif e.code == 429:
            print(f"  ⚠️  NVIDIA NIM rate limit (429)")
        else:
            print(f"  ⚠️  NVIDIA NIM HTTP {e.code}: {e.reason}")
    except urllib.error.URLError as e:
        print(f"  ⚠️  NVIDIA NIM bağlantı hatası: {e.reason}")
    except Exception as e:
        print(f"  ⚠️  NVIDIA NIM hata: {e}")

    return None


def generate_ai_summary_nvidia(title: str, description: str) -> str:
    """NVIDIA NIM ile 1-2 cümlelik AI özeti üret."""
    system = "Sen bir denizcilik ve lojistik uzmanısın. Haberleri 1-2 cümlelik, Türkçe, nesnel özetle. Sadece özeti döndür, açıklama yapma."
    prompt = f"Başlık: {title}\nAçıklama: {description}\n\nÖzet (1-2 cümle, Türkçe):"
    return call_nvidia_nim(prompt, system, max_tokens=150, temperature=0.2)


def generate_impact_commentary_nvidia(title: str, description: str, source: str) -> tuple:
    """NVIDIA NIM ile planlamacılar için etki yorumu üret."""
    system = "Sen bir liman operasyon ve lojistik planlama uzmanısın. Haberin planlamacılar (lojistik koordinatörü, gümrük müşaviri, liman operatörü, ihracat/ithalat yöneticisi) için somut, eyleme geçirilebilir etkisini 2-3 cümleyle açıkla. Temkinli dil kullan ('olabilir', 'değerlendirin', 'takip edin'). Yeterli bilgi yoksa 'Yeterli bilgi yok, kaynaktan doğrulayın' de."
    prompt = f"Kaynak: {source}\nBaşlık: {title}\nAçıklama: {description}\n\nPlanlamacılar için etki analizi (2-3 cümle, temkinli dil):"
    result = call_nvidia_nim(prompt, system, max_tokens=200, temperature=0.3)
    if result:
        # Başlık ve yorumu ayır (basit parse)
        parts = result.split('\n', 1)
        if len(parts) == 2:
            return parts[0].strip(), parts[1].strip()
        return "Planlamacılar için etkisi", result
    return None, None


def is_turkey_relevant_llm(title: str, description: str) -> bool:
    """NVIDIA NIM ile ikinci aşama LLM tabanlı alakalık kontrolü."""
    api_key = os.getenv("NVIDIA_API_KEY")
    if not api_key:
        return None  # LLM yoksa karar verme, keyword-based'e bırak

    system = "Sen bir denizcilik editörüsün. Verilen haberin TÜRKİYE limanları, boğazları (İstanbul/Çanakkale), sınır kapıları (Kapıkule, Habur, Gürbulak, Sarp), konteyner/ro-ro/tanker/bulk gemileri, deniz yolu lojistiği, gümrük işlemleri, liman operasyonları, grev/eylem, hava durumu uyarıları (MGM/MeteoAlarm), KEGM navigasyon tebliğleri ile alakalı olup olmadığını karar ver. Sadece 'EVET' veya 'HAYIR' cevabı ver."
    prompt = f"Başlık: {title}\nAçıklama: {description}\n\nTürkiye liman/boğaz/sınır/lojistik ile alakalı mı? (EVET/HAYIR):"
    result = call_nvidia_nim(prompt, system, max_tokens=10, temperature=0.0)

    if result:
        result_upper = result.upper().strip()
        if 'EVET' in result_upper and 'HAYIR' not in result_upper:
            return True
        elif 'HAYIR' in result_upper:
            return False

    return None  # Belirsizse keyword-based'e bırak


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
    """Haven Daily tarzı: Planlamacılar için somut, eyleme geçirilebilir etki analizi.
    NVIDIA_API_KEY varsa NVIDIA NIM kullan, yoksa kural tabanlı fallback.
    """
    # Önce NVIDIA NIM dene
    if os.getenv("NVIDIA_API_KEY"):
        nvidia_result = generate_impact_commentary_nvidia(title, description, source)
        if nvidia_result[0] and nvidia_result[1]:
            return nvidia_result

    # Fallback: Kural tabanlı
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
    """Haven Daily tarzı: 1-2 cümlelik kısa AI özeti.
    NVIDIA_API_KEY varsa NVIDIA NIM kullan, yoksa basit fallback.
    """
    # Önce NVIDIA NIM dene
    if os.getenv("NVIDIA_API_KEY"):
        nvidia_summary = generate_ai_summary_nvidia(title, description)
        if nvidia_summary:
            return nvidia_summary

    # Fallback: Basit ilk cümle
    text = f"{title}. {description}".strip()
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


def fetch_mgm_warnings():
    """MGM resmi uyarı API'sinden (veya MeteoAlarm) Türkiye uyarılarını çek.
    MGM API: https://servis.mgm.gov.tr/ (resmi, key gerektirebilir)
    MeteoAlarm: https://www.meteoalarm.org/api/ ( Avrupa kapsamlı, Türkiye dahil)
    Fallback: RSS'ten parse et
    """
    # Önce MeteoAlarm deneyelim (key'siz, Avrupa kapsamlı)
    try:
        # MeteoAlarm RSS/JSON endpoint for Turkey
        url = "https://www.meteoalarm.org/api/v1/alerts?country=TR"
        req = urllib.request.Request(url, headers={'User-Agent': 'LimanGunluguTR/1.0'})
        with urllib.request.urlopen(req, timeout=10) as response:
            data = json.load(response)

        # MeteoAlarm yanıtını parse et
        alerts = data.get('alerts', data.get('data', data.get('features', [])))
        if alerts:
            return parse_meteoalarm_alerts(alerts)
    except Exception as e:
        print(f"  ⚠️  MeteoAlarm API hatası: {e}")

    # Fallback: RSS'ten parse et (eski yöntem)
    return None


def parse_meteoalarm_alerts(alerts):
    """MeteoAlarm uyarılarını standart formata çevir."""
    if not alerts:
        return None

    # En yüksek seviyeli uyarıyı bul
    max_level = 0
    max_alert = None
    all_events = []
    all_areas = []

    for alert in alerts:
        # MeteoAlarm format: level (1=Green, 2=Yellow, 3=Orange, 4=Red), event, area
        level = alert.get('level', alert.get('awareness_level', alert.get('level_id', 0)))
        event = alert.get('event', alert.get('phenomenon', ''))
        area = alert.get('area', alert.get('region', alert.get('name', '')))

        try:
            level_int = int(level)
        except:
            level_int = 0

        if level_int > max_level:
            max_level = level_int
            max_alert = alert

        if event:
            all_events.append(event)
        if area:
            all_areas.append(area)

    if not max_alert:
        return None

    # Seviye eşleştirme
    level_map = {
        1: ("Yeşil", "ok", "Normal"),
        2: ("Sarı", "warn", "İzle"),
        3: ("Turuncu", "bad", "Hazırlıklı Ol"),
        4: ("Kırmızı", "bad", "Eylem Al")
    }
    seviye, seviye_class, ozet = level_map.get(max_level, ("İzle", "warn", "Uyarı var"))

    # Olay türleri
    olaylar = list(set(all_events))
    ozet_detay = " · ".join(olaylar) if olaylar else "Genel uyarı"

    # Bölgeler
    iller = list(set(all_areas))
    detay = f"MeteoAlarm · {ozet_detay}"
    if iller:
        detay += f" · {', '.join(iller[:5])}"

    return {
        "baslik": "Hava Uyarıları",
        "ozet": f"{ozet} · {ozet_detay}",
        "seviye": seviye,
        "seviye_class": seviye_class,
        "detay": detay
    }


def fetch_kegm_navigational_warnings():
    """KEGM Navigasyon Tebligleri'ni çek (RSS veya web scraping).
    KEGM RSS: https://www.kegm.gov.tr/ (resmi site)
    Alternatif: Navtex/NAVTEX yayınları
    """
    # KEGM RSS feed'leri (varsa)
    rss_urls = [
        "https://www.kegm.gov.tr/rss/navigasyon-tebligleri.xml",
        "https://www.kegm.gov.tr/rss.xml",
    ]

    for url in rss_urls:
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'LimanGunluguTR/1.0'})
            with urllib.request.urlopen(req, timeout=10) as response:
                content = response.read().decode('utf-8')

            # Basit XML parse (feedparser kullanmadan)
            # <item><title>...</title><description>...</description></item>
            items = []
            import re
            for match in re.finditer(r'<item>.*?</item>', content, re.DOTALL):
                item_xml = match.group(0)
                title_match = re.search(r'<title><!\[CDATA\[(.*?)\]\]></title>|<title>(.*?)</title>', item_xml)
                desc_match = re.search(r'<description><!\[CDATA\[(.*?)\]\]></description>|<description>(.*?)</description>', item_xml)
                pub_match = re.search(r'<pubDate>(.*?)</pubDate>', item_xml)

                title = title_match.group(1) or title_match.group(2) if title_match else ''
                desc = desc_match.group(1) or desc_match.group(2) if desc_match else ''
                pub = pub_match.group(1) if pub_match else ''

                if title or desc:
                    items.append({'title': title, 'description': desc, 'pubDate': pub})

            if items:
                return parse_kegm_items(items)
        except Exception as e:
            print(f"  ⚠️  KEGM RSS hatası ({url}): {e}")
            continue

    return None


def parse_kegm_items(items):
    """KEGM RSS item'larını standart formata çevir."""
    if not items:
        return None

    latest = items[0]
    title = latest.get('title', '')
    desc = latest.get('description', '')
    text = f"{title} {desc}".lower()

    # Kısıtlama var mı?
    kisitlama = any(w in text for w in ['kapalı', 'kısıtlama', 'kisitlama', 'durduruldu', 'bekliyor', 'geçiş yok', 'gecis yok', 'yasak', 'engel', 'için kapalı', 'icin kapali'])
    firtina = any(w in text for w in ['fırtına', 'firtina', 'rüzgâr', 'ruzgar', 'dalga', 'şiddetli rüzgâr', 'siddetli ruzgar'])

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


def parse_mgm_warnings(articles):
    """MGM uyarılarını parse et - önce canlı API, sonra RSS fallback."""
    # 1. Canlı API dene (MeteoAlarm)
    mgm_data = fetch_mgm_warnings()
    if mgm_data:
        print("  ✅ MGM uyarıları: MeteoAlarm API'den alındı")
        return mgm_data

    # 2. RSS fallback
    mgm_articles = [a for a in articles if 'MGM' in a.get('source', '')]

    if not mgm_articles:
        return {
            "baslik": "Hava Uyarıları",
            "ozet": "Uyarı yok",
            "seviye": "Normal",
            "seviye_class": "ok",
            "detay": "MGM/MeteoAlarm · Aktif uyarı bulunamadı"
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
    """KEGM boğaz geçiş durumunu parse et - önce canlı RSS, sonra RSS fallback."""
    # 1. Canlı RSS dene
    kegm_data = fetch_kegm_navigational_warnings()
    if kegm_data:
        print("  ✅ KEGM boğaz durumu: Canlı RSS'ten alındı")
        return kegm_data

    # 2. RSS fallback (collect_news.py'den gelen)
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


def parse_grev_status(articles):
    """Son 14 günün haberlerinde grev/eylem anahtar kelimelerini tara."""
    grev_keywords = ['grev', 'iş durması', 'çalışma durması', 'sendika', 'lokavt', 'eylem', 'mücadele', 'durdu', 'durdurdu']
    liman_keywords = ['liman', 'gümrük', 'tır', 'kamyon', 'işçi', 'mürettebat', 'terminal', 'rıhtım', 'ambarlı', 'mersin', 'izmir', 'aliağa', 'iskenderun', 'derince', 'gebze', 'kocaeli', 'tekirdağ', 'marmara', 'yenikapı', 'haydarpaşa', 'pendik', 'tuzla', 'petkim', 'kumport', 'mardas', 'mip', 'yılport', 'evyap', 'limak', 'borçelik', 'socar', 'nemport']

    grev_haberler = []
    for a in articles:
        text = f"{a.get('title', '')} {a.get('description', '')}".lower()
        has_grev = any(kw in text for kw in grev_keywords)
        has_liman = any(kw in text for kw in liman_keywords)
        if has_grev and has_liman:
            grev_haberler.append(a)

    if not grev_haberler:
        return {
            "baslik": "Grev Bayrağı",
            "ozet": "Aktif grev yok",
            "seviye": "Normal",
            "seviye_class": "ok",
            "detay": "Son 14 günde liman/gümrük/tır/işçi grevi haberi bulunamadı"
        }

    # En yeni haberi al
    latest = grev_haberler[0]
    title = latest.get('title', '')
    desc = latest.get('description', '')
    text = f"{title} {desc}".lower()
    source = latest.get('source', '')
    link = latest.get('link', '')

    # Aktif mi, ilan mı, iptal mi?
    aktif = any(w in text for w in ['başladı', 'basladi', 'devam', 'bugün', 'bugun', 'şu an', 'su an', 'şimdi', 'simdi'])
    iptal = any(w in text for w in ['iptal', 'ertele', 'biti', 'bitti', 'sona erdi', 'anlaştı', 'anlasti', 'uzlaştı', 'uzlasti'])
    ilan = any(w in text for w in ['ilan', 'duyurdu', 'karar aldı', 'karar aldi', 'başlayacak', 'baslayacak', 'planlı', 'planli'])

    if iptal:
        seviye, seviye_class, ozet = "Normal", "ok", "Grev iptal/ertele"
    elif aktif:
        seviye, seviye_class, ozet = "Aktif", "bad", "Grev devam ediyor"
    elif ilan:
        seviye, seviye_class, ozet = "İzle", "warn", "Grev ilan edildi"
    else:
        seviye, seviye_class, ozet = "İzle", "warn", "Grev/eylem haberi"

    detay = f"{source} · {ozet}"
    if link:
        detay += f" · <a href='{link}' target='_blank' rel='noopener'>Kaynak</a>"

    return {
        "baslik": "Grev Bayrağı",
        "ozet": ozet,
        "seviye": seviye,
        "seviye_class": seviye_class,
        "detay": detay
    }


def get_dynamic_status(articles):
    """RSS verilerinden dinamik durum kartları üret."""
    hava = build_weather_summary(articles)
    bogaz = parse_kegm_straits(articles)
    grev = parse_grev_status(articles)

    # Gemiler kartı - AIS verisi varsa gerçek sayıyı, yoksa "Veri yok"
    gemi_sayisi = 8  # Bu generate_today.py'de fetch_vesselfinder_ships'tan gelecek

    return {
        "hava": hava,
        "bogaz": bogaz,
        "grev": grev,
        "gemiler": {
            "baslik": "Limandaki Gemiler",
            "ozet": f"{gemi_sayisi} gemi",
            "seviye": "Normal",
            "seviye_class": "info",
            "detay": "Rıhtımda · demirde · seyirde (AIS)"
        }
    }


def load_ais_config():
    """AIS servis konfigürasyonunu config/ports.json'dan yükle."""
    config_path = Path("config/ports.json")
    if config_path.exists():
        with open(config_path, 'r', encoding='utf-8') as f:
            config = json.load(f)
        return config.get("ais_service", {})
    return {}


def load_sample_response():
    """Test için sample_response.json yükle."""
    sample_path = Path("tests/sample_response.json")
    if sample_path.exists():
        with open(sample_path, 'r', encoding='utf-8') as f:
            return json.load(f)
    return None


def save_sample_response(data):
    """İlk başarılı API cevabını sample_response.json olarak kaydet."""
    sample_path = Path("tests/sample_response.json")
    sample_path.parent.mkdir(parents=True, exist_ok=True)
    with open(sample_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"  💾 Sample response kaydedildi: {sample_path}")


def parse_ais_response(data, service_name="AISHub"):
    """AIS servis yanıtını standart gemi formatına çevir."""
    vessels = data.get('vessels', data.get('data', data.get('results', data.get('ships', []))))
    if not vessels:
        return []

    ships = []
    for v in vessels[:20]:  # Max 20 gemi
        # Yaygın alan isimlerini dene (AISHub, VesselFinder, MarineTraffic formatları)
        name = v.get('SHIPNAME', v.get('name', v.get('vessel_name', v.get('SHIP_NAME', 'Bilinmiyor'))))
        mmsi = v.get('MMSI', v.get('mmsi', v.get('MMSI_NUMBER', '')))
        imo = v.get('IMO', v.get('imo', v.get('IMO_NUMBER', '')))
        lat = v.get('LAT', v.get('lat', v.get('latitude', v.get('LATITUDE'))))
        lon = v.get('LON', v.get('lon', v.get('longitude', v.get('LONGITUDE'))))
        course = v.get('COURSE', v.get('course', v.get('heading', v.get('HEADING'))))
        speed = v.get('SPEED', v.get('speed', v.get('sog', v.get('SPEED_KNOTS'))))
        ship_type = v.get('TYPE_NAME', v.get('type_name', v.get('shiptype', v.get('SHIP_TYPE', 'Bilinmiyor'))))
        length = v.get('LENGTH', v.get('length', v.get('loa', v.get('LENGTH_M'))))
        draught = v.get('DRAUGHT', v.get('draught', v.get('draft', v.get('DRAUGHT_M'))))
        destination = v.get('DESTINATION', v.get('destination', v.get('next_port', v.get('DESTINATION_PORT', ''))))
        eta = v.get('ETA', v.get('eta', v.get('ETA_DATE', '')))
        status = v.get('NAVSTATUS', v.get('navstatus', v.get('status', v.get('NAV_STATUS', ''))))
        timestamp = v.get('TIMESTAMP', v.get('timestamp', v.get('last_pos', v.get('TIMESTAMP_UTC', ''))))

        # Tip sınıflandırma
        type_lower = str(ship_type).lower()
        if 'tanker' in type_lower or 'oil' in type_lower or 'chemical' in type_lower or 'lng' in type_lower or 'lpg' in type_lower:
            tip, tip_class = "Tanker", "tanker"
        elif 'cargo' in type_lower or 'container' in type_lower or 'bulk' in type_lower or 'freight' in type_lower:
            tip, tip_class = "Kargo", "cargo"
        elif 'passenger' in type_lower or 'ferry' in type_lower or 'ro-ro' in type_lower or 'roro' in type_lower:
            tip, tip_class = "Ro-Ro", "cargo"
        elif 'fishing' in type_lower:
            tip, tip_class = "Balıkçı", "other"
        elif 'tug' in type_lower or 'towing' in type_lower:
            tip, tip_class = "Römork", "other"
        else:
            tip, tip_class = "Diğer", "other"

        # Durum sınıflandırma
        status_lower = str(status).lower()
        if 'moored' in status_lower or 'berthed' in status_lower or 'docked' in status_lower or 'alongside' in status_lower or status_lower == '5':
            durum, durum_class = "Rıhtımda", "berthed"
        elif 'anchor' in status_lower or status_lower == '1':
            durum, durum_class = "Demirde", "anchored"
        elif 'underway' in status_lower or 'sailing' in status_lower or 'steaming' in status_lower or 'using_engine' in status_lower or status_lower == '0':
            durum, durum_class = "Seyirde", "underway"
        else:
            durum, durum_class = "Bilinmiyor", "berthed"

        # Konum tahmini (lat/lon'dan liman ismi)
        konum = "Koordinatlarda"
        if lat and lon:
            try:
                lat_f, lon_f = float(lat), float(lon)
                # Basit liman eşleştirme
                if 28.5 <= lon_f <= 29.5 and 40.5 <= lat_f <= 41.5:
                    konum = "İstanbul Boğazı / Marmara"
                elif 26.5 <= lon_f <= 27.5 and 38.0 <= lat_f <= 39.0:
                    konum = "İzmir Körfezi / Aliağa"
                elif 34.5 <= lon_f <= 35.5 and 36.5 <= lat_f <= 37.0:
                    konum = "Mersin / İskenderun"
                elif 30.0 <= lon_f <= 31.0 and 41.0 <= lat_f <= 42.0:
                    konum = "Samsun / Karadeniz"
                elif 28.0 <= lon_f <= 29.0 and 40.8 <= lat_f <= 41.2:
                    konum = "Tekirdağ / Marmara Ereğlisi"
                elif 29.0 <= lon_f <= 30.0 and 40.5 <= lat_f <= 41.0:
                    konum = "Ambarlı / Kocaeli"
                else:
                    konum = f"Lat: {lat_f:.2f}, Lon: {lon_f:.2f}"
            except:
                pass

        # AIS mesajı
        ais_parts = []
        if speed:
            try:
                ais_parts.append(f"{float(speed):.1f} kn")
            except:
                pass
        if course:
            try:
                ais_parts.append(f"Kurs {int(float(course))}°")
            except:
                pass
        if destination:
            ais_parts.append(f"→ {destination}")
        if timestamp:
            ais_parts.append(f"({timestamp[:16]})")
        ais_msg = " | ".join(ais_parts) if ais_parts else "AIS verisi alındı"

        ships.append({
            "ad": name,
            "tip": tip,
            "tip_class": tip_class,
            "durum": durum,
            "durum_class": durum_class,
            "konum": konum,
            "hedef": destination or "—",
            "ais": ais_msg,
            "boy": str(int(float(length))) if length and str(length).replace('.','').replace('-','').isdigit() else "—",
            "lat": str(lat) if lat else None,
            "lon": str(lon) if lon else None
        })

    return ships


def fetch_ais_ships(live=False):
    """AIS servisinden gemileri çek (config'e göre).

    Args:
        live: True ise gerçek API çağrısı yap, False ise sample_response.json kullan
    """
    ais_config = load_ais_config()
    service_name = ais_config.get("name", "AISHub")
    daily_limit = ais_config.get("daily_limit", 50)
    notes = ais_config.get("notes", "")

    # --live flag kontrolü
    if not live:
        print(f"  📋 Test modu: {service_name} sample_response.json kullanılıyor")
        sample = load_sample_response()
        if sample:
            ships = parse_ais_response(sample, service_name)
            if ships:
                print(f"  ✅ Sample'dan {len(ships)} gemi yüklendi")
                return ships
        print("  ⚠️  Sample response bulunamadı, dummy veri kullanılıyor")
        return get_dummy_ships()

    # Gerçek API çağrısı (--live)
    api_key = os.getenv("AIS_API_KEY")
    if not api_key:
        print(f"  ⚠️  AIS_API_KEY ortam değişkeni yok, dummy veri kullanılıyor")
        return get_dummy_ships()

    print(f"  🌐 Canlı mod: {service_name} API çağrılıyor...")

    # Rate limiting: günde en fazla 5 istek
    # Basit bir günlük sayaç dosyası kullan
    counter_file = Path("data/ais_request_count.json")
    today = datetime.now().strftime("%Y-%m-%d")

    if counter_file.exists():
        with open(counter_file, 'r') as f:
            counter = json.load(f)
    else:
        counter = {}

    today_count = counter.get(today, 0)
    max_daily_requests = 5  # Kullanıcı isteği: günde en fazla 5 istek

    if today_count >= max_daily_requests:
        print(f"  ⚠️  Günlük istek limiti aşıldı ({today_count}/{max_daily_requests}), sample/dummy kullanılıyor")
        sample = load_sample_response()
        if sample:
            ships = parse_ais_response(sample, service_name)
            if ships:
                return ships
        return get_dummy_ships()

    # AISHub API endpoint (config'e göre değişebilir)
    # Türkiye bbox: [minLon, minLat, maxLon, maxLat]
    bbox = "25.5,35.5,45.0,42.5"

    # AISHub format: https://data.aishub.net/ws.php?username=KEY&format=1&output=json&compress=0&bbox=...
    url = f"https://data.aishub.net/ws.php?username={api_key}&format=1&output=json&compress=0&bbox={bbox}"

    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'LimanGunluguTR/1.0'})
        with urllib.request.urlopen(req, timeout=15) as response:
            data = json.load(response)

        # İstek sayacını artır
        counter[today] = today_count + 1
        counter_file.parent.mkdir(parents=True, exist_ok=True)
        with open(counter_file, 'w') as f:
            json.dump(counter, f)

        ships = parse_ais_response(data, service_name)
        if ships:
            print(f"  ✅ {service_name}'den {len(ships)} gemi alındı (günlük: {counter[today]}/{max_daily_requests})")

            # İlk başarılı cevabı sample olarak kaydet (eğer yoksa)
            sample_path = Path("tests/sample_response.json")
            if not sample_path.exists():
                save_sample_response(data)

            return ships
        else:
            print(f"  ⚠️  {service_name} boş yanıt döndürdü")

    except urllib.error.HTTPError as e:
        if e.code == 401:
            print(f"  ❌ {service_name} API key geçersiz (401)")
        elif e.code == 429:
            print(f"  ⚠️  {service_name} rate limit (429)")
        else:
            print(f"  ⚠️  {service_name} HTTP {e.code}: {e.reason}")
    except urllib.error.URLError as e:
        print(f"  ⚠️  {service_name} bağlantı hatası: {e.reason}")
    except Exception as e:
        print(f"  ⚠️  {service_name} parse hatası: {e}")

    # Hata durumunda sample/dummy
    sample = load_sample_response()
    if sample:
        ships = parse_ais_response(sample, service_name)
        if ships:
            return ships
    return get_dummy_ships()


def get_dummy_ships():
    """Demo gemi listesi (API başarısız olursa fallback)."""
    return [
        {"ad": "MAERSK ESSEX", "tip": "Konteyner", "tip_class": "cargo", "durum": "Rıhtımda", "durum_class": "berthed", "konum": "Ambarlı Limanı - Kumport", "hedef": "Gebze → Aliağa", "ais": "Moored at Kumport berth 12", "boy": "366", "lat": "40.95", "lon": "28.95"},
        {"ad": "CMA CGM ZHENG HE", "tip": "Konteyner", "tip_class": "cargo", "durum": "Rıhtımda", "durum_class": "berthed", "konum": "Mersin Uluslararası Liman (MIP)", "hedef": "İskenderun → Port Said", "ais": "Loading at MIP berth 4", "boy": "399", "lat": "36.78", "lon": "34.62"},
        {"ad": "MT GOLAR BEAR", "tip": "LNG Tanker", "tip_class": "tanker", "durum": "Demirde", "durum_class": "anchored", "konum": "İzmir Körfezi - Aliağa", "hedef": "Aliağa LNG Terminali", "ais": "At anchor waiting for berth", "boy": "294", "lat": "38.50", "lon": "26.90"},
        {"ad": "BOSPHORUS EXPRESS", "tip": "Ro-Ro", "tip_class": "cargo", "durum": "Seyirde", "durum_class": "underway", "konum": "Marmara Denizi - Boğaz giriş", "hedef": "Haydarpaşa → Trieste", "ais": "Northbound 12.4 kn", "boy": "186", "lat": "40.90", "lon": "29.10"},
        {"ad": "BULK PATRIOT", "tip": "Bulk Carrier", "tip_class": "cargo", "durum": "Demirde", "durum_class": "anchored", "konum": "İskenderun Körfezi", "hedef": "İskenderun → Rotterdam", "ais": "Waiting for loading orders", "boy": "229", "lat": "36.58", "lon": "35.90"},
        {"ad": "TURKIYE MARMARA", "tip": "Yolcu/Feribot", "tip_class": "other", "durum": "Rıhtımda", "durum_class": "berthed", "konum": "Yenikapı İskelesi", "hedef": "Yenikapı ↔ Bandırma", "ais": "Docked at Yenikapi", "boy": "160", "lat": "41.00", "lon": "28.95"},
        {"ad": "SEA ROAD 1", "tip": "Ro-Ro", "tip_class": "cargo", "durum": "Seyirde", "durum_class": "underway", "konum": "Tekirdağ - Marmara Ereğlisi", "hedef": "Tekirdağ → Pendik", "ais": "Eastbound 14.2 kn", "boy": "179", "lat": "40.98", "lon": "27.50"},
        {"ad": "CRYSTAL STAR", "tip": "Kimya Tanker", "tip_class": "tanker", "durum": "Rıhtımda", "durum_class": "berthed", "konum": "Tuzla - Petkim Limanı", "hedef": "Tuzla → Antwerpen", "ais": "Discharging at Petkim", "boy": "183", "lat": "40.82", "lon": "29.35"},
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


def is_turkey_relevant(title: str, description: str) -> bool:
    """Haberin Türkiye limanları/boğazları/lojistiği ile alakalı olup olmadığını kontrol et.
    İki aşamalı filtre:
    1. Keyword-based hızlı filtre (pozitif/negatif anahtar kelimeler)
    2. LLM-based ikinci aşama (NVIDIA_API_KEY varsa) - keyword filtresinden geçenler için
    """
    text = f"{title} {description}".lower()

    # Pozitif anahtar kelimeler (Türkiye'ye özgü)
    tr_keywords = [
        'türkiye', 'turkiye', 'türk', 'turk', 'istanbul', 'izmir', 'mersin', 'ankara', 'antalya',
        'ambarlı', 'ambarli', 'kumport', 'mardas', 'yarımca', 'yarimca', 'derince', 'gebze', 'kocaeli',
        'tekirdağ', 'tekirdag', 'marmara ereğlisi', 'marmara ereglisi', 'pendik', 'tuzla', 'petkim',
        'haydarpaşa', 'haydarpasa', 'yenikapı', 'yenikapi', 'marmara', 'boğaz', 'bogaz', 'istanbul boğazı',
        'çanakkale', 'canakkale', 'dardaneller', 'kegm', 'mgm', 'meteoalarm',
        'aliağa', 'aliaga', 'izmir körfezi', 'izmir korfezi', 'nemport', 'socar',
        'iskenderun', 'iskenderun körfezi', 'iskenderun korfezi', 'limak', 'borçelik', 'borcelik',
        'mersin uluslararası liman', 'mersin uluslararasi liman', 'mip', 'serbest bölge', 'serbest bolge',
        'samsun', 'karadeniz', 'ereğli', 'eregli', 'zonguldak', 'bartın', 'bartin', 'ordu', 'giresun',
        'trabzon', 'rize', 'hopa', 'sarpi', 'kapıkule', 'kapikule', 'habur', 'gürbulak', 'gurbulak',
        'sınır kapısı', 'sinir kapi', 'gümrük', 'gumruk', 'tır', 'tir', 'kamyon', 'ro-ro', 'ro-ro gemisi',
        'konteyner', 'teu', 'kargo', 'nakliye', 'lojistik', 'tedarik zinciri', 'multimodal',
        'demiryolu', 'raylı', 'hava yolu', 'kara yolu', 'depo', 'depolama',
        'ihracat', 'ithalat', 'ithal', 'ihraç', 'beyaz eşya', 'beyaz esya', 'otomotiv', 'kimyasal',
        'petrol', 'lng', 'lng terminali', 'kriyojenik', 'bunker', 'brent',
        'gemi', 'tanker', 'bulk carrier', 'genel kargo', 'konteyner gemisi', 'ro-ro gemisi',
        'mürettebat', 'murettebat', 'denizci', 'liman işletmesi', 'liman isletmesi', 'liman müdürlüğü', 'liman mudurlugu',
        'deniz ticareti', 'amar', 'iskele', 'yük', 'yuk', 'boşaltma', 'bosaltma', 'yükleme', 'yukleme'
    ]

    # Negatif anahtar kelimeler (alakasız)
    negative_keywords = [
        'arktik', 'arktic', 'scania', 'ford', 'ranger', 'raptor', 'otomotiv tanıtım', 'otomotiv tanitim',
        'avrupa borsas', 'borsa', 'hisse', 'dolar', 'euro', 'kur ', 'faiz', 'enflasyon', 'ekonomi bülten',
        'google', 'veri merkezi', 'data center', 'yapay zeka', 'ai ', 'teknoloji yatırım', 'teknoloji yatirim',
        'startup', 'girişim', 'girisim', 'fintech', 'kripto', 'bitcoin', 'ethereum',
        'spor', 'futbol', 'basketbol', 'voleybol', 'tenis', 'formula 1', 'f1', 'moto gp',
        'magazin', 'sürpriz', 'surpriz', 'hayat', 'yaşam', 'yasam', 'sağlık', 'saglik', 'eğitim', 'egitim',
        'yazılım', 'yazilim', 'uygulama', 'app ', 'mobil', 'oyun', 'game ', 'e-spor', 'e-spor',
        'sinema', 'film', 'dizi', 'netflix', 'disney', 'spotify', 'youtube', 'instagram', 'twitter', 'x.com'
    ]

    # Aşama 1: Keyword-based hızlı filtre
    has_tr = any(kw in text for kw in tr_keywords)
    has_negative = any(kw in text for kw in negative_keywords)

    # Negatif anahtar kelime varsa hemen el
    if has_negative:
        return False

    # Pozitif anahtar kelime yoksa el
    if not has_tr:
        return False

    # Aşama 2: LLM-based ikinci aşama (NVIDIA_API_KEY varsa)
    # Keyword filtresinden geçen haberler için daha hassas kontrol
    llm_result = is_turkey_relevant_llm(title, description)
    if llm_result is not None:
        return llm_result

    # LLM kullanılamıyorsa veya belirsizse keyword sonucunu döndür
    return True


def select_diverse_news(articles, max_count=3):
    """Farklı konulardan/önceliklerden 3 haber seç - sadece Türkiye'ye alakalı."""
    if not articles:
        return []

    # Önce Türkiye'ye alakalı olanları filtrele
    tr_articles = [a for a in articles if is_turkey_relevant(a.get('title', ''), a.get('description', ''))]

    # Eğer hiç Turkey-relevant yoksa, en azından liman/denizcilik anahtar kelimesi olanları al
    if not tr_articles:
        maritime_keywords = ['liman', 'gemi', 'boğaz', 'bogaz', 'konteyner', 'kargo', 'nakliye', 'lojistik', 'tanker', 'ro-ro', 'bulk', 'mip', 'kumport', 'ambarlı', 'ambarli', 'dersince', 'dersince', 'aliağa', 'aliaga', 'iskenderun', 'kegm', 'mgm', 'grev', 'tır', 'tir', 'gümrük', 'gumruk', 'sınır', 'sinir']
        tr_articles = [a for a in articles if any(kw in f"{a.get('title', '')} {a.get('description', '')}".lower() for kw in maritime_keywords)]

    # Hala boşsa tümünü kullan (son çare)
    if not tr_articles:
        tr_articles = articles

    # Her habere öncelik ve kategori ata
    scored = []
    for a in tr_articles:
        seviye, seviye_class = map_source_to_level(a.get('source', ''))
        text = f"{a.get('title', '')} {a.get('description', '')}".lower()

        # Kategori belirle
        kategori = "genel"
        if any(w in text for w in ['boğaz', 'geçiş', 'fırtına', 'bekliyor', 'kegm', 'dardaneller', 'çanakkale', 'canakkale']):
            kategori = "bogaz"
        elif any(w in text for w in ['liman', 'rıhtım', 'terminal', 'kapasite', 'mendirek', 'ihale', 'proje', 'ambarlı', 'mersin', 'izmir', 'aliağa', 'iskenderun', 'kumport', 'mip']):
            kategori = "liman"
        elif any(w in text for w in ['gemi', 'tanker', 'ro-ro', 'kazası', 'batma', 'alabora', 'mürettebat', 'konteyner gemisi', 'bulk carrier']):
            kategori = "gemi"
        elif any(w in text for w in ['gümrük', 'sınır', 'kapıkule', 'habur', 'gürbulak', 'tır', 'kamyon', 'kapı']):
            kategori = "sinir"
        elif any(w in text for w in ['grev', 'iş durması', 'sendika', 'lokavt', 'eylem', 'mücadele']):
            kategori = "grev"
        elif any(w in text for w in ['lojistik', 'depo', 'tedarik', 'konteyner', 'teu', 'nakliye', 'kargo', 'multimodal', 'demiryolu']):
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
    parser = argparse.ArgumentParser(description="Liman Günlüğü TR - today.json generator")
    parser.add_argument("--live", action="store_true", help="Gerçek AIS API çağrısı yap (sample/dummy yerine)")
    args = parser.parse_args()

    news_raw_path = Path("data/news_raw.json")
    today_path = Path("data/today.json")

    if not news_raw_path.exists():
        print(f"❌ {news_raw_path} bulunamadı. Önce collect_news.py çalıştırın.")
        return

    with open(news_raw_path, 'r', encoding='utf-8') as f:
        raw = json.load(f)

    articles = raw.get('articles', [])

    # İstatistikler topla
    kaynak_kontrol = raw.get('sources_checked', 0)
    toplanan_haber = raw.get('total_articles', 0)
    hata_kaynak = raw.get('sources_with_errors', 0)
    hata_detay = []

    # Hata veren kaynakları topla
    for a in articles:
        if 'error' in a:
            hata_detay.append({"kaynak": a.get('source', 'Bilinmiyor'), "hata": a.get('error', 'Bilinmeyen hata')})

    # 3 farklı öncelikli/konulu haber seç
    selected_articles = select_diverse_news(articles, 3)
    uygun_bulunan = len(selected_articles)
    gosterilen = len(selected_articles)

    # Tarih
    tarih_str, gun_str = get_turkish_date()
    now = datetime.now()
    saat_str = now.strftime("%H:%M")
    bulten_no = now.strftime("%j")

    # Haberleri template formatına çevir
    haberler = []
    ozet_sayisi = 0
    for a in selected_articles:
        seviye, seviye_class = map_source_to_level(a.get('source', ''))
        etki_baslik, etki_yorum = generate_impact_commentary(
            a.get('title', ''),
            a.get('description', ''),
            a.get('source', '')
        )
        ai_ozet = generate_ai_summary(a.get('title', ''), a.get('description', ''))

        # AI özeti başarılı mı?
        if ai_ozet and ai_ozet != a.get('title', '')[:160]:
            ozet_sayisi += 1

        # Haber saatini published_at'ten çıkar
        haber_saati = ""
        if a.get('published_at'):
            try:
                pub_dt = datetime.fromisoformat(a['published_at'].replace('Z', '+00:00'))
                haber_saati = pub_dt.astimezone().strftime("%H:%M")
            except:
                pass

        haberler.append({
            "baslik": a.get('title', ''),
            "ozet": a.get('description', '')[:250] + ("..." if len(a.get('description', '')) > 250 else ""),
            "link": a.get('link', '#'),
            "kaynak": map_source_to_display(a.get('source', '')),
            "seviye": seviye,
            "seviye_class": seviye_class,
            "ai_ozet": ai_ozet,
            "etki_yorum": etki_yorum,
            "saat": haber_saati
        })

    # Gemileri çek (AIS API -> sample_response.json -> fallback dummy)
    print("  🚢 Gemiler çekiliyor...")
    gemi_listesi = fetch_ais_ships(live=args.live)
    gemi_sayisi = str(len(gemi_listesi))

    # Hazırlama istatistikleri
    hazirlama = {
        "kaynak_kontrol": kaynak_kontrol,
        "toplanan_haber": toplanan_haber,
        "uygun_bulunan": uygun_bulunan,
        "gosterilen": gosterilen,
        "ozet_sayisi": ozet_sayisi,
        "hata_kaynak": hata_kaynak,
        "hata_detay": hata_detay
    }

    # Dinamik durumları al (gemi sayısını güncelle)
    dynamic_status = get_dynamic_status(articles)
    dynamic_status["gemiler"]["ozet"] = f"{gemi_sayisi} gemi"

    # today.json oluştur
    today_data = {
        "tarih": tarih_str,
        "gun": gun_str,
        "saat": saat_str,
        "bulten_no": bulten_no,
        "haber_sayisi": len(haberler),
        **dynamic_status,
        "gemi_sayisi": gemi_sayisi,
        "haberler": haberler,
        "gemi_listesi": gemi_listesi,
        "hazirlama": hazirlama
    }

    with open(today_path, 'w', encoding='utf-8') as f:
        json.dump(today_data, f, ensure_ascii=False, indent=2)

    print(f"✅ {today_path} oluşturuldu")
    print(f"   Tarih: {tarih_str} {gun_str}")
    print(f"   Yayın: {saat_str}")
    print(f"   Bülten: #{bulten_no}")
    print(f"   Haber sayısı: {len(haberler)}")
    print(f"   Hazırlama: {kaynak_kontrol} kaynak, {toplanan_haber} haber, {uygun_bulunan} uygun, {gosterilen} gösterilen, {ozet_sayisi} özet, {hata_kaynak} hata")
    for h in haberler:
        print(f"   - [{h['seviye']}] {h['baslik'][:60]}...")
        print(f"     AI: {h['ai_ozet'][:80]}...")
        print(f"     Etki: {h['etki_yorum'][:80]}...")


if __name__ == "__main__":
    main()