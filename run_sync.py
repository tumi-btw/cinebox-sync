"""Batch mode: look at the channel, handle everything new, exit. Runs for free on GitHub Actions."""
import asyncio
import sys

from config import Settings
from core.pipeline import Pipeline
from core.publisher import GitHub
from core.report import Reporter
from core.storage import make_storage


async def main():
    s = Settings.from_env()
    need = {"API_ID": s.api_id, "API_HASH": s.api_hash, "TG_SESSION": s.session, "CHANNEL": s.channel, "GH_REPO": s.gh_repo, "GH_TOKEN": s.gh_token}
    miss = [k for k, v in need.items() if not v]
    if miss:
        sys.exit("Missing settings: " + ", ".join(miss))
    from sources.telegram_source import TelegramSource
    pipe = Pipeline(s, GitHub(s.gh_repo, s.gh_token, s.gh_branch), make_storage(s), Reporter(s.bot_token, s.admin_chat))
    async with TelegramSource(s) as src:
        res = await pipe.run(src)
    print({k: v for k, v in res.items() if k != "lines"})


asyncio.run(main())
