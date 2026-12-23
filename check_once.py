import html
import json
import os
import re
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
CHAT_ID = os.environ.get("CHAT_ID", "").strip()
URL = "https://gta6-mods.fr/en/mods/"
DATA_FILE = "seen_mods.json"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}


def send_telegram(text):
    api_url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
    }
    response = requests.post(api_url, data=payload, timeout=15)
    response.raise_for_status()


def load_seen():
    if not os.path.exists(DATA_FILE):
        return set()
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return set(data) if isinstance(data, list) else set()
    except Exception:
        return set()


def save_seen(urls):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(urls), f, ensure_ascii=False, indent=2)


def clean_title(text):
    if not text:
        return ""
    text = " ".join(text.split())
    text = re.sub(r"\s*[-|–—]\s*GTA\s*6[-\s]*Mods.*$", "", text, flags=re.IGNORECASE)
    return text.strip()[:150]


def clean_author(text):
    if not text:
        return ""
    text = " ".join(text.split())
    text = re.sub(
        r"^(?:by|author|created by|creator|uploaded by|mod by|written by|автор)\s*:?\s*",
        "",
        text,
        flags=re.IGNORECASE,
    )
    text = text.strip(" -|•·:,")
    if not text or len(text) > 60:
        return ""
    return text


def is_mod_url(full_url):
    parsed = urlparse(full_url)
    if not parsed.netloc.endswith("gta6-mods.fr"):
        return False
    if parsed.query:
        return False

    segments = [s.lower() for s in parsed.path.strip("/").split("/") if s]
    # У модов на gta6-mods.fr адрес вида /en/nazvanie-moda/ (ровно 2 части пути)
    if len(segments) != 2 or segments[0] != "en":
        return False

    slug = segments[1]
    if ":" in slug:
        return False
    if slug.endswith((".jpg", ".jpeg", ".png", ".webp", ".gif", ".svg", ".zip", ".rar", ".pdf", ".xml", ".json")):
        return False

    skip_slugs = {
        "mods", "mod", "home", "about", "about-us", "contact", "contact-us",
        "privacy-policy", "cookie-policy", "terms", "terms-of-use",
        "terms-and-conditions", "legal", "legal-notice", "dmca",
        "login", "register", "account", "my-account", "profile",
        "upload", "submit", "submit-mod", "add-mod", "faq", "help",
        "support", "blog", "news", "forum", "forums", "community",
        "discord", "donate", "shop", "store", "search", "categories",
        "tags", "authors", "creators", "users", "members", "sitemap",
        "feed", "my-mods", "favorites", "bookmarks", "notifications",
        "settings", "edit-profile", "reset-password", "lost-password",
    }
    if slug in skip_slugs:
        return False

    return True


def extract_author_from_area(area):
    if area is None:
        return ""

    author_selectors = (
        'a[rel="author"]',
        ".elementor-post-info__item--type-author",
        ".entry-author",
        ".author-name",
        ".vcard .fn",
        'a[href*="/author/"]',
        'a[href*="/user/"]',
        'a[href*="/profile/"]',
        'a[href*="/member/"]',
        'a[href*="/creator/"]',
    )
    for selector in author_selectors:
        el = area.select_one(selector)
        if el:
            cleaned = clean_author(el.get_text(" ", strip=True))
            if cleaned:
                return cleaned

    pattern = re.compile(
        r"^(?:by|author|created by|creator|uploaded by|mod by)\s*:?\s*([^\n]{2,50})$",
        re.IGNORECASE,
    )
    for el in area.find_all(["span", "p", "div", "li", "a", "td"]):
        text = " ".join(el.get_text(" ", strip=True).split())
        if not text or len(text) > 70:
            continue
        match = pattern.match(text)
        if match:
            cleaned = clean_author(match.group(1))
            if cleaned:
                return cleaned

    return ""


def extract_author_from_jsonld(soup):
    for script in soup.find_all("script", type="application/ld+json"):
        raw = script.string or script.get_text()
        if not raw or not raw.strip():
            continue
        try:
            data = json.loads(raw)
        except Exception:
            continue

        items = []
        stack = [data]
        while stack:
            curr = stack.pop()
            if isinstance(curr, list):
                stack.extend(curr)
            elif isinstance(curr, dict):
                items.append(curr)
                if isinstance(curr.get("@graph"), list):
                    stack.extend(curr["@graph"])

        persons_by_id = {}
        for item in items:
            item_type = item.get("@type", "")
            if item_type == "Person" or (isinstance(item_type, list) and "Person" in item_type):
                if item.get("@id") and item.get("name"):
                    persons_by_id[item["@id"]] = item["name"]

        for item in items:
            author = item.get("author")
            if not author:
                continue
            if isinstance(author, list) and author:
                author = author[0]
            if isinstance(author, str):
                cleaned = clean_author(author)
                if cleaned:
                    return cleaned
            elif isinstance(author, dict):
                name = author.get("name") or persons_by_id.get(author.get("@id", ""))
                cleaned = clean_author(name)
                if cleaned:
                    return cleaned

    return ""


