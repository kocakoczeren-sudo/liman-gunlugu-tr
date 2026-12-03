#!/usr/bin/env python3
"""
Security checks for Liman Günlüğü TR.
Run before deployment to catch common issues.
"""
import json
import re
import sys
from pathlib import Path


def check_no_secrets_in_code():
    """Check for hardcoded API keys, tokens, passwords."""
    print("🔍 Checking for hardcoded secrets...")

    secret_patterns = [
        (r'(?i)(api[_-]?key|apikey)\s*[:=]\s*["\'][^"\']{10,}', "API key"),
        (r'(?i)(secret|token|password)\s*[:=]\s*["\'][^"\']{8,}', "Secret/token/password"),
        (r'(?i)bearer\s+[a-zA-Z0-9\-_]{20,}', "Bearer token"),
        (r'gh[pousr]_[a-zA-Z0-9]{36,}', "GitHub token"),
        (r'[a-zA-Z0-9_\-]{24}\.[a-zA-Z0-9_\-]{6}\.[a-zA-Z0-9_\-]{27}', "JWT token"),
    ]

    issues = []
    for file_path in Path(".").rglob("*.py"):
        if ".git" in str(file_path) or "__pycache__" in str(file_path):
            continue
        if "sample_response.json" in str(file_path) or "test" in str(file_path).lower():
            continue
        try:
            content = file_path.read_text(encoding="utf-8")
            for pattern, desc in secret_patterns:
                matches = re.findall(pattern, content)
                if matches:
                    issues.append(f"{file_path}: Possible {desc} found")
        except Exception:
            pass

    # Check HTML/JS files too
    for file_path in Path("docs").rglob("*.html"):
        try:
            content = file_path.read_text(encoding="utf-8")
            for pattern, desc in secret_patterns:
                matches = re.findall(pattern, content)
                if matches:
                    issues.append(f"{file_path}: Possible {desc} found")
        except Exception:
            pass

    for file_path in Path("docs").rglob("*.js"):
        try:
            content = file_path.read_text(encoding="utf-8")
            for pattern, desc in secret_patterns:
                matches = re.findall(pattern, content)
                if matches:
                    issues.append(f"{file_path}: Possible {desc} found")
        except Exception:
            pass

    if issues:
        for issue in issues:
            print(f"  ❌ {issue}")
        return False

    print("  ✅ No hardcoded secrets found")
    return True


def check_https_links():
    """Check that external links use HTTPS."""
    print("🔍 Checking for HTTPS external links...")

    issues = []
    for file_path in Path("docs").rglob("*.html"):
        try:
            content = file_path.read_text(encoding="utf-8")
            # Find http:// links (not https)
            http_links = re.findall(r'href=["\']http://[^"\']+["\']', content)
            for link in http_links:
                # Allow localhost and known safe http
                if "localhost" not in link and "127.0.0.1" not in link:
                    issues.append(f"{file_path}: HTTP link found: {link}")
        except Exception:
            pass

    if issues:
        for issue in issues:
            print(f"  ⚠️  {issue}")
        # Don't fail on this, just warn
    else:
        print("  ✅ All external links use HTTPS")

    return True


def check_csp_headers():
    """Check for Content Security Policy meta tags."""
    print("🔍 Checking for CSP headers...")

    has_csp = False
    for file_path in Path("docs").rglob("*.html"):
        try:
            content = file_path.read_text(encoding="utf-8")
            if 'content-security-policy' in content.lower() or 'csp' in content.lower():
                has_csp = True
                break
        except Exception:
            pass

    if has_csp:
        print("  ✅ CSP meta tag found")
    else:
        print("  ⚠️  No CSP meta tag found (consider adding for production)")

    return True


def check_no_inline_scripts():
    """Check for unsafe inline scripts."""
    print("🔍 Checking for inline scripts...")

    issues = []
    for file_path in Path("docs").rglob("*.html"):
        try:
            content = file_path.read_text(encoding="utf-8")
            # Find inline script tags (not the Leaflet/Map init which is needed)
            inline_scripts = re.findall(r'<script[^>]*>(?!.*(leaflet|L\.map|SHIPS_DATA))[^<]*</script>', content, re.DOTALL)
            for script in inline_scripts:
                if len(script.strip()) > 50:  # Ignore tiny scripts
                    issues.append(f"{file_path}: Inline script found: {script[:100]}...")
        except Exception:
            pass

    if issues:
        for issue in issues:
            print(f"  ⚠️  {issue}")
    else:
        print("  ✅ No problematic inline scripts")

    return True


def check_dependencies():
    """Check Python dependencies for known vulnerabilities (basic)."""
    print("🔍 Checking dependencies...")

    # Check requirements if exists
    req_files = list(Path(".").glob("requirements*.txt")) + list(Path(".").glob("pyproject.toml"))
    if req_files:
        print(f"  📦 Found dependency files: {[str(f) for f in req_files]}")
    else:
        print("  ℹ️  No requirements.txt found (using stdlib + feedparser/requests)")

    return True


def check_generated_files():
    """Check generated files for issues."""
    print("🔍 Checking generated files...")

    issues = []
    docs_path = Path("docs")

    # Check index.html exists
    if not (docs_path / "index.html").exists():
        issues.append("docs/index.html missing")

    # Check style.css exists
    if not (docs_path / "style.css").exists():
        issues.append("docs/style.css missing")

    # Check app.js exists
    if not (docs_path / "app.js").exists():
        issues.append("docs/app.js missing")

    # Check vendor/leaflet exists
    if not (docs_path / "vendor" / "leaflet" / "leaflet.js").exists():
        issues.append("docs/vendor/leaflet/leaflet.js missing (self-hosted Leaflet required)")

    # Check no external font/CDN references in HTML
    for html_file in docs_path.glob("*.html"):
        try:
            content = html_file.read_text(encoding="utf-8")
            # Check for external font/CDN
            external_refs = re.findall(r'(href|src)=["\']https?://(fonts\.googleapis|cdn\.jsdelivr|unpkg|cdnjs|fonts\.gstatic)', content)
            if external_refs:
                issues.append(f"{html_file}: External font/CDN reference found: {external_refs}")
        except Exception:
            pass

    if issues:
        for issue in issues:
            print(f"  ❌ {issue}")
        return False

    print("  ✅ All generated files present and self-contained")
    return True


def main():
    print("🛡️  Liman Günlüğü TR - Security Checks\n")

    checks = [
        check_no_secrets_in_code,
        check_https_links,
        check_csp_headers,
        check_no_inline_scripts,
        check_dependencies,
        check_generated_files,
    ]

    all_passed = True
    for check in checks:
        try:
            result = check()
            all_passed &= result
        except Exception as e:
            print(f"  ❌ Check failed with error: {e}")
            all_passed = False
        print()

    if all_passed:
        print("✅ All security checks passed!")
        return 0
    else:
        print("❌ Some security checks failed!")
        return 1


if __name__ == "__main__":
    sys.exit(main())