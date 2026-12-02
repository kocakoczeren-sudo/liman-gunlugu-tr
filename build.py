#!/usr/bin/env python3
"""
Build script for Liman Günlüğü TR.
Reads data/today.json, renders templates/index.html, outputs to docs/index.html,
and copies static/style.css to docs/style.css.
"""
import json
import shutil
from pathlib import Path
from string import Template


def render_template(template_path: Path, data: dict) -> str:
    """Simple template renderer supporting {{key}}, {{obj.key}}, {{ list | tojson }} and {% for %} loops."""
    template = template_path.read_text(encoding="utf-8")

    import json
    import re

    # Handle {{ list | tojson }} - convert list to JSON
    def replace_tojson(match):
        key = match.group(1).strip()
        value = data.get(key)
        if isinstance(value, list):
            return json.dumps(value, ensure_ascii=False)
        elif isinstance(value, dict):
            return json.dumps(value, ensure_ascii=False)
        return str(value) if value is not None else ""

    template = re.sub(r"\{\{\s*(\w+)\s*\|\s*tojson\s*\}\}", replace_tojson, template)

    # Handle {% for haber in haberler %}...{% endfor %}
    def replace_for_loop(match):
        loop_content = match.group(1)
        items = data.get("haberler", [])
        result = []
        for item in items:
            item_html = loop_content
            # Replace {{ haber.key }} in loop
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

    # Flatten nested dicts for {{ obj.key }} replacement
    flat_data = {}
    for key, value in data.items():
        if isinstance(value, dict):
            for sub_key, sub_value in value.items():
                flat_data[f"{key}.{sub_key}"] = str(sub_value)
        elif not isinstance(value, list):  # lists handled by tojson above
            flat_data[key] = str(value)

    # Replace all {{ key }} placeholders
    for key, value in flat_data.items():
        template = template.replace(f"{{{{ {key} }}}}", value)

    return template


def main():
    base_dir = Path(__file__).parent
    data_path = base_dir / "data" / "today.json"
    template_path = base_dir / "templates" / "index.html"
    css_source = base_dir / "static" / "style.css"
    docs_dir = base_dir / "docs"
    output_path = docs_dir / "index.html"
    css_dest = docs_dir / "style.css"

    # Load data
    with open(data_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    # Render template
    html = render_template(template_path, data)

    # Ensure docs directory exists
    docs_dir.mkdir(parents=True, exist_ok=True)

    # Write output HTML
    output_path.write_text(html, encoding="utf-8")
    print(f"✓ Generated {output_path}")

    # Copy CSS
    shutil.copy2(css_source, css_dest)
    print(f"✓ Copied {css_source} → {css_dest}")

    print("\nBuild complete. Open docs/index.html in a browser to view.")


if __name__ == "__main__":
    main()