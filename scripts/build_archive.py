#!/usr/bin/env python3
"""
Arşiv ve about sayfalarını oluşturur.
"""
import json
import shutil
from pathlib import Path
from datetime import datetime
import re


def render_template(template_path: Path, data: dict) -> str:
    """Simple template renderer."""
    template = template_path.read_text(encoding="utf-8")

    import json as json_module
    import re

    # Handle {{ list | tojson }}
    def replace_tojson(match):
        key = match.group(1).strip()
        value = data.get(key)
        if isinstance(value, list):
            json_str = json_module.dumps(value, ensure_ascii=False)
        elif isinstance(value, dict):
            json_str = json_module.dumps(value, ensure_ascii=False)
        else:
            return str(value) if value is not None else ""
        return json_str.replace("</", "<\\/")

    template = re.sub(r"\{\{\s*(\w+)\s*\|\s*tojson\s*\}\}", replace_tojson, template)

    # Generate aylar_html from data
    if "aylar" in data:
        aylar_html = ""
        for ay in data["aylar"]:
            ay_html = f'<section class="archive-month">\n    <h2>{ay["ad"]}</h2>\n    <ol class="archive-list">\n'
            for gun in ay["gunler"]:
                gemi_chip = f'<span class="status-chip info">{gun["gemi_sayisi"]} gemi</span>' if gun.get("gemi_sayisi") else ""
                ay_html += f'''      <li>
        <a href="days/{gun["tarih"]}.html" class="archive-item">
          <div class="archive-item-main">
            <span class="archive-weekday">{gun["gun"]}</span>
            <span class="archive-date">{gun["tarih"]}</span>
            <span class="archive-issue">No. {gun["bulten_no"]}</span>
          </div>
          <div class="archive-summary">{gun["ozet"]}</div>
          <div class="archive-status">
            <span class="status-chip {gun["hava_class"]}">{gun["hava"]}</span>
            <span class="status-chip {gun["bogaz_class"]}">{gun["bogaz"]}</span>
            <span class="status-chip {gun["grev_class"]}">{gun["grev"]}</span>
            {gemi_chip}
          </div>
        </a>
      </li>
'''
            ay_html += '    </ol>\n  </section>\n'
            aylar_html += ay_html

        # Replace {{ aylar_html }} placeholder
        template = template.replace("{{ aylar_html }}", aylar_html)

    # Flatten nested dicts for {{ obj.key }} replacement
    flat_data = {}
    for key, value in data.items():
        if isinstance(value, dict):
            for sub_key, sub_value in value.items():
                flat_data[f"{key}.{sub_key}"] = str(sub_value)
        elif not isinstance(value, list):
            flat_data[key] = str(value)

    # Replace all {{ key }} placeholders
    for key, value in flat_data.items():
        template = template.replace(f"{{{{ {key} }}}}", value)

    return template


