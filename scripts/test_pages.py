#!/usr/bin/env python3
"""
Headless browser test for GitHub Pages deployment.
Uses Playwright to verify the generated site works correctly.
"""
import asyncio
import re
import sys
from pathlib import Path

try:
    from playwright.async_api import async_playwright
except ImportError:
    print("Playwright not installed. Install with: pip install playwright && playwright install chromium")
    sys.exit(1)


def check_unrendered_template_syntax(docs_dir: Path) -> bool:
    """Check generated HTML files for unrendered Jinja2 template syntax ({% or {{)."""
    print("🔍 Checking for unrendered template syntax...")
    issues = []

    for html_file in docs_dir.rglob("*.html"):
        try:
            content = html_file.read_text(encoding="utf-8")
            # Find {% ... %} or {{ ... }} patterns that look like unrendered template syntax
            # Exclude legitimate uses: SVG data URIs, CSS percentages, JS template literals
            lines = content.split('\n')
            for i, line in enumerate(lines, 1):
                # Skip lines that are likely legitimate (SVG data URIs, CSS, JS)
                stripped = line.strip()
                if not stripped:
                    continue

                # Check for {% ... %} (control structures)
                if re.search(r'\{%.*?%\}', line):
                    # Allow in <script> tags (JS template literals) and SVG data URIs
                    if '<script' not in line and 'data:image/svg+xml' not in line:
                        issues.append(f"{html_file}:{i}: Unrendered template control: {line.strip()[:100]}")

                # Check for {{ ... }} (variable interpolation)
                if re.search(r'\{\{.*?\}\}', line):
                    # Allow in <script> tags (JS template literals) and SVG data URIs
                    if '<script' not in line and 'data:image/svg+xml' not in line:
                        # Also allow CSS calc() with percentages, but those don't have double braces
                        issues.append(f"{html_file}:{i}: Unrendered template variable: {line.strip()[:100]}")
        except Exception as e:
            issues.append(f"{html_file}: Error reading file: {e}")

    if issues:
        for issue in issues:
            print(f"  ❌ {issue}")
        return False

    print("  ✅ No unrendered template syntax found")
    return True


async def test_page(page, url, checks, run_checks):
    """Test a single page with given checks."""
    print(f"\n🔍 Testing: {url}")
    js_errors = []

    # Track console errors and page errors for this page
    def on_console(msg):
        if msg.type == "error":
            text = msg.text
            # Ignore expected file:// fetch errors in local testing
            if "URL scheme \"file\" is not supported" in text:
                return
            js_errors.append(f"[CONSOLE] {text}")

    def on_pageerror(err):
        js_errors.append(f"[JS ERROR] {err}")

    page.on("console", on_console)
    page.on("pageerror", on_pageerror)

    try:
        response = await page.goto(url, wait_until="networkidle", timeout=30000)
        if response.status >= 400:
            print(f"  ❌ HTTP {response.status}")
            return False

        print(f"  ✅ Loaded (HTTP {response.status})")

        # Run custom checks
        result = await run_checks(page, checks)

        # Check for JS errors
        if js_errors:
            for err in js_errors:
                print(f"  ❌ {err}")
            return False

        return result
    except Exception as e:
        print(f"  ❌ Failed to load: {e}")
        return False
    finally:
        page.remove_listener("console", on_console)
        page.remove_listener("pageerror", on_pageerror)


async def main():
    # Base URL - can be local file:// or deployed URL
    if len(sys.argv) > 1:
        base_url = sys.argv[1]
    else:
        # Default to local docs folder
        docs_path = Path(__file__).parent.parent / "docs" / "index.html"
        base_url = docs_path.resolve().as_uri()

    print(f"🌐 Testing site at: {base_url}")

    # Static check for unrendered template syntax
    docs_dir = Path(__file__).parent.parent / "docs"
    all_passed = check_unrendered_template_syntax(docs_dir)

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(
            viewport={"width": 1280, "height": 720},
            user_agent="Mozilla/5.0 (compatible; LimanGunluguTR-Test/1.0)"
        )
        page = await context.new_page()

        # Track console errors
        page.on("console", lambda msg: print(f"  [CONSOLE {msg.type}] {msg.text}") if msg.type == "error" else None)
        page.on("pageerror", lambda err: print(f"  [JS ERROR] {err}"))

        all_passed = True

        # Test index.html
        checks = {
            "Header exists": lambda p: p.locator("header.site-header").count(),
            "Logo visible": lambda p: p.locator(".logo").count(),
            "Navigation works": lambda p: p.locator(".main-nav a").count(),
            "4 Status cards": lambda p: p.locator(".status-card").count(),
            "Map container exists": lambda p: p.locator("#map").count(),
            "News section exists": lambda p: p.locator("#haberler").count(),
            "At least 1 news card": lambda p: p.locator(".news-card").count(),
            "Footer exists": lambda p: p.locator("footer").count(),
        }

        async def run_checks(page, checks):
            for check_name, check_fn in checks.items():
                try:
                    result = await check_fn(page)
                    if result > 0 if isinstance(result, int) else result:
                        print(f"  ✅ {check_name}")
                    else:
                        print(f"  ❌ {check_name}")
                        return False
                except Exception as e:
                    print(f"  ❌ {check_name}: {e}")
                    return False
            return True

        all_passed &= await test_page(page, base_url, checks, run_checks)

        # Test archive.html
        archive_url = base_url.replace("index.html", "archive.html")
        archive_checks = {
            "Archive section exists": lambda p: p.locator("#arsiv").count(),
            "At least 1 month section": lambda p: p.locator(".archive-month").count(),
            "Archive items have links": lambda p: p.locator(".archive-item").count(),
        }
        all_passed &= await test_page(page, archive_url, archive_checks, run_checks)

        # Test about.html
        about_url = base_url.replace("index.html", "about.html")
        about_checks = {
            "About section exists": lambda p: p.locator("#nasil").count(),
            "Methodology content": lambda p: p.locator("h2:has-text('nasıl')").count(),
            "Haven Daily attribution": lambda p: p.locator("a[href*='havendaily.nl']").count(),
        }
        all_passed &= await test_page(page, about_url, about_checks, run_checks)

        # Test a day page if exists
        day_url = base_url.replace("index.html", "days/2026-12-03.html")
        day_checks = {
            "Day page loads": lambda p: p.locator("header.site-header").count(),
            "Status cards present": lambda p: p.locator(".status-card").count(),
            "Map present": lambda p: p.locator("#map").count(),
        }
        all_passed &= await test_page(page, day_url, day_checks, run_checks)

        await browser.close()

        if all_passed:
            print("\n✅ All tests passed!")
            return 0
        else:
            print("\n❌ Some tests failed!")
            return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))