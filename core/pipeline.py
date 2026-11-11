"""The whole job, independent of *how* it is run (GitHub Actions batch today, a live bot on a VPS later)."""
import asyncio
import io
import os
import shutil
import tempfile
from dataclasses import dataclass
from typing import Awaitable, Callable, Optional

from PIL import Image

from . import media
from .catalog import Catalog, now_ms
from .parser import match_title, parse_poster, parse_video, slug

DATA, STATE, NOTICES = "data.json", "sync-state.json", "notices.json"


class UserError(Exception):
    """A mistake in the post itself (reported once, never retried)."""


@dataclass
class Post:
    id: int
    kind: str                                   # photo | video | other
    caption: str = ""
    filename: str = ""
    link: str = ""                              # t.me link of the post (used for "Watch on Telegram")
    fetch: Optional[Callable[[str], Awaitable[str]]] = None   # async (dir) -> local file path


def poster_jpeg(path):
    im = Image.open(path).convert("RGB")
    im.thumbnail((600, 900))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=82, optimize=True)
    return buf.getvalue()


def apply_ops(cur, ops):
    c = Catalog(cur or {"items": []})
    for o in ops:
        c.apply(o)
    return c.to_data()


def merge_events(cur, events, limit=200):
    """Adds new notification events to notices.json (ids are deterministic, so replays never duplicate)."""
    items = (cur or {}).get("items", [])
    have = {i.get("id") for i in items}
    fresh = [e for e in events if e["id"] not in have]
    return {**(cur or {}), "items": (fresh + items)[:limit]} if fresh else None


