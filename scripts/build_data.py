"""Build site/data/games.js: every Japanese PlayStation release (PS1-PS5, PSP, Vita) with cover URLs.

Sources (downloaded into .cache/, re-used on later runs; delete .cache to refresh):
  PS1/PS2/PSP  niemasd/GameDB-*         game lists with serial, publisher, genre, date
               xlenore/psx-covers, ps2-covers   covers by serial
               libretro-database + libretro-thumbnails   Redump names -> box art (fallback)
  PS3          GameTDB ps3tdb.xml       list + covers at art.gametdb.com
  Vita/PS4/PS5 English Wikipedia game lists (rows with a JP release date) + article images

Usage:  python scripts/build_data.py
"""
import csv
import hashlib
import html
import io
import json
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / ".cache"
OUT = ROOT / "site" / "data" / "games.js"
UA = "ps-jp-db-builder/1.0 (personal game catalogue)"

csv.field_size_limit(10**8)


# ---------------------------------------------------------------- download helpers
def fetch(url, name=None, binary=False):
    """Download url (cached in .cache/name)."""
    CACHE.mkdir(exist_ok=True)
    path = CACHE / (name or re.sub(r"[^A-Za-z0-9._-]", "_", url)[-150:])
    if not path.exists():
        print("  GET", url, file=sys.stderr)
        headers = {"User-Agent": UA}
        import os
        if url.startswith("https://api.github.com/") and os.environ.get("GITHUB_TOKEN"):
            headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]  # avoids the 60/hour anonymous limit in CI
        req = urllib.request.Request(url, headers=headers)
        for attempt in range(6):
            try:
                with urllib.request.urlopen(req, timeout=120) as r:
                    path.write_bytes(r.read())
                break
            except Exception as e:  # noqa: BLE001
                if attempt == 5:
                    raise
                wait = 5 * (attempt + 1)
                if getattr(e, "code", None) == 429:
                    wait = max(wait * 4, int(e.headers.get("Retry-After") or 0))
                print(f"   retry in {wait}s:", e, file=sys.stderr)
                time.sleep(wait)
        if "wikipedia.org" in url or "redump.org" in url:
            time.sleep(1.5)  # be polite to the Wikipedia API / Redump
    data = path.read_bytes()
    return data if binary else data.decode("utf-8", "replace")


def gh_json(api_path, name):
    return json.loads(fetch("https://api.github.com/" + api_path, name))


def niemasd_tsv(platform):
    rel = gh_json(f"repos/niemasd/GameDB-{platform}/releases/latest", f"niemasd_{platform}_release.json")
    url = next(a["browser_download_url"] for a in rel["assets"] if a["name"] == f"{platform}.data.tsv")
    text = fetch(url, f"niemasd_{platform}.tsv")
    return list(csv.DictReader(io.StringIO(text), delimiter="\t", quoting=csv.QUOTE_NONE))


def gh_tree_paths(repo, sub, branch=None):
    """List file names in one directory of a GitHub repo (non-recursive tree of that folder)."""
    info = gh_json(f"repos/{repo}", f"gh_{repo.replace('/', '_')}.json")
    branch = branch or info["default_branch"]
    sha = None
    tree = gh_json(f"repos/{repo}/git/trees/{branch}", f"gh_{repo.replace('/', '_')}_root.json")
    node = tree
    for part in sub.split("/"):
        sha = next(x["sha"] for x in node["tree"] if x["path"] == part)
        node = gh_json(f"repos/{repo}/git/trees/{sha}", f"gh_{repo.replace('/', '_')}_{sha[:10]}.json")
    return branch, {x["path"] for x in node["tree"] if x["type"] == "blob"}


def redump_dat(platform_file):
    """serial -> Redump name for Japan entries in a libretro-database dat."""
    url = ("https://raw.githubusercontent.com/libretro/libretro-database/master/metadat/redump/"
           + urllib.parse.quote(platform_file))
    text = fetch(url, "dat_" + platform_file.replace(" ", "_"))
    out = {}
    for m in re.finditer(r'game \(\s*name "((?:[^"\\]|\\.)*)"(.*?)\n\)', text, re.S):
        name, body = m.group(1), m.group(2)
        for s in re.findall(r'serial "([^"]+)"', body):
            for one in re.split(r",\s*", s):
                out.setdefault(one.strip().upper(), name)
    return out


class LibretroArt:
    """Resolve a Redump/No-Intro name to a libretro-thumbnails box-art URL."""

    def __init__(self, system):
        self.repo = f"libretro-thumbnails/{system}"
        self.branch, self.files = gh_tree_paths(self.repo, "Named_Boxarts")
        # loose index: "title before first (" -> file, preferring Japanese box art
        self.loose = {}
        for f in sorted(self.files, key=lambda f: ("(Japan" not in f, len(f))):
            self.loose.setdefault(self._key(f), f)

    @staticmethod
    def _key(name):
        return re.sub(r"[^0-9a-z]+", "", name.split(" (")[0].lower())

    def url(self, name):
        if not name:
            return None
        fn = re.sub(r'[&*/:`<>?\\|"]', "_", name) + ".png"
        if fn not in self.files:
            fn = self.loose.get(self._key(re.sub(r'[&*/:`<>?\\|"]', "_", name)))
            if not fn or ("(Japan" in name) != ("(Japan" in fn):
                return None
        return (f"https://raw.githubusercontent.com/{self.repo}/{self.branch}/Named_Boxarts/"
                + urllib.parse.quote(fn))


# ---------------------------------------------------------------- normalising
DISC_RE = re.compile(r"\s*\((?:Disc|Disk|CD)\s*\d+[^)]*\).*$", re.I)
DEMO_RE = re.compile(r"\b(demo|trial|taikenban|sampler|preview|premium disc|tentou|"
                     r"press disc|promo|beta|prototype|kiosk|special disc|bonus disc)\b|体験版", re.I)
DEMO_PREFIX = ("PAPX", "PCPX", "PBPX", "PTPX", "DTL", "KRT", "PCPD", "SCZS")


HAS_JA = re.compile(r"[぀-ヿ一-鿿ｦ-ﾟ]")  # kana or kanji
JA_BY_SERIAL = {}  # serial_key -> Japanese title, filled while loading the lists (GameTDB) and from Redump


def serial_key(s):
    return re.sub(r"[^0-9A-Z]", "", (s or "").upper())


def clean(v):
    v = (v or "").strip()
    return "" if v in ("N/A", "None", "-", "—") else v


def base_title(t):
    t = DISC_RE.sub("", t).strip()
    return t


