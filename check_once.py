import json
import os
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
    response = requests.post(api_url, data={"chat_id": CHAT_ID, "text": text}, timeout=15)
    response.raise_for_status()


def load_seen():
    if not os.path.exists(DATA_FILE):
        return None
    with open(DATA_FILE, "r", encoding="utf-8") as f:
        return set(json.load(f))


def save_seen(urls):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(sorted(urls), f, ensure_ascii=False, indent=2)


def get_mods():
    response = requests.get(URL, headers=HEADERS, timeout=20)
    if response.status_code == 403:
        raise RuntimeError("Ошибка 403: сайт заблокировал запрос (вероятно, Cloudflare).")
    response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")
    mods = {}

    skip_parts = (
        "/page/", "/category/", "/categories/", "/tag/", "/tags/",
        "/author/", "/user/", "/upload", "/login", "/register", "/search"
    )

    for link in soup.find_all("a", href=True):
        full_url = urljoin(URL, link["href"]).split("#")[0]
        parsed = urlparse(full_url)

        if not parsed.netloc.endswith("gta6-mods.fr") or parsed.query:
            continue

        path = parsed.path.rstrip("/")
        if not ("/mods/" in path or "/mod/" in path):
            continue
        if path in ("/en/mods", "/mods", "/en/mod", "/mod"):
            continue
        if any(part in path.lower() for part in skip_parts):
            continue

        title = link.get_text(" ", strip=True)
        if not title:
            img = link.find("img")
            if img and img.get("alt"):
                title = img["alt"].strip()
        if not title:
            title = link.get("title", "").strip()
        if not title:
            title = path.split("/")[-1].replace("-", " ").capitalize()

        title = title[:120]
        if full_url not in mods or len(title) > len(mods[full_url]):
            mods[full_url] = title

    return mods


def main():
    if not BOT_TOKEN or not CHAT_ID:
        raise RuntimeError("Не заданы секреты BOT_TOKEN или CHAT_ID.")

    seen = load_seen()
    current_mods = get_mods()

    if seen is None:
        seen = set(current_mods.keys())
        save_seen(seen)
        send_telegram(
            f"Облачный парсер запущен!\n"
            f"Найдено ссылок на моды: {len(seen)}."
        )
        return

    new_urls = [u for u in current_mods if u not in seen]
    for mod_url in new_urls:
        title = current_mods[mod_url]
        send_telegram(f"Новый мод на GTA6-Mods!\n\n{title}\n{mod_url}")
        seen.add(mod_url)

    if new_urls:
        save_seen(seen)


if __name__ == "__main__":
    main()
