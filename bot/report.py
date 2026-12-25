"""Kunlik hisobot: kechagi lidlar + sarf -> PNG kartochka (brend ranglari) va yig'ma HTML izoh."""
import io
import os
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from PIL import Image, ImageDraw, ImageFont

from .telegram import esc

FONTS = os.path.join(os.path.dirname(__file__), "fonts")
BG, INK, MUTED, CARD, LINE, LIME = "#f0edea", "#262626", "#7a7670", "#f8f6f3", "#dcd7d0", "#c8ff3d"
GOOD, BAD = "#2f7d4f", "#c0493a"
WEEKDAYS = ["dushanba", "seshanba", "chorshanba", "payshanba", "juma", "shanba", "yakshanba"]
PROGRESS = {"noanswer": "ko'tarmadi", "callback": "keyin", "self": "o'zi bog'lanadi", "think": "o'ylaydi", "contacted": "bog'lanildi"}
# Holatlar chizig'i: (nomi, rangi, statuslar)
GROUPS = [
    ("Zakaz", INK, {"sold"}),
    ("Sifatli", GOOD, {"qualified"}),
    ("Jarayonda", "#7f8ea3", set(PROGRESS)),
    ("Javobsiz", "#b9b4a9", {"noreach"}),
    ("Sifatsiz", BAD, {"junk"}),
    ("Belgilanmagan", LIME, {"new"}),
]


def _font(size: int, bold=False, mono=False):
    name = "IBMPlexMono-Medium.ttf" if mono else "Geologica-Bold.ttf" if bold else "Geologica-Regular.ttf"
    return ImageFont.truetype(os.path.join(FONTS, name), size)


def money(x):
    return "—" if x is None else f"${x:,.2f}"


def _div(a, b):
    return a / b if b else None


def stats(leads: list[dict], spend_rows: list[dict], day: date, tz) -> dict:
    """leads: chat formalari lidlari (oxirgi ~15 kun); spend_rows: meta.ad_spend qatorlari (shu lidlar kampaniyalari bo'yicha filtrlanadi)."""
    campaigns = {l["campaign_name"] for l in leads if l.get("campaign_name")}
    rows = [r for r in spend_rows if r["campaign_name"] in campaigns]
    if not rows:  # lidlarda kampaniya nomi yo'q (bot tokeni akkauntni ko'rmaydi) -> akkauntning lid kampaniyalari
        rows = [r for r in spend_rows if r.get("objective") in ("OUTCOME_LEADS", "LEAD_GENERATION")]
    dkey = lambda ts: datetime.fromtimestamp(ts, tz).date()
    by_day = defaultdict(list)
    for l in leads:
        by_day[dkey(l["created_time"])].append(l)
    spend_day = defaultdict(float)
    for r in rows:
        spend_day[date.fromisoformat(r["date"])] += r["spend"]
    have_spend = bool(rows)

    def period(days):
        ls = [l for d in days for l in by_day[d]]
        sp = sum(spend_day[d] for d in days) if have_spend else None
        sold = sum(l["status"] == "sold" for l in ls)
        qual = sum(l["status"] in ("qualified", "sold") for l in ls)
        junk = sum(l["status"] == "junk" for l in ls)
        imp = sum(r["impressions"] for r in rows if date.fromisoformat(r["date"]) in days)
        clk = sum(r["clicks"] for r in rows if date.fromisoformat(r["date"]) in days)
        return {"n": len(ls), "spend": sp, "imp": imp if have_spend else None, "clk": clk if have_spend else None,
                "ctr": _div(clk * 100, imp) if have_spend else None,
                "cpm": _div(sp * 1000, imp) if have_spend else None, "cpc": _div(sp, clk) if have_spend else None, "sold": sold, "qual": qual, "junk": junk,
                "cpl": _div(sp, len(ls)) if sp is not None else None,
                "cpo": _div(sp, sold) if sp is not None else None,
                "cpq": _div(sp, qual) if sp is not None else None}

    y = by_day[day]
    st = Counter(l["status"] for l in y)
    reasons = Counter((l.get("status_by") or "").partition(" — ")[2] or "sababi yozilmagan" for l in y if l["status"] == "junk")

    week = [day - timedelta(days=i) for i in range(6, -1, -1)]
    ads = {}
    for l in (l for d in week for l in by_day[d]):
        a = ads.setdefault(l.get("ad_id") or l.get("ad_name"), {"name": l.get("ad_name") or "—", "n": 0, "qual": 0, "sold": 0, "spend": 0.0})
        a["n"] += 1
        a["qual"] += l["status"] in ("qualified", "sold")
        a["sold"] += l["status"] == "sold"
    for r in rows:
        if date.fromisoformat(r["date"]) in week:
            ads.setdefault(r["ad_id"], {"name": r["ad_name"], "n": 0, "qual": 0, "sold": 0, "spend": 0.0})["spend"] += r["spend"]
    ranked = [a for a in ads.values() if a["n"]]
    top = max(ranked, key=lambda a: (a["sold"], a["qual"], -a["spend"]), default=None)
    worst = max((a for a in ads.values() if a["spend"] >= 3 and not a["qual"]), key=lambda a: a["spend"], default=None)

    return {
        "day": day, "y": period([day]), "prev": period([day - timedelta(days=1)]),
        "status": st, "reasons": reasons,
        "week": [(d, len(by_day[d]), spend_day[d] if have_spend else None) for d in week],
        "this_week": period(week), "last_week": period([d - timedelta(days=7) for d in week]),
        "have_spend": have_spend,
        "top": top if top and (top["sold"] or top["qual"]) else None, "worst": worst,
    }


