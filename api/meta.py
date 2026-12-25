"""Meta Page leadgen webhook. Bot formalari (META_FORM_IDS) shu yerda; qolganlari FORWARD_WEBHOOK_URL ga."""
import hashlib
import hmac
import json
import logging
import sys
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse

import requests

sys.path.insert(0, __file__.rsplit("/api/", 1)[0])
from api._http import body, env, same, send  # noqa: E402

log = logging.getLogger("meta-webhook")


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
        if q.get("hub.mode") == "subscribe" and same(q.get("hub.verify_token"), env("VERIFY_TOKEN")):
            return send(self, 200, q.get("hub.challenge", ""))
        send(self, 403, "forbidden")

    def do_POST(self):
        raw = body(self)
        if secret := env("APP_SECRET"):
            sig = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
            if not same(self.headers.get("X-Hub-Signature-256"), sig):
                return send(self, 401, "bad signature")
        # shortcut: APP_SECRET bo'lmasa imzo tekshirilmaydi; lead baribir Graph'dan o'z tokenimiz bilan olinadi
        try:
            payload = json.loads(raw)
        except ValueError:
            return send(self, 400, "bad json")

        from bot.app import App
        from bot.config import Config

        app = App(Config())
        foreign = []
        try:
            for entry in payload.get("entry", []):
                for ch in entry.get("changes", []):
                    v = ch.get("value", {})
                    if ch.get("field") != "leadgen" or not v.get("leadgen_id"):
                        continue
                    fid = str(v.get("form_id", ""))
                    if env("BOT_PAUSED") and fid in app.cfg.form_ids and fid not in env("BOT_ACTIVE_FORMS").split(","):
                        continue  # bot to'xtatilgan: o'z formalarimiz e'tiborsiz (BOT_ACTIVE_FORMS bundan mustasno), boshqalar forward bo'laveradi
                    if not app.handle_webhook_lead(str(v["leadgen_id"]), str(v.get("form_id", ""))):
                        foreign.append(ch)
            try:
                app.send_due_reminders()
            except Exception:
                log.exception("Eslatmalar")
        except Exception:
            log.exception("Lead xatosi")  # 500 → Meta qayta yuboradi; dublikat insert_lead'da to'xtaydi
            return send(self, 500, "error")
        finally:
            app.db.conn.close()

        if foreign and (url := env("FORWARD_WEBHOOK_URL")):
            fwd = {"object": "page", "entry": [{"id": env("META_PAGE_ID"), "changes": foreign}]}
            try:
                r = requests.post(url, json=fwd, timeout=20)
                log.info("Forward %d ta lead → %s", len(foreign), r.status_code)
            except requests.RequestException as e:
                log.error("Forward xatosi: %s", e)
        send(self, 200, "ok")
