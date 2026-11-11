import asyncio, io, json, os, shutil, subprocess, tempfile, unittest

from PIL import Image

from config import Settings
from core import media
from core.catalog import Catalog
from core.parser import match_title, parse_poster, parse_video, slug
from core.pipeline import Pipeline, Post, apply_ops
from core.report import Reporter
from core.storage import LocalDriver


class FakeGH:
    def __init__(self):
        self.files = {}

    def read_json(self, path, default=None):
        return json.loads(self.files[path]) if path in self.files else default

    def update_json(self, path, fn, msg):
        cur = self.read_json(path)
        snap = json.dumps(cur, sort_keys=True)
        new = fn(cur)
        if new is None or json.dumps(new, sort_keys=True) == snap:
            return cur
        self.files[path] = json.dumps(new, ensure_ascii=False).encode()
        return new

    def put_bytes(self, path, data, msg):
        self.files[path] = data


def jpeg(path):
    Image.new("RGB", (800, 1200), (40, 30, 90)).save(path, "JPEG")


def photo(i, caption):
    async def f(d):
        p = os.path.join(d, f"{i}.jpg"); jpeg(p); return p
    return Post(i, "photo", caption, "", f"https://t.me/ch/{i}", f)


def video(i, filename, caption=""):
    async def f(d):
        p = os.path.join(d, filename); 
        with open(p, "wb") as fh:
            fh.write(b"fakevideo" + bytes([i]))
        return p
    return Post(i, "video", caption, filename, f"https://t.me/ch/{i}", f)


class Source:
    def __init__(self, posts):
        self.posts = posts

    async def fetch(self, since, limit):
        return [p for p in self.posts if p.id > since][:limit]


class PeerRanges(unittest.TestCase):
    def test_old_pyrogram_ranges_are_widened(self):
        from types import SimpleNamespace as NS
        from sources.telegram_source import patch_peer_ranges
        u = NS(MIN_CHANNEL_ID=-1002147483647, MIN_CHAT_ID=-2147483647, MAX_USER_ID=2147483647)
        patch_peer_ranges(u)
        self.assertLess(u.MIN_CHANNEL_ID, -1003954409005)
        self.assertGreater(u.MAX_USER_ID, 5000000000)
        new = NS(MIN_CHANNEL_ID=-1007852516352, MIN_CHAT_ID=-999999999999, MAX_USER_ID=999999999999)
        patch_peer_ranges(new)                                    # modern values stay as they are
        self.assertEqual(new.MIN_CHANNEL_ID, -1007852516352)


class QualityParse(unittest.TestCase):
    def test_quality_token(self):
        self.assertEqual(parse_video("", "Harbor.Lights.S01E03.720p.mkv")["quality"], "720p")
        self.assertEqual(parse_video("1080P Hindi", "x.mkv")["quality"], "1080p")
        self.assertEqual(parse_video("", "Movie.2160p10bit.mkv")["quality"], "")
        self.assertEqual(parse_video("", "S01E05.mkv")["quality"], "")


class Parser(unittest.TestCase):
    def test_poster(self):
        d = parse_poster("Crimson Skyline | Movie | Action | 2025\ndesc: A test\nhindi: क्रिमसन\nlang: hindi\nfeatured: yes")
        self.assertEqual((d["id"], d["type"], d["cat"], d["year"], d["lang"], d["featured"]), ("crimson-skyline", "movie", "Action", 2025, "Hindi", True))
        self.assertEqual(d["title_hi"], "क्रिमसन")
        self.assertIsNone(parse_poster("just a photo"))
        self.assertIsNone(parse_poster("Title | nonsense | x"))
        self.assertEqual(parse_poster("Only Two | anime")["cat"], "General")

    def test_video(self):
        v = parse_video("", "Harbor.Lights.S02E07.Hindi.1080p.mkv")
        self.assertEqual((v["season"], v["episode"], v["lang"]), (2, 7, "Hindi"))
        self.assertEqual(parse_video("Season 1 Episode 12 english", "")["episode"], 12)
        self.assertEqual(parse_video("3x05", "")["season"], 3)
        self.assertEqual(parse_video("Ep 9", "")["season"], 1)
        self.assertEqual(parse_video("", "movie.mkv", "Tamil")["lang"], "Tamil")
        self.assertIsNone(parse_video("", "movie.mkv")["episode"])

    def test_match(self):
        c = [("harbor-lights", "Harbor Lights"), ("harbor", "Harbor")]
        self.assertEqual(match_title("Harbor.Lights.S01E01", c), "harbor-lights")
        self.assertIsNone(match_title("something else", c))