# budget / reprint lines: "PlayStation the Best", "PSone Books", "Konami the Best", "Best Price", "Reprint", ...
REISSUE_LABEL = re.compile(
    r"\b(?:the best|best (?:hits?|hit selection|price|collection|selection|choice|edition|version|buy|of (?:the )?best)"
    r"|ps ?one books|reprint|mega hits|ultimate hits|superlite|value \d+|magical 1500|\d{4} (?:series|collection|selection)"
    r"|aquaprice|new price|price (?:version|revision)|teiban|takaramono|library|rockstar classics"
    r"|platinum|greatest hits)\b", re.I)


def strip_reissue(t):
    """'Armored Core 2: PlayStation 2 the Best' -> ('Armored Core 2', True)."""
    found = False

    def drop(m):
        nonlocal found
        if REISSUE_LABEL.search(m.group(0)) or re.search(r"\b(?:best|selection|collection)\b", m.group(0), re.I):
            found = True
            return ""
        return m.group(0)

    t2 = re.sub(r"\s*[\(\[][^)\]]*[\)\]]", drop, t)
    # trailing ": Label" / " - Label" (only short labels, so real subtitles are kept)
    m = re.search(r"\s*(?::|\s[-–])\s*([^:]{3,45})$", t2)
    if m and REISSUE_LABEL.search(m.group(1)) and len(m.group(1).split()) <= 6:
        t2, found = t2[:m.start()], True
    return (re.sub(r"\s+", " ", t2).strip(" :-") or t), found


def group_key(platform, title, demo):
    t = strip_reissue(base_title(title))[0].lower()
    t = re.sub(r"ou|oo", "o", re.sub(r"uu", "u", t))  # Shougi/Shogi, Koushien/Koshien
    t = re.sub(r"\([^)]*\)|\[[^]]*\]", "", t)
    t = re.sub(r"[^0-9a-z぀-ヿ一-鿿]+", "", t)
    return f"{platform}|{t}|{int(demo)}"


def norm_date(d):
    d = clean(d)
    m = re.match(r"(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?", d)
    if not m:
        return ""
    return "-".join(x for x in m.groups() if x)


class Catalogue:
    def __init__(self):
        self.groups = {}

    def add(self, platform, title, serial="", date="", publisher="", developer="", genre="",
            img=None, demo=None, link=None, aka=None):
        title = title.strip()
        if not title:
            return
        if demo is None:
            demo = bool(DEMO_RE.search(title)) or serial.upper().startswith(DEMO_PREFIX)
        key = group_key(platform, title, demo)
        g = self.groups.get(key)
        if g is None:
            g = self.groups[key] = {"p": platform, "t": strip_reissue(base_title(title))[0], "ed": [], "demo": demo,
                                    "pub": "", "dev": "", "g": "", "img": None, "link": link}
        g["ed"].append({"s": serial, "d": norm_date(date), "t": title, "img": img})
        for k, v in (("pub", publisher), ("dev", developer), ("g", genre)):
            if not g[k] and clean(v):
                g[k] = clean(v)
        if not g["img"] and img:
            g["img"] = img
        if not g.get("link") and link:
            g["link"] = link
        if aka:
            g.setdefault("aka", [])
            g["aka"] += [a for a in aka if a not in g["aka"] and a != g["t"]]

    def export(self):
        out = []
        for g in self.groups.values():
            eds = sorted(g["ed"], key=lambda e: (e["d"] or "9999", e["s"]))
            # collapse discs of the same edition (same date + same base title) into one row
            seen, rows = {}, []
            for e in eds:
                k = (e["d"], base_title(e["t"]))
                if k in seen:
                    if e["s"]:
                        seen[k]["s"] = (seen[k]["s"] + ", " + e["s"]).strip(", ")
                    seen[k]["n"] += 1
                    seen[k]["img"] = seen[k]["img"] or e["img"]
                    continue
                r = {"s": e["s"], "d": e["d"], "t": base_title(e["t"]), "n": 1,
                     "re": int(strip_reissue(base_title(e["t"]))[1]), "img": e["img"]}
                seen[k] = r
                rows.append(r)
            orig = [r for r in rows if not r["re"] and r["d"]] or [r for r in rows if r["d"]]
            if orig:
                months = lambda d: int(d[:4]) * 12 + int(d[5:7] or 1) if len(d) >= 7 else int(d[:4]) * 12  # noqa: E731
                for r in rows:
                    if not r["re"] and r["d"] and months(r["d"]) - months(orig[0]["d"]) >= 6:
                        r["re"] = 1
            rec = {"p": g["p"], "t": g["t"], "d": orig[0]["d"] if orig else ""}
            first_img = next((r["img"] for r in rows if not r["re"] and r["img"]), None)
            if first_img:  # card shows the original release's cover, not a reissue's
                g["img"] = first_img
            for k in ("pub", "dev", "g", "img", "link", "aka"):
                if g.get(k):
                    rec[k] = g[k]
            if g["demo"]:
                rec["demo"] = 1
            rec["ed"] = [{k: v for k, v in r.items() if v and not (k == "n" and v == 1)} for r in rows]
            out.append(rec)
        return out


# ---------------------------------------------------------------- PS1 / PS2
def build_disc_platform(cat, platform, gamedb, cover_repo, dat_file, libretro_system):
    print(f"{platform}: loading", file=sys.stderr)
    rows = [r for r in niemasd_tsv(gamedb) if r.get("region") == "NTSC-J"]
    branch, covers = gh_tree_paths(cover_repo, "covers/default")
    names = redump_dat(dat_file)
    art = LibretroArt(libretro_system)
    n_img = 0
    for r in rows:
        serial = clean(r.get("serial")) or r["ID"]
        img = None
        if f"{serial}.jpg" in covers:
            img = f"https://raw.githubusercontent.com/{cover_repo}/{branch}/covers/default/{serial}.jpg"
        else:
            rn = clean(r.get("release_name")) or names.get(serial.upper())
            img = art.url(rn)
        n_img += bool(img)
        # the Redump/release name often carries "(Trial Edition)", "(Demo)" etc. that the title lacks
        rel = clean(r.get("release_name")) or names.get(serial.upper(), "")
        demo = bool(DEMO_RE.search(r["title"]) or DEMO_RE.search(rel) or re.search(r"\((?:Trial|Taikenban)", rel)
                    or serial.upper().startswith(DEMO_PREFIX))
        cat.add(platform, r["title"], serial, r.get("release_date"), r.get("publisher"),
                r.get("developer"), r.get("genre"), img, demo=demo)
    print(f"{platform}: {len(rows)} discs, {n_img} with cover", file=sys.stderr)


