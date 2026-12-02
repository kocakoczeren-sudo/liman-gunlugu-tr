#!/usr/bin/env python3
"""
news_raw.json -> today.json dönüştürücü
build.py için uygun formata getirir.
"""

import json
from datetime import datetime
from pathlib import Path


def map_source_to_level(source: str) -> tuple:
    """Kaynak adına göre seviye ve CSS class belirle."""
    source_lower = source.lower()

    if any(k in source_lower for k in ['denizhaber', 'dosya haber', 'virahaber']):
        return "Yüksek", "warn"  # Turuncu - denizcilik odaklı
    elif any(k in source_lower for k in ['lojistik', 'lojiport']):
        return "Orta", "ok"  # Yeşil - lojistik odaklı
    elif any(k in source_lower for k in ['aa', 'anadolu']):
        return "Yüksek", "warn"
    else:
        return "Düşük", "ok"  # Genel ekonomi kaynakları


def map_source_to_display(source: str) -> str:
    """Kaynak adını kısa gösterim için map et."""
    mapping = {
        "Dosya Haber - Denizcilik ve Liman": "Dosya Haber",
        "Sözcü - Ekonomi": "Sözcü",
        "Gazete Duvar - Ekonomi": "Gazete Duvar",
    }
    return mapping.get(source, source)


def get_dummy_status():
    """Demo için statik liman durumu verisi (gerçek API entegrasyonu için placeholder)."""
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

    # Bugünün tarihi
    now = datetime.now()
    tarih_str = now.strftime("%d %B %Y").lstrip("0")  # 2 Aralık 2026 (Windows uyumlu)
    gun_str = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"][now.weekday()]

    # Bülten numarası (basit: yılın günü)
    bulten_no = now.strftime("%j")  # 001-366

    # Haberleri template formatına çevir
    haberler = []
    for a in articles[:8]:  # Max 8 haber göster
        seviye, seviye_class = map_source_to_level(a.get('source', ''))

        haberler.append({
            "baslik": a.get('title', ''),
            "ozet": a.get('description', '')[:200] + ("..." if len(a.get('description', '')) > 200 else ""),
            "link": a.get('link', '#'),
            "kaynak": map_source_to_display(a.get('source', '')),
            "seviye": seviye,
            "seviye_class": seviye_class,
            "etki": "Planlamacılar için etkisi · yorum",
            "yorum": f"{a.get('source', '')} kaynağından, {a.get('published_at', '')[:10] if a.get('published_at') else ''} tarihinde yayımlandı."
        })

    # today.json oluştur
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


if __name__ == "__main__":
    main()