def _delta(cur, prev, lower_is_better=False, neutral=False):
    """(+12%, rang) yoki None."""
    if cur is None or not prev:
        return None
    p = (cur - prev) / prev * 100
    if abs(p) < 1:
        return "≈ oldingi kun", MUTED
    good = (p < 0) if lower_is_better else (p > 0)
    return f"{'+' if p > 0 else '−'}{abs(p):.0f}% oldingi kunga", MUTED if neutral else GOOD if good else BAD


def image(name: str, s: dict) -> bytes:
    W, H, M = 1200, 1200, 56
    im = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(im)
    y, p = s["y"], s["prev"]

    # Sarlavha
    d.text((M, 48), name.upper(), font=_font(46, bold=True), fill=INK)
    day = s["day"]
    d.text((M, 108), f"Kunlik hisobot · {day:%d.%m.%Y}, {WEEKDAYS[day.weekday()]}", font=_font(26), fill=MUTED)
    d.text((W - M, 62), os.getenv("REPORT_BRAND", ""), font=_font(22), fill=MUTED, anchor="ra")

    # KPI kartalari
    cw, top = (W - 2 * M - 2 * 24) // 3, 168
    kpis = [("Sarf", money(y["spend"]), _delta(y["spend"], p["spend"], neutral=True)),
            ("Lidlar", str(y["n"]), _delta(y["n"], p["n"])),
            ("Lid narxi", money(y["cpl"]), _delta(y["cpl"], p["cpl"], lower_is_better=True))]
    for i, (label, val, dl) in enumerate(kpis):
        x = M + i * (cw + 24)
        d.rounded_rectangle((x, top, x + cw, top + 178), 20, fill=CARD, outline=LINE, width=2)
        d.text((x + 28, top + 24), label, font=_font(24), fill=MUTED)
        d.text((x + 28, top + 58), val, font=_font(62, bold=True), fill=INK)
        if dl:
            d.text((x + 28, top + 136), dl[0], font=_font(21), fill=dl[1])

    # Reklama ko'rsatkichlari
    top = 368
    num = lambda v, f: "—" if v is None else f(v)
    sub = [("Ko'rishlar", num(y["imp"], lambda v: f"{v:,}".replace(",", " "))), ("Kliklar", num(y["clk"], lambda v: f"{v:,}".replace(",", " "))),
           ("CTR", num(y["ctr"], lambda v: f"{v:.2f}%")), ("CPM", money(y["cpm"])), ("CPC", money(y["cpc"]))]
    sw = (W - 2 * M) / len(sub)
    d.rounded_rectangle((M, top, W - M, top + 108), 18, fill=CARD, outline=LINE, width=2)
    for i, (label, val) in enumerate(sub):
        x = M + 28 + i * sw
        if i:
            d.line((M + i * sw, top + 22, M + i * sw, top + 86), fill=LINE, width=2)
        d.text((x, top + 20), label, font=_font(21), fill=MUTED)
        d.text((x, top + 50), val, font=_font(34, bold=True), fill=INK)
    if not s["have_spend"]:
        d.text((W - M - 24, top + 20), "sarf olinmadi", font=_font(19), fill=BAD, anchor="ra")

    # Zakaz kartasi (qora)
    top = 500
    d.rounded_rectangle((M, top, W - M, top + 160), 22, fill=INK)
    d.text((M + 34, top + 26), "ZAKAZLAR", font=_font(22, bold=True), fill=LIME)
    d.text((M + 34, top + 56), str(y["sold"]), font=_font(78, bold=True), fill=LIME)
    for j, (label, val) in enumerate([("Zakaz narxi", money(y["cpo"])), ("Sifatli lid narxi", money(y["cpq"])),
                                      ("Sifatli lidlar", f"{y['qual']} / {y['n']}")]):
        x = M + 300 + j * 260
        d.text((x, top + 40), label, font=_font(22), fill="#b9b4a9")
        d.text((x, top + 74), val, font=_font(40, bold=True), fill="#f0edea")

    # Holatlar chizig'i
    top = 702
    d.text((M, top), "Kecha kelgan lidlar holati", font=_font(26, bold=True), fill=INK)
    counts = [(n, c, sum(s["status"][k] for k in keys)) for n, c, keys in GROUPS]
    total, bx, bw = max(y["n"], 1), M, W - 2 * M
    d.rounded_rectangle((M, top + 48, W - M, top + 92), 12, fill=LINE)
    for _, color, n in counts:
        if n:
            w = round(bw * n / total)
            d.rectangle((bx, top + 48, min(bx + w, W - M), top + 92), fill=color)
            bx += w
    lx, ly = M, top + 112
    for label, color, n in counts:
        text = f"{label} {n}"
        tw = d.textlength(text, font=_font(23)) + 52
        if lx + tw > W - M:
            lx, ly = M, ly + 40
        d.rounded_rectangle((lx, ly + 4, lx + 22, ly + 26), 6, fill=color, outline=INK if color == LIME else None)
        d.text((lx + 32, ly), text, font=_font(23), fill=INK)
        lx += tw + 10

    # 7 kunlik grafik
    top = 900
    d.text((M, top), "7 kun: lidlar soni va lid narxi", font=_font(26, bold=True), fill=INK)
    week = s["week"]
    mx = max((n for _, n, _ in week), default=1) or 1
    slot, base, hmax = (W - 2 * M) / len(week), top + 220, 150
    for i, (dd, n, sp) in enumerate(week):
        cx = M + slot * i + slot / 2
        h = max(round(hmax * n / mx), 4)
        last = i == len(week) - 1
        d.rounded_rectangle((cx - 34, base - h, cx + 34, base), 8, fill=LIME if last else INK, outline=INK if last else None, width=2)
        d.text((cx, base - h - 8), str(n), font=_font(24, bold=True), fill=INK, anchor="ms")
        d.text((cx, base + 30), f"{dd:%d.%m}", font=_font(21), fill=INK if last else MUTED, anchor="ms")
        cpl = _div(sp, n) if sp is not None else None
        d.text((cx, base + 60), money(cpl), font=_font(19, mono=True), fill=MUTED, anchor="ms")

    buf = io.BytesIO()
    im.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def caption(name: str, s: dict) -> str:
    y, p, st = s["y"], s["prev"], s["status"]
    cut = lambda t, n=30: t if len(t) <= n else t[: n - 1] + "…"
    lines = [f"📊 <b>{esc(name)} — {s['day']:%d.%m} kunlik hisobot</b>",
             f"Kecha <b>{y['n']} lid</b>, <b>{y['sold']} zakaz</b>. Lid narxi <b>{money(y['cpl'])}</b> (oldingi kun {money(p['cpl'])})."]
    if s["have_spend"]:
        lines.append(f"👁 {y['imp']:,} ko'rish · CTR {y['ctr'] or 0:.2f}% · CPM {money(y['cpm'])} · CPC {money(y['cpc'])}".replace(",", " "))
    else:
        lines.append("⚠️ Sarf ma'lumoti olinmadi (bot tokenida reklama akkauntiga ruxsat yo'q).")
    if st["new"]:
        lines.append(f"⚠️ <b>{st['new']} ta lid belgilanmagan</b> — iltimos, status bosing.")
    det = [f"<b>Holatlar</b>", f"✅ Sifatli {st['qualified']} · 💰 Zakaz {st['sold']}"]
    prog = [f"{PROGRESS[k]} {st[k]}" for k in PROGRESS if st[k]]
    if prog:
        det.append(f"⏳ Jarayonda {sum(st[k] for k in PROGRESS)} ({', '.join(prog)})")
    if st["noreach"]:
        det.append(f"🔕 Javobsiz {st['noreach']}")
    if st["junk"]:
        det.append(f"❌ Sifatsiz {st['junk']}: " + ", ".join(f"{esc(r)} {n}" for r, n in s["reasons"].most_common()))
    if s["top"] or s["worst"]:
        det += ["", "<b>Reklamalar (7 kun)</b>"]
        if a := s["top"]:
            det.append(f"🏆 {esc(cut(a['name']))} — {a['sold']} zakaz, {a['qual']} sifatli, {money(a['spend'])}")
        if a := s["worst"]:
            det.append(f"⚠️ {esc(cut(a['name']))} — {money(a['spend'])} sarf, 0 sifatli")
    if s["day"].weekday() == 6:  # dushanba ertalab: yakshanbagacha bo'lgan hafta
        t, l = s["this_week"], s["last_week"]
        det += ["", "<b>Hafta / o'tgan hafta</b>",
                f"Lid {t['n']} / {l['n']} · lid narxi {money(t['cpl'])} / {money(l['cpl'])}",
                f"Zakaz {t['sold']} / {l['sold']} · zakaz narxi {money(t['cpo'])} / {money(l['cpo'])}",
                f"Sifatsiz {t['junk']} / {l['junk']}"]
    full = "\n".join(lines + ["<blockquote expandable>" + "\n".join(det) + "</blockquote>"])
    return full if len(full) <= 1024 else "\n".join(lines)  # Telegram caption limiti; HTML'ni kesib buzmaymiz


def build(name: str, leads: list[dict], spend_rows: list[dict], day: date, tz) -> tuple[bytes, str]:
    s = stats(leads, spend_rows, day, tz)
    return image(name, s), caption(name, s)
