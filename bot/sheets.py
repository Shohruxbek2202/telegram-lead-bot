import logging
import re
from datetime import datetime, timedelta, timezone

import gspread

from .config import STATUS_BY_KEY, Config

log = logging.getLogger("sheets")

HEADER = [
    "Lead ID", "Sana", "Ism", "Telefon", "Email", "Kampaniya", "Adset", "Reklama",
    "Forma", "Platforma", "Status", "Kim o'zgartirdi", "Status vaqti", "Boshqa javoblar",
]
STATUS_COL = HEADER.index("Status") + 1


class Sheets:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.tz = timezone(timedelta(hours=cfg.tz_offset_hours))
        gc = gspread.service_account_from_dict(cfg.google_creds)
        sh = gc.open_by_key(cfg.sheet_id)
        try:
            self.ws = sh.worksheet(cfg.sheet_tab)
        except gspread.WorksheetNotFound:
            self.ws = sh.add_worksheet(cfg.sheet_tab, rows=1000, cols=len(HEADER))
        if self.ws.row_values(1) != HEADER:
            self.ws.update([HEADER], "A1", value_input_option="RAW")
            self.ws.freeze(rows=1)

    def _ts(self, ts: int | None) -> str:
        return datetime.fromtimestamp(ts, self.tz).strftime("%Y-%m-%d %H:%M") if ts else ""

    def append(self, lead: dict, extra: str) -> int | None:
        row = [
            lead["lead_id"], self._ts(lead["created_time"]), lead["name"], lead["phone"], lead["email"],
            lead["campaign_name"], lead["adset_name"], lead["ad_name"], lead["form_name"], lead["platform"],
            STATUS_BY_KEY["new"].label, "", "", extra,
        ]
        resp = self.ws.append_row(row, value_input_option="RAW", table_range="A1")
        m = re.search(r"![A-Z]+(\d+)", resp.get("updates", {}).get("updatedRange", ""))
        return int(m.group(1)) if m else None

    def set_status(self, lead: dict, status_key: str, user: str, ts: int):
        row = lead.get("sheet_row")
        if not row or self.ws.cell(row, 1).value != lead["lead_id"]:  # qator surilgan bo'lsa qidiramiz
            cell = self.ws.find(lead["lead_id"], in_column=1)
            if not cell:
                log.warning("Sheet'da lead topilmadi: %s", lead["lead_id"])
                return None
            row = cell.row
        self.ws.update(
            [[STATUS_BY_KEY[status_key].label, user, self._ts(ts)]],
            f"{gspread.utils.rowcol_to_a1(row, STATUS_COL)}",
            value_input_option="RAW",
        )
        return row
