import json
import os
import time

import psycopg
from psycopg.rows import dict_row

SCHEMA = """
CREATE TABLE IF NOT EXISTS leads (
    lead_id       TEXT PRIMARY KEY,
    created_time  BIGINT NOT NULL,
    form_id       TEXT,
    form_name     TEXT,
    campaign_id   TEXT,
    campaign_name TEXT,
    adset_id      TEXT,
    adset_name    TEXT,
    ad_id         TEXT,
    ad_name       TEXT,
    platform      TEXT,
    name          TEXT,
    phone         TEXT,
    email         TEXT,
    fields_json   TEXT,
    status        TEXT NOT NULL DEFAULT 'new',
    status_by     TEXT,
    status_at     BIGINT,
    tg_message_id BIGINT,
    sheet_row     INTEGER
);
CREATE TABLE IF NOT EXISTS events (
    id         BIGSERIAL PRIMARY KEY,
    lead_id    TEXT NOT NULL,
    status     TEXT NOT NULL,
    "user"     TEXT,
    at         BIGINT NOT NULL,
    capi_ok    INTEGER NOT NULL DEFAULT 0,
    capi_resp  TEXT
);
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);
"""


class DB:
    """Neon Postgres (DATABASE_URL). Serverless: har chaqiruvda yangi ulanish, autocommit."""

    def __init__(self, url: str | None = None):
        self.conn = psycopg.connect(url or os.environ["DATABASE_URL"], autocommit=True, row_factory=dict_row)

    def init_schema(self):
        self.conn.execute(SCHEMA)

    def query(self, sql: str, params=()) -> list[dict]:
        return self.conn.execute(sql, params).fetchall()

    def get(self, k: str, default=None):
        r = self.conn.execute("SELECT v FROM kv WHERE k=%s", (k,)).fetchone()
        return json.loads(r["v"]) if r else default

    def set(self, k: str, v):
        self.conn.execute("INSERT INTO kv(k,v) VALUES(%s,%s) ON CONFLICT (k) DO UPDATE SET v=EXCLUDED.v", (k, json.dumps(v)))

    def delete(self, k: str):
        self.conn.execute("DELETE FROM kv WHERE k=%s", (k,))

    def has_lead(self, lead_id: str) -> bool:
        return self.conn.execute("SELECT 1 FROM leads WHERE lead_id=%s", (lead_id,)).fetchone() is not None

    def insert_lead(self, lead: dict) -> bool:
        """True = yangi qo'shildi (Meta webhook qayta yuborsa ikkinchisi False oladi)."""
        cols = ",".join(lead)
        qs = ",".join(["%s"] * len(lead))
        cur = self.conn.execute(f"INSERT INTO leads({cols}) VALUES({qs}) ON CONFLICT (lead_id) DO NOTHING", tuple(lead.values()))
        return cur.rowcount == 1

    def lead(self, lead_id: str) -> dict | None:
        return self.conn.execute("SELECT * FROM leads WHERE lead_id=%s", (lead_id,)).fetchone()

    def update_lead(self, lead_id: str, **fields):
        sets = ",".join(f"{k}=%s" for k in fields)
        self.conn.execute(f"UPDATE leads SET {sets} WHERE lead_id=%s", (*fields.values(), lead_id))

    def log_event(self, lead_id: str, status: str, user: str, ok: bool, resp: str):
        self.conn.execute(
            'INSERT INTO events(lead_id,status,"user",at,capi_ok,capi_resp) VALUES(%s,%s,%s,%s,%s,%s)',
            (lead_id, status, user, int(time.time()), int(ok), resp[:2000]),
        )

    def pending_leads(self, since_ts: int) -> list[dict]:
        """Status belgilanmagan ("new") leadlar, eskisidan yangisiga."""
        return self.query("SELECT * FROM leads WHERE status='new' AND created_time >= %s ORDER BY created_time", (since_ts,))

    def leads_without_ad(self) -> list[str]:
        return [r["lead_id"] for r in self.query("SELECT lead_id FROM leads WHERE ad_id IS NULL")]

    def failed_events(self, limit: int = 50) -> list[dict]:
        """CAPI'ga yetib bormagan eventlar (retry uchun). Har lead+status uchun faqat oxirgisi."""
        return self.query(
            """SELECT e.* FROM events e
               WHERE e.capi_ok=0 AND e.id = (
                   SELECT MAX(id) FROM events x WHERE x.lead_id=e.lead_id AND x.status=e.status)
               AND e.at > %s ORDER BY e.id LIMIT %s""",
            (int(time.time()) - 6 * 86400, limit),
        )
