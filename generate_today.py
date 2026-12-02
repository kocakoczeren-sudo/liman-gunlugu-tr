#!/usr/bin/env python3
"""
news_raw.json -> today.json dönüştürücü
Haven Daily tarzı AI etki analizi ile zenginleştirir.
"""

import json
import re
from datetime import datetime
from pathlib import Path


def map_source_to_level(source: str) -> tuple:
    """Kaynak adına göre seviye ve CSS class belirle."""
    source_lower = source.lower()
    if any(k in source_lower for k in ['denizhaber', 'dosya haber', 'virahaber']):
        return "Yüksek", "warn"
    elif any(k in source_lower for k in ['lojistik', 'lojiport']):
        return "Orta", "ok"
    elif any(k in source_lower for k in ['aa', 'anadolu']):
        return "Yüksek", "warn"
    else:
        return "Düşük", "ok"


def map_source_to_display(source: str) -> str:
    mapping = {
        "Dosya Haber - Denizcilik ve Liman": "Dosya Haber",
        "Sözcü - Ekonomi": "Sözcü",
        "Gazete Duvar - Ekonomi": "Gazete Duvar",
    }
    return mapping.get(source, source)


def generate_impact_commentary(title: str, description: str, source: str) -> tuple:
    """
    Haven Daily tarzı: Planlamacılar için somut, eyleme geçirilebilir etki analizi.
    Returns: (etki_baslik, etki_yorum)
    """
    text = f"{title} {description}".lower()

    # Kelime sınırlarıyla eşleşme (word boundary)
    import re
    def has_word(text, word):
        return bool(re.search(rf'\b{re.escape(word)}\b', text))

    def has_any_word(text, words):
        return any(has_word(text, w) for w in words)

    # Kural tabanlı etki analizi (Haven Daily tarzı)
    rules = [
        # Boğaz / Geçiş
        (['boğaz', 'geçiş', 'bekliyor', 'durduruldu', 'kapalı', 'fırtına'],
         "Boğaz geçişi etkilenebilir",
         "Gemiler boğazda bekliyorsa teslimat planlarınızı 12-24 saat ileri alın; alternatif liman (İzmir/Mersin) rotasını değerlendirin."),

        # Liman / Rıhtım / Kapasite
        (['liman', 'rıhtım', 'kapasite', 'doluluk', 'bekleme', 'kuyruk'],
         "Liman bekleme süresi artabilir",
         "Rıhtım beklemesi varsa demuraj maliyetini hesaplayın; gemiyi erken/geç çekme penceresi için liman operatörüyle iletişime geçin."),

        # Konteyner / TEU / Yük
        (['konteyner', 'teu', 'boşaltma', 'yükleme', 'tonaj'],
         "Konteyner işlem hacmi değişebilir",
         "Hacim artışı/azalması depolama alanını etkiler; boş konteyner iade/çıkış planınızı gözden geçirin."),

        # Gemi / Tanker / Ro-Ro / Kaza
        (['tanker', 'ro-ro', 'karaya oturdu', 'alabora', 'kazası', 'batma', 'sürüklendi'],
         "Gemi seferleri kesintiye uğrayabilir",
         "Etkilenen geminin seferini takip edin; yükünüz o gemideyse alternatif sefer/liman rezervasyonu yapın."),

        # Gümrük / Sınır / Tır
        (['gümrük', 'sınır', 'kapıkule', 'habur', 'gürbulak', 'tır', 'kamyon'],
         "Sınır geçiş gecikmesi riski",
         "Tır kuyruğu varsa teslimat tarihini 1-2 gün öteleyin; öncelikli geçiş (TIR carnet, AEO) seçeneklerini kontrol edin."),

        # Grev / İş durması
        (['grev', 'iş durması', 'çalışma durması', 'sendika', 'mücadele'],
         "Operasyonel kesinti riski",
         "Grev başlarsa liman/terminal operasyonları durur; acil yükler için önceden çıkış yapın veya alternatif liman kullanın."),

        # İhracat / İthalat / Rejim / Tebliğ
        (['ihracat', 'ithalat', 'rejim', 'gümrük vergisi', 'tebliğ', 'yönetmelik', 'resmi gazete'],
         "Gümrük/rejim değişikliği olabilir",
         "Yeni tebliğ/resmi gazete tarihi kontrol edin; beyan usulü/HS kodu değişimi varsa yazılım/ekip güncellemesi planlayın."),

        # Lojistik / Depo / Tedarik zinciri
        (['lojistik', 'depo', 'depolama', 'tedarik zinciri', 'multimodal', 'demiryolu', 'raylı'],
         "Tedarik zinciri alternatifi değerlendirin",
         "Yeni lojistik tesis/hat açılıyorsa maliyet/teslimat süresi avantajı hesaplayın; mevcut rotanızla karşılaştırın."),

        # Yatırım / Proje / İhale
        (['ihale', 'proje', 'yatırım', 'inşa', 'yeni liman', 'genişleme', 'açılış'],
         "Orta vadeli kapasite artışı beklentisi",
         "Proje tamamlandığında (genelde 2-4 yıl) yeni kapasite gelir; uzun vadeli sözleşme/rota planlamanızda not edin."),

        # Petrol / LNG / Enerji / Brent
        (['petrol', 'lng', 'brent', 'ham petrol', 'bunker', 'yakıt fiyat'],
         "Yakıt maliyeti volatilitesi",
         "Brent/LNG fiyatı hareketi bunker ücretini etkiler; fiyat kilitleme (hedge) veya yakıt katma payı (BAF) güncellemesini takip edin."),

        # Kur / Döviz (kelime sınırlarıyla)
        (['dolar', 'euro', 'faiz', 'enflasyon'],
         "Kur riski maliyete yansır",
         "Döviz kuru dalgalanması flete/gümrük/yerel maliyetleri etkiler; faturalama kuru ve ödeme vadesini netleştirin."),
    ]

    for keywords, etki_baslik, etki_yorum in rules:
        if has_any_word(text, keywords):
            return etki_baslik, etki_yorum

    # Varsayılan (genel)
    return "Planlamacılar için etkisi", "Haber içeriği operasyonel planlamayı etkileyebilir; detayları kaynaktan doğrulayın ve risk değerlendirmesi yapın."


