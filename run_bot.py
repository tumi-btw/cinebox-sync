"""Live mode for later (any always-on machine): reacts to new channel posts instantly. Same core, same settings."""
import asyncio

from pyrogram import filters, idle

from config import Settings
from core.pipeline import Pipeline
from core.publisher import GitHub
from core.report import Reporter
from core.storage import make_storage
from sources.telegram_source import TelegramSource


async def main():
    s = Settings.from_env()
    pipe = Pipeline(s, GitHub(s.gh_repo, s.gh_token, s.gh_branch), make_storage(s), Reporter(s.bot_token, s.admin_chat))
    lock = asyncio.Lock()
    async with TelegramSource(s) as src:
        async with lock:
            await pipe.run(src)                                   # catch up on anything posted while we were offline

        @src.c.on_message(filters.chat(s.channel))
        async def on_post(_, m):
            async with lock:
                await pipe.process([src.to_post(m)])

        await idle()


asyncio.run(main())