def extract_author_from_meta(soup):
    meta_author = soup.find("meta", attrs={"name": "author"})
    if meta_author and meta_author.get("content"):
        cleaned = clean_author(meta_author["content"])
        if cleaned:
            return cleaned

    for idx in ("1", "2"):
        label = soup.find("meta", attrs={"name": f"twitter:label{idx}"})
        data = soup.find("meta", attrs={"name": f"twitter:data{idx}"})
        if label and data:
            label_text = (label.get("content") or "").lower()
            if any(word in label_text for word in ("author", "written", "creator", "écrit")):
                cleaned = clean_author(data.get("content", ""))
                if cleaned:
                    return cleaned

    return ""


def get_mods():
    response = requests.get(URL, headers=HEADERS, timeout=20)
    if response.status_code == 403:
        raise RuntimeError("Ошибка 403: сайт заблокировал запрос (вероятно, Cloudflare).")
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")
    for junk in soup.select("header, footer, nav, .jet-filters-pagination, .jet-smart-filters-pagination"):
        junk.decompose()

    mods = {}
    cards = (
        soup.select("#gta6_archive_mods .jet-listing-grid__item")
        or soup.select(".jet-listing-grid__item")
        or soup.select("article")
    )

    if cards:
        for card in cards:
            heading_links = card.select("h1 a[href], h2 a[href], h3 a[href], h4 a[href]")
            all_links = heading_links + card.find_all("a", href=True)

            mod_url = ""
            fallback_title = ""
            for link in all_links:
                candidate = urljoin(URL, link["href"]).split("#")[0]
                if not is_mod_url(candidate):
                    continue
                mod_url = candidate
                text = clean_title(link.get_text(" ", strip=True))
                if text:
                    fallback_title = text
                    break

            if not mod_url:
                continue

            if not fallback_title:
                heading = card.find(["h1", "h2", "h3", "h4"])
                if heading:
                    fallback_title = clean_title(heading.get_text(" ", strip=True))
            if not fallback_title:
                img = card.find("img")
                if img and img.get("alt"):
                    fallback_title = clean_title(img["alt"])

            fallback_author = extract_author_from_area(card)
            if mod_url not in mods:
                mods[mod_url] = {
                    "title": fallback_title,
                    "author": fallback_author,
                }
        if mods:
            return mods

    for link in soup.find_all("a", href=True):
        full_url = urljoin(URL, link["href"]).split("#")[0]
        if not is_mod_url(full_url):
            continue

        title = clean_title(link.get_text(" ", strip=True))
        if not title:
            img = link.find("img")
            if img and img.get("alt"):
                title = clean_title(img["alt"])

        if full_url not in mods or len(title) > len(mods[full_url]["title"]):
            mods[full_url] = {"title": title, "author": ""}

    return mods


def get_mod_details(mod_url, fallback_title="", fallback_author=""):
    title = fallback_title
    author = fallback_author

    try:
        response = requests.get(mod_url, headers=HEADERS, timeout=20)
        if response.ok:
            soup = BeautifulSoup(response.text, "html.parser")
            main_area = soup.find("main") or soup.find("article") or soup

            for h1 in main_area.find_all("h1"):
                if h1.find_parent(["header", "nav"]):
                    continue
                candidate = clean_title(h1.get_text(" ", strip=True))
                if candidate and candidate.lower() != "gta6-mods":
                    title = candidate
                    break

            if not title:
                og_title = soup.find("meta", property="og:title")
                if og_title and og_title.get("content"):
                    title = clean_title(og_title["content"])

            page_author = extract_author_from_area(main_area)
            if not page_author:
                page_author = extract_author_from_jsonld(soup)
            if not page_author:
                page_author = extract_author_from_meta(soup)

            if page_author:
                author = page_author
    except Exception:
        pass

    if not title:
        slug = urlparse(mod_url).path.rstrip("/").split("/")[-1]
        title = slug.replace("-", " ").capitalize()

    if not author:
        author = "Не указан"

    return title, author


def format_mod_message(title, author, mod_url):
    return (
        f"<b>{html.escape(title)}</b>\n"
        f"Автор: {html.escape(author)}\n"
        f"{html.escape(mod_url)}"
    )


def main():
    if not BOT_TOKEN or not CHAT_ID:
        raise RuntimeError("Не заданы секреты BOT_TOKEN или CHAT_ID.")

    seen = load_seen()
    current_mods = get_mods()

    if not current_mods:
        print("Не найдено ни одного мода на странице. Файл seen_mods.json не изменен.")
        return

    if not seen:
        seen = set(current_mods.keys())
        save_seen(seen)
        first_url = next(iter(current_mods))
        info = current_mods[first_url]
        title, author = get_mod_details(first_url, info["title"], info["author"])
        preview = format_mod_message(title, author, first_url)
        send_telegram(
            f"Парсер настроен! Найдено модов на странице: {len(seen)}.\n\n"
            f"Пример последнего мода:\n{preview}"
        )
        return

    new_urls = [u for u in current_mods if u not in seen]
    for mod_url in new_urls:
        info = current_mods[mod_url]
        title, author = get_mod_details(mod_url, info["title"], info["author"])
        send_telegram(format_mod_message(title, author, mod_url))
        seen.add(mod_url)

    if new_urls:
        save_seen(seen)


if __name__ == "__main__":
    main()
