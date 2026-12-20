import os
import re
import time
from bs4 import BeautifulSoup
from curl_cffi import requests as cffi
import requests

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

VOX_BASE = "https://egy.voxcinemas.com"
VOX_SKIP = {"whatson", "comingsoon"}
VOX_LINK = re.compile(r"^(?:https://egy\.voxcinemas\.com)?/movies/([\w\-]+)/?(?:[#?].*)?$")


def fetch(url):
    r = requests.get(url, timeout=(10, 30), headers=HEADERS)
    r.raise_for_status()
    return r.text


def fetch_vox(url):
    r = cffi.get(url, impersonate="chrome", timeout=30)
    r.raise_for_status()
    return r.text


def probe_vox():
    print("=== VOX PROBE ===")
    for page in ("/movies/whatson", "/movies/comingsoon"):
        html = fetch_vox(VOX_BASE + page)
        soup = BeautifulSoup(html, "html.parser")
        hrefs = [a.get("href", "") for a in soup.find_all("a")]
        movie_hrefs = [h for h in hrefs if VOX_LINK.match(h) and VOX_LINK.match(h).group(1) not in VOX_SKIP]
        showtimes = [h for h in movie_hrefs if "showtimes" in h or "book" in h.lower()]
        slugs = sorted({VOX_LINK.match(h).group(1) for h in movie_hrefs})
        print(f"{page}: {len(slugs)} slugs, {len(showtimes)} showtime/book links")
        for h in sorted(set(showtimes))[:10]:
            print("  link:", h)


def probe_scene():
    print("\n=== SCENE PROBE ===")
    html = fetch("https://cfc.scenecinemas.com/home")
    text_norm = html.replace("\\/", "/")
    slugs = sorted(set(re.findall(r"movie-details/([\w\-]+)\.html", text_norm)))
    print(f"home slugs: {len(slugs)}")

    keywords = ("book tickets", "buy tickets", "showtimes", "now showing", "coming soon", "reserve")
    for slug in slugs[:5]:
        url = f"https://cfc.scenecinemas.com/movie-details/{slug}.html"
        try:
            page_html = fetch(url)
        except Exception as e:
            print(f"  {slug}: ERROR {e}")
            continue
        visible = " ".join(BeautifulSoup(page_html, "html.parser").get_text(" ", strip=True).lower().split())
        hits = {k: visible.count(k) for k in keywords if k in visible}
        print(f"  {slug}: len={len(page_html)} hits={hits}")
        time.sleep(0.5)


if __name__ == "__main__":
    # Set DRY_RUN=1 if you only want to test imports/env without hitting the sites
    if os.environ.get("DRY_RUN") == "1":
        print("DRY_RUN ok")
    else:
        probe_vox()
        probe_scene()
