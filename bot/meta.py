import hashlib
import json
import logging
import re
import time
from datetime import datetime, timedelta, timezone

import requests

from .config import GRAPH, Config

log = logging.getLogger("meta")

LEAD_FIELDS = "id,created_time,field_data,form_id,campaign_id,campaign_name,adset_id,adset_name,ad_id,ad_name,platform,is_organic"


class MetaError(Exception):
    pass


def _get(url: str, params: dict) -> dict:
    r = requests.get(url, params=params, timeout=30)
    data = r.json()
    if "error" in data:
        raise MetaError(json.dumps(data["error"], ensure_ascii=False))
    return data


def _paged(url: str, params: dict):
    data = _get(url, params)
    while True:
        yield from data.get("data", [])
        nxt = data.get("paging", {}).get("next")
        if not nxt:
            return
        data = _get(nxt, {})


class MetaClient:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self._page_token: str | None = None
        self._forms_cache: tuple[float, list[dict]] = (0, [])

    @property
    def page_token(self) -> str:
        # Leadlarni o'qish uchun Page token kerak — system user token'dan olamiz.
        if not self._page_token:
            d = _get(f"{GRAPH}/{self.cfg.page_id}", {"fields": "access_token,name", "access_token": self.cfg.meta_token})
            self._page_token = d.get("access_token") or self.cfg.meta_token
            log.info("Page: %s", d.get("name"))
        return self._page_token

    def forms(self) -> list[dict]:
        ts, cached = self._forms_cache
        if time.time() - ts < 600 and cached:
            return cached
        forms = list(
            _paged(
                f"{GRAPH}/{self.cfg.page_id}/leadgen_forms",
                {"fields": "id,name,status", "limit": 100, "access_token": self.page_token},
            )
        )
        if self.cfg.form_ids:
            forms = [f for f in forms if f["id"] in self.cfg.form_ids]
        self._forms_cache = (time.time(), forms)
        return forms

    def form(self, form_id: str) -> dict:
        """Forma nomi; boshqa sahifadagi forma (BOT_ACTIVE_FORMS) bo'lsa — to'g'ridan so'raymiz."""
        f = next((f for f in self.forms() if f["id"] == form_id), None)
        if f or not form_id:
            return f or {"id": form_id, "name": ""}
        try:
            return _get(f"{GRAPH}/{form_id}", {"fields": "id,name", "access_token": self.cfg.meta_token})
        except Exception as e:
            log.error("Forma %s nomi olinmadi: %s", form_id, e)
            return {"id": form_id, "name": ""}

    def lead(self, lead_id: str) -> dict:
        return _get(f"{GRAPH}/{lead_id}", {"fields": LEAD_FIELDS, "access_token": self.page_token})

    def ad_account_ids(self, ad_ids: list[str]) -> set[str]:
        """Reklama ID'laridan kabinet(lar)ni aniqlaydi (sarfni olish uchun)."""
        accounts = set()
        for ad_id in ad_ids:
            try:
                accounts.add(_get(f"{GRAPH}/{ad_id}", {"fields": "account_id", "access_token": self.cfg.meta_token})["account_id"])
            except MetaError as e:
                log.warning("Reklama %s kabineti: %s", ad_id, e)
        return accounts

    def ad_spend(self, account_id: str, days: int = 90, token: str | None = None) -> list[dict]:
        """Har reklama bo'yicha kunlik sarf, ko'rish va klik (bugun ham kiradi)."""
        # date_preset=last_Nd bugunni o'z ichiga olmaydi, shuning uchun aniq oraliq.
        today = datetime.now(timezone(timedelta(hours=self.cfg.tz_offset_hours))).date()
        time_range = json.dumps({"since": str(today - timedelta(days=days - 1)), "until": str(today)})
        rows = _paged(
            f"{GRAPH}/act_{account_id}/insights",
            {"level": "ad", "fields": "ad_id,ad_name,adset_name,campaign_name,objective,spend,impressions,clicks",
             "time_increment": 1, "time_range": time_range, "limit": 500, "access_token": token or self.cfg.meta_token},
        )
        return [{
            "ad_id": r["ad_id"],
            "ad_name": r.get("ad_name", ""),
            "adset_name": r.get("adset_name", ""),
            "campaign_name": r.get("campaign_name", ""),
            "objective": r.get("objective", ""),
            "date": r["date_start"],
            "spend": float(r.get("spend") or 0),
            "impressions": int(r.get("impressions") or 0),
            "clicks": int(r.get("clicks") or 0),
        } for r in rows]

    def leads_since(self, form_id: str, since_ts: int) -> list[dict]:
        filtering = json.dumps([{"field": "time_created", "operator": "GREATER_THAN", "value": since_ts}])
        return list(
            _paged(
                f"{GRAPH}/{form_id}/leads",
                {"fields": LEAD_FIELDS, "filtering": filtering, "limit": 100, "access_token": self.page_token},
            )
        )


