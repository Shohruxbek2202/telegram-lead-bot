"""Telegram webhook: status tugmalari va /id."""
import json
import logging
import sys
from http.server import BaseHTTPRequestHandler

sys.path.insert(0, __file__.rsplit("/api/", 1)[0])
from api._http import body, env, same, send  # noqa: E402

log = logging.getLogger("tg-webhook")


class handler(BaseHTTPRequestHandler):
    def do_POST(self):
        if not same(self.headers.get("X-Telegram-Bot-Api-Secret-Token"), env("TG_WEBHOOK_SECRET")):
            return send(self, 401, "unauthorized")
        update = json.loads(body(self) or b"{}")
        from bot.app import App
        from bot.config import Config

        cfg = Config()
        if env("BOT_PAUSED"):  # pauzada faqat BOT_ACTIVE_FORMS guruhlari (status tugmalari) ishlaydi
            active = {cfg.form_chats.get(f) for f in env("BOT_ACTIVE_FORMS").split(",")} - {None}
            msg = (update.get("callback_query") or {}).get("message") or update.get("message") or {}
            if msg.get("chat", {}).get("id") not in active:
                return send(self, 200, "paused")
        app = App(cfg)
        try:
            app.on_update(update)
        except Exception:
            log.exception("Update xatosi")  # 200 qaytaramiz: Telegram xato update'ni cheksiz qayta yubormasin
        finally:
            app.db.conn.close()
        send(self, 200, "ok")
