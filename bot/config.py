import base64
import json
import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()

GRAPH_VERSION = os.getenv("GRAPH_VERSION", "v26.0")
GRAPH = f"https://graph.facebook.com/{GRAPH_VERSION}"


# Telegram'dagi status -> Meta CAPI event_name.
# Conversion Leads uchun event_name = CRM'dagi bosqich nomi. Events Manager'da
# shu nomlar ko'rinadi va optimizatsiya uchun bittasini (odatda QualifiedLead) tanlaysiz.
@dataclass(frozen=True)
class Status:
    key: str
    label: str
    event_name: str | None  # None = Meta'ga yuborilmaydi (lid hali hal qilinmagan)


STATUSES = [
    Status("new", "🆕 Yangi", "Lead"),
    Status("qualified", "✅ Sifatli", "QualifiedLead"),
    Status("sold", "💰 Zakaz berdi", "Converted"),
    Status("noanswer", "📵 Ko'tarmadi", None),
    Status("callback", "⏰ Keyin qo'ng'iroq", "Contacted"),
    Status("self", "🙋 O'zi bog'lanadi", "Contacted"),
    Status("think", "🤔 O'ylab ko'radi", "Contacted"),
    Status("junk", "❌ Sifatsiz", "Disqualified"),
    # tugmada yo'q: eski kartochkalar va avtomatik holat
    Status("contacted", "📞 Bog'lanildi", "Contacted"),
    Status("noreach", "🔕 Javobsiz (3 marta ko'tarmadi)", None),
]
STATUS_BY_KEY = {s.key: s for s in STATUSES}
BUTTONS = ["qualified", "sold", "noanswer", "callback", "self", "think", "junk"]
# Sifatsiz sababi (status_by ga qo'shiladi, Sheets/dashboard'da ko'rinadi)
JUNK_REASONS = {"num": "noto'g'ri raqam", "mis": "adashib bosgan", "no": "qiziqmaydi", "geo": "boshqa shahar/davlat"}
# Eslatma: status -> necha soatdan keyin karta qayta chiqadi
REMIND_HOURS = {"self": 24, "think": 48}
NOANSWER_MAX = 3  # shuncha marta ko'tarmasa -> noreach


def _req(name: str) -> str:
    v = os.getenv(name, "").strip()
    if not v:
        raise SystemExit(f"❌ .env: {name} kiritilmagan")
    return v


def _ids(name: str) -> set[int]:
    return {int(x) for x in os.getenv(name, "").replace(" ", "").split(",") if x}


def _pairs(name: str) -> dict[str, str]:
    out = {}
    for part in os.getenv(name, "").replace(" ", "").split(","):
        if part:
            k, _, v = part.partition(":")
            out[k] = v
    return out


def _test_codes() -> dict[str, str]:
    raw = os.getenv("META_TEST_EVENT_CODE", "").strip()
    if raw and ":" not in raw:
        return {"*": raw}
    return _pairs("META_TEST_EVENT_CODE")


def _google_creds() -> dict | None:
    raw = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if raw:
        if not raw.startswith("{"):
            raw = base64.b64decode(raw).decode()
        return json.loads(raw)
    path = os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE", "").strip()
    if path:
        with open(path) as f:
            return json.load(f)
    return None


@dataclass
class Config:
    meta_token: str = field(default_factory=lambda: _req("META_ACCESS_TOKEN"))
    page_id: str = field(default_factory=lambda: _req("META_PAGE_ID"))
    # Asosiy dataset (pixel). META_FORM_DATASETS'da yo'q formalar shunga ketadi.
    dataset_id: str = field(default_factory=lambda: os.getenv("META_DATASET_ID", "").strip())
    # Har formaga alohida pixel: "form_id:dataset_id,form_id2:dataset_id2"
    form_datasets: dict[str, str] = field(default_factory=lambda: _pairs("META_FORM_DATASETS"))
    # Har pixelga alohida CAPI token (Events Manager'da yaratilgan): "dataset_id:token,dataset_id2:token2"
    # Yo'q bo'lsa META_ACCESS_TOKEN ishlatiladi.
    dataset_tokens: dict[str, str] = field(default_factory=lambda: _pairs("META_DATASET_TOKENS"))
    # "TEST123" (hammasiga) yoki "dataset_id:TEST123,dataset_id2:TEST456" — test kodlari har datasetda har xil
    test_event_codes: dict[str, str] = field(default_factory=lambda: _test_codes())
    form_ids: set[str] = field(
        default_factory=lambda: {x for x in os.getenv("META_FORM_IDS", "").replace(" ", "").split(",") if x}
    )

    tg_token: str = field(default_factory=lambda: _req("TELEGRAM_BOT_TOKEN"))
    tg_chat_id: int = field(default_factory=lambda: int(_req("TELEGRAM_CHAT_ID")))
    # Har formaga alohida guruh: "form_id:chat_id,form_id2:chat_id2". Yo'q formalar TELEGRAM_CHAT_ID ga ketadi.
    form_chats: dict[str, int] = field(default_factory=lambda: {k: int(v) for k, v in _pairs("TELEGRAM_FORM_CHATS").items()})
    # REPORT_CHATS="-100123:Mijoz A,-100456:Mijoz B" — kunlik hisobot (cron 09:00) shu guruhlarga, shu guruh formalari lidlari bo'yicha
    report_chats: dict[int, str] = field(default_factory=lambda: {int(k): v for k, v in _pairs("REPORT_CHATS").items()})
    tg_allowed_users: set[int] = field(default_factory=lambda: _ids("TELEGRAM_ALLOWED_USER_IDS"))

    sheet_id: str = field(default_factory=lambda: os.getenv("GOOGLE_SHEET_ID", "").strip())
    sheet_tab: str = field(default_factory=lambda: os.getenv("GOOGLE_SHEET_TAB", "Leads").strip())
    google_creds: dict | None = field(default_factory=_google_creds)

    tz_offset_hours: int = field(default_factory=lambda: int(os.getenv("TZ_OFFSET_HOURS", "5")))
    # Har kuni (vercel.json cron, 09:00 Toshkent) oxirgi N kun ichida status belgilanmagan leadlar qayta yuboriladi
    digest_days: int = field(default_factory=lambda: int(os.getenv("DIGEST_DAYS", "5")))
    default_country_code: str = field(default_factory=lambda: os.getenv("DEFAULT_COUNTRY_CODE", "998"))
    # Dashboard API (Vercel dashboard o'qiydi). Token bo'sh = API o'chiq
    api_token: str = field(default_factory=lambda: os.getenv("DASHBOARD_API_TOKEN", "").strip())

    def __post_init__(self):
        if not self.dataset_id and not self.form_datasets:
            raise SystemExit("❌ .env: META_DATASET_ID yoki META_FORM_DATASETS kiritilmagan")

    def dataset_for(self, form_id: str) -> str:
        return self.form_datasets.get(form_id) or self.dataset_id

    def chat_for(self, form_id: str) -> int:
        return self.form_chats.get(form_id) or self.tg_chat_id

    @property
    def all_chats(self) -> set[int]:
        return {self.tg_chat_id, *self.form_chats.values()}

    def token_for(self, dataset_id: str) -> str:
        return self.dataset_tokens.get(dataset_id) or self.meta_token

    def test_code_for(self, dataset_id: str) -> str:
        return self.test_event_codes.get(dataset_id) or self.test_event_codes.get("*", "")

    @property
    def all_datasets(self) -> set[str]:
        return {d for d in [self.dataset_id, *self.form_datasets.values()] if d}

    @property
    def sheets_enabled(self) -> bool:
        return bool(self.sheet_id and self.google_creds)
