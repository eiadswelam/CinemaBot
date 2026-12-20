import json, os, re, sys, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup
from curl_cffi import requests as cffi

TOKEN = os.environ["TOKEN"]
CHAT_ID = os.environ["CHAT_ID"]

# How long one run keeps polling. 0 = a single pass (old behaviour).
LOOP_SECONDS = int(os.environ.get("LOOP_SECONDS") or 0)
INTERVAL = int(os.environ.get("INTERVAL") or 30)            # seconds between passes
SLOW_EVERY = int(os.environ.get("SLOW_EVERY") or 10)        # non-watchlist pages: every Nth pass
FAIL_ALERT_SECONDS = int(os.environ.get("FAIL_ALERT_MINUTES") or 20) * 60
MAX_INDIVIDUAL = 5                                          # more new films than this -> one summary
HEALTH_FILE = "seen_health.json"                            # matches seen*.json so it gets committed
TZ = ZoneInfo("Africa/Cairo")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}


# ---------- helpers ----------

def norm(s):
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def load_watchlist():
    try:
        with open("watchlist.txt", encoding="utf-8") as f:
            return [norm(l) for l in f if l.strip() and not l.lstrip().startswith("#")]
    except FileNotFoundError:
        return []


WATCH = load_watchlist()


def is_priority(name, href):
    hay = norm(f"{name} {href.rstrip('/').rsplit('/', 1)[-1]}")
    return any(k and k in hay for k in WATCH)


def load_json(file, default):
    if not os.path.exists(file):
        return default
    with open(file, "r", encoding="utf-8") as f:
        return json.load(f)


def save_json(file, data):
    tmp = file + ".tmp"  # atomic write: a killed run can't leave a half-written state file
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, sort_keys=isinstance(data, dict))
    os.replace(tmp, file)


def notify(text, tries=3):
    for i in range(tries):
        try:
            r = requests.post(
                f"https://api.telegram.org/bot{TOKEN}/sendMessage",
                data={"chat_id": CHAT_ID, "text": text},
                timeout=20,
            )
            if r.ok:
                return True
            if r.status_code == 429:  # Telegram flood control: wait as told, then retry
                try:
                    wait = r.json().get("parameters", {}).get("retry_after", 5)
                except Exception:
                    wait = 5
                print("Telegram rate limit, waiting", wait)
                time.sleep(min(wait, 30))
                continue
            print("Telegram error:", r.status_code, r.text)
        except requests.RequestException as e:
            print("Telegram error:", e)
        time.sleep(2)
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


# ---------- health: tell me if a source is broken so silence isn't mistaken for "nothing new" ----------

def record(label, ok, detail=""):
    health = load_json(HEALTH_FILE, {})
    before = json.dumps(health, sort_keys=True)
    h = health.get(label, {})
    now = int(time.time())
    if ok:
        if h.get("alerted"):
            notify(f"✅ {label} is working again")
        health.pop(label, None)
    else:
        h.setdefault("since", now)
        if not h.get("alerted") and now - h["since"] >= FAIL_ALERT_SECONDS:
            mins = (now - h["since"]) // 60
            if notify(f"⚠️ {label} has been failing for {mins} min ({detail}). You may miss alerts."):
                h["alerted"] = True
        health[label] = h
    if json.dumps(health, sort_keys=True) != before:
        save_json(HEALTH_FILE, health)


# ---------- alerts ----------

def announce(prefix, new, seen):
    """Send alerts for new {href: name}. Adds an href to `seen` only if its message was delivered."""
    stamp = datetime.now(TZ).strftime("%H:%M")
    items = sorted(new.items(), key=lambda kv: kv[1].lower())
    prio = [kv for kv in items if is_priority(kv[1], kv[0])]
    rest = [kv for kv in items if not is_priority(kv[1], kv[0])]

    for href, name in prio:  # watchlist films always go out individually, first
        if notify(f"🚨 BIG RELEASE\n{prefix}: {name}\n{href}\n🕒 {stamp}"):
            seen.add(href)

    if len(rest) <= MAX_INDIVIDUAL:
        for href, name in rest:
            if notify(f"{prefix}: {name}\n{href}\n🕒 {stamp}"):
                seen.add(href)
        return

    # many at once (site-wide change or a big drop): one digest instead of a flood
    chunks, cur, size = [], [], 0
    for href, name in rest:
        line = f"• {name}\n{href}"
        if size + len(line) > 3500 and cur:
            chunks.append(cur)
            cur, size = [], 0
        cur.append((href, line))
        size += len(line) + 1
    if cur:
        chunks.append(cur)
    for n, ch in enumerate(chunks, 1):
        head = f"{prefix}: {len(rest)} films ({n}/{len(chunks)}) 🕒 {stamp}"
        if notify(head + "\n" + "\n".join(l for _, l in ch)):
            seen.update(h for h, _ in ch)


