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

DATA, STATE = "data.json", "sync-state.json"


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
            op = {**meta, "op": "poster", "ts": now_ms(), "img": rel}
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
            url = await self._store(p, self._key(it, v))
            base = {"ts": now_ms(), "id": it["id"], "lang": v["lang"], "url": url, "tg": p.link}
            if it["type"] == "movie":
                op, label = {**base, "op": "movie"}, v["lang"] or "main"
            else:
                op, label = {**base, "op": "episode", "season": v["season"], "episode": v["episode"]}, f"S{v['season']:02d}E{v['episode']:02d} {v['lang']}".strip()
            cat.apply(op)
            ops.append(op)
            lines.append(f"🎞 {it['title']} {label}: " + ("uploaded" if url else "Telegram link only"))

    @staticmethod
    def _key(it, v):
        if it["type"] == "movie":
            return f"movie/{it['id']}/{slug(v['lang']) or 'main'}.mp4"
        lang = "-" + slug(v["lang"]) if v["lang"] else ""
        return f"{it['type']}/{it['id']}/S{v['season']:02d}E{v['episode']:03d}{lang}.mp4"

    async def _store(self, p, key):
        if not self.storage.enabled:
            return ""
        if await asyncio.to_thread(self.storage.exists, key):
            return key
        d = tempfile.mkdtemp(dir=self.cfg.workdir)
        try:
            src = await p.fetch(d)
            out = await asyncio.to_thread(media.prepare, src, d, self.cfg.transcode)
            await asyncio.to_thread(self.storage.put, key, out)
        finally:
            shutil.rmtree(d, ignore_errors=True)
        return key
