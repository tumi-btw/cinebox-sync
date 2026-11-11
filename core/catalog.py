"""Applies small, idempotent operations to the app's data.json structure (the same shape the CineBox app reads)."""
import copy
import re
import time


def _qn(label):
    return int(re.sub(r"\D", "", label or "") or 0)


def now_ms():
    return int(time.time() * 1000)


class Catalog:
    def __init__(self, data=None):
        data = data or {}
        self.items = copy.deepcopy(list(data.get("items", [])))
        self.extra = copy.deepcopy({k: v for k, v in data.items() if k != "items"})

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

    @staticmethod
    def _setv(node, key, url, quality):
        """Store a video url; when the same thing arrives in another quality keep all of them in node['q'] (best one is the default)."""
        if not url:
            node.setdefault(key, "")
            return
        old, oq = node.get(key), node.get("quality")
        if quality and old and oq and oq != quality and old != url:
            q = node.setdefault("q", {oq: old})
            q[quality] = url
            best = max(q, key=_qn)
            node[key], node["quality"] = q[best], best
        else:
            node[key] = url
            if quality:
                node["quality"] = quality
                if node.get("q"):
                    node["q"][quality] = url

    def has_episode(self, id_, season, n, lang):
        it = self.get(id_) or {}
        se = next((s for s in it.get("seasons", []) if s["n"] == season), None)
        return bool(se and any(e["n"] == n and e.get("lang", "") == lang for e in se["episodes"]))

    def has_version(self, id_, lang):
        it = self.get(id_) or {}
        main = ("lang" in it or it.get("src")) and it.get("lang", "") == lang
        return bool(main or any(a.get("lang", "") == lang for a in it.get("alts", [])))

    def _movie(self, o):
        it = self.get(o["id"])
        if not it:
            return None
        lang = o.get("lang", "")
        if ("lang" not in it and not it.get("src")) or it.get("lang", "") == lang:      # main version
            it["lang"] = lang
            self._setv(it, "src", o.get("url", ""), o.get("quality", ""))
            if o.get("tg"):
                it["tg"] = o["tg"]
        else:                                                                           # another language
            alts = it.setdefault("alts", [])
            a = next((x for x in alts if x.get("lang", "") == lang), None)
            if a is None:
                a = {"lang": lang}
                alts.append(a)
            self._setv(a, "url", o.get("url", ""), o.get("quality", ""))
            if o.get("tg"):
                a["tg"] = o["tg"]
            for k in [k for k in ("url",) if a.get(k) == ""]:
                a.pop(k)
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
        self._setv(ep, "url", o.get("url", ""), o.get("quality", ""))
        if lang:
            ep["lang"] = lang
        if o.get("tg"):
            ep["tg"] = o["tg"]
        se["episodes"].sort(key=lambda e: (e["n"], e.get("lang", "")))
        self._touch(it, o["ts"])
        return it