# ---------- scrapers ----------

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


def _vox_parse(html, booking_only=False):
    soup = BeautifulSoup(html, "html.parser")
    titles, slugs = {}, []
    last_title = None
    for el in soup.find_all(["img", "a"]):
        if el.name == "img":
            alt = el.get("alt", "")
            if alt.startswith("Movie poster for "):
                last_title = alt[len("Movie poster for "):]
        else:
            href = el.get("href", "")
            m = VOX_LINK.match(href)
            if m and m.group(1) not in VOX_SKIP:
                if booking_only and not href.endswith("#showtimes"):
                    continue
                slug = m.group(1)
                slugs.append(slug)
                if last_title:
                    titles.setdefault(slug, last_title)
                    last_title = None
    return {
        f"{VOX_BASE}/movies/{s}": titles.get(s) or s.replace("-", " ").title()
        for s in slugs
    }


def vox():
    movies = {}
    for page in ("/movies/whatson", "/movies/comingsoon"):
        try:
            movies.update(_vox_parse(fetch_vox(VOX_BASE + page)))
        except Exception as e:
            print("VOX page failed:", page, e)
    return movies


def vox_booking():
    """Films on What's On that have a Book (#showtimes) link."""
    return _vox_parse(fetch_vox(VOX_BASE + "/movies/whatson"), booking_only=True)


def page_bookable(href):
    """True / False, or None if the page could not be fetched."""
    try:
        html = fetch(href)
    except Exception as e:
        print("Scene page failed:", href, e)
        return None
    return "book tickets" in BeautifulSoup(html, "html.parser").get_text(" ", strip=True).lower()


def scene_booking(scene_movies, iteration):
    file = "seen_scene_booking.json"
    first = not os.path.exists(file)
    seen = set() if first else set(load_json(file, []))

    # The Scene home page only lists films that already have showtimes. Films seen on it
    # earlier but not bookable yet (coming soon) must still have their own pages polled.
    scene_movies = dict(scene_movies)
    for href in load_json("seen.json", []):
        if href not in scene_movies:
            slug = href.rsplit("/", 1)[-1].removesuffix(".html")
            scene_movies[href] = slug.replace("-", " ").replace("_", " ").title()

    # watchlist films are checked every pass, the rest every SLOW_EVERY passes
    todo = [
        h for h in scene_movies
        if h not in seen and (first or is_priority(scene_movies[h], h) or iteration % SLOW_EVERY == 0)
    ]
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(page_bookable, todo))

    if todo and all(r is None for r in results):
        record("Scene booking", False, "all film pages failed")
        raise RuntimeError("all Scene film pages failed")
    record("Scene booking", True)

    newly = {h: scene_movies[h] for h, r in zip(todo, results) if r}
    if first:
        if not newly:
            raise RuntimeError("no bookable Scene film found, detection may be wrong")
        seen |= set(newly)  # silent baseline
        save_json(file, sorted(seen))
    elif newly:
        announce("🎟️ BOOKING OPEN at Scene CFC", newly, seen)
        save_json(file, sorted(seen))
    print(f"Scene booking: polled {len(todo)} pages, bookable films known: {len(seen)}")


# ---------- one pass ----------

def run_check(label, fn, file, prefix):
    """Returns (movies or None, failed)."""
    try:
        movies = fn()
    except Exception as e:
        print(label, "error:", e)
        record(label, False, str(e)[:80])
        return None, True
    if not movies:
        print(label, "found 0 movies")
        record(label, False, "no movies found")
        return None, True
    record(label, True)
    print(label, "found", len(movies), "movies")

    if os.path.exists(file):
        seen = set(load_json(file, []))
        new = {h: movies[h] for h in movies.keys() - seen}
        if new:
            announce(prefix, new, seen)
            save_json(file, sorted(seen))
    else:
        save_json(file, sorted(movies))  # first run: silent baseline
    return movies, False


def run_pass(iteration):
    failed = False

    # most time-critical first: booking opening
    _, f = run_check("VOX booking", vox_booking, "seen_vox_booking.json", "🎟️ BOOKING OPEN at VOX")
    failed |= f

    scene_movies, f = run_check("Scene CFC", scene, "seen.json", "🎬 New at Scene CFC")
    failed |= f
    if scene_movies:
        try:
            scene_booking(scene_movies, iteration)
        except Exception as e:
            print("Scene booking error:", e)
            failed = True

    _, f = run_check("VOX", vox, "seen_vox.json", "🎬 New film at VOX")
    failed |= f
    return failed


def main():
    start, i = time.time(), 0
    while True:
        failed = run_pass(i)
        i += 1
        if time.time() - start + INTERVAL + 60 > LOOP_SECONDS:
            break
        time.sleep(INTERVAL)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
