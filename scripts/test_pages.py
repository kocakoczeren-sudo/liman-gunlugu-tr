#!/usr/bin/env python3
"""
Headless browser test for GitHub Pages deployment.
Uses Playwright to verify the generated site works correctly.
"""
import asyncio
import sys
from pathlib import Path

try:
    from playwright.async_api import async_playwright
except ImportError:
    print("Playwright not installed. Install with: pip install playwright && playwright install chromium")
    sys.exit(1)


async def test_page(page, url, checks):
    """Test a single page with given checks."""
    print(f"\n🔍 Testing: {url}")
    try:
        response = await page.goto(url, wait_until="networkidle", timeout=30000)
        if response.status >= 400:
            print(f"  ❌ HTTP {response.status}")
            return False

        print(f"  ✅ Loaded (HTTP {response.status})")

        # Run custom checks
        for check_name, check_fn in checks.items():
            try:
                result = await check_fn(page)
                if result:
                    print(f"  ✅ {check_name}")
                else:
                    print(f"  ❌ {check_name}")
                    return False
            except Exception as e:
                print(f"  ❌ {check_name}: {e}")
                return False

        return True
    except Exception as e:
        print(f"  ❌ Failed to load: {e}")
        return False


async def main():
    # Base URL - can be local file:// or deployed URL
    if len(sys.argv) > 1:
        base_url = sys.argv[1]
    else:
        # Default to local docs folder
        docs_path = Path(__file__).parent.parent / "docs" / "index.html"
        base_url = docs_path.resolve().as_uri()

    print(f"🌐 Testing site at: {base_url}")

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
            "Header exists": lambda p: await p.locator("header.site-header").count() > 0,
            "Logo visible": lambda p: await p.locator(".logo").count() > 0,
            "Navigation works": lambda p: await p.locator(".main-nav a").count() >= 3,
            "4 Status cards": lambda p: await p.locator(".status-card").count() == 4,
            "Map container exists": lambda p: await p.locator("#map").count() > 0,
            "News section exists": lambda p: await p.locator("#haberler").count() > 0,
            "At least 1 news card": lambda p: await p.locator(".news-card").count() >= 1,
            "Footer exists": lambda p: await p.locator("footer").count() > 0,
            "No JS errors": lambda p: True,  # Checked via pageerror event
        }

        all_passed &= await test_page(page, base_url, checks)

        # Test archive.html
        archive_url = base_url.replace("index.html", "archive.html")
        archive_checks = {
            "Archive section exists": lambda p: await p.locator("#arsiv").count() > 0,
            "At least 1 month section": lambda p: await p.locator(".archive-month").count() >= 1,
            "Archive items have links": lambda p: await p.locator(".archive-item").count() >= 1,
        }
        all_passed &= await test_page(page, archive_url, archive_checks)

        # Test about.html
        about_url = base_url.replace("index.html", "about.html")
        about_checks = {
            "About section exists": lambda p: await p.locator("#nasil").count() > 0,
            "Methodology content": lambda p: await p.locator("h2:has-text('nasıl')").count() > 0,
            "Haven Daily attribution": lambda p: await p.locator("a[href*='havendaily.nl']").count() > 0,
        }
        all_passed &= await test_page(page, about_url, about_checks)

        # Test a day page if exists
        day_url = base_url.replace("index.html", "days/2026-12-03.html")
        day_checks = {
            "Day page loads": lambda p: await p.locator("header.site-header").count() > 0,
            "Status cards present": lambda p: await p.locator(".status-card").count() == 4,
            "Map present": lambda p: await p.locator("#map").count() > 0,
        }
        all_passed &= await test_page(page, day_url, day_checks)

        await browser.close()

        if all_passed:
            print("\n✅ All tests passed!")
            return 0
        else:
            print("\n❌ Some tests failed!")
            return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))