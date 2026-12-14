from __future__ import annotations

import json
from importlib.metadata import PackageNotFoundError, distribution


def _chromium_token() -> str:
    # Keep the Googlebot probe consistent with the installed Chromium version.
    try:
        manifest = distribution("playwright").locate_file("playwright/driver/package/browsers.json")
        browsers = json.loads(manifest.read_text(encoding="utf-8"))["browsers"]
        for browser in browsers:
            if browser["name"] == "chromium":
                major = browser["browserVersion"].split(".")[0]
                if major.isdecimal():
                    return f"Chrome/{major}.0.0.0"
    except (PackageNotFoundError, OSError, ValueError, KeyError):
        pass
    return "Chrome/149.0.0.0"  # Representative version for HTTP-only installations.


CHROMIUM = _chromium_token()
GOOGLEBOT_SMARTPHONE_UA = (
    "Mozilla/5.0 (Linux; Android 6.0.1; Nexus 5X Build/MMB29P) "
    f"AppleWebKit/537.36 (KHTML, like Gecko) {CHROMIUM} Mobile "
    "Safari/537.36 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)"
)
OAI_SEARCH_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36; compatible; OAI-SearchBot/1.4; "
)
