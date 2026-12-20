import requests, json, os, sys
from urllib.parse import urljoin
from bs4 import BeautifulSoup

URL = "https://cfc.scenecinemas.com/home"
TOKEN = os.environ["TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]
FILE = "seen.json"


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


r = requests.get(URL, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
r.raise_for_status()
soup = BeautifulSoup(r.text, "html.parser")
print("status:", r.status_code, "length:", len(r.text))
print("title:", soup.title.string if soup.title else None)
print(r.text[:500])
import re

# names from anchor tags when available
names = {}
for a in soup.select('a[href*="movie-details/"]'):
    m = re.search(r"movie-details/([\w\-]+)\.html", a["href"])
    if m:
        n = a.get("title") or a.get_text(strip=True)
        if n:
            names.setdefault(m.group(1), n)

# find every movie URL anywhere in the page (links, JSON, scripts)
text = r.text.replace("\\/", "/")
slugs = set(re.findall(r"movie-details/([\w\-]+)\.html", text))

movies = {}
for slug in slugs:
    href = f"https://cfc.scenecinemas.com/movie-details/{slug}.html"
    movies[href] = names.get(slug) or slug.replace("-", " ").replace("_", " ").title()

if not movies:
    i = text.find("movie")
    print("no movie-details found. sample around first 'movie':", text[max(0, i-200):i+500])

print("لقيت", len(movies), "فيلم")
if not movies:
    sys.exit("مفيش أفلام اتقرأت")

if os.path.exists(FILE):
    seen = set(json.load(open(FILE)))
    for href in sorted(movies.keys() - seen):
        if notify(f"فيلم جديد نزل: {movies[href]}\n{href}"):
            seen.add(href)  # only mark as seen if the message was sent
else:
    seen = set(movies)  # first run: just record the baseline silently

json.dump(sorted(seen), open(FILE, "w"), ensure_ascii=False)