# ---------------------------------------------------------------- PSP
def build_psp(cat):
    print("PSP: loading", file=sys.stderr)
    rows = [r for r in niemasd_tsv("PSP") if r.get("region") == "NTSC-J"]
    names = redump_dat("Sony - PlayStation Portable.dat")
    art = LibretroArt("Sony_-_PlayStation_Portable")
    seen_serials = set()
    n_img = 0
    for r in rows:
        serial = clean(r.get("serial")) or r["ID"]
        # PSN ids are sometimes concatenated with the UMD id ("NPJH-50006ULJM-05533")
        parts = re.findall(r"[A-Z]{4}-\d{5}", serial) or [serial]
        seen_serials.update(parts)
        rn = next((names[p] for p in parts if p in names), None)
        img = art.url(rn)
        title = r["title"].split(" / ")[0]
        n_img += bool(img)
        cat.add("PSP", title, parts[-1], r.get("release_date"), r.get("publisher"), img=img)
    # Redump Japan entries not in GameDB
    extra = 0
    for serial, name in names.items():
        if "(Japan" in name and serial not in seen_serials:
            title = re.sub(r"\s*\((?:Japan|Asia|En|Ja|Rev \d+|v[\d.]+)[^)]*\)", "", name).strip()
            cat.add("PSP", title, serial, img=art.url(name))
            extra += 1
    print(f"PSP: {len(rows)} GameDB rows (+{extra} Redump), {n_img} with cover", file=sys.stderr)


# ---------------------------------------------------------------- PS3 (GameTDB)
def build_ps3(cat):
    print("PS3: loading", file=sys.stderr)
    z = zipfile.ZipFile(io.BytesIO(fetch("https://www.gametdb.com/ps3tdb.zip", "ps3tdb.zip", binary=True)))
    root = ET.fromstring(z.read("ps3tdb.xml"))
    n = 0
    for g in root.iter("game"):
        if (g.findtext("region") or "") != "NTSC-J":
            continue
        gid = g.findtext("id") or ""
        title = None
        for loc in g.findall("locale"):
            if loc.get("lang") == "JA" and loc.findtext("title"):
                title = loc.findtext("title")
        if title and HAS_JA.search(title):
            JA_BY_SERIAL.setdefault(serial_key(gid), title)
        en = next((l.findtext("title") for l in g.findall("locale") if l.get("lang") == "EN"), None)
        title = en or title or g.get("name", "")
        title = re.sub(r"\s*\((?:Japan|JA|EN|Asia)[^)]*\)\s*$", "", title)
        dt = g.find("date")
        date = ""
        if dt is not None and dt.get("year"):
            date = dt.get("year")
            if dt.get("month"):
                date += f"-{int(dt.get('month')):02d}"
                if dt.get("day"):
                    date += f"-{int(dt.get('day')):02d}"
        genre = g.findtext("genre") or ""
        cat.add("PS3", title, gid, date, g.findtext("publisher") or "", g.findtext("developer") or "",
                genre.replace(",", ", "), f"https://art.gametdb.com/ps3/cover/JA/{gid}.jpg",
                link=f"https://www.gametdb.com/PS3/{gid}")
        n += 1
    print(f"PS3: {n} entries", file=sys.stderr)


