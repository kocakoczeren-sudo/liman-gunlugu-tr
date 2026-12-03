#!/usr/bin/env python3
"""
Günlük arşiv sayfasını (days/YYYY-MM-DD.html) oluşturur.
today.json verisini kullanarak day.html template'ini render eder.
"""
import json
import shutil
from pathlib import Path
import re
from datetime import datetime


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

    # Handle {% for haber in haberler %}...{% endfor %}
    def replace_for_loop(match):
        loop_content = match.group(1)
        items = data.get("haberler", [])
        result = []
        for item in items:
            item_html = loop_content
            for key, value in item.items():
                item_html = item_html.replace(f"{{{{ haber.{key} }}}}", str(value))
            result.append(item_html)
        return "".join(result)

    template = re.sub(
        r"{% for haber in haberler %}(.*?){% endfor %}",
        replace_for_loop,
        template,
        flags=re.DOTALL
    )

    # Handle {% for ship in gemi_listesi %}...{% endfor %}
    def replace_ship_loop(match):
        loop_content = match.group(1)
        items = data.get("gemi_listesi", [])
        result = []
        for item in items:
            item_html = loop_content
            for key, value in item.items():
                item_html = item_html.replace(f"{{{{ ship.{key} }}}}", str(value))
            result.append(item_html)
        return "".join(result)

    template = re.sub(
        r"{% for ship in gemi_listesi %}(.*?){% endfor %}",
        replace_ship_loop,
        template,
        flags=re.DOTALL
    )

    # Handle {% if duzeltildi %}...{% endif %}
    def replace_if(match):
        condition = match.group(1).strip()
        content = match.group(2)
        if condition == "duzeltildi":
            return content if data.get("duzeltildi") else ""
        return ""

    template = re.sub(
        r"{% if (\w+) %}(.*?){% endif %}",
        replace_if,
        template,
        flags=re.DOTALL
    )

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


def main():
    base_dir = Path(__file__).parent.parent
    data_path = base_dir / "data" / "today.json"
    template_path = base_dir / "templates" / "day.html"
    days_dir = base_dir / "days"
    docs_days_dir = base_dir / "docs" / "days"

    if not data_path.exists():
        print(f"❌ {data_path} bulunamadı.")
        return

    if not template_path.exists():
        print(f"❌ {template_path} bulunamadı.")
        return

    # Veriyi yükle
    with open(data_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    # Template render et
    html = render_template(template_path, data)

    # Tarih dosya adı
    # today.json'dan tarih çıkar
    tarih = data.get("tarih", "")
    # "3 Aralık 2026" -> "2026-12-03"
    ay_map = {
        "Ocak": "01", "Şubat": "02", "Mart": "03", "Nisan": "04",
        "Mayıs": "05", "Haziran": "06", "Temmuz": "07", "Ağustos": "08",
        "Eylül": "09", "Ekim": "10", "Kasım": "11", "Aralık": "12"
    }
    parts = tarih.split()
    if len(parts) == 3:
        gun = parts[0].zfill(2)
        ay = ay_map.get(parts[1], "01")
        yil = parts[2]
        dosya_adi = f"{yil}-{ay}-{gun}.html"
    else:
        # Fallback: bugünün tarihi
        dosya_adi = datetime.now().strftime("%Y-%m-%d") + ".html"

    # docs/days klasörünü oluştur
    docs_days_dir.mkdir(parents=True, exist_ok=True)

    # Günlük arşiv sayfasını yaz
    output_path = docs_days_dir / dosya_adi
    output_path.write_text(html, encoding="utf-8")
    print(f"✓ Generated {output_path}")

    # Aynı zamanda days/ klasörüne de kopyala (arsiv generator için)
    days_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(output_path, days_dir / dosya_adi)
    print(f"✓ Copied to {days_dir / dosya_adi}")


if __name__ == "__main__":
    main()