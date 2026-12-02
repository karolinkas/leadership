"""Builds the public website into dist/. Run with: ./run site
Only the interface goes in: no server code, prompts, keys or logs."""

import os
import shutil
import sys

from src import config

NONE = "'none'"
DIST = config.ROOT / "dist"
FILES = ["style.css", "icq.css", "app.js", "theme.js", "flower.svg",
         "fonts/hanken-grotesk-latin-wght-normal.woff2", "fonts/hanken-grotesk-LICENSE.txt"]


def build(api: str | None, domain: str) -> None:
    """Without a server address the page says the beta is not open, and contacts nobody."""
    if api and not api.startswith("https://"):
        raise SystemExit("SITE_API must be an https:// address.")
    shutil.rmtree(DIST, ignore_errors=True)
    for name in FILES:
        target = DIST / "static" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(config.WEB / name, target)
    features = (config.WEB / "features.js").read_text("utf-8")
    assert "window.API = '';" in features
    (DIST / "static/features.js").write_text(features.replace("window.API = '';", f"window.API = '{api}';" if api else "window.API = null;"), "utf-8")
    csp = ("default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self'; "
           f"connect-src {api or NONE}; base-uri 'none'; form-action 'none'")
    page = (config.WEB / "index.html").read_text("utf-8")
    head = ('<meta charset="utf-8">\n'
            f'  <meta http-equiv="Content-Security-Policy" content="{csp}">\n'
            '  <meta name="referrer" content="no-referrer">')
    assert page.count('<meta charset="utf-8">') == 1
    (DIST / "index.html").write_text(page.replace('<meta charset="utf-8">', head), "utf-8")
    shutil.copy(config.ROOT / "site/README.md", DIST / "README.md")
    (DIST / "CNAME").write_text(domain + "\n")
    (DIST / ".nojekyll").touch()
    print(f"Built {DIST} for {domain}, {api or 'not open yet'}")


if __name__ == "__main__":
    build(os.getenv("SITE_API") or None,
          os.getenv("SITE_DOMAIN") or "leadership.inaedera.com")
    sys.exit(0)
