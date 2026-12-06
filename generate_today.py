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
import ssl
from datetime import datetime, timezone, timedelta
from pathlib import Path
import urllib.request
import urllib.error

# Load .env for local development (GitHub Actions sets env vars directly)
def load_dotenv():
    """Load .env file into environment variables."""
    env_path = Path(".env")
    if env_path.exists():
        with open(env_path, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    key, value = line.split("=", 1)
                    os.environ.setdefault(key, value)

load_dotenv()

# SSL context for handling certificate verification issues
def create_ssl_context(verify=True):
    """Create SSL context with certificate verification."""
    if verify:
        try:
            import certifi
            return ssl.create_default_context(cafile=certifi.where())
        except ImportError:
            return ssl.create_default_context()
    else:
        # Unverified context for problematic endpoints
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx

# Global SSL contexts
SSL_CONTEXT = create_ssl_context(verify=True)
SSL_CONTEXT_UNVERIFIED = create_ssl_context(verify=False)


def call_nvidia_nim(prompt: str, system_prompt: str = "", max_tokens: int = 300, temperature: float = 0.3) -> str:
    """NVIDIA NIM API'sini çağırarak AI yanıtı al.

    NVIDIA_API_KEY ortam değişkeni gereklidir.
    Model: meta/llama-3.1-8b-instruct (veya mevcut NIM model)
    429 hatasında en fazla 2 kez tekrar dener (exponential backoff).
    """
    api_key = os.getenv("NVIDIA_API_KEY")
    if not api_key:
        print("  ℹ️  NVIDIA_API_KEY tanımlı değil, AI özet/etki atlanıyor")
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

    max_retries = 2
    base_delay = 2  # saniye

    for attempt in range(max_retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=30, context=SSL_CONTEXT) as response:
                result = json.load(response)
                choices = result.get('choices', [])
                if choices:
                    content = choices[0].get('message', {}).get('content', '').strip()
                    return content
        except urllib.error.HTTPError as e:
            if e.code == 401:
                print(f"  ❌ NVIDIA NIM API key geçersiz (401)")
                return None
            elif e.code == 429:
                if attempt < max_retries:
                    delay = base_delay * (2 ** attempt)  # 2s, 4s
                    print(f"  ⚠️  NVIDIA NIM rate limit (429), {delay}s bekleyip tekrar deneniyor ({attempt + 1}/{max_retries})...")
                    time.sleep(delay)
                    continue
                else:
                    print(f"  ⚠️  NVIDIA NIM rate limit (429), en fazla {max_retries} deneme sonrası başarısız")
                    return None
            else:
                print(f"  ⚠️  NVIDIA NIM HTTP {e.code}: {e.reason}")
                return None
        except urllib.error.URLError as e:
            print(f"  ⚠️  NVIDIA NIM bağlantı hatası: {e.reason}")
            return None
        except Exception as e:
            print(f"  ⚠️  NVIDIA NIM hata: {e}")
            return None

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
    NVIDIA_API_KEY varsa NVIDIA NIM kullan (429'da 2 retry), yoksa/başarısız olursa kural tabanlı fallback.
    AI ve kural tabanlı da başarısız olursa: ("Sadece başlık · önem başlıktan", "") döndür.
    """
    # Önce NVIDIA NIM dene
    if os.getenv("NVIDIA_API_KEY"):
        nvidia_result = generate_impact_commentary_nvidia(title, description, source)
        if nvidia_result[0] and nvidia_result[1]:
            return nvidia_result
        # NVIDIA API key var ama 429/başarısız oldu
        print(f"  ⚠️  AI etki yorumu üretilemedi, kural tabanlı fallback deneniyor: {title[:50]}...")

    # Fallback: Kural tabanlı - kelime KOMBİNASYONLARI gerektir (tek kelime yeterli değil)
    text = f"{title} {description}".lower()

    def has_word(text, word):
        # Türkçe ekleri考虑 - kelime başında/sonunda harf/rakam olmamalı
        # \b Türkçe karakterlerde (ğ, ü, ş, ı, ö, ç) bazen çalışmaz, basit regex kullan
        pattern = rf'(?<![a-zA-ZğüşıöçĞÜŞİÖÇ0-9]){re.escape(word)}(?![a-zA-ZğüşıöçĞÜŞİÖÇ0-9])'
        return bool(re.search(pattern, text, re.IGNORECASE))

    def has_all_words(text, words):
        """Tüm kelimeler metinde varsa True döndür."""
        return all(has_word(text, w) for w in words)

    def has_any_word(text, words):
        return any(has_word(text, w) for w in words)

    # Her kural için: (zorunlu_ana_kelimeler, destekleyici_kelimeler, baslik, yorum)
    # Zorunlu ana kelimelerden EN AZ BİRİ + destekleyicilerden EN AZ BİRİ olmalı
    # SIRALAMA ÖNEMLİ: Özel kurallar (sınır, gemi kazası, grev) GENERİK boğaz kuralinden ÖNCE olmalı
    rules = [
        # Gümrük / Sınır / Tır - EN ÖNCE (spesifik: gümrük/sınır/tır/kapıkule/habur + kuyruk/bekliyor/kota)
        (['gümrük', 'sınır', 'sınırın', 'sınırında', 'sınırdan', 'kapıkule', 'habur', 'gürbulak', 'tır', 'kamyon', 'kapı', 'sarp'],
         ['kuyruk', 'kuyrukta', 'kuyruğu', 'bekliyor', 'bekleyen', 'geçiş', 'geçmeyi', 'gecikme', 'kota', 'kapalı', 'durduruldu', 'bekleme süresi', 'tonaj'],
         "Sınır geçiş gecikmesi riski",
         "Tır kuyruğu varsa teslimat tarihini 1-2 gün öteleyin; öncelikli geçiş (TIR carnet, AEO) seçeneklerini kontrol edin."),

        # Gemi / Tanker / Ro-Ro / Kaza - gemi/tanker/ro-ro/mürettebat + kazası/batma/alabora/karaya oturdu/kurtarıldı
        (['tanker', 'tankeri', 'ro-ro', 'roro', 'gemi', 'gemisi', 'gemisinde', 'mürettebat', 'murettebat', 'kaptan', 'armatör', 'bulk carrier', 'konteyner gemisi'],
         ['kazası', 'batma', 'alabora', 'karaya oturdu', 'sürüklendi', 'kurtarıldı', 'tahliye', 'yangın', 'mayın', 'mayına', 'mayine', 'çarptı', 'çarpması', 'hasar'],
         "Gemi seferleri kesintiye uğrayabilir",
         "Etkilenen geminin seferini takip edin; yükünüz o gemideyse alternatif sefer/liman rezervasyonu yapın."),

        # Grev / İş durması - grev/eylem/sendika + liman/gümrük/tır/terminal/işçi/mürettebat
        (['grev', 'iş durması', 'çalışma durması', 'sendika', 'mücadele', 'lokavt', 'eylem', 'boykot', 'duran'],
         ['liman', 'gümrük', 'tır', 'terminal', 'işçi', 'mürettebat', 'ambarlı', 'kumport', 'mip', 'mersin', 'izmir', 'aliağa', 'iskenderun', 'derince', 'gebze', 'yarımca', 'petkim', 'socar', 'limak', 'borçelik', 'nemport'],
         "Operasyonel kesinti riski",
         "Grev başlarsa liman/terminal operasyonları durur; acil yükler için önceden çıkış yapın veya alternatif liman kullanın."),

        # Liman / Rıhtım / Kapasite - liman/rıhtım/terminal/iskele/ambarlı/kumport/mip + kapasite/bekleme/kuyruk/mendirek/ihale
        (['liman', 'rıhtım', 'terminal', 'iskele', 'ambarlı', 'kumport', 'mip', 'mersin', 'izmir', 'aliağa', 'iskenderun', 'derince', 'gebze', 'yarımca'],
         ['kapasite', 'doluluk', 'bekleme', 'kuyruk', 'mendirek', 'ihale', 'proje', 'genişleme', 'yeni rıhtım', 'yeni iskele', 'yeni terminal'],
         "Liman bekleme süresi artabilir",
         "Rıhtım beklemesi varsa demuraj maliyetini hesaplayın; gemiyi erken/geç çekme penceresi için liman operatörüyle iletişime geçin."),

        # Boğaz / Geçiş - boğaz/kegm/istanbul boğaz/çanakkale boğaz/dardaneller + bekliyor/durduruldu/kapalı/fırtına/rüzgâr/kısıtlama
        # NOT: "geçiş" kelimesi gümrük kuralında da geçiyor, bu yüzden bu kural SONDA olmalı
        (['boğaz', 'kegm', 'istanbul boğaz', 'çanakkale boğaz', 'dardaneller'],
         ['bekliyor', 'durduruldu', 'kapalı', 'fırtına', 'rüzgâr', 'kuzey', 'güney', 'kısıtlama', 'geçiş yok'],
         "Boğaz geçişi etkilenebilir",
         "Gemiler boğazda bekliyorsa teslimat planlarınızı 12-24 saat ileri alın; alternatif liman (İzmir/Mersin) rotasını değerlendirin."),

        # Konteyner / TEU / Yük
        (['konteyner', 'teu', 'boşaltma', 'yükleme', 'tonaj', 'kargo', 'nakliye'],
         ['artış', 'azalış', 'hacim', 'rekor', 'düşüş', 'büyüme'],
         "Konteyner işlem hacmi değişebilir",
         "Hacim artışı/azalması depolama alanını etkiler; boş konteyner iade/çıkış planınızı gözden geçirin."),

        # İhracat / İthalat / Rejim / Tebliğ
        (['ihracat', 'ithalat', 'rejim', 'gümrük vergisi', 'tebliğ', 'yönetmelik', 'resmi gazete', 'beyanname'],
         ['değişiklik', 'yeni', 'güncelleme', 'uygulama', 'geçiş', 'kaldırıldı', 'eklendi'],
         "Gümrük/rejim değişikliği olabilir",
         "Yeni tebliğ/resmi gazete tarihi kontrol edin; beyan usulü/HS kodu değişimi varsa yazılım/ekip güncellemesi planlayın."),

        # Lojistik / Depo / Tedarik zinciri
        (['lojistik', 'depo', 'depolama', 'tedarik zinciri', 'multimodal', 'demiryolu', 'raylı', 'hava yolu', 'kara yolu'],
         ['yeni', 'açılış', 'genişleme', 'hizmet', 'hat', 'terminal', 'bağlantı', 'entegrasyon'],
         "Tedarik zinciri alternatifi değerlendirin",
         "Yeni lojistik tesis/hat açılıyorsa maliyet/teslimat süresi avantajı hesaplayın; mevcut rotanızla karşılaştırın."),

        # Yatırım / Proje / İhale
        (['ihale', 'proje', 'yatırım', 'inşa', 'yeni liman', 'genişleme', 'açılış', 'mendirek', 'geri saha'],
         ['milyar', 'milyon', 'tl', 'dolar', 'euro', 'finansman', 'onaylandı', 'başladı', 'tamamlandı'],
         "Orta vadeli kapasite artışı beklentisi",
         "Proje tamamlandığında (genelde 2-4 yıl) yeni kapasite gelir; uzun vadeli sözleşme/rota planlamanızda not edin."),

        # Petrol / LNG / Enerji / Brent
        (['petrol', 'lng', 'brent', 'ham petrol', 'bunker', 'yakıt fiyat', 'enerji'],
         ['fiyat', 'artış', 'düşüş', 'volatilite', 'hedge', 'baf', 'kriyojenik', 'terminal'],
         "Yakıt maliyeti volatilitesi",
         "Brent/LNG fiyatı hareketi bunker ücretini etkiler; fiyat kilitleme (hedge) veya yakıt katma payı (BAF) güncellemesini takip edin."),

        # Kur / Döviz
        (['dolar', 'euro', 'faiz', 'enflasyon', 'kur', 'tl', 'döviz'],
         ['artış', 'düşüş', 'rekor', 'en düşük', 'en yüksek', 'merkez bankası', 'faiz kararı'],
         "Kur riski maliyete yansır",
         "Döviz kuru dalgalanması flete/gümrük/yerel maliyetleri etkiler; faturalama kuru ve ödeme vadesini netleştirin."),
    ]

    for mandatory_words, supporting_words, etki_baslik, etki_yorum in rules:
        has_mandatory = has_any_word(text, mandatory_words)
        has_supporting = has_any_word(text, supporting_words)
        if has_mandatory and has_supporting:
            return etki_baslik, etki_yorum

    # Hiçbir kural eşleşmedi - sadece başlık göster
    return "Sadece başlık · önem başlıktan", ""


def generate_ai_summary(title: str, description: str) -> str:
    """Haven Daily tarzı: 1-2 cümlelik kısa AI özeti.
    NVIDIA_API_KEY varsa NVIDIA NIM kullan (429'da 2 retry), yoksa/başarısız olursa fallback.
    AI başarısız olursa: "Sadece başlık · önem başlıktan" döndür.
    """
    # Önce NVIDIA NIM dene
    if os.getenv("NVIDIA_API_KEY"):
        nvidia_summary = generate_ai_summary_nvidia(title, description)
        if nvidia_summary:
            return nvidia_summary
        # NVIDIA API key var ama 429/başarısız oldu
        print(f"  ⚠️  AI özet üretilemedi, fallback kullanılıyor: {title[:50]}...")
        return "Sadece başlık · önem başlıktan"

    # NVIDIA_API_KEY yok
    return "Sadece başlık · önem başlıktan"


def get_turkish_date():
    """Türkçe tarih formatı."""
    now = datetime.now()
    gunler = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
    aylar = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran",
             "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]
    gun_str = gunler[now.weekday()]
    tarih_str = f"{now.day} {aylar[now.month - 1]} {now.year}"
    return tarih_str, gun_str


def get_bulten_no():
    """Bülten numarasını sayaç dosyasından oku/artır (001, 002, ...)."""
    counter_file = Path("data/bulten_counter.json")
    today = datetime.now().strftime("%Y-%m-%d")

    if counter_file.exists():
        with open(counter_file, 'r', encoding='utf-8') as f:
            counter = json.load(f)
    else:
        counter = {}

    # Bugün için zaten sayaç varsa onu kullan, yoksa artır
    if today in counter:
        return f"{counter[today]:03d}"

    # Yeni gün - son numarayı bul ve 1 artır
    last_no = max(counter.values()) if counter else 0
    new_no = last_no + 1
    counter[today] = new_no

    counter_file.parent.mkdir(parents=True, exist_ok=True)
    with open(counter_file, 'w', encoding='utf-8') as f:
        json.dump(counter, f, ensure_ascii=False, indent=2)

    return f"{new_no:03d}"


def fetch_mgm_warnings():
    """MGM resmi uyarı API'sinden (veya MeteoAlarm) Türkiye uyarılarını çek.
    MGM API: https://servis.mgm.gov.tr/ (resmi, key gerektirebilir)
    MeteoAlarm: https://www.meteoalarm.org/api/ ( Avrupa kapsamlı, Türkiye dahil)
    Returns:
        tuple: (data_dict_or_None, error_message_or_None)
        - data_dict: parsed alert data if successful
        - error_message: string if API failed (network error, 404, etc.)
        - (None, None) if API succeeded but no alerts
    """
    # Önce MeteoAlarm deneyelim (key'siz, Avrupa kapsamlı)
    # Doğru MeteoAlarm API endpoint
    endpoints = [
        "https://www.meteoalarm.org/api/v1/alerts?country=TR",
        "https://www.meteoalarm.org/api/v1/alerts",
        "https://feeds.meteoalarm.org/feeds/meteoalarm-legacy-atom-turkey",
    ]

    last_error = None
    for url in endpoints:
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'LimanGunluguTR/1.0'})
            with urllib.request.urlopen(req, timeout=10, context=SSL_CONTEXT_UNVERIFIED) as response:
                content_type = response.headers.get('Content-Type', '')
                if 'json' in content_type:
                    data = json.load(response)
                    alerts = data.get('alerts', data.get('data', data.get('features', [])))
                    if alerts:
                        return parse_meteoalarm_alerts(alerts), None
                    else:
                        # API başarılı ama uyarı yok
                        return None, None
                elif 'xml' in content_type or 'atom' in content_type:
                    # XML/ATOM parse edilebilir
                    content = response.read().decode('utf-8')
                    return parse_meteoalarm_atom(content), None
        except urllib.error.HTTPError as e:
            last_error = f"HTTP {e.code}: {e.reason}"
            print(f"  ⚠️  MeteoAlarm API hatası ({url}): {last_error}")
            continue
        except urllib.error.URLError as e:
            last_error = f"Bağlantı hatası: {e.reason}"
            print(f"  ⚠️  MeteoAlarm API hatası ({url}): {last_error}")
            continue
        except Exception as e:
            last_error = f"Parse hatası: {e}"
            print(f"  ⚠️  MeteoAlarm API hatası ({url}): {last_error}")
            continue

    # Tüm endpoint'ler başarısız
    return None, last_error or "Bilinmeyen hata"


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


def parse_meteoalarm_atom(xml_content):
    """MeteoAlarm ATOM/XML feed'ini parse et."""
    import re
    # ATOM feed format: <entry><title>...</title><summary>...</summary></entry>
    entries = []
    for match in re.finditer(r'<entry>.*?</entry>', xml_content, re.DOTALL):
        entry_xml = match.group(0)
        title_match = re.search(r'<title[^>]*>(.*?)</title>', entry_xml)
        summary_match = re.search(r'<summary[^>]*>(.*?)</summary>', entry_xml)
        updated_match = re.search(r'<updated[^>]*>(.*?)</updated>', entry_xml)
        cap_event_match = re.search(r'<cap:event[^>]*>(.*?)</cap:event>', entry_xml)
        cap_severity_match = re.search(r'<cap:severity[^>]*>(.*?)</cap:severity>', entry_xml)
        cap_areas_match = re.search(r'<cap:areaDesc[^>]*>(.*?)</cap:areaDesc>', entry_xml)

        title = title_match.group(1) if title_match else ''
        summary = summary_match.group(1) if summary_match else ''
        event = cap_event_match.group(1) if cap_event_match else ''
        severity = cap_severity_match.group(1) if cap_severity_match else ''
        areas = cap_areas_match.group(1) if cap_areas_match else ''

        # Clean HTML entities
        import html
        title = html.unescape(title)
        summary = html.unescape(summary)

        if title or summary or event:
            entries.append({
                'title': title,
                'summary': summary,
                'event': event,
                'severity': severity,
                'areas': areas,
                'updated': updated_match.group(1) if updated_match else ''
            })

    if not entries:
        return None

    # Convert to alerts format for parse_meteoalarm_alerts
    alerts = []
    for e in entries:
        level_map = {'Minor': 1, 'Moderate': 2, 'Severe': 3, 'Extreme': 4}
        level = level_map.get(e.get('severity', ''), 2)
        alerts.append({
            'level': level,
            'event': e.get('event', ''),
            'area': e.get('areas', '')
        })

    return parse_meteoalarm_alerts(alerts)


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
        for attempt in range(2):  # 2 attempts
            try:
                req = urllib.request.Request(url, headers={'User-Agent': 'LimanGunluguTR/1.0'})
                with urllib.request.urlopen(req, timeout=30, context=SSL_CONTEXT_UNVERIFIED) as response:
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
                break  # Success but no items, don't retry
            except Exception as e:
                if attempt == 0:
                    print(f"  ⚠️  KEGM RSS deneme {attempt+1}/2 başarısız ({url}): {e}")
                    continue
                else:
                    print(f"  ⚠️  KEGM RSS hatası ({url}): {e}")
                    break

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
    """MGM uyarılarını parse et - önce canlı API, sonra RSS fallback.
    API başarısız olursa (network hatası) "Veri alınamadı" döndür.
    API başarılı ama uyarı yoksa "Uyarı yok" döndür.
    """
    # 1. Canlı API dene (MeteoAlarm)
    mgm_data, api_error = fetch_mgm_warnings()
    if mgm_data:
        print("  ✅ MGM uyarıları: MeteoAlarm API'den alındı")
        return mgm_data

    # API çağrısı başarısız oldu (network hatası, 404, vb.) - "Veri alınamadı" göster
    if api_error:
        print(f"  ❌ MGM uyarıları: API başarısız - {api_error}")
        return {
            "baslik": "Hava Uyarıları",
            "ozet": "Veri alınamadı",
            "seviye": "Veri yok",
            "seviye_class": "bad",
            "detay": f"MeteoAlarm API erişilemedi: {api_error}"
        }

    # 2. API başarılı ama uyarı yok - RSS fallback dene
    mgm_articles = [a for a in articles if 'MGM' in a.get('source', '')]

    if not mgm_articles:
        # RSS'de de MGM haberi yok - API başarılı oldu ama uyarı yok
        return {
            "baslik": "Hava Uyarıları",
            "ozet": "Uyarı yok",
            "seviye": "Normal",
            "seviye_class": "ok",
            "detay": "MGM / MeteoAlarm · Aktif uyarı bulunamadı"
        }

    # En son uyarıyı al (RSS'ten)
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

    detay = f"MGM RSS · {ozet_detay}"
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
    """KEGM boğaz geçiş durumunu parse et - önce canlı RSS, sonra RSS fallback.
    Gerçek veri yoksa 'Veri alınamadı' döndür."""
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
            "ozet": "Veri alınamadı",
            "seviye": "Veri yok",
            "seviye_class": "bad",
            "detay": "KEGM Navigasyon Tebligleri RSS erişilemedi / veri yok"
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

    detay = f"KEGM RSS"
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
            with urllib.request.urlopen(req, timeout=5, context=SSL_CONTEXT) as response:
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
    """Hava durumu kartı için özet oluştur - SADECE MGM/MeteoAlarm resmi uyarıları.
    API başarısız olursa 'Veri alınamadı' göster.
    Uyarı yoksa 'Uyarı yok' göster. Tahmin/genel hava durumu gösterme."""
    # MGM/MeteoAlarm uyarılarını al
    mgm = parse_mgm_warnings(articles)

    # API hatası varsa (seviye_class == "bad" ve seviye == "Veri yok") -> "Veri alınamadı" göster
    if mgm.get('seviye') == "Veri yok" and mgm.get('seviye_class') == "bad":
        return {
            "baslik": "Hava Uyarıları",
            "ozet": "Veri alınamadı",
            "seviye": "Veri yok",
            "seviye_class": "bad",
            "detay": mgm.get('detay', 'MeteoAlarm API erişilemedi')
        }

    # Resmi uyarı varsa (seviye Normal/Yeşil/İzle değilse), göster
    # MeteoAlarm: 1=Yeşil(Normal), 2=Sarı(İzle), 3=Turuncu(Hazırlıklı Ol), 4=Kırmızı(Eylem Al)
    # MGM RSS: Yeşil/Normal, Sarı/İzle, Turuncu/Hazırlıklı Ol, Kırmızı/Eylem Al
    uyari_seviyeleri = {
        "Sarı": "warn", "İzle": "warn",
        "Turuncu": "bad", "Hazırlıklı Ol": "bad",
        "Kırmızı": "bad", "Eylem Al": "bad",
    }

    if mgm['seviye'] in uyari_seviyeleri:
        # Resmi uyarı var - MGM/MeteoAlarm kaynağını belirt
        return {
            "baslik": "Hava Uyarıları",
            "ozet": mgm['ozet'],
            "seviye": mgm['seviye'],
            "seviye_class": mgm['seviye_class'],
            "detay": mgm['detay']
        }

    # Resmi uyarı YOK - "Uyarı yok" göster, kaynak MGM/MeteoAlarm
    return {
        "baslik": "Hava Uyarıları",
        "ozet": "Uyarı yok",
        "seviye": "Normal",
        "seviye_class": "ok",
        "detay": "MGM / MeteoAlarm · Aktif uyarı bulunamadı"
    }


def parse_grev_status(articles):
    """Son 14 günün haberlerinde grev/eylem anahtar kelimelerini tara."""
    import re
    grev_keywords = ['grev', 'iş durması', 'çalışma durması', 'sendika', 'lokavt', 'eylem', 'mücadele', 'durdu', 'durdurdu', 'boykot', 'lokavt']
    # Word boundaries kullan - "havalimanı" -> "liman" eşleşmesin
    liman_keywords = [
        r'\bliman\b', r'\bgümrük\b', r'\bgumruk\b', r'\btır\b', r'\btir\b', r'\bkamyon\b',
        r'\bişçi\b', r'\biscı\b', r'\bmürettebat\b', r'\bmurettebat\b', r'\bterminal\b',
        r'\brıhtım\b', r'\brihtim\b', r'\bambarlı\b', r'\bambarli\b',
        r'\bmersin\b', r'\bizmir\b', r'\baliağa\b', r'\baliaga\b', r'\biskenderun\b',
        r'\bderince\b', r'\bgebze\b', r'\bkocaeli\b', r'\btekirdağ\b', r'\btekirdag\b',
        r'\bmarmara\b', r'\byenikapı\b', r'\byenikapi\b', r'\bhaydarpaşa\b', r'\bhaydarpasa\b',
        r'\bpendik\b', r'\btuzla\b', r'\bpetkim\b', r'\bkumport\b', r'\bmardas\b',
        r'\bmip\b', r'\byılport\b', r'\byilport\b', r'\bevyap\b', r'\blimak\b',
        r'\bborçelik\b', r'\bborcelik\b', r'\bsocar\b', r'\bnemport\b',
    ]

    def has_word_boundary(text, pattern):
        return bool(re.search(pattern, text))

    grev_haberler = []
    for a in articles:
        text = f"{a.get('title', '')} {a.get('description', '')}".lower()
        has_grev = any(kw in text for kw in grev_keywords)
        has_liman = any(has_word_boundary(text, kw) for kw in liman_keywords)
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


def get_dynamic_status(articles, ships=None):
    """RSS verilerinden dinamik durum kartları üret."""
    hava = build_weather_summary(articles)
    bogaz = parse_kegm_straits(articles)
    grev = parse_grev_status(articles)

    # Gemiler kartı - liman başına sayım
    if ships:
        gemi_sayisi = len(ships)
        # Liman başına sayım
        port_counts = {}
        for s in ships:
            port = s.get('konum', 'Bilinmiyor')
            port_counts[port] = port_counts.get(port, 0) + 1
        port_summary = " · ".join([f"{port}: {count}" for port, count in sorted(port_counts.items())])
        detay = f"Rıhtımda · demirde · seyirde (VesselAPI) | {port_summary}"
    else:
        gemi_sayisi = 8  # Varsayılan
        detay = "Rıhtımda · demirde · seyirde (VesselAPI)"

    return {
        "hava": hava,
        "bogaz": bogaz,
        "grev": grev,
        "gemiler": {
            "baslik": "Limandaki Gemiler",
            "ozet": f"{gemi_sayisi} gemi",
            "seviye": "Normal",
            "seviye_class": "info",
            "detay": detay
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


def load_ports_config():
    """Liman konfigürasyonunu config/ports.json'dan yükle (bbox'lar için)."""
    config_path = Path("config/ports.json")
    if config_path.exists():
        with open(config_path, 'r', encoding='utf-8') as f:
            config = json.load(f)
        return config.get("ports", [])
    return []


def save_ships_json(ships, error_msg=None):
    """Gemileri data/ships.json ve docs/data/ships.json olarak kaydet.

    Hata durumunda (boş liste veya error_msg varsa) SON BAŞARILI VERİYİ KORUR.
    last_success_at ve last_error alanları eklenir.
    """
    data_path = Path("data/ships.json")
    docs_path = Path("docs/data/ships.json")

    # Mevcut başarılı veriyi yükle (varsa)
    existing_data = None
    if data_path.exists():
        try:
            with open(data_path, 'r', encoding='utf-8') as f:
                existing_data = json.load(f)
        except:
            pass

    now_utc = datetime.now(timezone.utc).isoformat()
    now_tr = datetime.now(timezone.utc).astimezone().isoformat()  # Local time for display

    # Başarılı veri varsa (gemi listesi dolu ve hata yok) -> güncelle
    if ships and not error_msg:
        data = {
            "updated_at": now_utc,
            "ship_count": len(ships),
            "ships": ships,
            "error": None,
            "source": "VesselAPI",
            "last_success_at": now_utc,
            "last_success_at_local": now_tr
        }
    else:
        # Hata veya boş veri -> son başarılı veriyi koru, sadece hata bilgisini ekle
        if existing_data and existing_data.get("ships"):
            # Son başarılı veriyi koru
            data = existing_data.copy()
            data["updated_at"] = now_utc
            data["last_error"] = error_msg or "Veri alınamadı"
            data["last_error_at"] = now_utc
            # ship_count ve ships KORUNUR
        else:
            # Hiç başarılı veri yoksa (ilk çalışma) -> boş yap ama hata yaz
            data = {
                "updated_at": now_utc,
                "ship_count": 0,
                "ships": [],
                "error": error_msg or "Veri alınamadı",
                "source": "VesselAPI",
                "last_success_at": None,
                "last_success_at_local": None,
                "last_error": error_msg or "Veri alınamadı",
                "last_error_at": now_utc
            }

    # data/ships.json
    data_path.parent.mkdir(parents=True, exist_ok=True)
    with open(data_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    status = "GÜNCELLENDİ" if ships and not error_msg else ("KORUNDU" if existing_data and existing_data.get("ships") else "BOŞ (ilk hata)")
    if error_msg:
        print(f"  ⚠️  Ships.json {status} (hata: {error_msg}) | Son başarılı: {data.get('last_success_at_local', 'yok')}")
    else:
        print(f"  ✅ Ships.json {status} ({len(ships)} gemi) | Son başarılı: {data.get('last_success_at_local', now_tr)}")

    # docs/data/ships.json (for frontend)
    docs_path.parent.mkdir(parents=True, exist_ok=True)
    with open(docs_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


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


def load_api_usage():
    """data/api_usage.json'dan aylık istek sayacını yükle."""
    usage_path = Path("data/api_usage.json")
    if usage_path.exists():
        with open(usage_path, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {}


def save_api_usage(usage):
    """data/api_usage.json'a aylık istek sayacını kaydet."""
    usage_path = Path("data/api_usage.json")
    usage_path.parent.mkdir(parents=True, exist_ok=True)
    with open(usage_path, 'w', encoding='utf-8') as f:
        json.dump(usage, f, ensure_ascii=False, indent=2)


def parse_vesselapi_response(data, port_name="Liman"):
    """VesselAPI yanıtını standart gemi formatına çevir.

    VesselAPI response format:
    {
        "vessels": [
            {
                "mmsi": 123456789,
                "imo": 9876543,
                "vessel_name": "SHIP NAME",
                "latitude": 40.95,
                "longitude": 28.95,
                "sog": 0.0,
                "cog": 0.0,
                "heading": 0,
                "nav_status": 5,
                "timestamp": "2026-12-03T06:30:00Z",
                "processed_timestamp": "2026-12-03T06:31:00Z"
            }
        ],
        "nextToken": "..."
    }
    """
    vessels = data.get('vessels', [])
    if not vessels:
        return []

    ships = []
    for v in vessels[:50]:  # Max 50 gemi per port (page size)
        # VesselAPI alanları
        name = v.get('vessel_name', v.get('name', 'Bilinmiyor'))
        mmsi = str(v.get('mmsi', ''))
        imo = str(v.get('imo', '')) if v.get('imo') else ''
        lat = v.get('latitude')
        lon = v.get('longitude')
        speed = v.get('sog')  # Speed over ground in knots
        course = v.get('cog')  # Course over ground in degrees
        heading = v.get('heading')
        nav_status = v.get('nav_status')
        timestamp = v.get('timestamp', v.get('processed_timestamp', ''))

        # Tip sınıflandırma - VesselAPI'da ship_type alanı yok, isimden/IMOdien tahmin
        # Nav status'tan durum belirle (0=underway, 1=anchor, 5=moored)
        type_lower = str(name).lower()
        if any(kw in type_lower for kw in ['tanker', 'tank', 'oil', 'chemical', 'lng', 'lpg', 'gas']):
            tip, tip_class = "Tanker", "tanker"
        elif any(kw in type_lower for kw in ['container', 'cargo', 'bulk', 'carrier', 'freight']):
            tip, tip_class = "Kargo", "cargo"
        elif any(kw in type_lower for kw in ['ro-ro', 'roro', 'ferry', 'passenger', 'pax']):
            tip, tip_class = "Ro-Ro", "cargo"
        elif any(kw in type_lower for kw in ['fishing', 'trawler']):
            tip, tip_class = "Balıkçı", "other"
        elif any(kw in type_lower for kw in ['tug', 'towing', 'supply', 'anchor handling']):
            tip, tip_class = "Römork", "other"
        else:
            # nav_status'tan da ipucu al
            if nav_status == 5:  # moored - genellikle limandaki gemiler kargo/tanker
                tip, tip_class = "Diğer", "other"
            else:
                tip, tip_class = "Diğer", "other"

        # Durum sınıflandırma - VesselAPI nav_status: 0=underway, 1=anchor, 5=moored
        if nav_status == 5 or nav_status == '5':
            durum, durum_class = "Rıhtımda", "berthed"
        elif nav_status == 1 or nav_status == '1':
            durum, durum_class = "Demirde", "anchored"
        elif nav_status == 0 or nav_status == '0':
            durum, durum_class = "Seyirde", "underway"
        else:
            # Hız ve nav_status yoksa hızdan tahmin et
            if speed is not None and float(speed) > 1.0:
                durum, durum_class = "Seyirde", "underway"
            elif speed is not None and float(speed) > 0.1:
                durum, durum_class = "Demirde", "anchored"
            else:
                durum, durum_class = "Rıhtımda", "berthed"

        # Konum - liman ismi verilen port_name'den gelsin
        konum = port_name

        # AIS mesajı
        ais_parts = []
        if speed is not None:
            try:
                ais_parts.append(f"{float(speed):.1f} kn")
            except:
                pass
        if course is not None:
            try:
                ais_parts.append(f"Kurs {int(float(course))}°")
            except:
                pass
        if heading is not None and heading != course:
            try:
                ais_parts.append(f"Baş {int(float(heading))}°")
            except:
                pass
        if timestamp:
            # ISO format'ten sadece tarih-saat
            ts_short = timestamp.replace('T', ' ').replace('Z', '')[:16]
            ais_parts.append(f"({ts_short})")
        ais_msg = " | ".join(ais_parts) if ais_parts else "AIS verisi (VesselAPI)"

        ships.append({
            "ad": name,
            "tip": tip,
            "tip_class": tip_class,
            "durum": durum,
            "durum_class": durum_class,
            "konum": konum,
            "hedef": "—",  # VesselAPI destination vermiyor
            "ais": ais_msg,
            "boy": "—",
            "lat": str(lat) if lat is not None else None,
            "lon": str(lon) if lon is not None else None,
            "mmsi": mmsi,
            "imo": imo,
            "nav_status": nav_status
        })

    return ships


def get_today_tr():
    """Europe/Istanbul saat diliminde bugünün tarihini döndür (YYYY-MM-DD)."""
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo("Europe/Istanbul")
        return datetime.now(tz).strftime("%Y-%m-%d")
    except Exception:
        # Fallback: UTC (eski davranış)
        return datetime.now().strftime("%Y-%m-%d")


def get_current_month_tr():
    """Europe/Istanbul saat diliminde bu ayın tarihini döndür (YYYY-MM)."""
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo("Europe/Istanbul")
        return datetime.now(tz).strftime("%Y-%m")
    except Exception:
        return datetime.now().strftime("%Y-%m")


def fetch_vesselapi_port(port, api_key, live=False):
    """Tek bir liman için VesselAPI bounding box sorgusu yap.

    Returns:
        tuple: (ships_list, error_message_or_None, request_count)
    """
    ais_config = load_ais_config()
    service_name = ais_config.get("name", "VesselAPI")
    base_url = ais_config.get("base_url", "https://api.vesselapi.com/v1/location/vessels/bounding-box")
    max_page_size = ais_config.get("max_page_size", 50)
    max_bbox_span = ais_config.get("max_bbox_span", 4.0)
    monthly_limit = ais_config.get("monthly_limit", 120)  # Cap at 120

    # Liman bbox'ı al
    bbox = port.get("ais_bbox")
    if not bbox:
        return [], f"{port['name']}: ais_bbox config'de tanımlı değil", 0

    # Bbox span kontrolü
    lat_span = abs(bbox['lat_top'] - bbox['lat_bottom'])
    lon_span = abs(bbox['lon_right'] - bbox['lon_left'])
    if lat_span + lon_span > max_bbox_span:
        return [], f"{port['name']}: bbox span ({lat_span + lon_span:.1f}°) > max ({max_bbox_span}°)", 0

    # Test modu
    if not live:
        sample = load_sample_response()
        if sample:
            ships = parse_vesselapi_response(sample, port['name'])
            if ships:
                print(f"  ✅ {port['name']}: Sample'dan {len(ships)} gemi yüklendi")
                return ships, None, 0
        return [], f"{port['name']}: Sample response bulunamadı", 0

    # Aylık limit kontrolü (Europe/Istanbul timezone)
    usage = load_api_usage()
    current_month = get_current_month_tr()
    month_usage = usage.get(current_month, {"count": 0, "ports": {}})

    if month_usage["count"] >= monthly_limit:
        return [], f"Aylık limit doldu ({month_usage['count']}/{monthly_limit})", 0

    # Günlük limit kontrolü (data/ais_request_count.json) - Europe/Istanbul timezone
    counter_file = Path("data/ais_request_count.json")
    today = get_today_tr()
    daily_limit = ais_config.get("daily_limit", 3)

    if counter_file.exists():
        with open(counter_file, 'r') as f:
            counter = json.load(f)
    else:
        counter = {}

    today_count = counter.get(today, 0)
    if today_count >= daily_limit:
        return [], f"Günlük limit doldu ({today_count}/{daily_limit})", 0

    # API çağrısı - VesselAPI formatı
    url_params = {
        "filter.lonLeft": bbox['lon_left'],
        "filter.lonRight": bbox['lon_right'],
        "filter.latBottom": bbox['lat_bottom'],
        "filter.latTop": bbox['lat_top'],
        "pagination.limit": max_page_size,
    }

    param_str = "&".join([f"{k}={v}" for k, v in url_params.items()])
    url = f"{base_url}?{param_str}"

    print(f"  🌐 {port['name']}: VesselAPI çağrılıyor (bbox: {bbox['lon_left']},{bbox['lat_bottom']}-{bbox['lon_right']},{bbox['lat_top']})...")

    req = urllib.request.Request(
        url,
        headers={
            'Authorization': f'Bearer {api_key}',
            'User-Agent': 'LimanGunluguTR/1.0',
            'Accept': 'application/json'
        },
        method='GET'
    )

    try:
        with urllib.request.urlopen(req, timeout=20, context=SSL_CONTEXT) as response:
            # Rate limit header'larını logla
            rate_limit_remaining = response.headers.get('X-RateLimit-Remaining', 'N/A')
            rate_limit_limit = response.headers.get('X-RateLimit-Limit', 'N/A')
            retry_after = response.headers.get('Retry-After', None)
            if retry_after:
                print(f"    ⚠️  Retry-After: {retry_after}s")
            print(f"    📊 Rate limit: {rate_limit_remaining}/{rate_limit_limit} remaining")

            data = json.load(response)

        # Sayaçları artır
        counter[today] = today_count + 1
        counter_file.parent.mkdir(parents=True, exist_ok=True)
        with open(counter_file, 'w') as f:
            json.dump(counter, f)

        month_usage["count"] = month_usage.get("count", 0) + 1
        month_usage["ports"][port['name']] = month_usage["ports"].get(port['name'], 0) + 1
        usage[current_month] = month_usage
        save_api_usage(usage)

        ships = parse_vesselapi_response(data, port['name'])
        vessel_count = len(data.get('vessels', []))
        has_more = 'nextToken' in data and data['nextToken']

        print(f"  ✅ {port['name']}: {vessel_count} gemi alındı (ilk sayfa, limit={max_page_size})" +
              (f", DEVAM VAR (nextToken)" if has_more else "") +
              f" | Günlük: {counter[today]}/{daily_limit} | Aylık: {month_usage['count']}/{monthly_limit}")

        # İlk başarılı cevabı sample olarak kaydet (eğer yoksa)
        sample_path = Path("tests/sample_response.json")
        if not sample_path.exists():
            save_sample_response(data)

        return ships, None, 1

    except urllib.error.HTTPError as e:
        error_body = ""
        try:
            error_body = e.read().decode('utf-8')
        except:
            pass

        if e.code == 401:
            error_msg = f"{port['name']}: API key geçersiz (401) - {error_body}"
        elif e.code == 402:
            error_msg = f"{port['name']}: Abonelik gerekli / kota tüketildi (402) - {error_body}"
        elif e.code == 429:
            retry_after = e.headers.get('Retry-After', 'bilinmiyor')
            error_msg = f"{port['name']}: Rate limit (429), Retry-After: {retry_after}s - {error_body}"
        elif e.code == 400:
            error_msg = f"{port['name']}: Geçersiz istek (400) - {error_body}"
        else:
            error_msg = f"{port['name']}: HTTP {e.code}: {e.reason} - {error_body}"

        print(f"  ❌ {error_msg}")
        return [], error_msg, 0

    except urllib.error.URLError as e:
        error_msg = f"{port['name']}: Bağlantı hatası: {e.reason}"
        print(f"  ❌ {error_msg}")
        return [], error_msg, 0
    except Exception as e:
        error_msg = f"{port['name']}: Parse hatası: {e}"
        print(f"  ❌ {error_msg}")
        return [], error_msg, 0


def fetch_ais_ships(live=False):
    """VesselAPI'den 3 liman (Ambarlı, Gebze-Derince, Mersin) için gemileri çek.

    Args:
        live: True ise gerçek API çağrısı yap, False ise sample_response.json kullan

    Returns:
        tuple: (combined_ships_list, error_message_or_None)
    """
    ais_config = load_ais_config()
    service_name = ais_config.get("name", "VesselAPI")
    ports_to_query = ais_config.get("ports_to_query", ["Ambarlı Limanı", "Gebze-Derince Limanı (Kocaeli)", "Mersin Uluslararası Liman (MIP)"])

    all_ports = load_ports_config()
    target_ports = [p for p in all_ports if p['name'] in ports_to_query]

    if not target_ports:
        return [], "Hiçbir hedef liman config'de bulunamadı"

    # --live flag kontrolü
    if not live:
        print(f"  📋 Test modu: {service_name} sample_response.json kullanılıyor")
        sample = load_sample_response()
        if sample:
            # Sample tek liman için, her liman için aynıyı kullan (test için)
            combined = []
            for port in target_ports:
                ships = parse_vesselapi_response(sample, port['name'])
                combined.extend(ships)
            print(f"  ✅ Sample'dan toplam {len(combined)} gemi yüklendi ({len(target_ports)} liman x {len(ships)})")
            return combined, None
        print("  ⚠️  Sample response bulunamadı")
        return [], "Sample response bulunamadı (test modunda --live kullanın veya tests/sample_response.json oluşturun)"

    # Gerçek API çağrısı (--live)
    api_key = os.getenv("AIS_API_KEY")
    if not api_key:
        return [], "AIS_API_KEY ortam değişkeni tanımlı değil"

    print(f"  🌐 Canlı mod: {service_name} - {len(target_ports)} liman sorgulanıyor...")

    all_ships = []
    all_errors = []
    total_requests = 0

    for port in target_ports:
        ships, error, req_count = fetch_vesselapi_port(port, api_key, live=True)
        total_requests += req_count
        if error:
            all_errors.append(error)
        else:
            all_ships.extend(ships)

    # Özet
    if all_errors:
        print(f"  ⚠️  Bazı limanlarda hata: {'; '.join(all_errors)}")

    print(f"  📊 Toplam: {len(all_ships)} gemi, {total_requests} istek harcandı")

    return all_ships, ("; ".join(all_errors) if all_errors else None)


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


def is_turkey_relevant(title: str, description: str, source: str = "") -> bool:
    """Haberin Türkiye limanları/boğazları/lojistiği ile alakalı olup olmadığını kontrol et.
    İki aşamalı filtre:
    1. Keyword-based hızlı filtre: HEM Türkiye lokasyonu HEM denizcilik/lojistik kelimesi gerektirir
       (Kaynak tabanlı filtre KALDIRILDI - içerik kontrolü yeterli)
    2. LLM-based ikinci aşama (NVIDIA_API_KEY varsa) - keyword filtresinden geçenler için
    """
    text = f"{title} {description}".lower()
    source_lower = source.lower()

    # Türkiye lokasyon anahtar kelimeleri
    tr_location_keywords = [
        'türkiye', 'turkiye', 'istanbul', 'izmir', 'mersin', 'ankara', 'antalya',
        'ambarlı', 'ambarli', 'kumport', 'mardas', 'yarımca', 'yarimca', 'derince', 'gebze', 'kocaeli',
        'tekirdağ', 'tekirdag', 'marmara', 'boğaz', 'bogaz', 'istanbul boğazı',
        'çanakkale', 'canakkale', 'dardaneller', 'kegm', 'mgm', 'meteoalarm',
        'aliağa', 'aliaga', 'izmir körfezi', 'izmir korfezi', 'nemport', 'socar',
        'iskenderun', 'iskenderun körfezi', 'iskenderun korfezi', 'limak', 'borçelik', 'borcelik',
        'mersin uluslararası liman', 'mersin uluslararasi liman', 'mip', 'serbest bölge', 'serbest bolge',
        'samsun', 'karadeniz', 'ereğli', 'eregli', 'zonguldak', 'bartın', 'bartin', 'ordu', 'giresun',
        'trabzon', 'rize', 'hopa', 'sarpi', 'kapıkule', 'kapikule', 'habur', 'gürbulak', 'gurbulak',
        'sınır kapısı', 'sinir kapi', 'gümrük', 'gumruk', 'tuzla', 'bodrum', 'pendik', 'haydarpaşa', 'haydarpasa',
        'yenikapı', 'yenikapi', 'marmara ereğlisi', 'marmara ereglisi', 'petkim', 'sarp',
        'sarıyer', 'sariyer', 'kilyos', 'kısırkaya', 'kisirkaya', 'kısırkaya', 'yassıada', 'yassiada',
        'sivriada', 'marmara adaları', 'marmara adalari', 'avşa', 'avsa', 'mar mara', 'paşalimanı', 'pasalimani',
        'kabataş', 'kabatas', 'beşiktaş', 'besiktas', 'karaköy', 'karakoy', 'eminönü', 'eminonu',
        'harem', 'Üsküdar', 'uskudar', 'kadıköy', 'kadikoy', 'bostancı', 'bostanci', 'kartal', 'pendik', 'tuzla',
        'gebze', 'dilovası', 'dilovasi', 'hereke', 'korfez', 'körfez', 'izmit', 'izmit körfezi', 'izmit korfezi',
        'yarımca', 'yarimca', 'alıaga', 'aliaga', 'çandarlı', 'candarli', 'foça', 'foca', 'dıkılı', 'dikili',
        'çeşme', 'cesme', 'urla', 'seferihisar', 'mordoğan', 'mordogan', 'karaburun',
        'dikili', 'bergama', 'kinik', 'soma', 'kirkağaç', 'kirakagac', 'akhisar', 'gölmarmara', 'göl marmara',
        'bandırma', 'bandirma', 'erkek', 'manyas', 'gönen', 'gonen', 'biga', 'çan', 'can', 'yenice', 'gelibolu',
        'ezine', 'ayvacık', 'ayvacik', 'bayramiç', 'bayramic', 'lapseki', 'biga', 'çanakkale boğazı', 'canakkale bogazi',
        'tekirdağ', 'tekirdag', 'çorlu', 'corlu', 'malkara', 'hayrabolu', 'süleymanpaşa', 'suleymanpasa',
        'marmara ereğlisi', 'marmara ereglisi', 'marmaraereğlisi', 'marmaraereglisi',
        'şarköy', 'sarkoy', 'marmara', 'gümüşyaka', 'gumusyaka', 'kumburgaz', 'silivri', 'çatalca', 'catalca',
        'büyükçekmece', 'buyukcekmece', 'küçükçekmece', 'kucukcekmece', 'avcılar', 'avcilar', 'beylikdüzü', 'beylikduzu',
        'büyükada', 'buyukada', 'heybeliada', 'burgazada', 'kınalıada', 'kinaliada', 'sedef adası', 'sedef adasi',
    ]

    # Denizcilik/Lojistik anahtar kelimeleri - SADECE somut denizcilik/lojistik terimleri
    maritime_keywords = [
        # Liman ve terminaller
        'liman', 'terminal', 'iskele', 'rıhtım', 'rihtim', 'ambarlı', 'ambarli', 'kumport', 'mip', 'mardas', 'yarımca', 'yarimca',
        'derince', 'gebze', 'kocaeli', 'tekirdağ', 'tekirdag', 'marmara', 'bodrum', 'pendik', 'haydarpaşa', 'haydarpasa',
        'yenikapı', 'yenikapi', 'harem', 'Üsküdar', 'uskudar', 'kadıköy', 'kadikoy', 'bostancı', 'bostanci', 'kartal', 'tuzla',
        'dilovası', 'dilovasi', 'hereke', 'korfez', 'körfez', 'izmit', 'izmit körfezi', 'izmit korfezi',
        'alıaga', 'aliaga', 'çandarlı', 'candarli', 'foça', 'foca', 'dıkılı', 'dikili', 'çeşme', 'cesme', 'urla', 'seferihisar',
        'mordoğan', 'mordogan', 'karaburun', 'dikili', 'bergama', 'bandırma', 'bandirma', 'erkek', 'manyas', 'gönen', 'gonen',
        'biga', 'çan', 'can', 'yenice', 'gelibolu', 'ezine', 'ayvacık', 'ayvacik', 'bayramiç', 'bayramic', 'lapseki',
        'samsun', 'karadeniz', 'ereğli', 'eregli', 'zonguldak', 'bartın', 'bartin', 'ordu', 'giresun',
        'trabzon', 'rize', 'hopa', 'sarpi', 'petkim', 'socar', 'limak', 'borçelik', 'borcelik', 'nemport',
        'mersin', 'iskenderun', 'iskenderun körfezi', 'iskenderun korfezi', 'mip', 'serbest bölge', 'serbest bolge',
        'kapıkule', 'kapikule', 'habur', 'gürbulak', 'gurbulak', 'sarp', 'sınır kapısı', 'sinir kapi', 'gümrük', 'gumruk',
        # Boğaz ve geçiş
        'boğaz', 'bogaz', 'istanbul boğazı', 'istanbul bogazi', 'çanakkale boğazı', 'canakkale bogazi', 'dardaneller', 'kegm', 'mgm', 'meteoalarm',
        'geçiş', 'gecis', 'kısıtlama', 'kisitlama', 'kapalı', 'kapali', 'durduruldu', 'bekliyor', 'geçiş yok', 'gecis yok',
        'fırtına', 'firtina', 'rüzgâr', 'ruzgar', 'dalga', 'şiddetli rüzgâr', 'siddetli ruzgar',
        # Gemiler ve denizcilik
        'gemi', 'tanker', 'ro-ro', 'roro', 'bulk', 'konteyner gemisi', 'bulk carrier', 'kruvaziyer', 'mürettebat', 'murettebat',
        'denizci', 'kaptan', 'armatör', 'armator', 'karaya oturdu', 'alabora', 'batma', 'sürüklendi', 'suruklendi',
        'tahliye', 'kurtarma', 'kurtarıldı', 'kurtarildi', 'mayın', 'mayin', 'yangın', 'yangin', 'petrol tankeri', 'lng gemisi',
        'denetim', 'eksiklik', 'alıkonulma', 'alikonulma', 'sicil',
        # Yük ve lojistik
        'konteyner', 'teu', 'kargo', 'nakliye', 'lojistik', 'yük', 'yuk', 'boşaltma', 'bosaltma', 'yükleme', 'yukleme',
        'boş konteyner', 'bos konteyner', 'demuraj', 'rıhtım bekleme', 'rihtim bekleme', 'bekleme süresi', 'bekleme suresi',
        'tedarik zinciri', 'multimodal', 'demiryolu', 'raylı', 'hava yolu', 'kara yolu',
        'depo', 'depolama', 'serbest liman', 'ro-ro terminali', 'konteyner terminali',
        # Sınır ve gümrük
        'tır', 'tir', 'kamyon', 'kapıkule', 'habur', 'gürbulak', 'kapı', 'kota', 'kuyruk', 'geçiş gecikme', 'gecis gecikme',
        # Enerji ve yakıt (liman bağlamında)
        'bunker', 'brent', 'lng terminali', 'kriyojenik', 'petrol', 'yakit', 'yakıt',
        # Kurumsal (sadece denizcilik bağlamında)
        'kıyı emniyeti', 'kiyı emniyeti', 'kegm', 'deniz ticareti',
        'liman işletmesi', 'liman isletmesi', 'liman müdürlüğü', 'liman mudurlugu', 'liman işletmecisi', 'liman isletmecisi',
    ]

    # Çok spesifik negatif anahtar kelimeler (sadece açıkça alakasız içerikler)
    negative_keywords = [
        'spor', 'futbol', 'basketbol', 'voleybol', 'tenis', 'formula 1', 'f1', 'moto gp',
        'magazin', 'sürpriz', 'surpriz', 'hayat', 'yaşam', 'yasam', 'sağlık', 'saglik', 'eğitim', 'egitim',
        'sinema', 'film', 'dizi', 'netflix', 'disney', 'spotify', 'youtube', 'instagram', 'twitter', 'x.com',
        'kripto', 'bitcoin', 'ethereum', 'fintech',
        'diploma', 'üniversite', 'universite', 'imamoğlu', 'imamoglu', 'ekrem',
        'gss', 'sigorta', 'prim', 'borç', 'borc', 'af ', 'meclis', 'tbmm', 'kanun', 'teklif',
        'togg', 'varlık fonu', 'varlik fonu', 'anadolu grubu', 'vestel', 'hissedar', 'devir',
        'milyarder', 'yatırım rotası', 'yatirim rotasi', 'borsadan',
        'uygulama', 'app ', 'mobil', 'oyun', 'game ', 'e-spor', 'e-spor',
        'yazılım', 'yazilim', 'startup', 'girişim', 'girisim',
        'google', 'veri merkezi', 'data center', 'yapay zeka', 'ai ', 'teknoloji yatırım', 'teknoloji yatirim',
        # Arktik/uluslararası deniz rotaları (Türkiye'ye özel değil)
        'arktik', 'arktic', 'arktik deniz', 'arktik rotas', 'buzulların erimesi', 'buzullarin erimesi',
        'avrupa-asya', 'ekosistem', 'bölge ekosistemi', 'bolge ekosistemi',
        # Orman/çevre/köy/baraj (lojistikle ilgisiz)
        'orman arazisi', 'orman arazisi', 'izin kurallari', 'izin kuralları', 'orman yasasi', 'orman yasası',
        'baraj gölü', 'baraj golu', 'köy', 'koy', 'balıkçı', 'balikci', 'balık', 'balik', 'i̇hraç', 'ihrac', 'satış', 'satis',
        'tarım', 'tarim', 'çiftçi', 'ciftci', 'hasat', 'ekim', 'toprak', 'sülama', 'sulama',
        'çevre', 'cevre', 'doğa koruma', 'doga koruma', 'millî park', 'milli park', 'yaban hayat', 'yabanhayat',
    ]

    # Aşama 1: Keyword-based hızlı filtre
    # HEM lokasyon HEM denizcilik kelimesi olmalı
    has_tr_location = any(kw in text for kw in tr_location_keywords)
    has_maritime = any(kw in text for kw in maritime_keywords)
    has_negative = any(kw in text for kw in negative_keywords)

    # Negatif anahtar kelime varsa hemen el
    if has_negative:
        return False

    # İkisi de yoksa el
    if not (has_tr_location and has_maritime):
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
    tr_articles = [a for a in articles if is_turkey_relevant(a.get('title', ''), a.get('description', ''), a.get('source', ''))]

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
    parser.add_argument("--skip-ais", action="store_true", help="AIS toplama adımını tamamen atla (ships.json'a dokunma)")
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

    # Tüm filtrelenmiş haberler (Tüm haberler bölümü için)
    tr_articles = [a for a in articles if is_turkey_relevant(a.get('title', ''), a.get('description', ''), a.get('source', ''))]
    if not tr_articles:
        maritime_keywords = ['liman', 'gemi', 'boğaz', 'bogaz', 'konteyner', 'kargo', 'nakliye', 'lojistik', 'tanker', 'ro-ro', 'bulk', 'mip', 'kumport', 'ambarlı', 'ambarli', 'dersince', 'dersince', 'alıağa', 'aliaga', 'iskenderun', 'kegm', 'mgm', 'grev', 'tır', 'tir', 'gümrük', 'gumruk', 'sınır', 'sinir']
        tr_articles = [a for a in articles if any(kw in f"{a.get('title', '')} {a.get('description', '')}".lower() for kw in maritime_keywords)]
    if not tr_articles:
        tr_articles = articles
    # Tümünü template formatına çevir
    tum_haberler = []
    for a in tr_articles:
        seviye, seviye_class = map_source_to_level(a.get('source', ''))
        etki_baslik, etki_yorum = generate_impact_commentary(
            a.get('title', ''),
            a.get('description', ''),
            a.get('source', '')
        )
        ai_ozet = generate_ai_summary(a.get('title', ''), a.get('description', ''))
        haber_saati = ""
        if a.get('published_at'):
            try:
                pub_dt = datetime.fromisoformat(a['published_at'].replace('Z', '+00:00'))
                haber_saati = pub_dt.astimezone().strftime("%H:%M")
            except:
                pass
        tum_haberler.append({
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

    # Tarih
    tarih_str, gun_str = get_turkish_date()
    now = datetime.now()
    saat_str = now.strftime("%H:%M")
    bulten_no = get_bulten_no()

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

    # Gemileri çek (AIS API -> sample_response.json -> hata mesajı)
    if args.skip_ais:
        print("  ⏭️  AIS toplama atlandı (--skip-ais)")
        gemi_listesi = []
        ais_error = None
        gemi_sayisi = "0"
        # Mevcut ships.json'dan gemi sayısını oku (varsa)
        ships_path = Path("data/ships.json")
        if ships_path.exists():
            try:
                with open(ships_path, 'r', encoding='utf-8') as f:
                    existing = json.load(f)
                    gemi_listesi = existing.get("ships", [])
                    gemi_sayisi = str(len(gemi_listesi))
                    if existing.get("last_error"):
                        ais_error = f"Son hata: {existing['last_error']}"
                    print(f"  📋 Mevcut ships.json kullanılıyor: {gemi_sayisi} gemi")
            except:
                pass
    else:
        print("  🚢 Gemiler çekiliyor...")
        gemi_listesi, ais_error = fetch_ais_ships(live=args.live)

        # Başarılıysa gemi sayısını kullan, hata varsa ships.json'dan korunan veriyi oku
        if ais_error:
            # Hata durumunda: ships.json'daki korunan gemileri kullan (varsa)
            ships_path = Path("data/ships.json")
            preserved_ships = []
            if ships_path.exists():
                try:
                    with open(ships_path, 'r', encoding='utf-8') as f:
                        existing = json.load(f)
                        preserved_ships = existing.get("ships", [])
                except:
                    pass
            if preserved_ships:
                gemi_listesi = preserved_ships
                gemi_sayisi = str(len(gemi_listesi))
                print(f"  📋 Hata oluştu, ships.json'dan {gemi_sayisi} gemi korunuyor")
            else:
                gemi_sayisi = "0"
        else:
            gemi_sayisi = str(len(gemi_listesi))

        # Gemileri JSON olarak kaydet (frontend için)
        save_ships_json(gemi_listesi, ais_error)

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
    dynamic_status = get_dynamic_status(articles, ships=gemi_listesi)
    if ais_error:
        dynamic_status["gemiler"]["ozet"] = f"Veri alınamadı"
        dynamic_status["gemiler"]["seviye"] = "Veri yok"
        dynamic_status["gemiler"]["seviye_class"] = "bad"
        dynamic_status["gemiler"]["detay"] = f"AIS hatası: {ais_error}"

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
        "tum_haberler": tum_haberler,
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