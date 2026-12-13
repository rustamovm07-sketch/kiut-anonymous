# KIUT Anonymous — arxitektura tahlili

Hujjat holati: PHASE 1–5 yakunlangan (2026-12-06). Phase 6 (production) — reja.

## 1. Arxitektura

Modulli monolit: bitta kod bazasi, aniq qatlamlar. Microservice'lar hozircha keraksiz murakkablik.

```
Telegram Mini App (HTML/CSS/JS)            Telegram bot (aiogram)
   │  HTTPS: /api/*  (initData imzosi)        │  /start → «Ilovani ochish», admin buyruqlari
   │  WSS:   /ws     (real-time chat)         │  to'lovlar (pre_checkout, successful_payment)
   │                                          │  moderatsiya tugmalari, bot/notifier.py
   ▼                                          ▼
 webapp/server.py + webapp/api/*  ── webapp/hub.py (ulanishlar, juftlar, relay — faqat xotirada)
   (content, dating, me, admin)               │
               │                              │
               └──────────────► services ◄────┘   chat, content, dating, rewards, billing,
                                                  admin (RBAC), moderation, user
                                   │
                                   ▼
                     database/repositories ──► SQLite (dev) / PostgreSQL (prod)
                                               Redis: rate limit + FSM (ixtiyoriy)
```

Bot va web-server bitta asyncio jarayonida ishlaydi (`run.py`), shuning uchun hub bot orqali adminlarga xabar yubora oladi, admin ban qilsa hub foydalanuvchining WebSocket'ini darhol uzadi.

Qoidalar:
- Handler SQL yozmaydi, servis Telegram API'ni chaqirmaydi. Shuning uchun ilovadagi admin panel va bot buyruqlari bir xil servislarni ishlatadi (Telegram'ga xabarlar faqat `bot/notifier.py` orqali).
- Har bir update uchun bitta `AsyncSession`; servislar `commit()` ni aniq chaqiradi.
- Tarjimalar faqat `app/localization/locales/*.json` da.
- Ichki `users.id` hamma joyda ishlatiladi; `telegram_id` faqat xabar yetkazish uchun.

## 2. Texnologiyalar tekshiruvi

