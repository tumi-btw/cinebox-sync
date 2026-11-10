"""The only file that knows about Telegram. Needs a user session (MTProto) because bots cannot read channel history
or download big files. Use a spare account that is a member of the storage channel."""
import os

from core.pipeline import Post


def patch_peer_ranges(utils):
    """Old Pyrogram releases reject every channel id above 2^31 ("Peer id invalid"), which is any channel created
    in recent years. Widen the accepted ranges (a no-op on current forks that already do this)."""
    if getattr(utils, "MIN_CHANNEL_ID", 0) > -1007852516352:
        utils.MIN_CHANNEL_ID = -1007852516352
    if getattr(utils, "MIN_CHAT_ID", 0) > -999999999999:
        utils.MIN_CHAT_ID = -999999999999
    if getattr(utils, "MAX_USER_ID", 0) < 999999999999:
        utils.MAX_USER_ID = 999999999999


class TelegramSource:
    def __init__(self, s):
        from pyrogram import Client, utils
        patch_peer_ranges(utils)
        self.s = s
        self.c = Client("cinebox-sync", api_id=s.api_id, api_hash=s.api_hash, session_string=s.session, in_memory=True)
        self.chat = None

    async def __aenter__(self):
        await self.c.start()
        await self._warm()
        self.chat = await self.c.get_chat(self.s.channel)
        return self

    async def _warm(self):
        """A fresh session knows no chats yet; walking the dialog list teaches it the channel's access hash."""
        want = self.s.channel
        async for d in self.c.get_dialogs():
            c = d.chat
            if c.id == want or (isinstance(want, str) and c.username and f"@{c.username}".lower() == want.lower()):
                return

    async def __aexit__(self, *a):
        await self.c.stop()

    def _link(self, m):
        u = getattr(self.chat, "username", None)
        return f"https://t.me/{u}/{m.id}" if u else f"https://t.me/c/{str(self.chat.id).replace('-100', '', 1)}/{m.id}"

    def to_post(self, m):
        kind, name = "other", ""
        if m.photo:
            kind, name = "photo", f"{m.id}.jpg"
        elif m.video or (m.document and (m.document.mime_type or "").startswith("video/")):
            f = m.video or m.document
            kind, name = "video", getattr(f, "file_name", None) or f"{m.id}.mp4"

        async def fetch(d, m=m, name=name):
            return await self.c.download_media(m, file_name=os.path.join(d, f"{m.id}_{name}"))

        return Post(id=m.id, kind=kind, caption=m.caption or "", filename=name if kind == "video" else "", link=self._link(m), fetch=fetch)

    async def fetch(self, since, limit):
        new = []
        async for m in self.c.get_chat_history(self.s.channel, limit=2000):
            if m.id <= since:
                break
            new.append(m)
        new.reverse()                                   # oldest first
        return [self.to_post(m) for m in new[:limit]]
