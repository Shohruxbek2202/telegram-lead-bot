# Meta Lead Bot

Meta Lead Ads → Telegram guruh → status tugmalari → **Conversions API (Conversion Leads)** → Meta.
Ixtiyoriy: Google Sheets'ga ham yozadi.

| Yangi lid | Status | Eslatma | Kunlik hisobot |
|---|---|---|---|
| ![Yangi lid kartasi](docs/1-yangi-lid.png) | ![Sifatli deb belgilangan karta](docs/2-sifatli.png) | ![Qayta qo'ng'iroq eslatmasi](docs/3-eslatma.png) | ![Kunlik hisobot](docs/4-hisobot.png) |

Rasmlardagi ma'lumotlar o'ylab topilgan.

## 🤖 Oson yo'l: AI o'zi o'rnatadi, siz tasdiqlaysiz

1. [Claude Code](https://claude.com/claude-code) va Chrome'ga [Claude kengaytmasini](https://claude.com/chrome) o'rnating.
2. Chrome'da Facebook (Business Manager admini), [Telegram Web](https://web.telegram.org) va [Vercel](https://vercel.com) ga kiring.
3. Terminalda `claude --chrome` ni oching va shuni yozing:

```
https://github.com/Shohruxbek2202/telegram-lead-bot ni yuklab ol, AGENTS.md ni o'qi va botni menga o'rnatib ber.
Meta, Telegram va Vercel'dagi ishlarni Chrome orqali o'zing bajar, har muhim qadamdan oldin mendan tasdiq so'ra.
```

Agent sahifalarni o'zi ochadi, tugmalarni bosadi va sinov lidini yuboradi. **Sizda qoladigani:** tasdiqlash, login, parol, 2FA kodi va Meta so'rasa hujjat.

Bu usulda tokenlar AI suhbatidan o'tadi. Istamasangiz, ularni `.env` fayliga o'zingiz qo'ying. Meta menyulari tez-tez o'zgaradi, agent to'xtab qolsa, quyidagi qo'lda o'rnatish bo'limiga qarang.

```
Lead forma ──(Meta webhook)──▶ /api/meta ──▶ Telegram kartochka [✅ Sifatli][💰 Zakaz berdi][📵 Ko'tarmadi][❌ Sifatsiz]
                                   │                                  │ (tugma bosiladi → /api/tg)
                                   ├──▶ Google Sheets                 └──▶ CAPI event (lead_id + hash telefon)
                                   └──▶ CAPI "Lead"
/api/cron  — har kuni 04:00 UTC (09:00 Toshkent): CAPI qayta urinish + belgilanmagan leadlarni qayta yuborish
/api/data  — dashboard uchun read-only API (Bearer DASHBOARD_API_TOKEN)
```

| Tugma | CAPI `event_name` | Keyin nima bo'ladi |
|---|---|---|
| 🆕 Yangi (avtomatik) | `Lead` | Status bosilmasa, ertasi kuni qayta chiqadi |
| ✅ Sifatli | `QualifiedLead` | |
| 💰 Zakaz berdi | `Converted` | |
| 📵 Ko'tarmadi | yuborilmaydi | 2 soatdan keyin, so'ng ertaga 10:00 da eslatadi; 3-martada «Javobsiz» |
| ⏰ Keyin qo'ng'iroq | `Contacted` | 1 soat, 3 soat yoki ertaga 10:00 |
| 🙋 O'zi bog'lanadi | `Contacted` | 24 soatdan keyin eslatadi |
| 🤔 O'ylab ko'radi | `Contacted` | 48 soatdan keyin eslatadi |
| ❌ Sifatsiz | `Disqualified` | Sababi so'raladi |

Nomlarni `bot/config.py` → `STATUSES` da o'zgartirish mumkin.

**Stack:** Python, Vercel serverless funksiyalar (`api/*.py`), Neon Postgres (`DATABASE_URL`). Polling yo'q — hammasi webhook.

---

## O'zingizda ishga tushirish (bosqichma-bosqich)

Kerak bo'ladi: GitHub, [Vercel](https://vercel.com) akkaunti (bepul), Meta Business Manager'da admin huquq, Telegram.

### 1. Repo'ni oling
```bash
git clone https://github.com/Shohruxbek2202/telegram-lead-bot.git && cd telegram-lead-bot
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env   # quyidagi qadamlarda to'ldirasiz
```

### 2. Meta sozlash
1. **developers.facebook.com** → yangi App (Business turi). App ID va **App Secret** (`APP_SECRET`) ni oling.
2. **Business Settings → System users** → Admin system user yarating → **Assign assets**: Page (full control), Ad account, Dataset (Pixel).
3. System user → **Generate token** (muddatsiz), app'ni tanlang, ruxsatlar:
   `leads_retrieval`, `pages_show_list`, `pages_read_engagement`, `pages_manage_metadata`, `ads_management` → `META_ACCESS_TOKEN`.
4. **Business Settings → Integrations → Leads Access** → app'ga ruxsat berilganini tekshiring.
5. **Events Manager** → Dataset (Pixel) → *Settings* → **Conversion Leads / CRM** ni yoqing (Page'ni ulang). Dataset ID → `META_DATASET_ID`.
   - Har formaga alohida pixel: `META_FORM_DATASETS=form_id:dataset_id,...`
   - Har pixelga alohida CAPI token (Events Manager → Settings → Generate access token): `META_DATASET_TOKENS=dataset_id:token,...`
   - ⚠️ Events Manager CAPI tokeni leadlarni **o'qiy olmaydi** — leadlar uchun system user tokeni kerak.
6. Page ID → `META_PAGE_ID`. Bot faqat shu formalarni ishlasin desangiz → `META_FORM_IDS` (vergul bilan).

### 3. Telegram
1. @BotFather → yangi bot → token → `TELEGRAM_BOT_TOKEN`.
2. Botni guruhga qo'shing va **admin** qiling. Guruh ID (`-100...`) → `TELEGRAM_CHAT_ID`
   (deploydan keyin guruhda `/id` yozsangiz bot ID'ni aytadi).
3. Har formaga alohida guruh (ixtiyoriy): `TELEGRAM_FORM_CHATS=form_id:chat_id,...`
4. Faqat ma'lum odamlar status bossin desangiz: `TELEGRAM_ALLOWED_USER_IDS`.

### 4. Google Sheets (ixtiyoriy)
GCP → Service account → JSON key. Jadvalni service account email'iga **Editor** qilib share qiling.
`GOOGLE_SHEET_ID` = URL'dagi ID, `GOOGLE_SERVICE_ACCOUNT_JSON` = JSON matni (yoki base64).

### 5. Vercel + Neon
```bash
npm i -g vercel
vercel link                         # yangi Vercel loyiha yarating
vercel integration add neon         # Neon Postgres → DATABASE_URL avtomatik qo'shiladi
vercel env pull .env.vercel         # DATABASE_URL ni lokal olish uchun (keyin .env ga ko'chiring)
```
Qo'shimcha tasodifiy sirlarni yarating (`openssl rand -hex 24` bilan):
`VERIFY_TOKEN`, `TG_WEBHOOK_SECRET`, `CRON_SECRET`, `DASHBOARD_API_TOKEN`.

`.env` dagi **hamma** qiymatlarni Vercel → Project → Settings → **Environment Variables** (Production) ga kiriting, keyin:
```bash
vercel --prod
```

### 6. Ulash va tekshirish
```bash
.venv/bin/python -m bot check                          # hamma qator ✅ bo'lishi kerak
.venv/bin/python -m bot setup https://<sizning-loyiha>.vercel.app   # DB schema + Telegram webhook
```
Meta App → **Webhooks** → *Page* obyekti:
- Callback URL: `https://<sizning-loyiha>.vercel.app/api/meta`
- Verify token: `VERIFY_TOKEN` qiymati
- `leadgen` maydoniga obuna bo'ling.

Page'ni app'ga obuna qiling (page token bilan):
```bash
curl -X POST "https://graph.facebook.com/v26.0/<PAGE_ID>/subscribed_apps?subscribed_fields=leadgen&access_token=<PAGE_TOKEN>"
```
App'ni **Live (Published)** rejimga o'tkazing — aks holda haqiqiy leadlar webhookka kelmaydi.

### 7. Test
1. `META_TEST_EVENT_CODE` ga Events Manager → *Test events* kodini qo'ying (Vercel env), qayta deploy.
2. [Lead Ads Testing Tool](https://developers.facebook.com/tools/lead-ads-testing) orqali test lead yuboring.
3. Lead Telegram guruhga tushadi → tugma bosing → Events Manager → Test events'da event ko'rinadi.
4. Keyin `META_TEST_EVENT_CODE` ni **o'chiring** va qayta deploy qiling.

---

## Foydali buyruqlar (lokal, `.env` da `DATABASE_URL` bilan)
| Buyruq | Nima qiladi |
|---|---|
| `python -m bot check` | Telegram, guruhlar, Meta formalar, har pixel CAPI'ni tekshiradi |
| `python -m bot setup <url>` | DB schema + Telegram webhook o'rnatadi |
| `python -m bot import <unix_ts>` | Meta'dan oxirgi 90 kun leadlarini DB'ga oladi; `<unix_ts>` dan keyingilarini guruhga ham yuboradi |

**Botni vaqtincha to'xtatish:** Vercel env'ga `BOT_PAUSED=1` qo'shing va redeploy — webhooklar va cron jim turadi. Pauzada ham ishlashi kerak bo'lgan formalar — `BOT_ACTIVE_FORMS=id1,id2` (cron baribir jim).

## Dashboard (ixtiyoriy)
`dashboard/` — alohida Vercel loyiha. Env: `BOT_API_URL=https://<bot>.vercel.app`, `BOT_API_TOKEN=<DASHBOARD_API_TOKEN>`.

## Eslatmalar
- CAPI eventlar lead yaratilganidan keyin **7 kun** ichida yuborilishi kerak; muvaffaqiyatsiz yuborilganlar har kungi cron'da qayta urinadi.
- Conversion Leads optimizatsiyasi uchun Meta'ga odatda oyiga ~200+ lead va har bosqichda yetarli event kerak.
- `.env` ni hech qachon gitga qo'shmang (`.gitignore` da bor).
- Eslatmalar yangi lid, tugma bosilishi yoki kunlik cron paytida tekshiriladi. Lid kam bo'lsa, kechikishi mumkin.
- Bot mijozlarning ismi va telefonini sizning bazangizda saqlaydi. Guruhga faqat kerakli odamlarni qo'shing.
- Vercel'ning bepul rejasi tijorat uchun mo'ljallanmagan bo'lishi mumkin: ishga tushirishdan oldin shartlarini o'qing.

## Tez-tez uchraydigan xatolar
| Belgisi | Tekshiring |
|---|---|
| Sinov lidi keladi, haqiqiysi kelmaydi | App **Live** rejimdami; Page `leadgen` ga obunami |
| Webhook 401 qaytaradi | `APP_SECRET` shu app'nikimi |
| Tugma bosilsa «Ruxsat yo'q» | Guruh ID `TELEGRAM_CHAT_ID` yoki `TELEGRAM_FORM_CHATS` da bormi |
| Lid bor, Meta'ga event ketmaydi | `python -m bot check` da pixel qatori ✅ mi |

## Litsenziya
Kod: MIT (`LICENSE`). `bot/fonts/` dagi Geologica va IBM Plex Mono shriftlari o'z litsenziyasi (SIL OFL 1.1) bilan tarqatiladi.