| Texnologiya | Holat | Izoh |
|---|---|---|
| Python | 3.12+ (lokal 3.14.10 da test qilindi) | Docker image: 3.12-slim |
| aiogram 3.x | 3.34 | `copy_message`, `protect_content`, CallbackData |
| SQLAlchemy 2.x async | 2.0.59 | aiosqlite (dev), asyncpg (prod) |
| Alembic | 1.20 | async env, SQLite uchun batch rejim |
| Redis | ixtiyoriy | `REDIS_URL` bo'lsa FSM va rate limit Redis'da |
| FastAPI + uvicorn | ishlatilmoqda | Mini App API va WebSocket |
| Telegram Payments | ishlatilmoqda | Stars (XTR, merchant'siz); Payme/Click — BotFather provider token orqali, alohida merchant API integratsiyasisiz |

## 3. Database sxemasi

Migratsiyalar: `fe7bf77cdc1b` (Phase 1), `04d45245df02` (Phase 2–5).

### Phase 1
| Jadval | Asosiy ustunlar | Cheklovlar |
|---|---|---|
| ✅ users | id, telegram_id, username, language, referral_code, referred_by_id, terms_accepted_at, is_premium, premium_until, is_banned, ban_until, ban_reason, bot_blocked, chats_count, messages_sent, created_at, last_active_at | UNIQUE telegram_id, UNIQUE referral_code |
| ✅ chat_queue | id, user_id, created_at | UNIQUE user_id (navbatda takrorlanmaydi) |
| ✅ anonymous_matches | id, user_a_id, user_b_id, status, messages_count, started_at, ended_at, ended_by_id, end_reason | Partial UNIQUE (user_a_id) va (user_b_id) WHERE status='active' → bitta faol suhbat |
| ✅ blocked_users | blocker_id, blocked_id, match_id | UNIQUE (blocker_id, blocked_id) |
| ✅ reports | reporter_id, reported_id, match_id, target_type, target_id, reason, status, resolved_by, resolution | UNIQUE (reporter_id, match_id); target_type keyingi kontent turlari uchun |
| ✅ admin_logs | admin_telegram_id, action, target_user_id, details | audit |

`users` ga Phase 2–5 da qo'shildi: `role` (user/moderator/admin), `points`, `streak`, `last_reward_date`.

### Phase 2–5
| Jadval | Asosiy ustunlar | Cheklovlar |
|---|---|---|
| posts | author_id, kind (confession/community/question), section, text, status (pending/approved/rejected/hidden/deleted), likes_count, comments_count, published_at, moderated_by, reject_reason | confessions, community va savollar bitta jadvalda — moderatsiya va shikoyat bitta mexanizm |
| post_likes | post_id, user_id | UNIQUE (post_id, user_id) |
| post_comments | post_id, author_id, text, status (visible/hidden/deleted) | |
| polls / poll_options / poll_votes | question, status, total_votes, closes_at; option: position, text, votes_count | UNIQUE (poll_id, user_id) — bir kishi bir ovoz |
| dating_profiles | user_id, nickname, age, faculty, interests, bio, is_hidden, age_confirmed_at | UNIQUE user_id, CHECK age 18–60 |
| dating_likes | from_id, to_id, liked | UNIQUE (from_id, to_id); ikkala tomonda liked=true → match |
| referrals | referrer_id, referred_id, status (pending/qualified), qualified_at | UNIQUE referred_id |
| daily_rewards | user_id, reward_date, streak, points | UNIQUE (user_id, reward_date) — kuniga bir marta |
| user_settings | user_id PK, notify_comments, notify_matches, notify_system | |
| payments | user_id, provider (stars/payme/click), provider_charge_id, product, amount, currency, payload | UNIQUE provider_charge_id — to'lov ikki marta hisoblanmaydi |
| subscriptions | user_id, plan, source (payment/points/admin), starts_at, ends_at, payment_id | Premium tarixi |
| advertisements | title, text, url (faqat https), is_active, impressions, clicks | |
| broadcasts | admin_telegram_id, segment, texts (JSON uz/ru/en), status, total, sent, failed | |

Admin panel alohida login/parol ishlatmaydi: kirish Telegram initData orqali, rol `users.role` yoki `ADMIN_IDS` dan olinadi.

Ma'lumot saqlash muddati: tugagan suhbat metama'lumotlari `MATCH_RETENTION_DAYS` (standart 90 kun) dan keyin avtomatik o'chiriladi. Chat xabarlari matni hech qachon bazaga yozilmaydi.

## 4. Modullar orasidagi bog'lanish

| Modul | Bog'liq | Izoh |
|---|---|---|
| Anonim chat | users, blocked_users, reports | hub.py + chat_service |
| Confessions / Community / Q&A / Polls | posts, polls, reports (target_type=post/comment/poll) | content_service; yangi post → notifier.new_post → moderatorlarga tugmali xabar |
| Dating | dating_profiles, dating_likes, blocked_users, reports (target_type=dating_profile) | Chatdagi bloklash datingda ham amal qiladi; match → hub `direct` → chat_service.start_direct |
| Referral | users.referred_by_id, referrals | Bonus faqat taklif qilingan foydalanuvchi keyingi Toshkent kunida ilovani ochsa, kunlik limit bilan |
| Daily rewards | users.points/streak, daily_rewards | Toshkent sanasi (UTC+5) |
| Premium | payments, subscriptions → users.is_premium/premium_until | Faqat `successful_payment` dan keyin; ballar evaziga ham |
| Reklama | advertisements | Premium bo'lmaganlarga, «Reklama» belgisi bilan |
| Admin panel | admin_service (RBAC) → barcha servislar, admin_logs | Ilova ichida; bot buyruqlari bilan bir xil servis qatlami |

## 5. Xavfsizlik xavflari va choralar

| Xavf | Chora | Holat |
|---|---|---|
| Suhbatdosh shaxsini aniqlash | Chat Mini App ichida: suhbatdoshga hech qanday ID/username yuborilmaydi, faqat match_id va xabar; rasm faqat JPEG/PNG/WebP, suhbatdoshda xiralashgan holda | ✅ |
| Soxta foydalanuvchi (API'ga to'g'ridan-to'g'ri so'rov) | Har bir REST va WebSocket so'rovi Telegram initData HMAC imzosi bilan tekshiriladi, `auth_date` muddati cheklangan; dev auth faqat `WEB_HOST=127.0.0.1` da yoqiladi | ✅ |
| XSS Mini App'da | Barcha foydalanuvchi matni `textContent` orqali, qat'iy CSP (`script-src 'self' telegram.org`, inline skript yo'q), `nosniff` | ✅ |
| Doxxing / ta'qib / tahdid | Shikoyat → avtomatik blok, adminlarga xabar, N ta shikoyatdan keyin avtomatik vaqtinchalik ban | ✅ |
| Spam / flood | Har foydalanuvchi uchun rate limit (xabar va tugma), chatda havolalar bloklangan | ✅ |
| Race condition (ikki marta match) | Jarayon lock + partial unique index + navbat qatorini o'chirish bitta tranzaksiyada; PostgreSQL'da `FOR UPDATE SKIP LOCKED` | ✅ (test bilan) |
| SQL injection | Faqat SQLAlchemy parametrli so'rovlar | ✅ |
| Callback ma'lumotini soxtalashtirish | Har bir match_id/report_id serverda qayta tekshiriladi (foydalanuvchi ishtirokchimi) | ✅ |
| HTML injection botda | Foydalanuvchi/admin matnlari `html.escape` | ✅ |
| Admin buyruqlarini suiiste'mol qilish | `ADMIN_IDS` filtri, barcha harakatlar `admin_logs` da | ✅ |
| Token sizib chiqishi | `.env` (gitignore), `SecretStr` | ✅ |
| Loglarda shaxsiy ma'lumot | Xabar matnlari loglanmaydi, ichki ID loglanadi | ✅ |
| Ban'dan qochish (yangi akkaunt) | Telegram ID bo'yicha ban; ban paytida `/delete_me` taqiqlangan. Yangi Telegram akkaunt — to'liq hal qilib bo'lmaydi | qisman |
| Soxta referral | Bonus faqat taklif qilingan odam ertasi kuni ham kirganda; o'zini taklif qilish, takror va kuniga `REFERRAL_DAILY_CAP` dan ko'pi hisoblanmaydi | ✅ (test bilan) |
| Yosh (dating 18+) | Telegram yoshni tasdiqlamaydi: o'zi bildirgan yosh (DB CHECK 18–60) + rozilik belgisi + shikoyat. Cheklov foydalanuvchiga ochiq aytiladi | qisman (to'liq tekshirib bo'lmaydi) |
| Soxta to'lov / Premium | Premium faqat Telegram `successful_payment` da; pre_checkout payload, summa va valyutani tekshiradi; `provider_charge_id` UNIQUE | ✅ (test bilan) |
| Lentada muallifni aniqlash | API javobida author_id yo'q, faqat `mine` belgisi; adminlar ichki ID ni ko'radi | ✅ (test bilan) |
| Kontent spam | Moderatsiyadan oldin chop etilmaydi, havola/@username bloklanadi, kunlik limit, shikoyatdan avtomatik yashirish | ✅ |
| Admin huquqlarini oshirish | Har bir admin endpoint `admin_service.require(perm)`; rol berish faqat admin; `ADMIN_IDS` dagilarni pasaytirib bo'lmaydi | ✅ (test bilan) |
| CSRF / sessiya (admin panel) | Cookie yo'q: har so'rovda `Authorization` header'da imzolangan initData — CSRF qo'llanilmaydi | ✅ |
| Backup | `scripts/backup_sqlite.py`, prod'da `pg_dump` cron | ✅ / reja |

## 6. Mini App'ga o'tish (2026-12-06)

Foydalanuvchi talabi bilan butun platforma Telegram Mini App'ga birlashtirildi:
- Chat endi bot orqali (`copy_message`) emas, WebSocket orqali Mini App ichida.
- Onboarding (til, qoidalar), profil, sozlamalar, ma'lumot o'chirish — ilovada.
- Bot: `/start` va ilovani ochish tugmasi, menyu tugmasi, admin buyruqlari va bildirishnomalar.
- DB sxemasi o'zgarmadi; `chat_service` va `moderation_service` bot va ilova uchun umumiy.

## 7. PHASE 1 ish rejasi (bajarildi)

1. Loyiha skeleti, konfiguratsiya, logging, `.env.example`.
2. Modellar + Alembic migratsiya (SQLite va PostgreSQL bilan mos).
3. Lokalizatsiya (uz/ru/en) va tugma filtrlari.
4. Middlewares: anti-flood, DB sessiya, ro'yxat/ban/private chat tekshiruvi.
5. Onboarding: /start → til → qoidalar va maxfiylik → menyu (referral payload saqlanadi).
6. Anonim chat: navbat, match, relay, Keyingi/Tugatish, Bloklash/Shikoyat, qidiruv timeout.
7. Minimal moderatsiya (admin buyruqlari), avtomatik ban, retention tozalash.
8. Testlar: servislar, konkurent match, handler oqimi (soxta Telegram sessiya).
9. Docker, Windows setup skripti, README.

## 8. PHASE 2–5 (bajarildi)

- **Servislar**: `content_service`, `dating_service`, `rewards_service`, `billing_service`, `admin_service`; xatolar `ServiceError(code, status)` orqali → API `{"detail": code}` → ilova `app_err_<code>` tarjimasini ko'rsatadi.
- **API**: `app/webapp/api/` (content, dating, me, admin), umumiy `Deps` (initData, rate limit, ro'yxatdan o'tgan/ban tekshiruvi, rol ruxsati).
- **Bot**: `notifier.py` (fon vazifalar, foydalanuvchi sozlamalarini hisobga oladi), `handlers/payments.py`, `handlers/moderation.py` (navbatdagi postni botdan tasdiqlash).
- **Ilova**: modullarga bo'lingan (`pages.js` — sahifalar steki va UI komponentlar, `feed.js`, `dating.js`, `me.js`, `admin.js`), umumiy `window.KIUT`.
- **Testlar**: `tests/test_features_services.py` (servislar), `tests/test_features_api.py` (API va WebSocket orqali tanishuv chati).

Ma'lum cheklovlar ro'yxati README.md da.

## 9. v3.1: Sozlamalar, Premium tariflar, admin qo'shimchalari

- **Migratsiya `0003` (5b7e2c9d1a03)**: `user_settings` ga `hide_read`, `hide_typing`, `same_language`, `show_premium_badge`; `posts.pinned_at`; yangi `app_config` jadvali (kalit → JSON; hozircha e'lon banneri).
- **Premium maxfiylik**: `user_service.ChatPrefs` — hub har ulanishda yuklaydi, sozlama yoki Premium o'zgarganda `hub.refresh_prefs()` yangilaydi; `active()` har foydalanishda Premium muddatini qayta tekshiradi. Premium'siz yoqishga urinish → 402 `premium_required`.
- **Bir xil tilli suhbatdosh**: `chat_service.search(prefer_language=...)` avval shu tildagi navbatdagi odamni oladi, topilmasa oddiy qidiruv.
- **Tanishuv boost**: `dating_service.candidates` Premium profillarni birinchi beradi, keyin tasodifiy.
- **Tariflar**: `billing_service.PLANS` (1m / 3m −15% / 12m −40%); payload `p:{user}:{method}:{plan}:{nonce}`; eski 4 qismli payload 1 oy deb qabul qilinadi; `pre_checkout` narxni tarif bo'yicha tekshiradi; kunlar `record_payment` da tarifdan olinadi.
- **Admin**: ruxsatlar `message` (moderator ham), `payments`, `points`, `announce` (faqat admin); postni biriktirish `moderate` bilan, har turda ≤3; barcha amallar `admin_logs` ga yoziladi.
- **Ilova**: `settings.js` + `settings.css`; rang mavzusi CSS o'zgaruvchilari orqali (`--primary`, `--primary-rgb`, `--accent`, ...), shu sababli qattiq yozilgan binafsha ranglar o'zgaruvchilarga o'tkazildi.