# ---------------------------------------------------------------- Vita / PS4 / PS5 (Wikipedia)
class TableParser(HTMLParser):
    """Extract wikitables as row grids with rowspan/colspan expanded. Cell = (text, first_href, is_th)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables, self.stack = [], []
        self.cell = None
        self.skip = 0

    def handle_starttag(self, tag, a):
        a = dict(a)
        if tag == "table":
            self.stack.append({"rows": [], "wiki": "wikitable" in (a.get("class") or "")})
        elif not self.stack:
            return
        elif tag == "tr":
            self.stack[-1]["rows"].append([])
        elif tag in ("td", "th") and self.stack[-1]["rows"] is not None:
            self.cell = {"text": "", "href": None, "th": tag == "th",
                         "rs": int(re.sub(r"\D", "", a.get("rowspan", "1")) or 1),
                         "cs": int(re.sub(r"\D", "", a.get("colspan", "1")) or 1)}
        elif tag in ("sup", "style", "script") or (tag == "span" and "sortkey" in (a.get("class") or "")):
            self.skip += 1
        elif tag == "a" and self.cell is not None and not self.skip and self.cell["href"] is None:
            self.cell["href"] = a.get("href")
        elif tag == "br" and self.cell is not None:
            self.cell["text"] += " / "
        elif tag == "li" and self.cell is not None and self.cell["text"].strip():
            self.cell["text"] += ", "

    def handle_endtag(self, tag):
        if tag == "table" and self.stack:
            t = self.stack.pop()
            if t["wiki"]:
                self.tables.append(t["rows"])
        elif tag in ("td", "th") and self.cell is not None and self.stack:
            if self.stack[-1]["rows"]:
                self.stack[-1]["rows"][-1].append(self.cell)
            self.cell = None
        elif tag in ("sup", "style", "script") or (tag == "span" and self.skip):
            self.skip = max(0, self.skip - 1)

    def handle_data(self, d):
        if self.cell is not None and not self.skip:
            self.cell["text"] += d


def expand(rows):
    grid, carry = [], {}
    for raw in rows:
        out, col, it = [], 0, iter(raw)
        cell = next(it, None)
        while cell is not None or col in carry:
            if col in carry:
                c, left = carry[col]
                out.append(c)
                if left <= 1:
                    del carry[col]
                else:
                    carry[col] = (c, left - 1)
                col += 1
                continue
            for _ in range(cell["cs"]):
                out.append(cell)
                if cell["rs"] > 1:
                    carry[col] = (cell, cell["rs"] - 1)
                col += 1
            cell = next(it, None)
        grid.append(out)
    return grid


MONTHS = {m: i for i, m in enumerate(
    "january february march april may june july august september october november december".split(), 1)}


def parse_wp_date(s):
    s = re.sub(r"\s+", " ", s).strip()
    if not s or re.search(r"unreleased|tba|tbd|cancel|n/a|^[-–—]$|unknown", s, re.I):
        return None
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return m.group(0)
    m = re.search(r"([A-Za-z]+)\s+(\d{1,2}),\s*(\d{4})", s) or re.search(r"(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})", s)
    if m:
        a, b, y = m.groups()
        mon, day = (a, b) if a[0].isalpha() else (b, a)
        mi = MONTHS.get(mon.lower()) or next((v for k, v in MONTHS.items() if k.startswith(mon.lower()[:3])), None)
        if mi:
            return f"{y}-{mi:02d}-{int(day):02d}"
    m = re.search(r"([A-Za-z]+)\s+(\d{4})", s)
    if m and m.group(1).lower()[:3] in [k[:3] for k in MONTHS]:
        mi = next(v for k, v in MONTHS.items() if k.startswith(m.group(1).lower()[:3]))
        return f"{m.group(2)}-{mi:02d}"
    m = re.search(r"\b(19|20)\d{2}\b", s)
    return m.group(0) if m else ""  # "" = released, date unknown


def wp_parse(page):
    url = ("https://en.wikipedia.org/w/api.php?action=parse&format=json&formatversion=2&prop=text&redirects=1&page="
           + urllib.parse.quote(page))
    data = json.loads(fetch(url, "wp_" + re.sub(r"\W", "_", page) + ".json"))
    if "error" in data:
        print("  !!", page, data["error"].get("info"), file=sys.stderr)
        return ""
    return data["parse"]["text"]


def wp_rows(page):
    p = TableParser()
    p.feed(wp_parse(page))
    for rows in p.tables:
        grid = expand(rows)
        head = [r for r in grid if r and all(c["th"] for c in r)]
        if not head:
            continue
        ncol = max(len(r) for r in head)
        labels = [" ".join(re.sub(r"\s+", " ", r[i]["text"]).strip() for r in head if i < len(r)).lower()
                  for i in range(ncol)]
        jp = next((i for i, l in enumerate(labels) if re.search(r"\b(jp|japan)\b", l)), None)
        if jp is None:
            continue
        col = lambda *keys: next((i for i, l in enumerate(labels) if any(k in l for k in keys)), None)  # noqa: E731
        ci = {"t": col("title") or 0, "g": col("genre"), "dev": col("developer"), "pub": col("publisher")}
        for r in grid:
            if r in head or len(r) <= jp:
                continue
            title_cell = r[ci["t"]]
            yield {
                "t": re.sub(r"\s+", " ", title_cell["text"]).strip(" /"),
                "href": title_cell["href"],
                "jp": parse_wp_date(r[jp]["text"]),
                **{k: re.sub(r"\s+", " ", r[i]["text"]).strip(" /") for k, i in ci.items()
                   if k != "t" and i is not None and i < len(r)},
            }


def wp_images(titles):
    """Article title -> thumbnail URL (any licence: game infobox covers are non-free)."""
    out, titles = {}, sorted(set(titles))
    for i in range(0, len(titles), 50):
        chunk = titles[i:i + 50]
        q = urllib.parse.urlencode({
            "action": "query", "format": "json", "formatversion": 2, "redirects": 1,
            "prop": "pageimages", "piprop": "thumbnail", "pithumbsize": 400, "pilicense": "any",
            "titles": "|".join(chunk)})
        data = json.loads(fetch("https://en.wikipedia.org/w/api.php?" + q, "wpimg_" + hashlib.md5("|".join(chunk).encode()).hexdigest()[:16] + ".json"))
        qd = data.get("query", {})
        alias = {}
        for kind in ("normalized", "redirects"):
            for n in qd.get(kind, []):
                alias[n["from"]] = n["to"]
        found = {pg["title"]: pg["thumbnail"]["source"] for pg in qd.get("pages", []) if "thumbnail" in pg}
        for t in chunk:
            r = t
            for _ in range(3):
                r = alias.get(r, r)
            if r in found:
                out[t] = found[r]
    return out


WP_PAGES = {
    "Vita": ["List of PlayStation Vita games (A–D)", "List of PlayStation Vita games (E–H)",
             "List of PlayStation Vita games (I–L)", "List of PlayStation Vita games (M–O)",
             "List of PlayStation Vita games (P–R)", "List of PlayStation Vita games (S)",
             "List of PlayStation Vita games (T–V)", "List of PlayStation Vita games (W–Z)"],
    "PS4": ["List of PlayStation 4 games (A–L)", "List of PlayStation 4 games (M–Z)"],
    "PS5": ["List of PlayStation 5 games"],
}


def build_wikipedia(cat):
    for platform, pages in WP_PAGES.items():
        rows = []
        for page in pages:
            got = [r for r in wp_rows(page) if r["jp"] is not None and r["t"]]
            print(f"{platform}: {page}: {len(got)} JP rows", file=sys.stderr)
            rows += got
        arts = {}
        for r in rows:
            h = r["href"] or ""
            if h.startswith("/wiki/") and "#" not in h and ":" not in h[6:]:
                arts[id(r)] = urllib.parse.unquote(h[6:]).replace("_", " ")
        imgs = wp_images(arts.values())
        n_img = 0
        for r in rows:
            a = arts.get(id(r))
            img = imgs.get(a) if a else None
            n_img += bool(img)
            link = "https://en.wikipedia.org/wiki/" + urllib.parse.quote(a.replace(" ", "_")) if a else None
            t = re.sub(r"\s*\[(?:ja|jp)\]", "", r["t"])
            names = [x.strip(" •") for x in t.split(" / ") if x.strip(" •")]
            if not names:
                continue
            cat.add(platform, names[0], "", r["jp"], r.get("pub", ""), r.get("dev", ""), r.get("g", ""),
                    img, demo=False, link=link, aka=names[1:])
        print(f"{platform}: {len(rows)} JP games, {n_img} with image", file=sys.stderr)


# ---------------------------------------------------------------- IGDB enrichment
IGDB_PLATFORMS = {"PS1": 7, "PS2": 8, "PSP": 38, "PS3": 9, "Vita": 46, "PS4": 48, "PS5": 167}
IGDB_ADD_MISSING = {"PS3", "Vita", "PS4", "PS5"}  # base lists for these are incomplete
IGDB_GAME_TYPES = {0, 4, 8, 9, 10, 11}  # main, standalone exp., remake, remaster, expanded, port
IGDB_JAPAN_RELEASE = 5   # release_date_regions: japan
IGDB_JAPAN_LOCALE = 3    # regions: ja-JP (game_localizations)
IGDB_IMG = "https://images.igdb.com/igdb/image/upload/t_cover_big/{}.jpg"
ROMAN = {"i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8",
         "ix": "9", "x": "10", "xi": "11", "xii": "12", "xiii": "13"}


def load_env():
    env = dict()
    f = ROOT / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"\'')
    import os
    env.update({k: v for k, v in os.environ.items() if k.startswith("IGDB_")})
    return env


def title_keys(t):
    """Loose match keys for a title: accents/punctuation dropped, roman numerals -> digits."""
    import unicodedata
    t = unicodedata.normalize("NFKC", t or "")
    t = "".join(c for c in unicodedata.normalize("NFKD", t) if not unicodedata.combining(c)).lower()
    t = t.replace("&", " and ").replace("ō", "o").replace("ū", "u")
    t = re.sub(r"\([^)]*\)|\[[^]]*\]", " ", t)
    words = re.findall(r"[0-9a-z]+|[぀-ヿ一-鿿ｦ-ﾟ]+", t)
    if not words:
        return set()
    k1 = "".join(words)
    k2 = "".join(ROMAN.get(w, w) for w in words)
    # romanisation variants: Koushien/Koshien, Shougi/Shogi, "Colin McRae: The Rally" / "Colin McRae Rally"
    k3 = re.sub(r"ou|oo", "o", re.sub(r"uu", "u", "".join(ROMAN.get(w, w) for w in words if w != "the")))
    keys = {k1, k2, k3}
    # "Title: Subtitle" and "Title - Subtitle" spelled with/without "the"
    keys |= {k.removeprefix("the") for k in keys}
    return {k for k in keys if len(k) >= 2}


class IGDB:
    def __init__(self, cid, secret):
        self.cid = cid
        q = urllib.parse.urlencode({"client_id": cid, "client_secret": secret, "grant_type": "client_credentials"})
        req = urllib.request.Request("https://id.twitch.tv/oauth2/token?" + q, method="POST", headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as r:
            self.token = json.load(r)["access_token"]

    def query(self, endpoint, body):
        req = urllib.request.Request(f"https://api.igdb.com/v4/{endpoint}", data=body.encode(), method="POST",
                                     headers={"Client-ID": self.cid, "Authorization": f"Bearer {self.token}",
                                              "User-Agent": UA, "Accept": "application/json"})
        for attempt in range(6):
            try:
                with urllib.request.urlopen(req, timeout=120) as r:
                    time.sleep(0.27)  # API limit: 4 requests/second
                    return json.load(r)
            except urllib.error.HTTPError as e:
                if e.code != 429 or attempt == 5:
                    raise
                time.sleep(2 * (attempt + 1))

    def platform_games(self, pid):
        """All IGDB games on a platform (cached per platform)."""
        path = CACHE / f"igdb_v2_platform_{pid}.json"
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        fields = ("name,slug,url,first_release_date,alternative_names.name,alternative_names.comment,"
                  "cover.image_id,game_localizations.name,game_localizations.region,"
                  "game_localizations.cover.image_id,involved_companies.company.name,"
                  "involved_companies.publisher,involved_companies.developer,genres.name,"
                  "release_dates.date,release_dates.platform,release_dates.release_region,"
                  "game_type,version_parent,parent_game")
        out, last = [], 0
        while True:
            batch = self.query("games", f"fields {fields}; where platforms = ({pid}) & id > {last}; "
                                        f"sort id asc; limit 500;")
            out += batch
            print(f"  IGDB platform {pid}: {len(out)} games", file=sys.stderr)
            if len(batch) < 500:
                break
            last = batch[-1]["id"]
        path.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        return out

    def lineage(self, ids):
        """id -> (game_type, parent_game, version_parent) for games not on our platforms (cached)."""
        path = CACHE / "igdb_lineage.json"
        known = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        todo = sorted(i for i in ids if str(i) not in known)
        for i in range(0, len(todo), 500):
            chunk = todo[i:i + 500]
            for g in self.query("games", f"fields game_type,parent_game,version_parent; "
                                         f"where id = ({','.join(map(str, chunk))}); limit 500;"):
                known[str(g["id"])] = [g.get("game_type", 0), g.get("parent_game"), g.get("version_parent")]
            for c in chunk:
                known.setdefault(str(c), [0, None, None])
        path.write_text(json.dumps(known), encoding="utf-8")
        return {int(k): v for k, v in known.items()}


def igdb_info(g, pid):
    """Pull the fields we use out of one IGDB game record, preferring Japanese data."""
    loc = next((l for l in g.get("game_localizations", []) if l.get("region") == IGDB_JAPAN_LOCALE), None)
    ja = loc.get("name") if loc else None
    if not ja:
        ja = next((a["name"] for a in g.get("alternative_names", [])
                   if "japanese" in (a.get("comment") or "").lower()
                   and re.search(r"[぀-ヿ一-鿿]", a.get("name", ""))), None)
    jp_dates = sorted(r["date"] for r in g.get("release_dates", [])
                      if r.get("platform") == pid and r.get("release_region") == IGDB_JAPAN_RELEASE and r.get("date"))
    cover_ja = (loc or {}).get("cover", {}).get("image_id")
    cover = cover_ja or (g.get("cover") or {}).get("image_id")
    companies = g.get("involved_companies", [])
    return {
        "ja": ja,
        "jp_date": time.strftime("%Y-%m-%d", time.gmtime(jp_dates[0])) if jp_dates else "",
        "img": IGDB_IMG.format(cover) if cover else None,
        "img_is_ja": bool(cover_ja),
        # earliest Japanese release per platform (all platforms this IGDB game is on)
        "jpd": {plat: time.strftime("%Y-%m-%d", time.gmtime(min(ds))) for plat, ds in (
            (pn, [r["date"] for r in g.get("release_dates", []) if r.get("platform") == pp
                  and r.get("release_region") == IGDB_JAPAN_RELEASE and r.get("date")])
            for pn, pp in IGDB_PLATFORMS.items()) if ds},
        "pub": ", ".join(c["company"]["name"] for c in companies if c.get("publisher") and c.get("company")),
        "dev": ", ".join(c["company"]["name"] for c in companies if c.get("developer") and c.get("company")),
        "g": ", ".join(x["name"] for x in g.get("genres", [])),
        "url": g.get("url"),
        "names": [g.get("name", "")] + [a.get("name", "") for a in g.get("alternative_names", [])]
                 + [l.get("name", "") for l in g.get("game_localizations", [])],
    }


def enrich_with_igdb(games):
    env = load_env()
    if not env.get("IGDB_CLIENT_ID") or not env.get("IGDB_CLIENT_SECRET"):
        print("IGDB: no credentials in .env / environment, skipping", file=sys.stderr)
        return games
    api = IGDB(env["IGDB_CLIENT_ID"], env["IGDB_CLIENT_SECRET"])
    raws = {plat: api.platform_games(pid) for plat, pid in IGDB_PLATFORMS.items()}
    # lineage: ports (game_type 11) and editions point back to the game they re-release
    meta = {g["id"]: [g.get("game_type", 0), g.get("parent_game"), g.get("version_parent")]
            for raw in raws.values() for g in raw}
    for _ in range(4):
        missing = {x for m in meta.values() for x in (m[1], m[2]) if x and x not in meta}
        if not missing:
            break
        meta.update(api.lineage(missing))

    def root(i):
        for _ in range(6):
            gtype, parent, vparent = meta.get(i, [0, None, None])
            if vparent:
                i = vparent
            elif gtype == 11 and parent:
                i = parent
            else:
                break
        return i

    added = []
    for plat, pid in IGDB_PLATFORMS.items():
        raw = raws[plat]
        infos = {g["id"]: igdb_info(g, pid) for g in raw}
        # key -> igdb ids; prefer games that actually have a Japanese release on this platform
        index = {}
        for g in sorted(raw, key=lambda g: (g.get("game_type", 0) not in IGDB_GAME_TYPES, not infos[g["id"]]["jp_date"],
                                            g.get("version_parent") is not None, g["id"])):
            for k in title_keys(g.get("name", "")):  # main titles first ...
                index.setdefault(k, g["id"])
        for g in sorted(raw, key=lambda g: (g.get("game_type", 0) not in IGDB_GAME_TYPES, not infos[g["id"]]["jp_date"],
                                            g.get("version_parent") is not None, g["id"])):
            for n in infos[g["id"]]["names"][1:]:  # ... then alternative / localized names
                for k in title_keys(n):
                    index.setdefault(k, g["id"])
        mine = [g for g in games if g["p"] == plat]
        used, n_match, n_img, have_keys = set(), 0, 0, set()
        for rec in mine:
            cands = [rec["t"], *(rec.get("aka") or []), *(e.get("t", "") for e in rec.get("ed", []))]
            have_keys |= {k for c in cands for k in title_keys(c)}
            gid = next((index[k] for c in cands for k in title_keys(c) if k in index), None)
            if gid is None:
                continue
            used.add(gid)
            rec["_iid"] = root(gid)
            n_match += 1
            info = infos[gid]
            rec["_jpd"] = info["jpd"]
            if info["ja"] and info["ja"] != rec["t"]:
                rec["ja"] = info["ja"]
            # disc-based platforms already have Japanese scans; newer ones mostly Western Wikipedia art
            if info["img"] and (not rec.get("img") or (info["img_is_ja"] and plat in IGDB_ADD_MISSING)):
                n_img += not rec.get("img")
                if rec.get("img"):
                    rec["alt"] = rec["img"]
                rec["img"] = info["img"]
            elif info["img"] and rec.get("img") != info["img"]:
                rec["alt"] = info["img"]  # fallback if the primary cover fails to load
            if not rec.get("d") or (len(rec["d"]) < 10 and info["jp_date"]):
                rec["d"] = info["jp_date"] or rec.get("d", "")
                if rec.get("ed") and not rec["ed"][0].get("d") and info["jp_date"]:
                    rec["ed"][0]["d"] = info["jp_date"]
            for k in ("pub", "dev", "g"):
                if not rec.get(k) and info[k]:
                    rec[k] = info[k]
            if info["url"]:
                rec["igdb"] = info["url"]
        n_add = 0
        if plat in IGDB_ADD_MISSING:
            for g in raw:
                info = infos[g["id"]]
                if (g["id"] in used or not info["jp_date"] or g.get("version_parent")
                        or g.get("game_type", 0) not in IGDB_GAME_TYPES
                        or any(k in have_keys for n in info["names"] for k in title_keys(n))):
                    continue
                for n in info["names"]:
                    have_keys |= title_keys(n)  # avoid adding the same game twice
                rec = {"p": plat, "t": g["name"], "d": info["jp_date"], "src": "igdb", "_iid": root(g["id"]), "_jpd": info["jpd"]}
                for k in ("ja", "pub", "dev", "g", "img"):
                    if info[k]:
                        rec[k] = info[k]
                if info["url"]:
                    rec["igdb"] = info["url"]
                rec["ed"] = [{"d": info["jp_date"], "t": g["name"]}]
                added.append(rec)
                n_add += 1
        print(f"IGDB {plat}: {len(raw)} on IGDB, matched {n_match}/{len(mine)}, +{n_img} covers, +{n_add} new games",
              file=sys.stderr)
    return games + added


# ---------------------------------------------------------------- Japanese titles for games IGDB had none for
REDUMP_SYSTEMS = {"psx": "PS1", "ps2": "PS2", "psp": "PSP", "ps3": "PS3"}


def ja_clean(t):
    """Full-width letters/digits/spaces -> normal ones, so shop searches match; kana and kanji are kept."""
    import unicodedata
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", html.unescape(t))).strip()


def redump_ja(system):
    """Read Redump's Japan disc list (100 per page): serial -> Japanese title ("foreign title").
    Its pager counts every disc of the system, not just Japan's, so read until a page is not full."""
    """Read Redump's Japan disc list (100 per page).
    Returns ({serial_key: Japanese title}, {romaji title key: {Japanese titles}}).
    Its pager counts every disc of the system, not just Japan's, so read until a page is not full."""
    url = f"http://redump.org/discs/system/{system}/region/J/"
    by_serial, by_key, pages = {}, {}, 0
    for p in range(1, 500):
        rows = fetch(url + (f"?page={p}" if p > 1 else ""), f"redump_{system}_{p}.html").split("<tr>")[1:]
        pages += 1
        for serials, romaji, ja in redump_rows(rows):
            for s in serials:
                by_serial.setdefault(s, ja)
            for k in title_keys(romaji):
                by_key.setdefault(k, set()).add(ja)
        if len(rows) < 100:
            break
    print(f"Redump {system}: {pages} pages, {len(by_serial)} serials with a Japanese title", file=sys.stderr)
    return by_serial, by_key


