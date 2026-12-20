import requests, json, os, re, sys
import time
from bs4 import BeautifulSoup
from curl_cffi import requests as cffi

TOKEN = os.environ["TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


def notify(text):
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{TOKEN}/sendMessage",
            data={"chat_id": CHAT_ID, "text": text},
            timeout=20,
        )
        if not r.ok:
            print("Telegram error:", r.status_code, r.text)
        return r.ok
    except requests.RequestException as e:
        print("Telegram error:", e)
        return False


def fetch(url, tries=2):
    for i in range(tries):
        try:
            r = requests.get(url, timeout=(10, 30), headers=HEADERS)
            r.raise_for_status()
            return r.text
        except requests.RequestException as e:
            print("fetch failed:", url, "try", i + 1, e)
            if i == tries - 1:
                raise
            time.sleep(3)


def fetch_vox(url, tries=2):
    for i in range(tries):
        try:
            r = cffi.get(url, impersonate="chrome", timeout=30)
            r.raise_for_status()
            return r.text
        except Exception as e:
            print("VOX fetch failed:", url, "try", i + 1, e)
            if i == tries - 1:
                raise
            time.sleep(3)


def scene():
    html = fetch("https://cfc.scenecinemas.com/home")
    soup = BeautifulSoup(html, "html.parser")
    names = {}
    for a in soup.select('a[href*="movie-details/"]'):
        m = re.search(r"movie-details/([\w\-]+)\.html", a["href"])
        if m:
            n = a.get("title") or a.get_text(strip=True)
            if n:
                names.setdefault(m.group(1), n)
    text = html.replace("\\/", "/")
    movies = {}
    for slug in set(re.findall(r"movie-details/([\w\-]+)\.html", text)):
        href = f"https://cfc.scenecinemas.com/movie-details/{slug}.html"
        movies[href] = names.get(slug) or slug.replace("-", " ").replace("_", " ").title()
    return movies


VOX_BASE = "https://egy.voxcinemas.com"
VOX_SKIP = {"whatson", "comingsoon"}
VOX_LINK = re.compile(r"^(?:https://egy\.voxcinemas\.com)?/movies/([\w\-]+)/?(?:[#?].*)?$")
