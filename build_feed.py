
import requests
import xml.etree.ElementTree as ET
from bs4 import BeautifulSoup
from datetime import datetime, timezone
from email.utils import format_datetime
from urllib.parse import urljoin
import json
import re
import os

BASE = "https://wotblitz.com"
NEWS = BASE + "/en/news"
OUTPUT = "docs/feed.xml"

HEADERS = {"User-Agent": "Mozilla/5.0"}

def get_page(url):
    r = requests.get(url, headers=HEADERS, timeout=30)
    r.raise_for_status()
    return BeautifulSoup(r.text, "html.parser")

def get_meta(soup, *names):
    for name in names:
        tag = soup.find("meta", property=name)
        if not tag:
            tag = soup.find("meta", attrs={"name": name})
        if tag and tag.get("content"):
            return tag["content"].strip()
    return ""

def find_date(soup):
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or script.get_text())
            objects = data if isinstance(data, list) else [data]

            for obj in objects:
                if isinstance(obj, dict):
                    date = obj.get("datePublished")
                    if date:
                        return datetime.fromisoformat(
                            date.replace("Z", "+00:00")
                        )
        except (ValueError, TypeError):
            pass

    return None

# Read news listing
listing = get_page(NEWS)

articles = []
seen = set()

for link in listing.find_all("a", href=True):

    url = urljoin(BASE, link["href"].split("?")[0])

    if not re.match(r"https://wotblitz\.com/en/news/[^/]+$", url):
        continue

    if url in seen:
        continue

    seen.add(url)

    try:
        # Read individual article
        page = get_page(url)

        heading = page.find("h1")
        title = heading.get_text(" ", strip=True) if heading else ""

        if not title:
            continue

        # Find short teaser from the news listing
        card_text = link.get_text(" ", strip=True)
        teaser = card_text.replace(title, "", 1).strip()

        teaser = re.sub(
            r"\s+(GENERAL|EVENTS|MEDIA|TOURNAMENTS|UPDATES)\s*$",
            "",
            teaser,
            flags=re.IGNORECASE
        ).strip()

        # Use article metadata for image
        image = get_meta(
            page,
            "og:image",
            "twitter:image"
        )

        # Fallback to the first article image
        if not image:
            img = page.find("img", alt=re.compile(re.escape(title), re.I))
            if img:
                image = (
                    img.get("src")
                    or img.get("data-src")
                    or ""
                )

        if image:
            image = urljoin(url, image)

        # Publication date
        date = find_date(page)

        if not date:
            date = datetime.now(timezone.utc)

        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)

        articles.append({
            "title": title,
            "description": teaser,
            "link": url,
            "image": image,
            "date": date
        })

        print("Extracted:", title, "| Image:", bool(image))

    except requests.RequestException as error:
        print("Skipped:", url, error)

# Build RSS
rss = ET.Element("rss", {
    "version": "2.0",
    "xmlns:media": "http://search.yahoo.com/mrss/"
})

channel = ET.SubElement(rss, "channel")

ET.SubElement(channel, "title").text = "World of Tanks Blitz"
ET.SubElement(channel, "description").text = "Official WoT Blitz News"
ET.SubElement(channel, "link").text = NEWS
ET.SubElement(channel, "language").text = "en"

ET.SubElement(channel, "lastBuildDate").text = format_datetime(
    datetime.now(timezone.utc)
)

for article in articles[:30]:

    item = ET.SubElement(channel, "item")

    ET.SubElement(item, "title").text = article["title"]
    ET.SubElement(item, "link").text = article["link"]

    ET.SubElement(item, "guid", {
        "isPermaLink": "true"
    }).text = article["link"]

    ET.SubElement(item, "pubDate").text = format_datetime(
        article["date"]
    )

    description = article["description"]

    if article["image"]:
        description = (
            '<img src="' + article["image"] + '" />'
            + "<div>" + description + "</div>"
        )

        ET.SubElement(
            item,
            "{http://search.yahoo.com/mrss/}content",
            {
                "url": article["image"],
                "medium": "image"
            }
        )

    ET.SubElement(item, "description").text = description

os.makedirs("docs", exist_ok=True)

tree = ET.ElementTree(rss)
ET.indent(tree, space="  ")
tree.write(OUTPUT, encoding="utf-8", xml_declaration=True)

print("RSS generated:", OUTPUT)
print("Total articles:", len(articles))