def redump_rows(rows):
    """Table rows of one Redump list page -> [(serial keys, romaji title, Japanese title)]."""
    out = []
    for row in rows:
        m = re.search(r'<a href="/disc/\d+/">(.*?)<br /><span class="small">(.*?)</span>', row)
        cells = re.findall(r"<td([^>]*)>(.*?)</td>", row, re.S)
        if not m or len(cells) < 7:
            continue
        ja = ja_clean(m.group(2))
        if not HAS_JA.search(ja):
            continue
        attrs, text = cells[6]  # Serial column; several serials are listed in its tooltip
        serials = re.search(r'title="([^"]+)"', attrs)
        keys = [k for s in re.split(r",\s*", serials.group(1) if serials else text) if (k := serial_key(s))]
        out.append((keys, html.unescape(m.group(1)), ja))
    return out


def wp_ja_titles(titles):
    """English Wikipedia article -> (article it resolves to after redirects, title of its Japanese counterpart)."""
    out, titles = {}, sorted(set(titles))
    for i in range(0, len(titles), 50):
        chunk = titles[i:i + 50]
        q = urllib.parse.urlencode({
            "action": "query", "format": "json", "formatversion": 2, "redirects": 1,
            "prop": "langlinks", "lllang": "ja", "lllimit": "max", "titles": "|".join(chunk)})
        data = json.loads(fetch("https://en.wikipedia.org/w/api.php?" + q,
                                "wpja_" + hashlib.md5("|".join(chunk).encode()).hexdigest()[:16] + ".json"))
        qd = data.get("query", {})
        alias = {n["from"]: n["to"] for kind in ("normalized", "redirects") for n in qd.get(kind, [])}
        found = {pg["title"]: pg["langlinks"][0]["title"] for pg in qd.get("pages", []) if pg.get("langlinks")}
        for t in chunk:
            r = t
            for _ in range(3):
                r = alias.get(r, r)
            if r in found:
                out[t] = (r, found[r])
    return out


