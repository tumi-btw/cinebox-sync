"""All settings come from environment variables (GitHub Secrets today, a .env file on a VPS later)."""
import os
from dataclasses import dataclass


def _bool(v, default=False):
    return default if v in (None, "") else str(v).strip().lower() in ("1", "true", "yes", "on")


def _chat(v):
    v = (v or "").strip()
    return int(v) if v.lstrip("-").isdigit() else v


@dataclass
class Settings:
    api_id: int = 0
    api_hash: str = ""
    session: str = ""            # Pyrogram string session of a (spare) account that is a member of the channel
    channel: object = ""         # storage channel id (-100...) or @username
    bot_token: str = ""          # optional: used only to send reports
    admin_chat: object = ""      # where reports go (your user id or the channel)
    gh_repo: str = ""            # e.g. tumi-btw/Btw  (the repo that hosts the app / data.json)
    gh_token: str = ""           # fine-grained token: Contents read/write on that repo
    gh_branch: str = "main"
    storage: str = "none"        # none | s3 | local
    s3_endpoint: str = ""
    s3_bucket: str = ""
    s3_key: str = ""
    s3_secret: str = ""
    s3_region: str = "auto"
    local_dir: str = "out/videos"
    transcode: str = "auto"      # auto | never
    max_batch: int = 20          # posts handled per run
    start_id: int = 0            # first run only: ignore channel posts up to this message id
    dry_run: bool = False
    workdir: str = "work"

    @classmethod
    def from_env(cls, e=os.environ):
        return cls(
            api_id=int(e.get("API_ID") or 0), api_hash=e.get("API_HASH", ""), session=e.get("TG_SESSION", ""),
            channel=_chat(e.get("CHANNEL")), bot_token=e.get("BOT_TOKEN", ""), admin_chat=_chat(e.get("ADMIN_CHAT")),
            gh_repo=e.get("GH_REPO", ""), gh_token=e.get("GH_TOKEN", ""), gh_branch=e.get("GH_BRANCH", "main"),
            storage=(e.get("STORAGE") or "none").lower(), s3_endpoint=e.get("S3_ENDPOINT", ""), s3_bucket=e.get("S3_BUCKET", ""),
            s3_key=e.get("S3_KEY", ""), s3_secret=e.get("S3_SECRET", ""), s3_region=e.get("S3_REGION", "auto"),
            local_dir=e.get("LOCAL_DIR", "out/videos"), transcode=(e.get("TRANSCODE") or "auto").lower(),
            max_batch=int(e.get("MAX_BATCH") or 20), start_id=int(e.get("START_ID") or 0), dry_run=_bool(e.get("DRY_RUN")), workdir=e.get("WORKDIR", "work"),
        )