class Pipeline:
    def __init__(self, cfg, gh, storage, reporter, log=print):
        self.cfg, self.gh, self.storage, self.reporter, self.log = cfg, gh, storage, reporter, log
        os.makedirs(cfg.workdir, exist_ok=True)

    # -- state ---------------------------------------------------------------------------------------------------
    def _load_state(self):
        st = self.gh.read_json(STATE, None) or {}
        return {"last_id": st.get("last_id", self.cfg.start_id), "ctx": st.get("ctx", {}), "fails": st.get("fails", {})}

    async def run(self, source):
        st = self._load_state()
        posts = await source.fetch(st["last_id"], self.cfg.max_batch)
        return await self.process(posts, st)

    async def process(self, posts, st=None):
        st = st or self._load_state()
        cat = Catalog(self.gh.read_json(DATA, {"items": []}))        # snapshot, only used to resolve titles inside this batch
        ops, lines, last, ctx = [], [], st["last_id"], st["ctx"]
        self._created = set()
        for p in posts:
            try:
                await self._handle(p, cat, ctx, ops, lines)
            except UserError as e:
                lines.append(f"⚠️ #{p.id}: {e}")
            except Exception as e:                                    # network / storage hiccup: retry next run, keep order
                n = st["fails"].get(str(p.id), 0) + 1
                st["fails"][str(p.id)] = n
                lines.append(f"❌ #{p.id}: {type(e).__name__}: {e} (try {n}/3)")
                self.log(lines[-1])
                if n < 3:
                    break
                lines.append(f"⏭ #{p.id} skipped after 3 tries")
            last = p.id
            st["fails"].pop(str(p.id), None)
        if ops and not self.cfg.dry_run:
            self.gh.update_json(DATA, lambda cur: apply_ops(cur, ops), f"Sync: {len(ops)} update(s) from Telegram")
        events = self._events(ops, self._created, now_ms())
        if events and not self.cfg.dry_run:
            self.gh.update_json(NOTICES, lambda cur: merge_events(cur, events), f"Notify: {len(events)} update(s)")
        st.update(last_id=last, ctx=ctx)
        if not self.cfg.dry_run and posts:
            self.gh.update_json(STATE, lambda cur: st, "Sync state")
        if lines:
            self.reporter.send("CineBox sync\n" + "\n".join(lines))
        for l in lines:
            self.log(l)
        return {"processed": len(posts), "ops": len(ops), "last_id": last, "lines": lines}

    # -- one post ------------------------------------------------------------------------------------------------
    async def _handle(self, p, cat, ctx, ops, lines):
        if p.kind == "photo":
            meta = parse_poster(p.caption)
            if not meta:
                return
            path = await p.fetch(self.cfg.workdir)
            try:
                img = poster_jpeg(path)
            finally:
                os.remove(path)
            rel = f"images/{meta['id']}.jpg"
            if self.cfg.dry_run:
                os.makedirs("out/images", exist_ok=True)
                open(os.path.join("out", rel), "wb").write(img)
            else:
                self.gh.put_bytes(rel, img, f"Poster: {meta['title']}")
            existed = cat.get(meta["id"]) is not None
            op = {**meta, "op": "poster", "ts": now_ms(), "img": rel, "pid": p.id}
            if not existed:
                self._created.add(meta["id"])
            cat.apply(op)
            ops.append(op)
            ctx["current"], ctx["lang"] = meta["id"], meta.get("lang", "")
            lines.append(("🔄 Updated " if existed else "🆕 Added ") + f"{meta['title']} ({meta['type']})")
        elif p.kind == "video":
            v = parse_video(p.caption, p.filename, ctx.get("lang", ""))
            tid = match_title(v["text"], cat.titles()) or ctx.get("current")
            it = cat.get(tid) if tid else None
            if not it:
                raise UserError("no title found. Post the poster first: Title | movie/series/anime | genre | year")
            if it["type"] != "movie" and v["episode"] is None:
                raise UserError(f"episode number missing for {it['title']} (put S01E05 in the caption or file name)")
            url, probed = await self._store(p, self._key(it, v))
            quality = v["quality"] or probed
            if it["type"] == "movie":
                new = bool(("lang" in it or it.get("src")) and not cat.has_version(it["id"], v["lang"]))
            else:
                new = not cat.has_episode(it["id"], v["season"], v["episode"], v["lang"])
            base = {"ts": now_ms(), "id": it["id"], "lang": v["lang"], "url": url, "tg": p.link, "quality": quality, "new": new, "pid": p.id}
            if it["type"] == "movie":
                op, label = {**base, "op": "movie"}, v["lang"] or "main"
            else:
                op, label = {**base, "op": "episode", "season": v["season"], "episode": v["episode"]}, f"S{v['season']:02d}E{v['episode']:02d} {v['lang']}".strip()
            cat.apply(op)
            ops.append(op)
            lines.append(f"🎞 {it['title']} {label}{' ' + quality if quality else ''}: " + ("uploaded" if url else "Telegram link only"))

    @staticmethod
    def _key(it, v):
        q = "-" + v["quality"] if v["quality"] else ""
        if it["type"] == "movie":
            return f"movie/{it['id']}/{slug(v['lang']) or 'main'}{q}.mp4"
        lang = "-" + slug(v["lang"]) if v["lang"] else ""
        return f"{it['type']}/{it['id']}/S{v['season']:02d}E{v['episode']:03d}{lang}{q}.mp4"

    @staticmethod
    def _events(ops, created, ts):
        ev, groups = [], {}
        for o in ops:
            if o["op"] == "poster" and o["id"] in created:
                ev.append({"id": f"title:{o['id']}:{o['pid']}", "type": "title", "ts": ts, "item": o["id"], "kind": o["type"]})
            elif o["id"] in created or not o.get("new"):
                continue
            elif o["op"] == "episode":
                groups.setdefault((o["id"], o["season"], o.get("lang", "")), []).append(o)
            elif o["op"] == "movie":
                ev.append({"id": f"language:{o['id']}:{o.get('lang', '')}:{o['pid']}", "type": "language", "ts": ts, "item": o["id"], "lang": o.get("lang", "")})
        for (i, s, lang), os_ in groups.items():
            ns = sorted(x["episode"] for x in os_)
            ev.append({"id": f"episodes:{i}:{s}:{lang}:{os_[0]['pid']}", "type": "episodes", "ts": ts, "item": i, "count": len(ns), "s": s, "from": ns[0], "to": ns[-1], "lang": lang})
        return ev

    async def _store(self, p, key):
        """Returns (url, quality_label_from_the_real_file). url is '' when no storage is configured."""
        if not self.storage.enabled:
            return "", ""
        if await asyncio.to_thread(self.storage.exists, key):
            return key, ""
        d = tempfile.mkdtemp(dir=self.cfg.workdir)
        try:
            src = await p.fetch(d)
            out = await asyncio.to_thread(media.prepare, src, d, self.cfg.transcode)
            label = await asyncio.to_thread(media.quality_label, out) if self.cfg.transcode != "never" else ""
            await asyncio.to_thread(self.storage.put, key, out)
        finally:
            shutil.rmtree(d, ignore_errors=True)
        return key, label