def wikidata_ja_by_igdb():
    """IGDB slug -> Japanese label of the Wikidata item with that IGDB game ID (P5794): one query."""
    q = 'SELECT ?igdb ?ja WHERE { ?item wdt:P5794 ?igdb; rdfs:label ?ja. FILTER(LANG(?ja) = "ja") }'
    data = json.loads(fetch("https://query.wikidata.org/sparql?" + urllib.parse.urlencode({"query": q, "format": "json"}),
                            "wikidata_igdb_ja.json"))
    out = {}
    for b in data["results"]["bindings"]:
        ja = b["ja"]["value"]
        if HAS_JA.search(ja):
            out.setdefault(b["igdb"]["value"], ja)
    return out


def add_japanese_titles(games):
    """Fill in "ja" where IGDB had no Japanese title: by disc serial (Redump, GameTDB), then by Redump's
    romanised title, then via Wikipedia."""
    by_key = {}  # platform -> romaji title key -> {Japanese titles}
    for system, plat in REDUMP_SYSTEMS.items():
        serials, by_key[plat] = redump_ja(system)
        for k, v in serials.items():
            JA_BY_SERIAL.setdefault(k, v)
    n_serial = n_title = n_wp = 0
    for g in games:
        if g.get("ja"):
            continue
        # original release first, then re-releases (whose serials can belong to another platform)
        for e in sorted(g.get("ed", []), key=lambda e: bool(e.get("re"))):
            ja = next((JA_BY_SERIAL[k] for s in re.split(r",\s*", e.get("s") or "")
                       if (k := serial_key(s)) in JA_BY_SERIAL), None)
            if ja:
                g["ja"] = ja
                n_serial += 1
                break
        else:
            # no serial on Redump (digital, Korean or reprint serials): same romaji title, if unambiguous
            index = by_key.get(g["p"], {})
            for name in [g["t"], *(g.get("aka") or [])]:
                found = {j for k in title_keys(name) for j in index.get(k, ())}
                if len(found) == 1:
                    g["ja"] = found.pop()
                    n_title += 1
                    break
    # the IGDB game we matched, looked up on Wikidata
    n_wd = 0
    wd = wikidata_ja_by_igdb()
    for g in games:
        slug = (g.get("igdb") or "").rstrip("/").rsplit("/games/", 1)[-1]
        if not g.get("ja") and g.get("igdb") and slug in wd:
            g["ja"] = wd[slug]
            n_wd += 1
    # Vita/PS4/PS5 lists come from English Wikipedia: follow the article to its Japanese counterpart
    arts = {}
    for g in games:
        link = g.get("link") or ""
        if not g.get("ja") and link.startswith("https://en.wikipedia.org/wiki/"):
            arts[id(g)] = urllib.parse.unquote(link.rsplit("/wiki/", 1)[1]).replace("_", " ")
    found = wp_ja_titles(arts.values())
    for g in games:
        if id(g) not in arts or arts[id(g)] not in found:
            continue
        en, ja = found[arts[id(g)]]
        # only when the English article is about this game itself, not its series, the original game or
        # a section of a bigger article ("Hyperdimension Neptunia Re;Birth 2" links to "...Mk2")
        mine = {k for n in [g["t"], *(g.get("aka") or [])] for k in title_keys(n)}
        if "#" in ja or not (title_keys(en) & mine):
            continue
        ja = re.sub(r"\s*\([^)]*\)$", "", ja).strip()  # "(ゲーム)", "(2016年のゲーム)" disambiguators
        if HAS_JA.search(ja):
            g["ja"] = ja
            n_wp += 1
    left = sum(1 for g in games if not g.get("ja"))
    print(f"Japanese titles: +{n_serial} by serial, +{n_title} by Redump title, +{n_wd} via Wikidata, "
          f"+{n_wp} via Wikipedia; "
          f"{left} games still without one", file=sys.stderr)
    return games