class CatalogTests(unittest.TestCase):
    def test_ops_idempotent_and_shape(self):
        ops = [{"op": "poster", "id": "a", "title": "A", "type": "series", "cat": "Drama", "year": 2024, "img": "images/a.jpg", "ts": 1},
               {"op": "episode", "ts": 2, "id": "a", "season": 1, "episode": 2, "lang": "Hindi", "url": "series/a/x.mp4", "tg": "t"},
               {"op": "episode", "ts": 3, "id": "a", "season": 1, "episode": 1, "lang": "Hindi", "url": "u1"}]
        once = apply_ops(None, ops)
        twice = apply_ops(once, ops)
        self.assertEqual(once, twice)
        eps = once["items"][0]["seasons"][0]["episodes"]
        self.assertEqual([e["n"] for e in eps], [1, 2])
        self.assertEqual(once["items"][0]["added"], 1)

    def test_remote_edits_survive(self):
        remote = {"items": [{"id": "other", "title": "Other", "type": "movie"}]}
        out = apply_ops(remote, [{"op": "poster", "id": "n", "title": "N", "type": "movie", "cat": "Action", "img": "i", "ts": 5}])
        self.assertEqual({i["id"] for i in out["items"]}, {"other", "n"})


class MediaTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg missing")
    def test_plan_and_prepare(self):
        d = tempfile.mkdtemp()
        def mk(name, v, a):
            p = os.path.join(d, name)
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=d=1:s=160x90:r=10", "-f", "lavfi", "-i", "sine=d=1", "-c:v", v, "-pix_fmt", "yuv420p", "-c:a", a, p], check=True)
            return p
        good = mk("good.mkv", "libx264", "aac")
        bad = mk("bad.avi", "mpeg4", "mp3")
        self.assertEqual(media.plan(media.probe(good)), "copy")
        self.assertEqual(media.plan(media.probe(bad)), "transcode")
        for src in (good, bad):
            out = media.prepare(src, d)
            info = media.probe(out)
            self.assertEqual(media.plan(info), "copy")                # now web friendly
            self.assertEqual(info["format"]["format_name"].split(",")[0], "mov")
        shutil.rmtree(d)


