"""Kunlik cron (vercel.json): CAPI retry + belgilanmagan leadlarni qayta yuborish + reklama sarfi keshi."""
import logging
import sys
from http.server import BaseHTTPRequestHandler

sys.path.insert(0, __file__.rsplit("/api/", 1)[0])
from api._http import env, same, send  # noqa: E402

log = logging.getLogger("cron")


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if not same(self.headers.get("Authorization"), f"Bearer {env('CRON_SECRET')}"):
            return send(self, 401, "unauthorized")
        from bot.app import App
        from bot.config import Config

        app = App(Config())
        done = []
        try:
            active = {f for f in env("BOT_ACTIVE_FORMS").split(",") if f}
            steps = (lambda: app.maybe_repost_pending(active), app.send_due_reminders, app.daily_report) if env("BOT_PAUSED") else (app.retry_failed_capi, app.maybe_repost_pending, app.send_due_reminders, app.ad_spend_rows, app.daily_report)
            for step in steps:
                try:
                    step()
                    done.append(getattr(step, "__name__", "repost_active_forms"))
                except Exception:
                    log.exception("Cron %s", getattr(step, "__name__", "repost_active_forms"))
        finally:
            app.db.conn.close()
        send(self, 200, {"done": done})