# ---------------------------------------------------------------- final cleanup
JP_LAUNCH = {"PS1": "1994-12", "PS2": "2000-03", "PSP": "2004-12", "PS3": "2006-11",
             "Vita": "2011-12", "PS4": "2014-02", "PS5": "2020-11"}
REGION_TAG = re.compile(r"\b((?:JP|NA|EU|PAL|WW|AU|KR|AS|ASI|INT|UK|EU/AU|NA/EU|NA/PAL|JP/AS|JP/ASI)):\s*")


def jp_credit(text):
    """'JP: Konami, WW: Ubisoft' -> 'Konami'."""
    if not text or not REGION_TAG.search(text):
        return text
    parts = REGION_TAG.split(text)
    pairs = [(parts[i], parts[i + 1].strip(" ,/")) for i in range(1, len(parts) - 1, 2)]
    jp = [v for k, v in pairs if "JP" in k] or [v for k, v in pairs if k in ("WW", "INT")] or [pairs[0][1]]
    return jp[0]


def cleanup(games):
    out = []
    for g in games:
        launch = JP_LAUNCH[g["p"]]
        if g.get("d") and g["d"] < launch and g["p"] in ("PS3", "Vita", "PS4", "PS5"):
            if g.get("src") == "igdb":
                continue  # IGDB lists the original (older-platform) release; not a real entry here
            g["d"] = ""
            for e in g.get("ed", []):
                if e.get("d", "") < launch:
                    e.pop("d", None)
        for k in ("pub", "dev"):
            if g.get(k):
                g[k] = jp_credit(g[k])
        out.append(g)
    return out


# ---------------------------------------------------------------- re-releases -> original
PLAT_ORDER = ["PS1", "PS2", "PSP", "PS3", "Vita", "PS4", "PS5"]
CLASSIC_SOURCES = {"PS1", "PS2", "PSP"}  # games re-released later as "Classics"/"Archives" on newer hardware


def is_reissue_only(g):
    return bool(g.get("ed")) and all(e.get("re") for e in g["ed"])


def absorb(target, src):
    """Put src's releases under target as re-releases."""
    for e in src.get("ed") or [{"t": src["t"], "d": src.get("d", "")}]:
        e = dict(e, re=1)
        if not e.get("img") and src.get("img"):
            e["img"] = src["img"]
        if src["p"] != target["p"]:
            e["p"] = src["p"]
        target["ed"].append(e)
    target["ed"].sort(key=lambda e: (bool(e.get("re")), e.get("d") or "9999"))
    if src["t"] != target["t"]:
        target.setdefault("aka", [])
        if src["t"] not in target["aka"]:
            target["aka"].append(src["t"])
    for k in ("ja", "pub", "dev", "g", "igdb", "link"):
        if not target.get(k) and src.get(k):
            target[k] = src[k]
    if not target.get("img") and src.get("img"):
        target["img"] = src["img"]
    elif not target.get("alt") and src.get("img") and src["img"] != target.get("img"):
        target["alt"] = src["img"]
    if not target.get("d") and src.get("d") and src["p"] == target["p"]:
        target["d"] = src["d"]


