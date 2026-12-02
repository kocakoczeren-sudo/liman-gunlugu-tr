#!/usr/bin/env python3
"""
Haber toplayıcı: RSS kaynaklarından son 24 saatin haberlerini çeker,
anahtar kelime filtresi uygular ve data/news_raw.json dosyasına yazar.
"""

import json
import sys
import re
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional
import feedparser
import requests


def load_config(config_path: Path) -> dict:
    """Config dosyasını yükle."""
    with open(config_path, 'r', encoding='utf-8') as f:
        return json.load(f)


def parse_rss_date(entry) -> Optional[datetime]:
    """RSS entry'den tarih parse et."""
    # feedparser farklı tarih alanlarını dener
    for date_field in ['published_parsed', 'updated_parsed', 'created_parsed']:
        if hasattr(entry, date_field) and getattr(entry, date_field):
            try:
                return datetime(*getattr(entry, date_field)[:6], tzinfo=timezone.utc)
            except (TypeError, ValueError):
                continue

    # String tarih alanları
    for date_field in ['published', 'updated', 'created']:
        if hasattr(entry, date_field) and getattr(entry, date_field):
            try:
                # feedparser genelde parsed versiyonu oluşturur
                parsed = getattr(entry, f"{date_field}_parsed", None)
                if parsed:
                    return datetime(*parsed[:6], tzinfo=timezone.utc)
            except (TypeError, ValueError):
                continue

    return None


def is_within_hours(entry_date: datetime, hours: int, require_date: bool = True) -> bool:
    """Haber son N saat içinde mi?"""
    if entry_date is None:
        return not require_date  # require_date=True ise RED, False ise dahil et
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=hours)
    return entry_date >= cutoff


def matches_keywords(text: str, keywords: list) -> bool:
    """Metin anahtar kelimelerden birini içeriyor mu?"""
    if not text:
        return False
    text_lower = text.lower()
    for kw in keywords:
        if kw.lower() in text_lower:
            return True
    return False


def clean_text(text: str) -> str:
    """HTML etiketlerini ve fazla boşlukları temizle."""
    if not text:
        return ""
    # HTML etiketlerini kaldır
    text = re.sub(r'<[^>]+>', '', text)
    # HTML entity'leri decode et
    text = text.replace('&nbsp;', ' ').replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>')
    text = text.replace('&quot;', '"').replace('&#39;', "'")
    # Fazla boşlukları temizle
    text = re.sub(r'\s+', ' ', text).strip()
    return text


def fetch_source(source: dict, hours_back: int, timeout: int, keywords: list,
                  max_items: int = 10, require_date: bool = True, keyword_in_title_only: bool = False) -> tuple:
    """Tek bir kaynaktan haber çek."""
    name = source['name']
    url = source['url']

    # Gov siteleri için özel headers ve timeout
    gov_sites = ['mgm.gov.tr', 'kegm.gov.tr', 'tcdd.gov.tr', 'trade.gov.tr']
    is_gov = any(site in url for site in gov_sites)

    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Accept': 'application/rss+xml, application/xml, text/xml, */*',
        'Accept-Language': 'tr-TR,tr;q=0.9,en;q=0.8',
        'Connection': 'keep-alive',
    }
    # Gov siteleri için daha uzun timeout
    actual_timeout = timeout * 3 if is_gov else timeout

    max_retries = 2 if is_gov else 1

    for attempt in range(max_retries):
        try:
            # Feedparser ile RSS çek
            response = requests.get(url, headers=headers, timeout=actual_timeout)
            response.raise_for_status()

            feed = feedparser.parse(response.content)

            if feed.bozo and feed.bozo_exception:
                print(f"  ⚠️  {name}: Parse uyarısı - {feed.bozo_exception}")

            articles = []
            for entry in feed.entries[:max_items]:  # max items per source
                # Tarih kontrolü
                entry_date = parse_rss_date(entry)
                if not is_within_hours(entry_date, hours_back, require_date):
                    continue

                # Başlık ve açıklama
                title = clean_text(getattr(entry, 'title', ''))
                description = clean_text(getattr(entry, 'summary', '') or getattr(entry, 'description', ''))
                link = getattr(entry, 'link', '')

                if not title or not link:
                    continue

                # Anahtar kelime filtresi
                search_text = title if keyword_in_title_only else f"{title} {description}"
                if not matches_keywords(search_text, keywords):
                    continue

                articles.append({
                    "title": title,
                    "link": link,
                    "source": name,
                    "published_at": entry_date.isoformat() if entry_date else None,
                    "description": description[:500] if description else ""  # Max 500 char
                })

            return name, articles, None

        except requests.exceptions.Timeout:
            if attempt < max_retries - 1:
                continue
            return name, [], f"Timeout ({actual_timeout}s)"
        except requests.exceptions.RequestException as e:
            if attempt < max_retries - 1:
                continue
            return name, [], f"HTTP hatası: {e}"
        except Exception as e:
            return name, [], f"Genel hata: {e}"

    return name, [], "Max retries exceeded"


def main():
    config_path = Path("config/sources.json")
    output_path = Path("data/news_raw.json")

    if not config_path.exists():
        print(f"❌ Config dosyası bulunamadı: {config_path}")
        sys.exit(1)

    config = load_config(config_path)
    sources = config['sources']
    keywords = config['keywords']
    settings = config['settings']

    hours_back = settings.get('hours_back', 24)
    timeout = settings.get('timeout_seconds', 15)
    max_items = settings.get('max_items_per_source', 10)
    require_date = settings.get('require_date', True)
    keyword_in_title_only = settings.get('keyword_in_title_only', False)

    print(f"📡 {len(sources)} kaynak taranıyor (son {hours_back} saat, max {max_items}/kaynak, tarih zorunlu: {require_date})...\n")

    all_articles = []
    errors = []

    for source in sources:
        name = source['name']
        print(f"  🔄 {name}...", end=" ")

        source_name, articles, error = fetch_source(
            source, hours_back, timeout, keywords,
            max_items, require_date, keyword_in_title_only
        )

        if error:
            print(f"❌ {error}")
            errors.append({"source": source_name, "error": error})
        else:
            print(f"✅ {len(articles)} haber")
            all_articles.extend(articles)

    # Duplikatları temizle (link bazında)
    seen_links = set()
    unique_articles = []
    for article in all_articles:
        if article['link'] not in seen_links:
            seen_links.add(article['link'])
            unique_articles.append(article)

    # Tarihe göre sırala (en yeni üstte)
    unique_articles.sort(key=lambda x: x['published_at'] or '', reverse=True)

    # Sonucu yaz
    output_data = {
        "collected_at": datetime.now(timezone.utc).isoformat(),
        "total_articles": len(unique_articles),
        "sources_checked": len(sources),
        "sources_with_errors": len(errors),
        "articles": unique_articles
    }

    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(output_data, f, ensure_ascii=False, indent=2)

    print(f"\n📊 Özet:")
    print(f"   Toplam kaynak: {len(sources)}")
    print(f"   Hata veren: {len(errors)}")
    print(f"   Benzersiz haber: {len(unique_articles)}")
    print(f"   Çıktı: {output_path}")

    if errors:
        print(f"\n❌ Hatalı kaynaklar:")
        for err in errors:
            print(f"   - {err['source']}: {err['error']}")


if __name__ == "__main__":
    main()