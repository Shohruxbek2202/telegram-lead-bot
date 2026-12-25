import html
import logging

import requests

log = logging.getLogger("tg")


class Telegram:
    def __init__(self, token: str):
        self.base = f"https://api.telegram.org/bot{token}"

    def call(self, method: str, timeout: int = 30, **params) -> dict:
        r = requests.post(f"{self.base}/{method}", json=params, timeout=timeout + 10)
        data = r.json()
        if not data.get("ok"):
            # "message is not modified" — zararsiz
            if "not modified" not in data.get("description", ""):
                log.error("TG %s xato: %s", method, data)
        return data

    def send(self, chat_id: int, text: str, keyboard=None) -> int | None:
        p = {"chat_id": chat_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True}
        if keyboard:
            p["reply_markup"] = {"inline_keyboard": keyboard}
        return (self.call("sendMessage", **p).get("result") or {}).get("message_id")

    def send_photo(self, chat_id: int, png: bytes, caption: str) -> int | None:
        r = requests.post(f"{self.base}/sendPhoto", data={"chat_id": chat_id, "caption": caption, "parse_mode": "HTML"},
                          files={"photo": ("hisobot.png", png, "image/png")}, timeout=60).json()
        if not r.get("ok"):
            log.error("TG sendPhoto xato: %s", r)
        return (r.get("result") or {}).get("message_id")

    def edit(self, chat_id: int, message_id: int, text: str, keyboard=None):
        p = {"chat_id": chat_id, "message_id": message_id, "text": text, "parse_mode": "HTML",
             "disable_web_page_preview": True, "reply_markup": {"inline_keyboard": keyboard or []}}
        self.call("editMessageText", **p)

    def answer(self, callback_id: str, text: str = "", alert: bool = False):
        self.call("answerCallbackQuery", callback_query_id=callback_id, text=text, show_alert=alert)

    def updates(self, offset: int, timeout: int = 25) -> list[dict]:
        try:
            return self.call("getUpdates", timeout=timeout, offset=offset,
                             allowed_updates=["callback_query", "message"]).get("result", [])
        except requests.RequestException as e:
            log.warning("getUpdates: %s", e)
            return []


def esc(s) -> str:
    return html.escape(str(s or ""))
