#!/usr/bin/env python3
"""
Build script for Liman Günlüğü TR.
Reads data/today.json, renders templates/index.html using Jinja2,
outputs to docs/index.html, and copies static/style.css to docs/style.css.
Also renders day pages from days/ folder using templates/day.html.
"""
import json
import shutil
import sys
import traceback
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape


def render_template(template_path: Path, data: dict) -> str:
    """Render template using Jinja2."""
    env = Environment(
        loader=FileSystemLoader(template_path.parent),
        autoescape=select_autoescape(['html', 'xml']),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    # Add custom filters if needed
    env.filters['tojson'] = json.dumps

    template = env.get_template(template_path.name)
    return template.render(**data)


def safe_copy(src: Path, dst: Path, label: str = "") -> bool:
    """Copy file only if source and destination are different files.
    Returns True if copied, False if skipped (same file or missing)."""
    if not src.exists():
        return False
    try:
        if src.resolve() == dst.resolve():
            print(f"⏭️  Skipped {label or src.name}: source and destination are the same file")
            return False
    except Exception:
        # If resolve() fails (e.g., broken symlink), proceed with copy
        pass
    try:
        shutil.copy2(src, dst)
        print(f"✓ Copied {label or src} → {dst}")
        return True
    except PermissionError:
        print(f"⚠️  Could not copy {label or src} (permission error), using existing")
        return False
    except shutil.SameFileError:
        print(f"⏭️  Skipped {label or src.name}: SameFileError")
        return False


def safe_copytree(src: Path, dst: Path, label: str = "") -> bool:
    """Copy directory tree, skipping if source doesn't exist."""
    if not src.exists():
        return False
    try:
        shutil.copytree(src, dst, dirs_exist_ok=True)
        print(f"✓ Copied {label or src} → {dst}")
        return True
    except Exception as e:
        print(f"⚠️  Could not copy {label or src}: {e}")
        return False


def main():
    base_dir = Path(__file__).parent
    print(f"📁 Base dir: {base_dir}")
    data_path = base_dir / "data" / "today.json"
    index_template_path = base_dir / "templates" / "index.html"
    day_template_path = base_dir / "templates" / "day.html"
    css_source = base_dir / "static" / "style.css"
    docs_dir = base_dir / "docs"
    days_source_dir = base_dir / "days"
    days_output_dir = docs_dir / "days"

    print(f"📄 Data: {data_path} (exists: {data_path.exists()})")
    print(f"📄 Index template: {index_template_path} (exists: {index_template_path.exists()})")
    print(f"📄 Day template: {day_template_path} (exists: {day_template_path.exists()})")
    print(f"📄 CSS: {css_source} (exists: {css_source.exists()})")
    print(f"📄 Days source: {days_source_dir} (exists: {days_source_dir.exists()})")

    # Load data (use today.json for all pages for demo)
    with open(data_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    print(f"📰 Loaded today.json: {data.get('tarih', 'unknown')}, bulten: {data.get('bulten_no', 'unknown')}, haberler: {len(data.get('haberler', []))}")

    # Ensure docs directories exist
    docs_dir.mkdir(parents=True, exist_ok=True)
    days_output_dir.mkdir(parents=True, exist_ok=True)

    # Render index.html
    html = render_template(index_template_path, data)
    output_path = docs_dir / "index.html"
    output_path.write_text(html, encoding="utf-8")
    print(f"✓ Generated {output_path}")

    # Render day pages from days/ folder using day template
    if days_source_dir.exists():
        for day_file in days_source_dir.glob("*.html"):
            # Use day template with today's data for demo
            html = render_template(day_template_path, data)
            output_path = days_output_dir / day_file.name
            output_path.write_text(html, encoding="utf-8")
            print(f"✓ Generated {output_path}")

    # Copy CSS
    safe_copy(css_source, docs_dir / "style.css", "style.css")

    # Copy vendor assets
    vendor_source = base_dir / "static" / "vendor"
    vendor_dest = docs_dir / "vendor"
    safe_copytree(vendor_source, vendor_dest, "vendor assets")

    # Copy data files (ships.json for map)
    data_source = base_dir / "data" / "ships.json"
    data_dest_dir = docs_dir / "data"
    data_dest_dir.mkdir(parents=True, exist_ok=True)
    safe_copy(data_source, data_dest_dir / "ships.json", "ships.json")

    # Copy app.js from static if exists (don't fall back to docs/app.js - that's the destination)
    app_js_source = base_dir / "static" / "app.js"
    app_js_dest = docs_dir / "app.js"
    if app_js_source.exists():
        safe_copy(app_js_source, app_js_dest, "app.js")
    else:
        print(f"ℹ️  static/app.js not found, skipping copy (docs/app.js will be served as-is or generated separately)")

    print("\nBuild complete. Open docs/index.html in a browser to view.")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"\n❌ Build failed: {e}", file=sys.stderr)
        traceback.print_exc()
        sys.exit(1)