
import requests
import xml.etree.ElementTree as ET
from bs4 import BeautifulSoup
from datetime import datetime, timezone
from email.utils import format_datetime
from urllib.parse import urljoin
import os
import re

BASE_URL = "https://wotblitz.com"
NEWS_URL = BASE_URL + "/en/news"
OUTPUT = "docs/feed.xml"

HEADERS = {"User-Agent": "Mozilla/5.0"}

response = requests.get(NEWS_URL, headers=HEADERS, timeout=30)
response.raise_for_status()
soup = BeautifulSoup(response.text, "html.parser")

articles = []
seen = set()

def get_image(img, page_url):
    if not img:
        return ""

    image = (
        img.get("data-src")
        or img.get("data-lazy-src")
        or img.get("src")
        or ""
    )

    if not image and img.get("srcset"):
        image = img["srcset"].split(",")[-1].strip().split(" ")[0]

    if image.startswith("data:"):
        image = ""

    return urljoin(page_url, image) if image else ""


for link in soup.find_all("a", href=True):

    url = urljoin(BASE_URL, link["href"].split("?")[0])

    if not re.match(r"https://wotblitz\.com/en/news/[^/]+$", url):
        continue

    if url in seen:
        continue

    seen.add(url)

    # Find the news card containing this link
    card = link

    for parent in link.parents:
        if parent.find("img") and parent.find(["h2", "h3", "p"]):
            card = parent
            break

    # Get the article page
    try:
        page = requests.get(url, headers=HEADERS, timeout=20)
        page.raise_for_status()
        detail = BeautifulSoup(page.text, "html.parser")
    except requests.RequestException as error:
        print("Could not fetch:", url, error)
        continue

    # Exact article title
    heading = detail.find("h1")
    title = heading.get_text(" ", strip=True) if heading else ""

    if not title:
        continue

    # Short description from the news card
    description = ""

    for p in card.find_all("p"):
        candidate = p.get_text(" ", strip=True)

        if candidate and candidate.lower() != title.lower():
            description = candidate
            break

    # Fallback to article description metadata
    if not description:
        meta = detail.find("meta", property="og:description")
        if meta:
            description = meta.get("content", "")

    # Prefer the image belonging to this article
    image = ""

    for img in detail.find_all("img"):
        alt = img.get("alt", "").strip()

        if title.lower() in alt.lower():
            image = get_image(img, url)
            if image:
                break

    # Fallback: use an image from the news card
    if not image:
        image = get_image(card.find("img"), NEWS_URL)

    # Last fallback: article's Open Graph image
    if not image:
        meta = detail.find("meta", property="og:image")
        if meta:
            image = urljoin(url, meta.get("content", ""))

    articles.append({
        "title": title,
        "link": url,
        "description": description,
        "image": image
    })

    print("Found:", title, "| Image:", bool(image))


# Create RSS feed
rss = ET.Element("rss", {
    "version": "2.0",
    "xmlns:media": "http://search.yahoo.com/mrss/"
})

channel = ET.SubElement(rss, "channel")

ET.SubElement(channel, "title").text = "World of Tanks Blitz"
ET.SubElement(channel, "description").text = "Official WoT Blitz News"
ET.SubElement(channel, "link").text = NEWS_URL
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
        datetime.now(timezone.utc)
    )

    description = article["description"]

    if article["image"]:
        description = (
            '<img src="' + article["image"] + '" />'
            + "<p>" + description + "</p>"
        )

        ET.SubElement(
            item,
            "{http://search.yahoo.com/mrss/}content",
            {"url": article["image"], "medium": "image"}
        )

    ET.SubElement(item, "description").text = description


os.makedirs("docs", exist_ok=True)

tree = ET.ElementTree(rss)
ET.indent(tree, space="  ")
tree.write(OUTPUT, encoding="utf-8", xml_declaration=True)

print("RSS feed generated:", OUTPUT)
print("Articles found:", len(articles))