# ---------- lead parsing ----------

NAME_KEYS = ("full_name", "first_name", "last_name", "name", "ism", "имя")
PHONE_KEYS = ("phone_number", "phone", "telefon", "телефон")
EMAIL_KEYS = ("email",)


def parse_fields(field_data: list[dict]) -> dict[str, str]:
    return {f["name"]: ", ".join(f.get("values") or []) for f in field_data}


def pick(fields: dict[str, str], keys) -> str:
    found = [v for k, v in fields.items() if any(key in k.lower() for key in keys) and v]
    return " ".join(found[:2]) if keys is NAME_KEYS else (found[0] if found else "")


def normalize_phone(phone: str, cc: str) -> str:
    d = re.sub(r"\D", "", phone or "")
    if not d:
        return ""
    if len(d) == 9 and cc:  # 90 123 45 67 -> 998901234567
        d = cc + d
    return d


def sha(v: str) -> str:
    return hashlib.sha256(v.strip().lower().encode()).hexdigest()


# ---------- Conversions API ----------


def norm_name(v: str) -> str:
    """Meta: kichik harf, tinish belgilarisiz (UTF-8 harflar qoladi)."""
    return re.sub(r"[^\w]", "", (v or "").lower().replace("_", ""))


def user_data_for(cfg: Config, lead: dict) -> dict:
    """Lead haqidagi barcha moslash kalitlari (Meta talabiga ko'ra normallashtirilgan va SHA256)."""
    user_data: dict = {"lead_id": int(lead["lead_id"])}
    try:
        fields = json.loads(lead.get("fields_json") or "{}")
    except ValueError:
        fields = {}

    # Telefonlar: asosiy + formadagi qo'shimcha raqam ("raqamingiz" kabi savollar)
    phones = [normalize_phone(lead.get("phone") or "", cfg.default_country_code)]
    phones += [normalize_phone(v, cfg.default_country_code) for k, v in fields.items() if "raqam" in k.lower()]
    phones = list(dict.fromkeys(p for p in phones if 11 <= len(p) <= 15))
    if phones:
        user_data["ph"] = [sha(p) for p in phones]
    if lead.get("email"):
        user_data["em"] = [sha(lead["email"])]

    parts = [norm_name(x) for x in (lead.get("name") or "").split()]
    parts = [x for x in parts if x]
    if parts:
        user_data["fn"] = [sha(parts[0])]
    if len(parts) > 1:
        user_data["ln"] = [sha(parts[-1])]

    city = next((v for k, v in fields.items() if any(c in k.lower() for c in ("city", "shahar", "viloyat", "город"))), "")
    if norm_name(city):
        user_data["ct"] = [sha(norm_name(city))]
    if cfg.default_country_code == "998":
        user_data["country"] = [sha("uz")]
    user_data["external_id"] = [sha(str(lead["lead_id"]))]
    return user_data


def send_capi(cfg: Config, lead: dict, event_name: str, event_time: int | None = None) -> tuple[bool, str]:
    user_data = user_data_for(cfg, lead)

    event = {
        "event_name": event_name,
        # Qayta yuborishda (retry) Meta dublikatni tashlab yuboradi
        "event_id": f"{lead['lead_id']}:{event_name}",
        "event_time": event_time or int(time.time()),
        "action_source": "system_generated",
        "user_data": user_data,
        "custom_data": {"event_source": "crm", "lead_event_source": "Telegram Lead Bot"},
    }
    dataset = cfg.dataset_for(lead.get("form_id") or "")
    if not dataset:
        log.error("Forma %s uchun dataset yo'q", lead.get("form_id"))
        return False, "no dataset for form"
    payload = {"data": json.dumps([event]), "access_token": cfg.token_for(dataset)}
    if code := cfg.test_code_for(dataset):
        payload["test_event_code"] = code
    try:
        r = requests.post(f"{GRAPH}/{dataset}/events", data=payload, timeout=30)
        body = r.text
        ok = r.ok and r.json().get("events_received", 0) >= 1
    except Exception as e:  # tarmoq xatosi — keyinroq qayta yuboriladi
        ok, body = False, repr(e)
    (log.info if ok else log.error)("CAPI %s lead=%s dataset=%s -> %s", event_name, lead["lead_id"], dataset, body[:300])
    return ok, body
