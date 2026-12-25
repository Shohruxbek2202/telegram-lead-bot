"""
Bot Vercel'da webhooklar bilan ishlaydi (api/*.py). Bu buyruqlar lokal, DATABASE_URL bilan:
python -m bot check                — tokenlar / formalar / sheets / CAPI ulanishini tekshirish
python -m bot setup <base_url>     — Neon schema + Telegram webhook (TG_WEBHOOK_SECRET bilan)
python -m bot import <post_after>  — Meta'dan oxirgi 90 kun leadlari; created_time > post_after bo'lganlari
                                     guruhga yuboriladi + CAPI Lead (server to'xtagan paytda tushib qolganlar)
"""
import logging
import sys

from .config import Config


def check(cfg: Config):
    import json
    import time

    import requests

    from .meta import GRAPH, MetaClient, sha
    from .telegram import Telegram

    tg = Telegram(cfg.tg_token)
    me = tg.call("getMe")
    print("Telegram:", "✅ @" + me["result"]["username"] if me.get("ok") else f"❌ {me}")
    for cid in sorted(cfg.all_chats):
        chat = tg.call("getChat", chat_id=cid)
        print("Guruh:", "✅ " + chat["result"].get("title", "") if chat.get("ok") else f"❌ {cid}: {chat.get('description')}")

    m = MetaClient(cfg)
    try:
        forms = m.forms()
        print(f"Meta page: ✅ {len(forms)} ta forma")
        for f in forms:
            ds = cfg.dataset_for(f["id"])
            print(f"   - {f['name']} ({f['id']}) {f.get('status', '')} → pixel {ds or '❌ biriktirilmagan'}")
    except Exception as e:
        print("Meta page/leads: ❌", e)

    for ds in sorted(cfg.all_datasets):
        try:
            # CAPI tokenlarida granular_scopes ishonchsiz — test event bilan tekshiramiz (Test events'da ko'rinadi, statistikaga tushmaydi)
            ev = [{"event_name": "Lead", "event_time": int(time.time()), "action_source": "system_generated",
                   "user_data": {"ph": [sha("998000000000")]},
                   "custom_data": {"event_source": "crm", "lead_event_source": "Telegram Lead Bot"}}]
            r = requests.post(f"{GRAPH}/{ds}/events", timeout=30, data={
                "data": json.dumps(ev), "test_event_code": "TEST_BOTCHECK", "access_token": cfg.token_for(ds)}).json()
            ok = r.get("events_received") == 1
            print(f"Pixel {ds}: {'✅ CAPI ishlayapti' if ok else '❌ ' + r.get('error', {}).get('message', str(r))[:150]}")
        except Exception as e:
            print(f"Dataset {ds}: ❌", e)

    if cfg.sheets_enabled:
        try:
            from .sheets import Sheets
            s = Sheets(cfg)
            print("Sheets: ✅", s.ws.title)
        except Exception as e:
            print("Sheets: ❌", e)
    else:
        print("Sheets: ⏭  o'chiq")


def setup(cfg: Config, base_url: str):
    import os

    from .db import DB
    from .telegram import Telegram

    DB().init_schema()
    r = Telegram(cfg.tg_token).call("setWebhook", url=f"{base_url.rstrip('/')}/api/tg", secret_token=os.environ["TG_WEBHOOK_SECRET"],
                                    allowed_updates=["callback_query", "message"], drop_pending_updates=False)
    print("Schema ✅, setWebhook:", r)


def import_leads(cfg: Config, post_after: int):
    import time

    from .app import App

    app = App(cfg)
    app.db.set("digest_after", int(time.time()))  # import qilingan statussiz leadlar ertalabki digestga tushmasin
    silent = posted = 0
    for form in app.meta.forms():
        for raw in sorted(app.meta.leads_since(form["id"], int(time.time()) - 90 * 86400), key=lambda l: l["created_time"]):
            created = app._parse_created(raw)
            if created > post_after and not app.db.has_lead(raw["id"]):
                app.handle_new_lead(raw, form, created)
                posted += 1
                time.sleep(1)  # Telegram guruh limiti
            elif app.db.insert_lead(app._lead_row(raw, form, created)):
                silent += 1
    print(f"Import: {silent} ta jim (tarix), {posted} ta guruhga yuborildi")


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    cfg = Config()
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "check":
        return check(cfg)
    if cmd == "setup":
        return setup(cfg, sys.argv[2])
    if cmd == "import":
        return import_leads(cfg, int(sys.argv[2]))
    print(__doc__)


if __name__ == "__main__":
    main()
