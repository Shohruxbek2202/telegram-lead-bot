import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone

from .config import BUTTONS, JUNK_REASONS, NOANSWER_MAX, REMIND_HOURS, STATUS_BY_KEY, Config
from .db import DB
from .meta import EMAIL_KEYS, NAME_KEYS, PHONE_KEYS, MetaClient, parse_fields, pick, send_capi
from .sheets import Sheets
from .telegram import Telegram, esc

log = logging.getLogger("app")

# Lead kartochkasida alohida ko'rsatilmaydigan (asosiy) maydonlar
MAIN_KEYS = NAME_KEYS + PHONE_KEYS + EMAIL_KEYS


class App:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.db = DB()
        self.meta = MetaClient(cfg)
        self.tg = Telegram(cfg.tg_token)
        self.sheets = Sheets(cfg) if cfg.sheets_enabled else None
        self.tz = timezone(timedelta(hours=cfg.tz_offset_hours))
        if not self.sheets:
            log.warning("Google Sheets o'chiq (GOOGLE_SHEET_ID / service account yo'q)")
        if cfg.test_event_codes:
            log.warning("CAPI TEST rejimida: %s", cfg.test_event_codes)

    # ---------- rendering ----------

    def _fmt_time(self, ts: int) -> str:
        return datetime.fromtimestamp(ts, self.tz).strftime("%d.%m.%Y %H:%M")

    def render(self, lead: dict, header: str = "") -> tuple[str, list]:
        fields = json.loads(lead["fields_json"] or "{}")
        extra = {k: v for k, v in fields.items() if not any(m in k.lower() for m in MAIN_KEYS)}
        st = STATUS_BY_KEY[lead["status"]]
        lines = [header, ""] if header else []
        lines += [
            f"<b>{esc(st.label)}</b>  ·  lead #{esc(lead['lead_id'])}",
            "",
            f"👤 <b>{esc(lead['name']) or '—'}</b>",
            f"📱 {esc(lead['phone']) or '—'}",
        ]
        if lead["email"]:
            lines.append(f"✉️ {esc(lead['email'])}")
        for k, v in extra.items():
            lines.append(f"▫️ {esc(k.replace('_', ' '))}: {esc(v)}")
        lines += [
            "",
            f"📣 {esc(lead['campaign_name'])}" + (f" / {esc(lead['ad_name'])}" if lead["ad_name"] else ""),
            f"📝 {esc(lead['form_name'])} · {esc(lead['platform'])} · {self._fmt_time(lead['created_time'])}",
        ]
        if lead["status_by"]:
            lines.append(f"🔄 {esc(lead['status_by'])} · {self._fmt_time(lead['status_at'])}")

        buttons = [
            {"text": STATUS_BY_KEY[k].label, "callback_data": f"st:{k}:{lead['lead_id']}"}
            for k in BUTTONS
            if k != lead["status"] or k == "noanswer"  # har "Ko'tarmadi" bosish = yangi urinish
        ]
        keyboard = [buttons[i : i + 2] for i in range(0, len(buttons), 2)]
        return "\n".join(lines), keyboard

    # ---------- Meta poller ----------

    def handle_webhook_lead(self, leadgen_id: str, form_id: str) -> bool:
        """Meta leadgen webhook. False = bu forma botniki emas (META_FORM_IDS'da yo'q)."""
        if self.cfg.form_ids and form_id not in self.cfg.form_ids:
            return False
        if self.db.has_lead(leadgen_id):
            return True
        raw = self.meta.lead(leadgen_id)
        form = self.meta.form(raw.get("form_id") or form_id)
        self.handle_new_lead(raw, form, self._parse_created(raw))
        return True

    def _parse_created(self, raw: dict) -> int:
        return int(datetime.strptime(raw["created_time"], "%Y-%m-%dT%H:%M:%S%z").timestamp())

    def restore_lead(self, lead_id: str) -> dict | None:
        """Bazada yo'q lead (masalan server ko'chirilgandan keyin eski kartochka) — Meta'dan qayta tiklaymiz."""
        try:
            raw = self.meta.lead(lead_id)
        except Exception as e:
            log.error("Lead %s tiklanmadi: %s", lead_id, e)
            return None
        form = self.meta.form(raw.get("form_id"))
        self.db.insert_lead(self._lead_row(raw, form, self._parse_created(raw)))
        log.info("Lead %s Meta'dan tiklandi", lead_id)
        return self.db.lead(lead_id)

    def _lead_row(self, raw: dict, form: dict, created: int) -> dict:
        fields = parse_fields(raw.get("field_data", []))
        return {
            "lead_id": raw["id"],
            "created_time": created,
            "form_id": form["id"],
            "form_name": form["name"],
            "campaign_id": raw.get("campaign_id", ""),
            "campaign_name": raw.get("campaign_name") or ("Organik" if raw.get("is_organic") else ""),
            "adset_id": raw.get("adset_id", ""),
            "adset_name": raw.get("adset_name", ""),
            "ad_id": raw.get("ad_id", ""),
            "ad_name": raw.get("ad_name", ""),
            "platform": {"fb": "Facebook", "ig": "Instagram"}.get(raw.get("platform", ""), raw.get("platform", "")),
            "name": pick(fields, NAME_KEYS),
            "phone": pick(fields, PHONE_KEYS),
            "email": pick(fields, EMAIL_KEYS),
            "fields_json": json.dumps(fields, ensure_ascii=False),
            "status": "new",
        }

    def handle_new_lead(self, raw: dict, form: dict, created: int):
        fields = parse_fields(raw.get("field_data", []))
        if not self.db.insert_lead(self._lead_row(raw, form, created)):
            return  # boshqa so'rov allaqachon olgan (Meta webhook qayta yuborishi)
        lead = self.db.lead(raw["id"])
        log.info("Yangi lead %s: %s %s", lead["lead_id"], lead["name"], lead["phone"])

        text, kb = self.render(lead)
        msg_id = self.tg.send(self.cfg.chat_for(lead["form_id"]), text, kb)
        self.db.update_lead(lead["lead_id"], tg_message_id=msg_id)

        if self.sheets:
            try:
                extra = "; ".join(f"{k}: {v}" for k, v in fields.items() if not any(m in k.lower() for m in MAIN_KEYS))
                row = self.sheets.append(lead, extra)
                self.db.update_lead(lead["lead_id"], sheet_row=row)
            except Exception as e:
                log.error("Sheets append: %s", e)

        ok, resp = send_capi(self.cfg, lead, STATUS_BY_KEY["new"].event_name, created)
        self.db.log_event(lead["lead_id"], "new", "system", ok, resp)

    def backfill_ads(self):
        """Reklama ma'lumoti yo'q eski leadlarni Meta'dan to'ldiradi (kabinetga ruxsat berilgandan keyin)."""
        for lead_id in self.db.leads_without_ad():
            try:
                raw = self.meta.lead(lead_id)
            except Exception as e:
                log.warning("Lead %s reklama ma'lumoti: %s", lead_id, e)
                continue
            self.db.update_lead(
                lead_id,
                campaign_id=raw.get("campaign_id", ""),
                campaign_name=raw.get("campaign_name") or ("Organik" if raw.get("is_organic") else ""),
                adset_id=raw.get("adset_id", ""),
                adset_name=raw.get("adset_name", ""),
                ad_id=raw.get("ad_id", ""),
                ad_name=raw.get("ad_name", ""),
            )

    def ad_spend_rows(self) -> list[dict]:
        """Reklamalar sarfi, Neon kv'da 30 daqiqa keshlanadi (dashboard: qualified lead narxi)."""
        cache = self.db.get("ad_spend") or {}
        if time.time() - cache.get("at", 0) < 1800:
            return cache.get("rows", [])
        ad_ids = {r["ad_id"] for r in self.db.query("SELECT DISTINCT ad_id FROM leads WHERE ad_id <> ''")}
        known = set(cache.get("known_ads", []))
        accounts = set(cache.get("accounts", [])) | self.meta.ad_account_ids(sorted(ad_ids - known))
        rows = []
        for acc in accounts:
            try:
                rows += self.meta.ad_spend(acc)
            except Exception as e:
                log.warning("Kabinet %s sarfi: %s", acc, e)
        self.db.set("ad_spend", {"at": time.time(), "rows": rows, "accounts": sorted(accounts), "known_ads": sorted(ad_ids | known)})
        return rows

    def retry_failed_capi(self):
        for ev in self.db.failed_events():
            lead = self.db.lead(ev["lead_id"])
            if not lead:
                continue
            ok, resp = send_capi(self.cfg, lead, STATUS_BY_KEY[ev["status"]].event_name, ev["at"])
            self.db.log_event(ev["lead_id"], ev["status"], ev["user"], ok, resp)

    # ---------- Kunlik qayta yuborish ----------

    def maybe_repost_pending(self, only_forms: set[str] | None = None):
        """Har kuni (cron) oxirgi DIGEST_DAYS kun ichida belgilanmagan leadlarni guruhga qayta tushiradi."""
        now = datetime.now(self.tz)
        today = now.strftime("%Y-%m-%d")
        if self.db.get("digest_date") == today:
            return
        self.db.set("digest_date", today)  # xato bo'lsa ham bir kunda bir marta
        # digest_after: boshqa serverdan ko'chirishda statussiz import qilingan eski leadlar qayta yuborilmasin
        since = max(int(now.timestamp()) - self.cfg.digest_days * 86400, self.db.get("digest_after", 0))
        leads = self.db.pending_leads(since)
        if only_forms is not None:  # bot pauzada: faqat BOT_ACTIVE_FORMS leadlari qayta yuboriladi
            leads = [l for l in leads if l["form_id"] in only_forms]
        if not leads:
            log.info("Kunlik qayta yuborish: belgilanmagan lead yo'q")
            return
        log.info("Kunlik qayta yuborish: %d ta belgilanmagan lead", len(leads))
        for chat in {self.cfg.chat_for(l["form_id"]) for l in leads}:
            n = sum(self.cfg.chat_for(l["form_id"]) == chat for l in leads)
            self.tg.send(
                chat,
                f"🔁 <b>Kechagi leadlar</b> — status belgilanmagan: <b>{n} ta</b>\n"
                f"(oxirgi {self.cfg.digest_days} kun). Iltimos, har biriga status bosing 👇",
            )
        for lead in leads:
            days = (now.date() - datetime.fromtimestamp(lead["created_time"], self.tz).date()).days
            ago = "bugun" if days == 0 else "kecha" if days == 1 else f"{days} kun oldin"
            text, kb = self.render(lead, header=f"🔁 <b>Qayta: {ago} kelgan, status belgilanmagan</b>")
            if msg_id := self.tg.send(self.cfg.chat_for(lead["form_id"]), text, kb):
                self.db.update_lead(lead["lead_id"], tg_message_id=msg_id)
            time.sleep(1)  # Telegram guruh limiti (~20 xabar/daqiqa)

    def daily_report(self):
        """REPORT_CHATS guruhlariga kechagi kun hisoboti (rasm + yig'ma izoh), kuniga bir marta."""
        from . import report  # Pillow faqat hisobotga kerak: import xatosi lid oqimini to'xtatmasin

        now = datetime.now(self.tz)
        for chat, spec in self.cfg.report_chats.items():
            if self.db.get(f"hisobot:{chat}") == f"{now:%Y-%m-%d}":
                continue  # bugun sarf bilan yuborilgan; sarfsiz yuborilgan bo'lsa qayta ishga tushirishda yana urinadi
            self.db.set(f"hisobot:{chat}", f"{now:%Y-%m-%d}")
            name, _, account = spec.partition(":")
            forms = [f for f in set(self.cfg.form_ids) | set(self.cfg.form_chats) if self.cfg.chat_for(f) == chat]
            rows = []
            # bot tokeni mijoz akkauntini ko'rmasligi mumkin: avval shu mijoz pikseli (CAPI) tokeni, keyin asosiy token
            tokens = dict.fromkeys([os.getenv("META_REPORT_TOKEN", "")] * bool(os.getenv("META_REPORT_TOKEN")) + [self.cfg.token_for(self.cfg.dataset_for(f)) for f in forms] + [self.cfg.meta_token])
            for i, tok in enumerate(tokens if account else []):
                try:
                    if rows := self.meta.ad_spend(account, days=16, token=tok):
                        break
                except Exception as e:
                    log.warning("Hisobot %s: sarf (%d-token): %s", name, i + 1, e)
            if not account:
                rows = self.ad_spend_rows()
            leads = self.db.query(
                "SELECT created_time,status,status_by,ad_id,ad_name,campaign_name FROM leads WHERE form_id = ANY(%s) AND created_time >= %s",
                (forms, int(now.timestamp()) - 16 * 86400))
            if not forms:
                log.warning("Hisobot: %s (%s) guruhiga forma bog'lanmagan", name, chat)
                continue
            st = report.stats(leads, rows, now.date() - timedelta(days=1), self.tz)
            if not st["have_spend"]:
                self.db.set(f"hisobot:{chat}", f"{now:%Y-%m-%d}:nospend")
            png, cap = report.image(name, st), report.caption(name, st)
            if msg_id := self.tg.send_photo(chat, png, cap):
                # yangi hisobot tepaga qadaladi, kechagisi olinadi (botga guruhda "Pin messages" huquqi kerak)
                if old := self.db.get(f"hisobot_pin:{chat}"):
                    self.tg.call("unpinChatMessage", chat_id=chat, message_id=old)
                self.tg.call("pinChatMessage", chat_id=chat, message_id=msg_id, disable_notification=True)
                self.db.set(f"hisobot_pin:{chat}", msg_id)

    def send_due_reminders(self):
        """Vaqti kelgan eslatmalar (kv rem:<lead>) — kartani guruhga qayta chiqaradi. Har webhook/cron'da, 5 daqiqada bir marta."""
        now = int(time.time())
        if now - (self.db.get("rem_check") or 0) < 300 or not 9 <= datetime.now(self.tz).hour < 21:
            return  # tunda yubormaymiz: vaqti o'tganlari ertalab birinchi so'rovda chiqadi
        self.db.set("rem_check", now)
        # shortcut: Vercel cron kuniga 1 marta, eslatmalar shu sababli webhook/tugma kelganda tekshiriladi; trafik yo'q soatlarda kechikadi
        for r in self.db.query("SELECT k, v FROM kv WHERE left(k, 4) = 'rem:'"):
            rem, lead_id = json.loads(r["v"]), r["k"][4:]
            if rem["at"] > now:
                continue
            self.db.delete(r["k"])
            lead = self.db.lead(lead_id)
            if not lead or lead["status"] not in ("noanswer", "callback", "self", "think"):
                continue
            head = {"noanswer": f"📵 <b>Qayta qo'ng'iroq qiling</b> ({rem.get('n', 1) + 1}-urinish)",
                    "callback": "⏰ <b>Qo'ng'iroq vaqti keldi</b>",
                    "self": "🙋 <b>O'zi bog'lanmadi</b> — qo'ng'iroq qiling",
                    "think": "🤔 <b>O'ylab ko'rdimi?</b> — qo'ng'iroq qiling"}[lead["status"]]
            text, kb = self.render(lead, header=head)
            if msg_id := self.tg.send(self.cfg.chat_for(lead["form_id"]), text, kb):
                self.db.update_lead(lead_id, tg_message_id=msg_id)
            time.sleep(1)

    # ---------- Telegram ----------

    def on_callback(self, cq: dict):
        user = cq["from"]
        chat_id = cq.get("message", {}).get("chat", {}).get("id")
        if chat_id not in self.cfg.all_chats or (self.cfg.tg_allowed_users and user["id"] not in self.cfg.tg_allowed_users):
            return self.tg.answer(cq["id"], "Ruxsat yo'q", alert=True)

        try:
            kind, arg, lead_id = cq["data"].split(":", 2)
        except ValueError:
            return self.tg.answer(cq["id"])
        lead = self.db.lead(lead_id) or self.restore_lead(lead_id)
        if not lead or (kind == "st" and arg not in STATUS_BY_KEY):
            return self.tg.answer(cq["id"], "Lead topilmadi", alert=True)
        msg_id = cq["message"]["message_id"]

        # Pastki menyular: "Keyin qo'ng'iroq" -> vaqt, "Sifatsiz" -> sabab, "Orqaga" -> asosiy tugmalar
        sub = None
        if kind == "st" and arg == "callback":
            sub = [[{"text": t, "callback_data": f"cb:{v}:{lead_id}"} for t, v in (("1 soat", "1"), ("3 soat", "3"), ("Ertaga 10:00", "m"))]]
        elif kind == "st" and arg == "junk":
            sub = [[{"text": t, "callback_data": f"jk:{k}:{lead_id}"}] for k, t in JUNK_REASONS.items()]
        if sub is not None or kind == "bk":
            text, kb = self.render(lead)
            if sub is not None:
                kb = sub + [[{"text": "↩️ Orqaga", "callback_data": f"bk:-:{lead_id}"}]]
            self.tg.edit(chat_id, msg_id, text, kb)
            return self.tg.answer(cq["id"])

        status = {"cb": "callback", "jk": "junk"}.get(kind, arg)
        if status not in STATUS_BY_KEY or (kind == "jk" and arg not in JUNK_REASONS) or (kind == "cb" and arg not in ("1", "3", "m")):
            return self.tg.answer(cq["id"])
        if lead["status"] == status and status not in ("noanswer", "callback"):
            return self.tg.answer(cq["id"], "Status allaqachon shu")

        who = user.get("first_name", "") + (f" (@{user['username']})" if user.get("username") else "")
        if kind == "jk":
            who += f" — {JUNK_REASONS[arg]}"
        now = int(time.time())

        # Eslatma (kv rem:<lead>): qachon karta guruhga qayta chiqadi
        rem_key, remind_at, n = f"rem:{lead_id}", None, 0
        tomorrow10 = int((datetime.now(self.tz) + timedelta(days=1)).replace(hour=10, minute=0, second=0).timestamp())
        if status == "noanswer":
            n = (self.db.get(rem_key) or {}).get("n", 0) + 1
            if n >= NOANSWER_MAX:
                status = "noreach"
            else:
                remind_at = now + 2 * 3600 if n == 1 else tomorrow10
        elif kind == "cb":
            remind_at = tomorrow10 if arg == "m" else now + int(arg) * 3600
        elif status in REMIND_HOURS:
            remind_at = now + REMIND_HOURS[status] * 3600
        if remind_at:
            self.db.set(rem_key, {"at": remind_at, "n": n})
        else:
            self.db.delete(rem_key)

        self.db.update_lead(lead_id, status=status, status_by=who, status_at=now)
        lead = self.db.lead(lead_id)

        st = STATUS_BY_KEY[status]
        ok, resp = send_capi(self.cfg, lead, st.event_name, now) if st.event_name else (True, "skip: Meta'ga yuborilmaydi")
        self.db.log_event(lead_id, status, who, ok, resp)
        when = f" · eslatma {datetime.fromtimestamp(remind_at, self.tz).strftime('%d.%m %H:%M')}" if remind_at else ""
        meta = "" if not st.event_name else " ✓ Meta'ga yuborildi" if ok else " (Meta'ga keyinroq qayta yuboriladi)"
        self.tg.answer(cq["id"], st.label + when + meta)

        text, kb = self.render(lead)
        self.tg.edit(chat_id, cq["message"]["message_id"], text, kb)
        # Lead qayta yuborilgan bo'lsa, ikkinchi kartochka ham yangilansin
        if lead["tg_message_id"] and lead["tg_message_id"] != cq["message"]["message_id"]:
            self.tg.edit(chat_id, lead["tg_message_id"], text, kb)

        if self.sheets:
            try:
                row = self.sheets.set_status(lead, status, who, now)
                if row and row != lead["sheet_row"]:
                    self.db.update_lead(lead_id, sheet_row=row)
            except Exception as e:
                log.error("Sheets status: %s", e)

    def on_message(self, msg: dict):
        text = (msg.get("text") or "").strip()
        if text.startswith("/id"):
            self.tg.send(msg["chat"]["id"], f"chat_id: <code>{msg['chat']['id']}</code>\nuser_id: <code>{msg['from']['id']}</code>")

    def on_update(self, u: dict):
        if "callback_query" in u:
            self.on_callback(u["callback_query"])
        elif "message" in u:
            self.on_message(u["message"])
        try:
            self.send_due_reminders()
        except Exception:
            log.exception("Eslatmalar")
