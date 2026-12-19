import json, os, re, hashlib, sys
from datetime import datetime, timezone
from email.utils import format_datetime
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright

BASE = "https://wotblitz.com"
LIST_URL = BASE + "/en/news"
SLUG_RE = re.compile(r"^/en/news/[^/?#]+/?$")
STATE_FILE = "state.json"
OUT_FILE = "feed.xml"
MAX_ITEMS = 30
FEED_URL = os.environ.get("FEED_URL", "")

def cdata(s):
    return "<![CDATA[ " + (s or "").replace("]]>", "]]]]><![CDATA[>") + " ]]>"

def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}

def meta(page, sel, attr="content"):
    try:
        el = page.query_selector(sel)
        return (el.get_attribute(attr) or "").strip() if el else ""
    except Exception:
        return ""

def clean_title(t):
    return re.split(r"\s+[|\-–—]\s+World of Tanks Blitz", t)[0].strip()

def parse_date(s):
    if not s:
        return None
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d.astimezone(timezone.utc).isoformat()
    except Exception:
        return None

def get_listing(page):
    page.goto(LIST_URL, wait_until="networkidle", timeout=60000)
    try:
        page.wait_for_selector('a[href*="/en/news/"]', timeout=20000)
    except Exception:
        pass
    for _ in range(3):
        page.mouse.wheel(0, 3000)
        page.wait_for_timeout(1000)
    hrefs = page.evaluate(
        """() => [...document.querySelectorAll('a[href]')].map(a => ({
              href: a.href,
              img: (a.querySelector('img') || {}).src || ''
        }))"""
    )
    seen, out = set(), []
    for h in hrefs:
        path = urlparse(h["href"]).path
        if SLUG_RE.match(path):
            link = BASE + path.rstrip("/")
            if link not in seen:
                seen.add(link)
                out.append({"link": link, "img": h["img"]})
    if not out:
        with open("debug.html", "w", encoding="utf-8") as f:
            f.write(page.content())
        print("No articles found, saved debug.html", file=sys.stderr)
        sys.exit(1)
    return out

def get_article(page, link, fallback_img):
    page.goto(link, wait_until="networkidle", timeout=60000)
    title = clean_title(meta(page, 'meta[property="og:title"]') or page.title())
    desc = meta(page, 'meta[property="og:description"]') or meta(page, 'meta[name="description"]')
    img = meta(page, 'meta[property="og:image"]') or fallback_img
    date = (parse_date(meta(page, 'meta[property="article:published_time"]'))
            or parse_date(meta(page, "time[datetime]", "datetime")))
    return {"title": title, "desc": desc, "img": img, "date": date}

def main():
    state = load_state()
    now = datetime.now(timezone.utc).isoformat()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                       "(KHTML, like Gecko) Chrome/124.0 Safari/537.36",
            locale="en-US",
        ).new_page()
        listing = get_listing(page)[:MAX_ITEMS]
        print("FOUND:", [e["link"] for e in listing])
        for entry in listing:
            link = entry["link"]
            if link in state and state[link].get("title"):
                continue
            try:
                info = get_article(page, link, entry["img"])
            except Exception as e:
                print(f"Failed {link}: {e}", file=sys.stderr)
                continue
            if not info["title"]:
                continue
            info["date"] = info["date"] or now
            state[link] = info
        browser.close()

    items = [dict(link=e["link"], **state[e["link"]]) for e in listing if e["link"] in state]
    items.sort(key=lambda i: i["date"], reverse=True)

    keep = {i["link"] for i in items}
    state = {k: v for k, v in state.items() if k in keep}
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)

    def rfc(d):
        return format_datetime(datetime.fromisoformat(d))

    last = rfc(items[0]["date"]) if items else rfc(now)
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<rss xmlns:dc="http://purl.org/dc/elements/1.1/" '
        'xmlns:content="http://purl.org/rss/1.0/modules/content/" '
        'xmlns:atom="http://www.w3.org/2005/Atom" '
        'xmlns:media="http://search.yahoo.com/mrss/" version="2.0">',
        "<channel>",
        f"<title>{cdata('World of Tanks Blitz')}</title>",
        f"<description>{cdata('World of Tanks Blitz news')}</description>",
        f"<link>{LIST_URL}</link>",
        "<image><url>https://wotblitz.com/images/logo-blitzshield_dark.svg</url>"
        f"<title>World of Tanks Blitz</title><link>{LIST_URL}</link></image>",
        f"<lastBuildDate>{last}</lastBuildDate>",
    ]
    if FEED_URL:
        parts.append(f'<atom:link href="{FEED_URL}" rel="self" type="application/rss+xml"/>')
    parts.append(f"<language>{cdata('en')}</language>")

    for i in items:
        guid = hashlib.md5(i["link"].encode()).hexdigest()
        desc_html = (
            f'<div><img src="{i["img"]}" style="width: 100%;" />'
            f'<div>{i["desc"]}</div></div>' if i["img"] else f'<div>{i["desc"]}</div>'
        )
        parts += [
            "<item>",
            f"<title>{cdata(i['title'])}</title>",
            f"<description>{cdata(desc_html)}</description>",
            f"<link>{i['link']}</link>",
            f'<guid isPermaLink="false">{guid}</guid>',
            f"<dc:creator>{cdata('World of Tanks Blitz')}</dc:creator>",
            f"<pubDate>{rfc(i['date'])}</pubDate>",
        ]
        if i["img"]:
            parts.append(f'<media:content medium="image" url="{i["img"]}"/>')
        parts.append("</item>")
    parts += ["</channel>", "</rss>"]

    with open(OUT_FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(parts))
    print(f"Wrote {len(items)} items")

if __name__ == "__main__":
    main()
