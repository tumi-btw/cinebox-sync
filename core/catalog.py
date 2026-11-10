"""Applies small, idempotent operations to the app's data.json structure (the same shape the CineBox app reads)."""
import time


def now_ms():
    return int(time.time() * 1000)


class Catalog:
    def __init__(self, data=None):
        data = data or {}
        self.items = list(data.get("items", []))
        self.extra = {k: v for k, v in data.items() if k != "items"}

    def get(self, id_):
        return next((i for i in self.items if i.get("id") == id_), None)

    def titles(self):
        return [(i["id"], i["title"]) for i in self.items]

    def to_data(self):
        return {**self.extra, "items": self.items}

    def apply(self, op):
        return getattr(self, "_" + op["op"])(op)

    # -- operations ------------------------------------------------------------------------------------------------
    def _poster(self, o):
        it = self.get(o["id"])
        fields = {"title": o["title"], "type": o["type"], "cat": o["cat"], "img": o["img"]}
        if o.get("year"):
            fields["year"] = o["year"]
        if o.get("desc") is not None:
            fields["desc"] = o["desc"]
        for k in ("featured", "mature"):
            if o.get(k) is not None:
                fields[k] = o[k]
        if o.get("tg"):
            fields["tg"] = o["tg"]
        if o.get("title_hi") or o.get("desc_hi"):
            fields["tr"] = {"hi": {"title": o.get("title_hi", ""), "desc": o.get("desc_hi", "")}}
        if it:
            it.update(fields)
            return it
        it = {"id": o["id"], "desc": "", "featured": False, "added": o["ts"], **fields}
        self.items.insert(0, it)
        return it

    def _touch(self, it, ts):
        if ts - it.get("added", ts) > 6 * 3600 * 1000:       # "Updated on CineBox" only for older titles
            it["upd"] = ts

    def _movie(self, o):
        it = self.get(o["id"])
        if not it:
            return None
        lang = o.get("lang", "")
        ver = {k: o[k] for k in ("url", "tg") if o.get(k)}
        if ("lang" not in it and not it.get("src")) or it.get("lang", "") == lang:      # main version
            it["lang"] = lang
            if ver.get("url"):
                it["src"] = ver["url"]
            if ver.get("tg"):
                it["tg"] = ver["tg"]
        else:                                                                           # another language
            alts = [a for a in it.get("alts", []) if a.get("lang", "") != lang]
            alts.append({"lang": lang, **{("url" if k == "url" else "tg"): v for k, v in ver.items()}})
            it["alts"] = alts
        self._touch(it, o["ts"])
        return it

    def _episode(self, o):
        it = self.get(o["id"])
        if not it:
            return None
        seasons = it.setdefault("seasons", [])
        se = next((s for s in seasons if s["n"] == o["season"]), None)
        if not se:
            se = {"n": o["season"], "episodes": []}
            seasons.append(se)
            seasons.sort(key=lambda s: s["n"])
        lang = o.get("lang", "")
        ep = next((e for e in se["episodes"] if e["n"] == o["episode"] and e.get("lang", "") == lang), None)
        if not ep:
            ep = {"n": o["episode"]}
            se["episodes"].append(ep)
        ep["url"] = o.get("url", "")
        if lang:
            ep["lang"] = lang
        if o.get("tg"):
            ep["tg"] = o["tg"]
        se["episodes"].sort(key=lambda e: (e["n"], e.get("lang", "")))
        self._touch(it, o["ts"])
        return it
