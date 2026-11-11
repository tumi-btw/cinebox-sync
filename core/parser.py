"""Turns channel posts (captions / file names) into structured data. No Telegram code in here."""
import re
import unicodedata

LANGS = ["Hindi", "English", "Tamil", "Telugu", "Malayalam", "Kannada", "Bengali", "Marathi", "Punjabi", "Urdu", "Gujarati",
         "Japanese", "Korean", "Chinese", "Spanish", "French", "German", "Italian", "Russian", "Portuguese", "Arabic", "Turkish", "Thai", "Indonesian"]
TYPES = {"movie": "movie", "film": "movie", "series": "series", "show": "series", "tv": "series", "anime": "anime"}
SE_RX = re.compile(r"(?<![a-z0-9])s(?:eason)?[ ._-]?(\d{1,2})[ ._-]*(?:e|ep|episode)[ ._-]?(\d{1,4})(?![0-9])", re.I)
X_RX = re.compile(r"(?<![0-9])(\d{1,2})x(\d{2,4})(?![0-9])", re.I)
Q_RX = re.compile(r"(?<![0-9])(2160|1440|1080|720|576|480|360|240)p(?![a-z0-9])", re.I)
EP_RX = re.compile(r"(?<![a-z0-9])(?:ep|episode)[ ._-]?(\d{1,4})(?![0-9])", re.I)


def slug(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def _lines(caption):
    return [l.strip() for l in (caption or "").splitlines() if l.strip()]


def _lang(v):
    v = (v or "").strip()
    for l in LANGS:
        if l.lower() == v.lower():
            return l
    return v.title()


def _flag(v):
    return v.strip().lower() in ("1", "yes", "y", "true", "on")


def parse_poster(caption):
    """First line:  Title | type | genre | year      Next lines: key: value (desc, hindi, hindi desc, tg, lang, featured, mature)."""
    L = _lines(caption)
    if not L or "|" not in L[0]:
        return None
    p = [x.strip() for x in L[0].split("|")]
    if len(p) < 2 or not p[0] or p[1].lower() not in TYPES:
        return None
    year = int(p[3]) if len(p) > 3 and re.fullmatch(r"\d{4}", p[3] or "") else None
    d = {"id": slug(p[0]), "title": p[0], "type": TYPES[p[1].lower()], "cat": (p[2] if len(p) > 2 and p[2] else "General"), "year": year}
    for line in L[1:]:
        k, sep, v = line.partition(":")
        if not sep:
            continue
        k, v = k.strip().lower(), v.strip()
        if k in ("desc", "description"):
            d["desc"] = v
        elif k in ("hindi", "hindi title", "title hi"):
            d["title_hi"] = v
        elif k in ("hindi desc", "desc hi", "description hi"):
            d["desc_hi"] = v
        elif k == "tg":
            d["tg"] = v
        elif k == "lang":
            d["lang"] = _lang(v)
        elif k in ("featured", "mature"):
            d[k] = _flag(v)
    return d if d["id"] else None


def parse_video(caption, filename, default_lang=""):
    text = " ".join(x for x in (caption or "", filename or "") if x)
    season = ep = None
    for src in (caption or "", filename or ""):
        m = SE_RX.search(src) or X_RX.search(src)
        if m:
            season, ep = int(m.group(1)), int(m.group(2))
            break
        m = EP_RX.search(src)
        if m:
            season, ep = 1, int(m.group(1))
            break
    lang = default_lang
    m = re.search(r"lang(?:uage)?\s*[:=]\s*([A-Za-z]+)", caption or "", re.I)
    if m:
        lang = _lang(m.group(1))
    else:
        for l in LANGS:
            if re.search(rf"(?<![A-Za-z]){l}(?![A-Za-z])", text, re.I):
                lang = l
                break
    q = Q_RX.search(text)
    return {"season": season, "episode": ep, "lang": lang, "quality": f"{q.group(1)}p" if q else "", "text": text}


def match_title(text, candidates):
    """candidates: [(id, title)]. Longest title that appears inside the text wins."""
    t = slug(text)
    best = None
    for cid, title in candidates:
        s = slug(title)
        if s and s in t and (best is None or len(s) > best[1]):
            best = (cid, len(s))
    return best[0] if best else None
