import requests, json, os, re, sys
from bs4 import BeautifulSoup

TOKEN = os.environ["TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]
HEADERS = {"User-Agent": "Mozilla/5.0"}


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


def fetch(url):
    r = requests.get(url, timeout=20, headers=HEADERS)
    r.raise_for_status()
    return r.text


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


def vox():
    titles, slugs = {}, []
    for page in ("/movies/whatson", "/movies/comingsoon"):
        try:
            soup = BeautifulSoup(fetch(VOX_BASE + page), "html.parser")
        except requests.RequestException as e:
            print("VOX page failed:", page, e)
            continue
        last_title = None
        for el in soup.find_all(["img", "a"]):
            if el.name == "img":
                alt = el.get("alt", "")
                if alt.startswith("Movie poster for "):
                    last_title = alt[len("Movie poster for "):]
            else:
                m = VOX_LINK.match(el.get("href", ""))
                if m and m.group(1) not in VOX_SKIP:
                    slug = m.group(1)
                    slugs.append(slug)
                    if last_title:
                        titles.setdefault(slug, last_title)
                        last_title = None
    return {
        f"{VOX_BASE}/movies/{s}": titles.get(s) or s.replace("-", " ").title()
        for s in slugs
    }


CINEMAS = [
    ("Scene CFC", scene, "seen.json"),
    ("VOX", vox, "seen_vox.json"),
]

failed = False
for label, fn, file in CINEMAS:
    try:
        movies = fn()
    except Exception as e:
        print(label, "error:", e)
        failed = True
        continue

    print(label, "found", len(movies), "movies")
    if not movies:
        failed = True
        continue

    if os.path.exists(file):
        seen = set(json.load(open(file)))
        for href in sorted(movies.keys() - seen):
            if notify(f"🎬 New at {label}: {movies[href]}\n{href}"):
                seen.add(href)  # only mark as seen if the message was sent
    else:
        seen = set(movies)  # first run for this cinema: silent baseline

    json.dump(sorted(seen), open(file, "w"), ensure_ascii=False)

sys.exit(1 if failed else 0)
