
import requests
import xml.etree.ElementTree as ET
from bs4 import BeautifulSoup
from datetime import datetime, timezone
from email.utils import format_datetime
from urllib.parse import urljoin
import os
import re

BASE_URL = "https://wotblitz.com"
NEWS_URL = "https://wotblitz.com/en/news"
OUTPUT = "docs/feed.xml"

HEADERS = {
    "User-Agent": "Mozilla/5.0"
}

response = requests.get(NEWS_URL, headers=HEADERS, timeout=30)
response.raise_for_status()

soup = BeautifulSoup(response.text, "html.parser")

articles = []
seen = set()

for link in soup.find_all("a", href=True):

    url = urljoin(BASE_URL, link["href"].split("?")[0])

    if not re.match(r"https://wotblitz\.com/en/news/[^/]+$", url):
        continue

    if url in seen:
        continue

    title = link.get_text(" ", strip=True)

    if not title:
        continue

    seen.add(url)

    card = link

    for parent in link.parents:
        if parent.name in ["article", "li"]:
            card = parent
            break

        if parent.name == "div" and parent.find("img"):
            card = parent
            break

    image = ""

    img = card.find("img")

    if img:
        image = (
            img.get("src")
            or img.get("data-src")
            or img.get("data-lazy-src")
            or ""
        )

        if not image and img.get("srcset"):
            image = img["srcset"].split(",")[-1].strip().split(" ")[0]

        if image:
            image = urljoin(url, image)

    description = card.get_text(" ", strip=True)

    if title in description:
        description = description.replace(title, "", 1).strip()

    articles.append({
        "title": title,
        "link": url,
        "description": description,
        "image": image,
        "date": None
    })


# Get missing images and descriptions from article pages

for article in articles[:30]:

    try:
        page = requests.get(
            article["link"],
            headers=HEADERS,
            timeout=20
        )

        page.raise_for_status()
        detail = BeautifulSoup(page.text, "html.parser")

        def meta_value(*names):
            for name in names:
                tag = detail.find(
                    "meta",
                    attrs={"property": name}
                ) or detail.find(
                    "meta",
                    attrs={"name": name}
                )

                if tag and tag.get("content"):
                    return tag["content"]

            return ""

        if not article["image"]:
            article["image"] = meta_value("og:image")

        if not article["description"]:
            article["description"] = meta_value(
                "og:description",
                "description"
            )

        date = meta_value(
            "article:published_time",
            "datePublished"
        )

        if date:
            try:
                article["date"] = datetime.fromisoformat(
                    date.replace("Z", "+00:00")
                )
            except ValueError:
                pass

    except requests.RequestException as error:
        print("Could not fetch:", article["link"], error)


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

now = datetime.now(timezone.utc)
ET.SubElement(channel, "lastBuildDate").text = format_datetime(now)

for article in articles[:30]:

    item = ET.SubElement(channel, "item")

    ET.SubElement(item, "title").text = article["title"]
    ET.SubElement(item, "link").text = article["link"]
    ET.SubElement(item, "guid", {
        "isPermaLink": "true"
    }).text = article["link"]

    date = article["date"] or now
    if date.tzinfo is None:
        date = date.replace(tzinfo=timezone.utc)

    ET.SubElement(item, "pubDate").text = format_datetime(date)

    description = article["description"]

    if article["image"]:
        image_html = (
            '<img src="' + article["image"] +
            '" style="width:100%;" />'
        )
        description = image_html + "<p>" + description + "</p>"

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

tree.write(
    OUTPUT,
    encoding="utf-8",
    xml_declaration=True
)

print("RSS feed generated:", OUTPUT)
print("Articles found:", len(articles))