def load_all_days(days_dir: Path):
    """days/ klasöründeki tüm HTML dosyalarından veri topla."""
    aylar = {}
    ay_sirasi = [
        "Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran",
        "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"
    ]

    for html_file in sorted(days_dir.glob("*.html"), reverse=True):
        # Dosya adından tarih çıkar: 2026-12-03.html
        match = re.match(r"(\d{4})-(\d{2})-(\d{2})\.html", html_file.name)
        if not match:
            continue

        yil, ay, gun = match.groups()
        ay_adi = ay_sirasi[int(ay) - 1]
        ay_key = f"{yil}-{ay}"

        # HTML'den veri çıkar (basit parse)
        content = html_file.read_text(encoding="utf-8")

        # Bülten no
        bulten_match = re.search(r'Sabah özeti · No\. (\d+)', content)
        bulten_no = bulten_match.group(1) if bulten_match else "?"

        # Hava durumu
        hava_match = re.search(r'<span class="lbl">Hava Uyarıları</span>.*?<span class="val">(.*?)</span>.*?<span class="pill (\w+)">(.*?)</span>', content, re.DOTALL)
        if hava_match:
            hava_ozet = hava_match.group(1)
            hava_class = hava_match.group(2)
            hava_seviye = hava_match.group(3)
        else:
            hava_ozet = "—"
            hava_class = "ok"
            hava_seviye = "Normal"

        # Boğaz
        bogaz_match = re.search(r'<span class="lbl">Boğaz Geçişleri</span>.*?<span class="val">(.*?)</span>.*?<span class="pill (\w+)">(.*?)</span>', content, re.DOTALL)
        if bogaz_match:
            bogaz_ozet = bogaz_match.group(1)
            bogaz_class = bogaz_match.group(2)
            bogaz_seviye = bogaz_match.group(3)
        else:
            bogaz_ozet = "—"
            bogaz_class = "ok"
            bogaz_seviye = "Normal"

        # Grev
        grev_match = re.search(r'<span class="lbl">Grev Bayrağı</span>.*?<span class="val">(.*?)</span>.*?<span class="pill (\w+)">(.*?)</span>', content, re.DOTALL)
        if grev_match:
            grev_ozet = grev_match.group(1)
            grev_class = grev_match.group(2)
            grev_seviye = grev_match.group(3)
        else:
            grev_ozet = "—"
            grev_class = "ok"
            grev_seviye = "Normal"

        # Gemi sayısı
        gemi_match = re.search(r'Harita · (\d+) gemi', content)
        gemi_sayisi = gemi_match.group(1) if gemi_match else ""

        # Özet (ilk haber başlığı)
        ozet_match = re.search(r'<h3><a href="[^"]+" target="_blank" rel="noopener">([^<]+)</a></h3>', content)
        ozet = ozet_match.group(1)[:80] if ozet_match else "Yayın hazırlandı"

        # Haftanın günü
        try:
            dt = datetime(int(yil), int(ay), int(gun))
            gunler_tr = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
            gun_adi = gunler_tr[dt.weekday()]
        except:
            gun_adi = ""

        if ay_key not in aylar:
            aylar[ay_key] = {"ad": f"{ay_adi} {yil}", "gunler": []}

        aylar[ay_key]["gunler"].append({
            "tarih": f"{yil}-{ay}-{gun}",
            "gun": gun_adi,
            "bulten_no": bulten_no,
            "ozet": ozet,
            "hava": hava_seviye,
            "hava_class": hava_class,
            "bogaz": bogaz_seviye,
            "bogaz_class": bogaz_class,
            "grev": grev_seviye,
            "grev_class": grev_class,
            "gemi_sayisi": gemi_sayisi
        })

    # Ayları sırala (en yeni üstte)
    sirali_aylar = []
    for ay_key in sorted(aylar.keys(), reverse=True):
        sirali_aylar.append(aylar[ay_key])

    return {"aylar": sirali_aylar}


def main():
    base_dir = Path(__file__).parent.parent
    templates_dir = base_dir / "templates"
    docs_dir = base_dir / "docs"
    days_dir = base_dir / "days"

    # days klasörünü oluştur
    days_dir.mkdir(parents=True, exist_ok=True)

    # Arşiv verilerini topla
    archive_data = load_all_days(days_dir)

    # archive.html oluştur
    archive_template = templates_dir / "archive.html"
    if archive_template.exists():
        archive_html = render_template(archive_template, archive_data)
        (docs_dir / "archive.html").write_text(archive_html, encoding="utf-8")
        print(f"✓ Generated docs/archive.html")

    # about.html oluştur (statik template)
    about_template = templates_dir / "about.html"
    if about_template.exists():
        about_html = render_template(about_template, {})
        (docs_dir / "about.html").write_text(about_html, encoding="utf-8")
        print(f"✓ Generated docs/about.html")

    print("\nArşiv sayfaları oluşturuldu.")


if __name__ == "__main__":
    main()