"""Tell Bing and other IndexNow search engines which pages are new or changed.

Run after the site has been built (dist/sitemap.xml) and pushed:
  python scripts/indexnow.py            pages new since the last deploy, or dated today/yesterday (IST)
  python scripts/indexnow.py --all      every page in the sitemap
  python scripts/indexnow.py --dry-run  only list the pages
Only pages in the main sitemap are ever sent. The key is public by design: it proves ownership
through the file https://<site>/<KEY>.txt.
"""
import datetime as dt
import json
import re
import sys
import time
import urllib.error
import urllib.request
from html import unescape
from pathlib import Path

BASE = "https://www.kunaldarwani.com"
KEY = "cbecb4000334324190d9cb6e542666af"
ROOT = Path(__file__).resolve().parent.parent
WAIT_SECONDS = 540
UA = {"User-Agent": "Mozilla/5.0 (compatible; site-indexnow/1.0)"}


def get(path):
    url = f"{BASE}{path}?t={int(time.time())}"  # query string avoids a stale cached copy
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
        return r.read().decode("utf-8")


def parse(xml):
    out = {}
    for block in re.findall(r"<url>(.*?)</url>", xml, re.S):
        loc = unescape(re.search(r"<loc>(.*?)</loc>", block).group(1).strip())
        lm = re.search(r"<lastmod>(.*?)</lastmod>", block)
        out[loc] = lm.group(1)[:10] if lm else ""
    return out


def live_state():
    try:
        key_ok = get(f"/{KEY}.txt").strip() == KEY
    except (OSError, ValueError):
        key_ok = False
    try:
        return key_ok, parse(get("/sitemap.xml"))
    except (OSError, ValueError):
        return key_ok, {}


def main():
    built = parse((ROOT / "dist" / "sitemap.xml").read_text(encoding="utf-8"))
    key_ok, live = live_state()
    ist = dt.datetime.now(dt.timezone(dt.timedelta(hours=5, minutes=30))).date()
    since = (ist - dt.timedelta(days=1)).isoformat()
    if "--all" in sys.argv:
        urls = list(built)
    else:
        urls = [u for u, d in built.items() if d >= since or (live and u not in live)]
    print(f"{len(urls)} page(s) to send")
    print("\n".join(urls))
    if "--dry-run" in sys.argv or not urls:
        return 0
    # Wait until the new version of the site is live, so search engines never fetch an old page.
    deadline = time.time() + WAIT_SECONDS
    while not (key_ok and all(u in live and live[u] == built[u] for u in urls)):
        if time.time() > deadline:
            if not key_ok:
                print("Key file is not live; nothing sent.")
                return 1
            urls = [u for u in urls if u in live]
            print(f"Site not fully updated in time; sending the {len(urls)} live page(s).")
            break
        time.sleep(20)
        key_ok, live = live_state()
    if not urls:
        return 1
    body = json.dumps({"host": BASE.split("//")[1], "key": KEY, "keyLocation": f"{BASE}/{KEY}.txt", "urlList": urls})
    req = urllib.request.Request("https://api.indexnow.org/indexnow", data=body.encode(), method="POST",
                                 headers={**UA, "Content-Type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            print(f"IndexNow accepted {len(urls)} page(s): HTTP {r.status}")
            return 0
    except urllib.error.HTTPError as e:
        print(f"IndexNow refused: HTTP {e.code} {e.read().decode(errors='replace')[:300]}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