def get_dummy_status():
    return {
        "hava": {"ozet": "Sarı kod · Rüzgâr", "seviye": "İzle", "seviye_class": "warn", "kaynak": "MGM · sabah anlık görüntüsü"},
        "bogaz": {"ozet": "Normal", "seviye": "Normal", "seviye_class": "ok", "detay": "İstanbul ve Çanakkale · bekleyen gemi sayısı"},
        "sinir_kapilari": {"ozet": "Tır kuyruğu", "seviye": "Kritik", "seviye_class": "bad", "detay": "Kapıkule · Habur · Gürbulak"},
        "gemi_sayisi": "127"
    }


def main():
    news_raw_path = Path("data/news_raw.json")
    today_path = Path("data/today.json")

    if not news_raw_path.exists():
        print(f"❌ {news_raw_path} bulunamadı. Önce collect_news.py çalıştırın.")
        return

    with open(news_raw_path, 'r', encoding='utf-8') as f:
        raw = json.load(f)

    articles = raw.get('articles', [])

    now = datetime.now()
    tarih_str = now.strftime("%d %B %Y").lstrip("0")
    gun_str = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"][now.weekday()]
    bulten_no = now.strftime("%j")

    haberler = []
    for a in articles[:10]:  # Max 10 haber
        seviye, seviye_class = map_source_to_level(a.get('source', ''))

        # Haven Daily tarzı etki analizi
        etki_baslik, etki_yorum = generate_impact_commentary(
            a.get('title', ''),
            a.get('description', ''),
            a.get('source', '')
        )

        # Saat formatı (HH:MM)
        published_at = a.get('published_at', '')
        saat_str = ""
        if published_at:
            try:
                dt = datetime.fromisoformat(published_at.replace('Z', '+00:00'))
                saat_str = dt.strftime("%H:%M")
            except:
                saat_str = ""

        haberler.append({
            "baslik": a.get('title', ''),
            "ozet": a.get('description', '')[:250] + ("..." if len(a.get('description', '')) > 250 else ""),
            "link": a.get('link', '#'),
            "kaynak": map_source_to_display(a.get('source', '')),
            "saat": saat_str,
            "seviye": seviye,
            "seviye_class": seviye_class,
            "etki_baslik": etki_baslik,
            "etki_yorum": etki_yorum
        })

    today_data = {
        "tarih": tarih_str,
        "gun": gun_str,
        "bulten_no": bulten_no,
        **get_dummy_status(),
        "haberler": haberler
    }

    with open(today_path, 'w', encoding='utf-8') as f:
        json.dump(today_data, f, ensure_ascii=False, indent=2)

    print(f"✅ {today_path} oluşturuldu")
    print(f"   Tarih: {tarih_str} {gun_str}")
    print(f"   Bülten: #{bulten_no}")
    print(f"   Haber sayısı: {len(haberler)}")
    for h in haberler:
        print(f"   - [{h['saat']}] {h['baslik'][:50]}... → {h['etki_baslik']}")


if __name__ == "__main__":
    main()