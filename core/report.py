import requests


class Reporter:
    """Sends a short summary to Telegram through the bot token. Silent no-op when not configured."""

    def __init__(self, token="", chat=""):
        self.token, self.chat = token, chat

    def send(self, text):
        if not (self.token and self.chat and text):
            return
        try:
            requests.post(f"https://api.telegram.org/bot{self.token}/sendMessage", json={"chat_id": self.chat, "text": text[:3900], "disable_web_page_preview": True}, timeout=20)
        except Exception:
            pass
