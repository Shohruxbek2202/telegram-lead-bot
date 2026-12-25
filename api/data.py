"""Dashboard uchun faqat-o'qish API: GET /api/data (Bearer DASHBOARD_API_TOKEN)."""
import logging
import sys
from http.server import BaseHTTPRequestHandler

sys.path.insert(0, __file__.rsplit("/api/", 1)[0])
from api._http import env, same, send  # noqa: E402

log = logging.getLogger("data")


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if not same(self.headers.get("Authorization"), f"Bearer {env('DASHBOARD_API_TOKEN')}"):
            return send(self, 401, {"error": "unauthorized"})
        from bot.api import snapshot
        from bot.app import App
        from bot.config import Config

        app = App(Config())
        try:
            send(self, 200, snapshot(app))
        except Exception as e:
            log.exception("API xatosi")
            send(self, 500, {"error": str(e)})
        finally:
            app.db.conn.close()