def merge_rereleases(games):
    gone = set()
    n_same = n_cross = n_dup = 0
    # 0) same platform + same IGDB game listed under two names ("'98 Koushien" / "'98 Koushien: Koukou Yakyuu
    #    Simulation"): merge when the dates agree, one is undated, or one title extends the other
    def same_game(a, b):
        if not a.get("d") or not b.get("d") or a["d"] == b["d"]:
            return True
        ka, kb = title_keys(a["t"]), title_keys(b["t"])
        return any(x.startswith(y) or y.startswith(x) for x in ka for y in kb if min(len(x), len(y)) >= 4)

    by_pi = {}
    for g in games:
        if g.get("_iid") and not g.get("demo"):
            by_pi.setdefault((g["p"], g["_iid"]), []).append(g)
    for group in by_pi.values():
        group.sort(key=lambda g: (g.get("d") or "9999", len(g["t"])))
        keep = []
        for g in group:
            t = next((k for k in keep if same_game(k, g)), None)
            if t is None:
                keep.append(g)
                continue
            if len(g["t"]) < len(t["t"]) and t.get("d") == g.get("d"):
                t["t"], g["t"] = g["t"], t["t"]  # same day: the shorter name becomes the card title
            t["ed"] += [e if e.get("img") or not g.get("img") else dict(e, img=g["img"]) for e in g.get("ed", [])]
            t.setdefault("aka", [])
            t["aka"] += [n for n in [g["t"], *(g.get("aka") or [])] if n != t["t"] and n not in t["aka"]]
            for f in ("ja", "pub", "dev", "g", "igdb", "link", "img", "d"):
                if not t.get(f) and g.get(f):
                    t[f] = g[f]
            gone.add(id(g))
            n_dup += 1
    # 1) same platform: reissue-only cards ("[PSone Books]" etc.) whose original didn't group by exact title
    for plat in PLAT_ORDER:
        mine = [g for g in games if g["p"] == plat and not g.get("demo") and id(g) not in gone]
        originals = [g for g in mine if not is_reissue_only(g)]
        by_iid, by_key = {}, {}
        for g in originals:
            if g.get("_iid"):
                by_iid.setdefault(g["_iid"], g)
            for k in title_keys(g["t"]):
                by_key.setdefault(k, []).append(g)
        for g in mine:
            if not is_reissue_only(g):
                continue
            keys = title_keys(g["t"])
            target = by_iid.get(g.get("_iid"))
            if target is None:
                exact = {id(o): o for k in keys for o in by_key.get(k, [])}
                if len(exact) == 1:
                    target = next(iter(exact.values()))
            if target is None:  # "Gran Turismo 2: The Real Driving Simulator" vs "Gran Turismo 2"
                best, pref = 0, {}
                for k in keys:
                    for ok, os_ in by_key.items():
                        if len(ok) >= 6 and len(k) >= 6 and (k.startswith(ok) or ok.startswith(k)):
                            overlap = min(len(k), len(ok))  # longest shared prefix wins
                            if overlap > best:
                                best, pref = overlap, {}
                            if overlap == best:
                                pref.update({id(o): o for o in os_})
                if len(pref) == 1:
                    target = next(iter(pref.values()))
            if target is not None and target is not g:
                absorb(target, g)
                gone.add(id(g))
                n_same += 1
    # 2) other platform: same IGDB game re-released later on newer hardware (PS1 Classics on PS3/PSP/Vita, PS2 on PS4...)
    first = {}
    for g in sorted(games, key=lambda g: (PLAT_ORDER.index(g["p"]), g.get("d") or "9999")):
        if g.get("_iid") and id(g) not in gone and not g.get("demo"):
            first.setdefault(g["_iid"], g)
    for g in games:
        o = first.get(g.get("_iid"))
        if (o is None or o is g or id(g) in gone or g.get("demo") or o["p"] not in CLASSIC_SOURCES
                or PLAT_ORDER.index(g["p"]) <= PLAT_ORDER.index(o["p"])):
            continue
        od = o.get("d") or o.get("_jpd", {}).get(o["p"])
        gd = g.get("d") or g.get("_jpd", {}).get(g["p"]) or o.get("_jpd", {}).get(g["p"])
        if not od or not gd or int(gd[:4]) - int(od[:4]) < 1:
            continue  # unknown dates or simultaneous multi-platform release: not a re-release
        absorb(o, g)
        gone.add(id(g))
        n_cross += 1
    out = [g for g in games if id(g) not in gone]
    months = lambda d: int(d[:4]) * 12 + (int(d[5:7]) if len(d) >= 7 else 1)  # noqa: E731
    for g in out:
        firsts = sorted(e["d"] for e in g.get("ed", []) if e.get("d") and not e.get("re"))
        if firsts:  # editions released 6+ months after the original are re-releases
            for e in g["ed"]:
                if not e.get("re") and e.get("d") and months(e["d"]) - months(firsts[0]) >= 6:
                    e["re"] = 1
        g.pop("_iid", None)
        g.pop("_jpd", None)
        for e in g.get("ed", []):  # per-release covers; 1 = "same as the card's cover" (keeps the file small)
            if e.get("img") and e["img"] == g.get("img"):
                e["img"] = 1
        rr =sum(1 for e in g.get("ed", []) if e.get("re"))
        if rr and rr < len(g["ed"]):
            g["rr"] = rr
    print(f"re-releases: {n_same} same-platform and {n_cross} cross-platform cards merged into originals; "
          f"{n_dup} duplicate listings merged",
          file=sys.stderr)
    return out


# ---------------------------------------------------------------- main
def main():
    cat = Catalogue()
    build_disc_platform(cat, "PS1", "PSX", "xlenore/psx-covers", "Sony - PlayStation.dat", "Sony_-_PlayStation")
    build_disc_platform(cat, "PS2", "PS2", "xlenore/ps2-covers", "Sony - PlayStation 2.dat", "Sony_-_PlayStation_2")
    build_psp(cat)
    build_ps3(cat)
    build_wikipedia(cat)
    games = add_japanese_titles(merge_rereleases(cleanup(enrich_with_igdb(cat.export()))))
    order = {p: i for i, p in enumerate(["PS1", "PS2", "PSP", "PS3", "Vita", "PS4", "PS5"])}
    games.sort(key=lambda g: (order[g["p"]], g["t"].lower()))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    meta = {"built": time.strftime("%Y-%m-%d"), "count": len(games)}
    OUT.write_text("window.PSJP_META=" + json.dumps(meta) + ";\nwindow.PSJP_GAMES="
                   + json.dumps(games, ensure_ascii=False, separators=(",", ":")) + ";\n", encoding="utf-8")
    from collections import Counter
    c = Counter(g["p"] for g in games)
    ci = Counter(g["p"] for g in games if g.get("img"))
    for p in order:
        print(f"  {p:5} {c[p]:6} games  {ci[p]:6} with image", file=sys.stderr)
    print(f"wrote {OUT} ({OUT.stat().st_size / 1e6:.1f} MB, {len(games)} games)", file=sys.stderr)


if __name__ == "__main__":
    main()