class QualityLabel(unittest.TestCase):
    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg missing")
    def test_labels(self):
        d = tempfile.mkdtemp()
        for size, want in (("1280x720", "720p"), ("854x480", "480p"), ("1920x800", "1080p"), ("640x360", "360p")):
            p = os.path.join(d, size + ".mp4")
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"testsrc=d=1:s={size}:r=5", "-pix_fmt", "yuv420p", p], check=True)
            self.assertEqual(media.quality_label(p), want, size)
        shutil.rmtree(d)


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.cwd = os.getcwd(); os.chdir(self.tmp)
        self.cfg = Settings(storage="local", local_dir=os.path.join(self.tmp, "vid"), transcode="never", workdir=os.path.join(self.tmp, "w"))
        self.gh = FakeGH()
        self.sent = []
        rep = Reporter(); rep.send = self.sent.append
        self.pipe = Pipeline(self.cfg, self.gh, LocalDriver(self.cfg.local_dir), rep, log=lambda *_: None)

    def tearDown(self):
        os.chdir(self.cwd); shutil.rmtree(self.tmp, ignore_errors=True)

    def posts(self):
        return [photo(1, "Crimson Skyline | movie | Action | 2025\ndesc: A test\nhindi: क्रिमसन\nlang: Hindi"),
                video(2, "Crimson.Skyline.Hindi.mkv"), video(3, "x.mkv", "Crimson Skyline English"),
                photo(4, "Harbor Lights | series | Drama | 2024\nlang: Hindi"),
                video(5, "Harbor.Lights.S01E01.mkv"), video(6, "Harbor.Lights.S01E02.mkv"), video(7, "Harbor.Lights.S02E01.mkv"),
                video(8, "clip.mp4"), Post(9, "other", "hello"), video(10, "Harbor Lights S01E01 English.mkv")]

    def test_end_to_end_and_idempotent(self):
        res = asyncio.run(self.pipe.run(Source(self.posts())))
        self.assertEqual(res["last_id"], 10)
        data = self.gh.read_json("data.json")
        by = {i["id"]: i for i in data["items"]}
        m = by["crimson-skyline"]
        self.assertEqual((m["src"], m["lang"], m["img"]), ("movie/crimson-skyline/hindi.mp4", "Hindi", "images/crimson-skyline.jpg"))
        self.assertEqual(m["alts"], [{"lang": "English", "url": "movie/crimson-skyline/english.mp4", "tg": "https://t.me/ch/3"}])
        self.assertEqual(m["tr"]["hi"]["title"], "क्रिमसन")
        s = by["harbor-lights"]
        self.assertEqual([(se["n"], [(e["n"], e.get("lang")) for e in se["episodes"]]) for se in s["seasons"]],
                         [(1, [(1, "English"), (1, "Hindi"), (2, "Hindi")]), (2, [(1, "Hindi")])])
        self.assertTrue(os.path.exists(os.path.join(self.cfg.local_dir, "series", "harbor-lights", "S01E001-hindi.mp4")))
        self.assertIn("images/harbor-lights.jpg", self.gh.files)
        self.assertTrue(any("episode number missing" in l for l in res["lines"]))
        self.assertEqual(self.gh.read_json("sync-state.json")["last_id"], 10)
        # nothing new -> nothing changes
        res2 = asyncio.run(self.pipe.run(Source(self.posts())))
        self.assertEqual((res2["processed"], res2["ops"]), (0, 0))
        # state lost -> full replay must give the identical catalog
        del self.gh.files["sync-state.json"]
        asyncio.run(self.pipe.run(Source(self.posts())))
        self.assertEqual(self.gh.read_json("data.json"), data)

    def _titles(self):
        return {i["id"]: i for i in self.gh.read_json("data.json")["items"]}

    def test_quality_events_and_replay(self):
        batch1 = [photo(1, "Harbor Lights | series | Drama | 2024\nlang: Hindi"), video(2, "Harbor.Lights.S01E01.720p.mkv"), video(3, "Harbor.Lights.S01E01.480p.mkv")]
        asyncio.run(self.pipe.run(Source(batch1)))
        ep = self._titles()["harbor-lights"]["seasons"][0]["episodes"][0]
        self.assertEqual((ep["quality"], ep["q"]), ("720p", {"720p": "series/harbor-lights/S01E001-hindi-720p.mp4", "480p": "series/harbor-lights/S01E001-hindi-480p.mp4"}))
        self.assertEqual(ep["url"], ep["q"]["720p"])
        ev = self.gh.read_json("notices.json")["items"]
        self.assertEqual([(e["type"], e["item"]) for e in ev], [("title", "harbor-lights")])            # no episode spam for a brand-new title
        batch2 = [video(4, "Harbor.Lights.S01E02.mkv"), video(5, "Harbor.Lights.S01E03.mkv"), photo(6, "Crimson | movie | Action | 2025\nlang: Hindi"),
                  video(7, "Crimson.Hindi.mkv"), video(8, "Crimson.English.1080p.mkv")]
        asyncio.run(self.pipe.run(Source(batch1 + batch2)))
        ev = {e["id"]: e for e in self.gh.read_json("notices.json")["items"]}
        kinds = sorted((e["type"], e["item"], e.get("count")) for e in ev.values())
        self.assertEqual(kinds, [("episodes", "harbor-lights", 2), ("title", "crimson", None), ("title", "harbor-lights", None)])
        e2 = [e for e in ev.values() if e["type"] == "episodes"][0]
        self.assertEqual((e2["s"], e2["from"], e2["to"], e2["lang"]), (1, 2, 3, "Hindi"))
        asyncio.run(self.pipe.run(Source(batch1 + batch2 + [video(9, "Crimson.Tamil.mkv")])))
        self.assertIn(("language", "crimson"), [(e["type"], e["item"]) for e in self.gh.read_json("notices.json")["items"]])
        crimson = self._titles()["crimson"]
        self.assertEqual((crimson["lang"], crimson["alts"][0]["lang"], crimson["alts"][0]["quality"]), ("Hindi", "English", "1080p"))
        # state lost + full replay: catalog and notices must stay identical
        data, notes = self.gh.read_json("data.json"), self.gh.read_json("notices.json")
        del self.gh.files["sync-state.json"]
        asyncio.run(self.pipe.run(Source(batch1 + batch2 + [video(9, "Crimson.Tamil.mkv")])))
        self.assertEqual((self.gh.read_json("data.json"), self.gh.read_json("notices.json")), (data, notes))

    def test_new_episode_for_existing_title_is_saved(self):
        asyncio.run(self.pipe.run(Source([photo(1, "Harbor Lights | series | Drama | 2024\nlang: Hindi"), video(2, "Harbor.Lights.S01E01.mkv")])))
        posts = [photo(1, "x"), video(2, "x.mkv"), video(3, "Harbor.Lights.S01E02.mkv"), video(4, "Crimson.mkv")]
        asyncio.run(self.pipe.run(Source(posts)))
        eps = self._titles()["harbor-lights"]["seasons"][0]["episodes"]
        self.assertEqual([e["n"] for e in eps], [1, 2])
        self.assertIn("episodes", [e["type"] for e in self.gh.read_json("notices.json")["items"]])

    def test_failure_is_retried_then_skipped(self):
        calls = {"n": 0}
        async def boom(d):
            calls["n"] += 1; raise ConnectionError("net down")
        posts = [photo(1, "T | movie | Action | 2025"), Post(2, "video", "", "t.mkv", "l", boom), photo(3, "U | movie | Drama | 2024")]
        for expected_last in (1, 1, 3):
            asyncio.run(self.pipe.run(Source(posts)))
            self.assertEqual(self.gh.read_json("sync-state.json")["last_id"], expected_last)
        self.assertEqual(calls["n"], 3)
        self.assertEqual({i["id"] for i in self.gh.read_json("data.json")["items"]}, {"t", "u"})


if __name__ == "__main__":
    unittest.main()
