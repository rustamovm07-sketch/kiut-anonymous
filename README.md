# KIUT Anonymous

KIUT (Kimyo International University in Tashkent) talabalari uchun **Telegram Mini App**.
Hamma narsa ilova ichida: anonim chat, confessions, community, savol-javob, so'rovnomalar, 18+ tanishuv, bonuslar, Premium va admin panel.
Bot — kirish eshigi (`/start` → «Ilovani ochish»), to'lovlarni qabul qiladi, bildirishnomalar va moderatsiya tugmalarini yuboradi.

Arxitektura, DB sxemasi va xavfsizlik tahlili: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

| Bosqich | Holat |
|---|---|
| 1. Core: Mini App, ro'yxatdan o'tish, til, real-time anonim chat, bloklash, shikoyat, profil | ✅ tayyor |
| 2. Community: confessions, community bo'limlari, savol-javob, so'rovnomalar, izoh, like, moderatsiya | ✅ tayyor |
| 3. Social: 18+ tanishuv, mutual match → shaxsiy chat, referral (anti-fraud), kunlik bonus | ✅ tayyor |
| 4. Premium: Telegram Stars ✅; karta (Payme/Click) — kod tayyor, BotFather provider token kerak | ✅ / ⚙️ |
| 5. Admin panel (ilova ichida, RBAC, jurnal, reklama, 3 tilda xabar yuborish) | ✅ tayyor |
| 6. Production (VPS, HTTPS, systemd, kunlik zaxira) | ✅ ishlab turibdi; Docker sinab ko'rilmagan |
| 7. v6: bir nechta chat, ochiq qidiruv, ovozli xabar, profil rasmi, storis, 7 kunlik sovg'a Premium, arzon narxlar, botdagi bildirishnomalar | ✅ tayyor |
| 8. v7: avval onlayn qidiruv, soatlik limit, adminga murojaat (ilova + bot), bot menyusi, admin «Profillar» (Telegram ma'lumotlari), «Bot haqida» (versiya, yangiliklar, rejalar) | ✅ tayyor |
| 10. v9: chat tarixi serverda (1 kun / Premium 5 kun), 10 tagacha rasm, qayta yuborish, FAQ (ilova + /faq), 47 ta KIUT yo'nalishi, storis va postlardagi xatolar tuzatildi | ✅ tayyor |
| 9. v8 «O'sish»: chat olovi 🔥, taklif sovg'alari (1/3/5/10 do'st), inline rejim (@bot — so'rovnoma, taklif kartasi, top postlar), guruhdagi bot (/anon, /poll, /top, /kiut), avto-kanal | ✅ kod tayyor; inline uchun BotFather'da `/setinline`, kanal uchun `CHANNEL_ID` kerak |
| 11. v10: «Juftini top» o'yini, Minimal dizayn (batareya), Premium dizaynlar, 16 ta sovg'a, admin chat nazorati | ✅ tayyor (`alembic upgrade head` — migratsiya 0011) |
| 12. v10.5: do'stlar bilan 2–4 kishilik guruhlar (yaratish — Premium), chatlarni va xabarlarni tanlab o'chirish, mikrofon ruxsati bir marta | ✅ tayyor (`alembic upgrade head` — migratsiya 0012) |
| 13. v17: Stars do'koni (Plus … VIP+ tariflari, ballar, boost/spin, stikerlar, sovg'alar), stikerlar, ball tikib o'ynash, xodimlar istalgan odamga yozadi, admin tozalash vositalari, tiniqroq ovoz | ✅ tayyor (`alembic upgrade head` — migratsiya 0013) |

## v24.2 — Mafia hamma uchun, yangi rollar, animatsiyalar; Anonim savollar, himoya, admin vositalari (migratsiya 0020, 0021)

- **Mafia hamma uchun**: ilovada "O'ynash" — ochiq o'yin bo'lmasa, bosgan odam ochadi (`MafiaEngine.play`), 4 kishidan keyin bot o'zi boshlaydi. Sovrinli o'yinni admin ochadi yoki ochiq ro'yxatni sovrinliga aylantiradi (o'yinchilar saqlanadi). Bepul o'yinlarda g'oliblarga guruh pointi (5+ o'yinchi, kuniga 3 marta). Guruhda `/mafia` ni har kim ochadi, "Boshlash"ni o'yinchilar bosadi; bekor qilish va `/mafia_next` — ochgan odam yoki adminlar.
- **Yangi rollar** (`mafia_game.py`): Ma'shuqa (tunda bir kishining harakatini bekor qiladi, 7+), Manyak (yolg'iz qotil, 8+), Suitsid (chiqarib yuborilsa yolg'iz yutadi, 10+); Komissar ertalab aniq rolni biladi. So'nggi so'z (o'lgandan keyin 1 daqiqa), guruhda tungi mafiya chati bot orqali, reyting (`/mafia_top`, ilovada "Eng yaxshi o'yinchilar" — faqat saqlanadigan g'oliblar yozuvlaridan).
- **Animatsiyalar** (`mafia.js`, `mafia.css`): tun / tong / ovoz berish ekranlari, rol kartasining aylanishi, o'lim, g'alaba konfettisi; "harakatni kamaytirish" sozlamasida o'chadi. Bosh sahifa kartasi doim ko'rinadi, Kampusda Mafia moduli, do'stlarni chaqirish havolasi (`?start=mafia`).

## v24.1 — Anonim savollar, hujumlardan himoya, admin vositalari (migratsiya 0020, 0021)

- **Anonim savollar** (`ask_service.py`, `handlers/ask.py`, `ask.js`): har bir talabaning shaxsiy havolasi `t.me/<bot>?start=q_<kod>`. Havolani ochgan odam botda anonim savol yozadi; egasi botda va ilovada oladi — javob beradi (javob yozganga anonim boradi), yashiradi, yozganni bloklaydi (kimligini baribir bilmaydi) yoki shikoyat qiladi (moderatorlar muallifni ko'radi). Yuborgandan keyin "O'z havolamni olish" taklifi; havola orqali botga kelgan yangi odam egasining taklifi hisoblanadi (odatdagi referal mukofoti). Telegram storisga to'g'ridan-to'g'ri ulashish (`ask_story.jpg`). Spamga qarshi: soatiga 12 ta, bir odamga 5 ta, havolalar taqiqlangan.
- **Himoya** (`core/guard.py`): IP bo'yicha flood chegarasi (universitet Wi-Fi'i uchun yuqori), ko'p rad etilgan kirishdan keyin vaqtinchalik blok, 12 MB dan katta so'rovlar rad etiladi, bitta akkauntga 5 tagacha WebSocket. Sozlamalar: `GUARD_REQUESTS_PER_MINUTE`, `GUARD_AUTH_FAILS_PER_MINUTE`, `GUARD_BLOCK_MINUTES`.
- **Admin**: "Xavfsizlik" bo'limi (tizim holati, zaxiralar, himoya hisoblagichlari, bloklangan manzillar va blokdan chiqarish, oxirgi xatolar — token yashirilgan), ommaviy xabar ostida tugma va "avval o'zimga yuborish", admin jurnalida qidiruv va "yana ko'rsatish", o'sish statistikasida anonim savollar.
- Migratsiya 0020: `broadcasts.button` ustuni; 0021: `ask_links`, `ask_messages`, `ask_blocks` jadvallari. Mavjud ma'lumotlar o'zgarmaydi.

## v24 — Mafia (ilovada va guruhlarda), hammaga sovg'a, KIUT Cabinet (migratsiya 0019)

- **Mafia — Mini App** (`mafia_game.py` qoidalar, `mafia_service.py` dvigatel, `mafia.js`, `mafia.css`): admin (`mafia` huquqi) o'yin ochadi — mukofotlar (g'oliblarga point / Premium kunlari / sovg'a, hammaga ishtirok pointi), tezlik, "hammaga xabar berish". Talabalar qo'shiladi, admin boshlaydi. Rollar: Don, Mafiya, Doktor, Komissar, Tinch aholi (4–30 kishi). Tun / kun / ovoz berish taymer bilan; hamma harakat qilsa bosqich erta tugaydi; admin bosqichni o'tkazib yuboradi, uzaytiradi, o'yinchini chiqaradi yoki bekor qiladi. Chat (tunda faqat mafiya o'zaro), o'lganlarning roli ochiladi. Har bir ko'rinishda faqat ruxsat etilgan rollar bor (o'zi, mafiya jamoadoshlari, o'lganlar; o'ynamayotgan boshlovchi — hammasi).
- **Mafia — guruhlarda** (`bot/mafia_group.py`, `handlers/mafia.py`): bot qo'shilgan istalgan guruhda adminlar `/mafia` bilan ro'yxat ochadi, `/mafia_next`, `/mafia_stop`. Rol va tungi tanlov — botning shaxsiy xabarida, muhokama va ovoz berish — guruhda. G'oliblarga point (admin panelida sozlanadi, standart 200; kamida 5 o'yinchi, bir kishiga kuniga 3 marta). Kanallarda o'yin bo'lmaydi (a'zolar yozolmaydi) — kanalning muhokama guruhida bo'ladi.
- **Faqat kim yutgani saqlanadi**: o'yin tugagach yutqazganlar yozuvlari va barcha rollar o'chiriladi, chat xotiradan tozalanadi, guruhda bot o'yin xabarlarini (guruh + shaxsiy) o'chiradi va faqat "kim yutdi" xabari qoladi. Bekor qilingan yoki qayta ishga tushishda uzilgan o'yin butunlay o'chadi.
- **Hammaga sovg'a** (`gift_service.py`, admin → "Hammaga sovg'a", `gift_all` huquqi): Premium kunlari va/yoki point — hammaga / faollarga / Premiumi yo'qlarga. Foydalanuvchilar id tartibida, 100 tadan; `last_user_id` sovg'a bilan bitta tranzaksiyada siljiydi — to'xtasa davom ettiriladi, hech kim ikki marta olmaydi.
- **KIUT Cabinet**: rasmiy ilova (`uz.newcabinet.kiut`) faqat `cabinet.kiut.uz/app…` havolalarini ochadi, bu manzil saytda 404. Shuning uchun birinchi bosishda "ilova bormi?" so'raladi va javob telefonda eslab qolinadi (o'zgartirish — "KIUT saytlari" pastida).
- Migratsiya 0019 faqat yangi jadvallar qo'shadi (`mafia_games`, `mafia_players`, `mass_gifts`).

## v23 — davomat, imtihon sanog'i, bonus vazifalar (migratsiya 0017, 0018)

- **Davomat** (`planner_service.attendance`, Kampus → Talaba kundaligi → Davomat, bot `/attendance` · `/davomat`): boshlangan darsni bir bosishda belgilash (qatnashdim / qoldirdim / sababli), fanlar bo'yicha qoldirilgan ulush va ogohlantirish chegarasi (10–30%, o'chirish mumkin), oxirgi 2 haftadagi belgilanmagan darslar. Faqat egasiga ko'rinadi; rasmiy davomat emas.
- **Yaqin imtihon**: eng yaqin imtihon/oraliq/yakuniy (60 kun ichida) — kundalik va "Bugun" kartasida kunlar soni, botdagi `/today` da ham.
- **Bot**: bosh menyuda Bugun · Hafta · Muddatlar · Davomat; `/week` (`/hafta`) — shu haftaning jadvali, `/deadlines` (`/vazifalar`) — ochiq muddatlar "✅" tugmalari bilan.
- **🎁 Bonus vazifalar** (`quest_service`, `quests.js`, bot `/bonus`): admin panel → «Vazifalar»da kanal / Instagram / storis / havola vazifalari va mukofoti (point, Premium kunlari, sovg'a). Telegram kanal obunasini bot o'zi tekshiradi (bot kanalda **admin** bo'lishi kerak); Instagram va storis — skrinshot, admin tasdiqlaydi yoki sabab bilan rad etadi (skrinshot ko'rib chiqilgach o'chiriladi). Har mukofot bir marta. Kunlik eslatma faqat vazifasi qolganlarga, admin tanlagan soatda; "🔕 Eslatmasin" tugmasi va tizim bildirishnomasi sozlamasi hurmat qilinadi.
- **Audit**: moderatorlar endi chatlarni ocha olmaydi (faqat adminlar; maxfiylik matni yangilandi), qayta ishga tushishdagi uvicorn xato izi tuzatildi, bot yordam matnida kundalik va kampus buyruqlari.

## v22 — rasmiy KIUT ko'rinishi, Talaba kundaligi, yangi bot menyusi va xodimlar paneli (migratsiya 0015)

- **Rasmiy ko'rinish** (`kiut.css`, `app.js`): kiut.uz ranglari (ko'k `#0096DB`, to'q ko'k, oltin). Minimal dizaynda **kunduzgi/tungi rejim**: «Avto» (Telegram mavzusiga moslashadi), «Kunduzgi», «Tungi» — Sozlamalar → Mavzu. Shisha va AMOLED doim tungi.
- **Talaba kundaligi** (`planner_service`, `planner.js`): shaxsiy dars jadvali (toq/juft hafta), muddatlar (topshiriq, oraliq, yakuniy, loyiha…), GPA kalkulyatori (4.0 va 5 lik tizim, faqat qurilmada), KIUT xizmatlari havolalari (cabinet, intranet, LMS, kutubxona, qabul). Kampus tepasida «Bugun» kartasi.
- **Eslatmalar**: dars boshlanishidan 10/15/30/60 daqiqa oldin (yoki o'chiq) va muddatdan 1 kun hamda 2 soat oldin — har biri bir marta. Jadval va muddatlar faqat egasiga ko'rinadi.
- **Bot**: yangi bosh menyu (Bugun, Dars jadvali, Yangiliklar, Tadbirlar, Student Voice, Muddatlar, Yordam…), `/today`, `/news`, `/events`; FAQ/qoidalar/maxfiylik «Yordam» ichida. Birinchi til Telegram tilidan olinadi.
- **Xodimlar paneli** (`/admin`, `handlers/panel.py`): rolga qarab statistika, shikoyatlar, murojaatlar, Student Voice, tadbirlarni tasdiqlash, foydalanuvchi qidirish va bloklash. Eski buyruqlar ro'yxati — `/commands`.
- **Audit tuzatishlari** — `docs/BOT_AUDIT.md`. Migratsiya faqat 3 ta yangi jadval qo'shadi; mavjud ma'lumotlar o'zgarmaydi.
- **v22.1** (migratsiya 0016, faqat yangi ustunlar): bir darsni bir nechta kunga birdan qo'shish, tugash vaqti avtomatik (+80 daq), oraliq "bo'sh vaqt"; o'quv haftasini to'g'rilash (toq/juft); jadvalni guruhdoshlarga kod/havola bilan ulashish (`/start tt_KOD`, faqat darslar, kim ulashgani ko'rinmaydi); ertalabki xabar (07:00); muddatlar guruhlangan, tez sana tugmalari, eslatma ostida "✅ Bajarildi".
- **Yo'qolgan buyumlar** (Kampus): alohida bo'lim — yo'qotdim / topdim, joy va sana, bitta rasm (EXIF serverda o'chiriladi), o'xshash e'lonlarni so'zlar bo'yicha moslash va egasiga bot xabari, egasini tekshirish bo'yicha maslahatlar.

## v21 — Kampus: KIUT yangiliklari, Student Voice, tadbirlar, bozor, Study Hub (migratsiya 0014)

- **Kampus tabi** (`campus.js`, `campus.css`) «Tanishuv» o'rnida. Tanishuv yopildi: `dating.js` yuklanmaydi, `/api/dating` faqat `DATING_ENABLED=true` bo'lsa ulanadi. Kod va jadvallar **o'chirilmagan** (profillar saqlanadi).
- **KIUT yangiliklari** (`news_service.SOURCES`): KIUT'ning barcha rasmiy yangilik manbalari — kiut.uz, sam.kiut.uz (Samarqand filiali), nam.kiut.uz (Namangan filiali) uz/ru/en sahifalari va @kiut_official Telegram kanali (ochiq `t.me/s/` sahifasi; postlar hamma tilda ko'rinadi, rasmsiz). Har `KIUT_NEWS_INTERVAL_MINUTES` (30) daqiqada sarlavha, qisqa matn, sana, rasm va havola olinadi; to'liq matn manbada ochiladi. Faqat manbaning o'z domenidagi havolalar, 3 MB / 20 s limit. Har kartada manba nomi. Admin: yashirish, «hozir yangilash». (admission/conference saytlarida yangiliklar tasmasi yo'q; Instagram/Facebook login talab qiladi — olinmaydi.)
- **Taxallus majburiy** (`nickname_gate.js`): taxallusi yo'q har bir foydalanuvchi ilovaga kirganda yopilmaydigan oynada taxallus tanlaydi; qolgan profil maydonlari ixtiyoriy. Server taxallusni o'chirishga ruxsat bermaydi (`nickname_required`).
- **Student Voice** (`voice_service`): taklif/shikoyat/muammo, 11 yo'nalish, ixtiyoriy fakultet, anonim (standart). Murojaat egasi alohida jadvalda (`voice_case_owners`) — xodim kartasida hech qachon akkaunt yo'q; anonim murojaatda muallif umuman ko'rsatilmaydi. Holatlar: new → under_review → needs_info / response_provided → closed (yoki rejected). Har ochish jurnalga yoziladi. Statistika faqat agregat (3 tadan kam fakultetlar «boshqa»ga), CSV eksport matnsiz.
- **Tadbirlar** (`events_service`): rasmiy (xodim yaratadi) va talabalar taklifi (moderatsiyadan keyin). Ro'yxatdan o'tish, joylar limiti, 3 soat oldin eslatma, qatnashchilar CSV.
- **Talabalar bozori** (`market_service`): kitob, buyum, yo'qolgan/topilgan. Telefon va havola taqiqlangan — aloqa ilova ichidagi chat taklifi orqali. 30 kun, 3 shikoyatda avtomatik yashiriladi.
- **Study Hub** (`study_service`): fan guruhlari, https-havolalar va qisqa konspektlar (fayl yuklanmaydi).
- **Yangi rollar** (eng kam huquq): `organizer` — faqat tadbirlar; `university` — Student Voice + statistika; `uni_viewer` — faqat statistika. Ular foydalanuvchilar, chatlar va Telegram ma'lumotlarini ko'rmaydi.
- `APP_VERSION` ataylab **o'zgartirilmadi** (v20): uni oshirish hamma foydalanuvchiga xabar yuboradi — faqat egasining ruxsati bilan.

## v20 — surib javob berish, hamma narsa pointga (migratsiyasiz)

- **Surib javob berish** (`v20.js`): xabarni chapga surish — javob (chat va guruhlarda). Faqat aniq gorizontal harakat suriladi, vertikal aylantirishga xalaqit bermaydi.
- **«Ball» → «point»**: barcha uz/ru matnlarda.
- **Pointga xarid** (`POST /api/shop/points`, `shop_service.buy_with_points`): tariflar, stiker to'plamlari, boost va spinlar. Narx = Stars narxi × `POINTS_PER_STAR` (32 — eng katta point to'plamining kursi, shuning uchun point orqali Stars'dan arzon olib bo'lmaydi). Point to'plamlari faqat Stars bilan. «Premium pointga» (`/me/redeem`) ham shu narxda.
- **Sovg'alar faqat pointga**: Stars sovg'alari olib tashlandi, noyob sovg'alar (ajdar, tovus, galaktika, xazina) Premium uchun 700–2200 point.
- Point yig'ish o'zgarmadi (kunlik bonus, ketma-ketlik, taklif, spin, o'yinlar) — osonlashtirilmadi.

## v17 — do'kon, tariflar, stikerlar, ball tikish, xodimlar chati (migratsiya 0013)

- **Tariflar** (`app/core/plans.py`): free → plus → pro → premium → premium_plus → vip → vip_plus. Har bir pullik tarifda `User.has_premium()` rost; farq — imkoniyatlarda (`Perks`): chatlar soni, tarix muddati, ovoz uzunligi, guruhlar, kunlik bonus ko'paytmasi, sovg'a chegirmasi. VIP: cheksiz chatlar, tarix chat davom etguncha saqlanadi, chatlar faolsizlikdan tugamaydi. `users.tier` NULL bo'lsa — eski Premium (`premium`).
- **Do'kon** (`shop.js`, `app/services/shop_service.py`, `app/webapp/api/shop.py`): hammasi Telegram Stars bilan. SKU'lar: `t.<tier>.<plan>`, `pts.N`, `g.<gift>`, `boost.N`, `spin.N`, `stk.<pack>`. Payload `s:<uid>:<sku>:<arg>:<nonce>`; tovar faqat `successful_payment` da, bitta charge id uchun bir marta beriladi. Narxlar: tarif = `PREMIUM_STARS_PRICE × PRICE_SHARE`, uzoq rejalarda Premium kabi chegirma.
- **Stikerlar** (`app/core/stickers.py`, `v17.js`): xabar turi `sticker`, matn `pack.n`. Bepul, tarifga bog'liq va Stars bilan sotib olinadigan to'plamlar; chat va guruhlarda.
- **Ball tikish**: ttt / c4 / numduel / react / memory (duel). Boshlovchi ballni darhol to'laydi, suhbatdosh qabul qilsa o'yin boshlanadi, yutgan ikkalasini oladi; durang, rad etish yoki 10 daqiqa javobsizlikda ballar qaytadi; o'yin o'rtasida chatni tugatgan yutqazadi. Server qayta ishga tushsa ochiq tikishlar qaytariladi (`game_stakes`).
- **Xodimlar chati**: moderator va adminlar «Chatlar» bo'limidagi «🛡 Barcha chatlar» yoki foydalanuvchi sahifasidagi «Chat ochib yozish» orqali istalgan odamga yozadi. Odam suhbatdoshni «🛡 KIUT Administratsiyasi» deb ko'radi (`origin=staff`); har bir ko'rish va ochish jurnalga yoziladi.
- **Admin**: istalgan tarifni istalgan muddatga berish; «Tozalash» bo'limi — xotira statistikasi, keshni tozalash, eski rasm/ovoz/story/log va yetim fayllarni o'chirish.
- **Ovoz**: 48 kHz mono, 96 kbps yozuv; serverda ffmpeg `highpass + loudnorm` bilan 96k MP3.
- **Xatolar**: bot sozlamalari menyusidagi `callback_data` dagi `:` xatosi, profil yaratishdagi `UNIQUE` poygasi tuzatildi.

## v10.5 — guruhlar, tanlab o'chirish, mikrofon (migratsiya 0012)

- **Guruhlar** (`groups.js`, `app/services/groupchat_service.py`, `app/webapp/api/groups.py`): faqat Premium foydalanuvchi guruh yaratadi (`PREMIUM_GROUPS`, standart 10 ta), lekin unga Premiumsiz o'zaro do'stlarni ham qo'sha oladi. Guruhda ko'pi bilan `GROUP_MAX_MEMBERS` (standart 4) kishi. Xabarlar (matn, rasm, ovoz, javob) WebSocket orqali `group_message` bilan yuboriladi va oddiy chatdagi tekshiruvlardan o'tadi; boshqaruv (qo'shish, chiqarish, nom, chiqish, o'chirish) — REST. Ega chiqsa, egalik eng uzoq turgan a'zoga o'tadi; oxirgi a'zo chiqsa, guruh o'chadi. Oflayn a'zolarga bot 3 daqiqada bir marta xabar beradi. Xabarlar chat tarixi muddatidan keyin o'chadi (`cleanup`).
- **Chatlarni tanlab o'chirish**: chatlar ro'yxatida «Tanlash» yoki chatni bosib turish → bir nechtasini belgilab o'chirish (`stop_many`, ko'pi bilan 50 ta).
- **Xabarlarni tanlab o'chirish**: xabar menyusida «Tanlash» yoki chat menyusida «Xabarlarni tanlash». «O'zim uchun o'chirish» serverda `chat_messages.hidden_for` ga yoziladi (tarix sinxronlanganda qaytib kelmaydi); ikkala suhbatdosh ham o'chirsa, xabar va fayl butunlay o'chadi. «Hamma uchun» — faqat o'z xabarlari, 1 soat ichida. «Yozishmani tozalash» hammasini o'zingiz uchun yashiradi.
- **Mikrofon ruxsati bir marta**: ovoz yozilgandan keyin mikrofon oqimi 10 daqiqa o'chirilgan (`enabled=false`) holda saqlanadi, shuning uchun keyingi yozuvlar ruxsat so'ramaydi. iPhone'da shu vaqt ichida mikrofon belgisi ko'rinib turishi mumkin. Ilova yopilganda oqim yopiladi.
- **Admin**: odamning chatlari sahifasida uning guruhlari (a'zolarning Telegram ID'lari bilan), guruh jurnali va «Guruhni yopish» — har biri jurnalga yoziladi.

## v10 — Minimal dizayn, «Juftini top», admin chat nazorati (migratsiya 0011)

- **Minimal dizayn hammaga** (`v10.css`, `v10.js`): blur (`backdrop-filter`), cheksiz animatsiyali fon sharlari, aylanuvchi gradient va har bir xabardagi soyalar o'chirilgan — Android'da qotish va iPhone'da qizish/zaryad yeyishning asosiy sabablari shular edi. Ilova fonda turganda (`visibilitychange` → `html.is-bg`) barcha animatsiyalar to'xtaydi. Chat tarixini telefonga yozish endi har xabarda emas, 0,7 soniyada bir marta (`persist()` debounce); suhbat taymeri ilova yashirin bo'lsa ishlamaydi.
- **Dizaynlar**: `minimal` (bepul), `glass` (eski shisha ko'rinish) va `amoled` (qop-qora) — oxirgi ikkisi faqat Premium (`POST /api/me/design`, `user_settings.design`). Premium tugasa server o'zi `minimal` ni beradi.
- **Admin dizayn nazorati**: foydalanuvchi sahifasida «Minimal dizaynga o'tkazish 🔒» — bir bosishda minimal qo'yiladi va qulflanadi (`design_locked`), o'zgarish ochiq ilovaga darhol yetadi. «Hammani Minimal dizaynga o'tkazish» — hammaning tanlovini tiklaydi. Ikkalasi ham jurnalga yoziladi.
- **Admin chat nazorati** (`chats` ruxsati — admin va owner): foydalanuvchi sahifasida Telegram ID, «Chatlar» → faol suhbatlar (suhbatdosh, Telegram ID, onlayn holati) → saqlangan xabarlar (matn, rasm, ovoz) + **jonli ko'rish** (yangi xabarlar va «yozmoqda…» real vaqtda), **«🛡 Administratsiya» belgili xabar** ikkala tomonga va **chatni yakunlash**. Admin hech qachon foydalanuvchi nomidan yozmaydi; yuborilmagan matn ko'rinmaydi. Har bir ko'rish/xabar/yakunlash `admin_logs` ga yoziladi va maxfiylik matnida ochiq yozilgan.
- **«Juftini top» (memory)**: 16 ta karta (8 juft, mevalar yoki stikerlar), rasmlar serverda — yopiq karta telefonga yuborilmaydi (aldab bo'lmaydi). «Bellashuv» — juft topgan yana yuradi, ko'p juft topgan yutadi; «Birgalikda» — bir kishi birinchi, ikkinchisi ikkinchi kartani ochadi, kam urinishda tozalash (⭐⭐⭐).
- **Sovg'alar** qimmatlashdi va ko'paydi (16 ta): atirgul 15 … qasr 450; olmos, yagona shox, toj, uzuk, qasr — Premium.
- **Premium qiyinlashdi**: ballga Premium 400 ball (`POINTS_PREMIUM_COST`), yangi akkauntga sovg'a Premium 3 kun (`WELCOME_PREMIUM_DAYS`).
- **Tuzatildi**: viktorinada to'g'ri javob va kim topgani yo'qolib qolardi; serverda Pillow bo'lmasa rasm yuborish yiqilardi (`requirements.txt` bilan o'rnating).

## v9 — chat tarixi, FAQ, yo'nalishlar (migratsiya 0009)

- **Chat tarixi serverda** (`chat_history_service.py`, `chat_messages` jadvali): matn, rasm va ovozli xabarlar `CHAT_HISTORY_HOURS` (24 soat), Premium uchun `CHAT_HISTORY_HOURS_PREMIUM` (120 soat = 5 kun) saqlanadi. Har kim o'z oynasini ko'radi. Suhbat tugasa, hammasi 10 daqiqa ichida o'chadi. Bir martalik rasmlar umuman saqlanmaydi. Rasmlar Pillow bilan qayta kodlanadi (EXIF/GPS o'chadi) va `MEDIA_DIR/chat/` ga tasodifiy nom bilan yoziladi. Chatga faqat URL yuboriladi, shuning uchun telefon xotirasi to'lmaydi va eski rasmlar «muddati o'tmaydi». Ilova chat ochilganda `GET /api/chats/{id}/messages` orqali tarixni oladi: boshqa telefon yoki tozalangan xotira bo'lsa ham ishlaydi.
- Server qayta ishga tushgandan keyin ham javob, reaksiya, tahrirlash, o'chirish va pin eski xabarlarda ishlaydi (xabar bazadan topiladi).
- **Rasmlar**: bir yo'la 10 tagacha, rasm qaysi chatda tanlangan bo'lsa o'sha chatga ketadi, shaffof PNG oq fonda chiqadi.
- **Yuborilmagan xabarlar**: internet uzilsa navbatda kutadi; 25 soniyada javob kelmasa ↻ belgisi chiqadi: «Qayta yuborish» yoki «O'chirish».
- **Storis**: o'chirish/shikoyat/ko'rganlar oynasi endi storis ustida chiqadi (avval orqasida qolardi). Fayl tanlash iOS WebView'da ham ishlaydi.
- **Postlar**: tez «like» bosishda xato yo'q. Batafsil oynada o'chirilgan post lentadan ham o'chadi. Like va izohlar soni hamma kartada bir xil. Sahifalashda takroriy postlar yo'q. Bo'lim tez almashtirilganda lenta qotib qolmaydi. Lentaga 2 daqiqadan keyin qaytilsa, u yangilanadi.
- **Duel o'yinlar** (hub `BOARD_GAMES`, server har bir yurishni tekshiradi): X-O, 4 ta qator (7×6), Sonni top (server 1–100 dan son yashiradi, navbat bilan taxmin qilinadi, «kattaroq/kichikroq» javobi keladi), Kim tezroq? (yashil bo'lganda birinchi bosgan yutadi, erta bosgan yutqazadi), Viktorina (24 savol, javoblar yashirin, keyin to'g'risi ochiladi), Emoji topishmoq (24 ta).
- **Chat o'yinlari** (`games.js`, hub `DUO_GAMES`): «+» → «🎮 O'yinlar». *Yaqinlashish*: Moslik testi (24 savol, moslik foizi), Meni qanchalik bilasan? (16), Qaysi birimiz…? (20), Men hech qachon… (24). Bularda javoblar ikkalasi tanlaguncha yashirin, keyin birdaniga ochiladi. Yaqinroq: 3 bosqich × 10 chuqur savol. Kompliment: 12 mavzu. *Qiziqarli*: haqiqat yoki jasorat, nimani tanlaysan, tosh-qaychi, icebreaker, zar, tanga, son. Savollar har chatda aralashtiriladi va hammasi ko'rsatilmaguncha takrorlanmaydi. Eskirgan kartaga javob berilsa, «karta eskirgan» deb chiqadi.
- **Ko'p so'raladigan savollar**: ilovada (Profil → FAQ, qidiruv va bo'limlar bilan, «Adminga murojaat» sahifasida ham havola) va botda `/faq` (yig'iladigan javoblar). 24 ta savol-javob, 3 tilda; raqamlar sozlamalardan olinadi.
- **Yo'nalishlar** (`app/core/kiut.py`): KIUT'ning 8 fakulteti va 47 ta bakalavr yo'nalishi qisqartmalari bilan (ISE, BMA, BAN, IER, UZB…), qidiruvli tanlagich. Eski qiymatlar (it, business…) ham ishlashda davom etadi. Universitet saytida qisqartmalar yo'q: ISE, BMA, BAN, IER, UZB talabalar ishlatadigan kodlar, qolganlari nomning bosh harflaridan tuzilgan va `kiut.py` da oson o'zgartiriladi.

## v8 — o'sish funksiyalari (migratsiya 0008)

- **Chat olovi 🔥** (`streak_service.py`): ikkala suhbatdosh bir kunda (Toshkent vaqti) kamida bittadan xabar yozsa, olov +1. Bir kun o'tkazib yuborilsa, qaytadan boshlanadi. 7/30/100 kunda ikkalasiga ham 20/100/300 ball. Kechqurun (`STREAK_REMINDER_HOUR`, 20:00) olovi o'chay deb turganlarga bot eslatadi (juftlikka kuniga bir marta). Chat ro'yxatida va suhbat sarlavhasida 🔥 belgisi; bosilsa — qoidalar. Faqat juftlik va sanalar saqlanadi, xabar matni emas.
- **Taklif sovg'alari** (`REFERRAL_MILESTONES=1:1,3:3,5:7,10:30`): hisoblangan do'stlar soniga qarab Premium kunlari, har bir daraja bir marta. Do'st havola orqali botga kirib, Mini App'da qoidalarga **rozi bo'lishi bilan darhol** hisoblanadi (ball + sovg'a). Faqat yangi Telegram akkauntlar taklif qilinadi; bir taklifchiga kuniga ko'pi bilan `REFERRAL_DAILY_CAP` (20) ta mukofot.
- **Postlar moderatsiyasiz** (`POST_PREMODERATION=false`): postlar va so'rovnomalar darhol lentada chiqadi; 3 ta shikoyatdan keyin avtomatik yashiriladi, moderatorlar o'chira oladi. Oldingi tartibga qaytish uchun `.env` da `POST_PREMODERATION=true`. «Mukofotlar» sahifasida yutuqlar paneli; «Telegramda ulashish» tugmasi chat tanlash oynasini ochadi.
- **Inline rejim**: istalgan chatda `@KiutAnonymous_bot` deb yozing — taklif kartasi (sizning taklif havolangiz bilan) va haftaning top postlari; `@KiutAnonymous_bot Savol? | A | B` — anonim so'rovnoma (kim nima tanlagani ko'rinmaydi, ovozni o'zgartirish mumkin). Ovoz berilmagan qoralamalar bir kundan keyin o'chiriladi.
- **Guruhdagi bot**: botni kurs guruhiga qo'shing. `/anon` — tugma botni ochadi, xabar u yerda yoziladi va guruhga ismsiz chiqadi (kuniga 5 ta, havolasiz; 3 kishi 🚩 bossa yashiriladi va moderatorlarga muallif bilan xabar boradi). `/poll Savol? | A | B`, `/top`, `/kiut` (faqat guruh adminlari: anonimni yoqish/o'chirish, til).
- **Avto-kanal**: `CHANNEL_ID` to'ldirilsa, har `CHANNEL_POST_INTERVAL_HOURS` soatda (9:00–22:00) so'nggi 3 kunning eng yaxshi tasdiqlangan confession/savol/community postlari (reyting = like + 2×izoh ≥ `CHANNEL_MIN_SCORE`) kanalga muallifsiz chiqadi. «O'qituvchilar» bo'limi hech qachon chiqmaydi. Admin panel → **O'sish**: navbatdagi postlar, «Hozir joylash» / «O'tkazib yuborish», guruhlar, so'rovnomalar, olov va taklif statistikasi.

**Qo'lda qilinadigan sozlamalar (bir marta):**
1. @BotFather → `/setinline` → botni tanlang → placeholder: `Savol? | Ha | Yo'q`. Busiz inline rejim ishlamaydi.
2. Kanal oching → botni kanalga **admin** qiling (xabar yozish huquqi) → serverdagi `.env` ga `CHANNEL_ID=@kanal_nomi` yozing va `systemctl restart kiut`.
3. Botni guruhlarga qo'shing (guruh sozlamalari → a'zo qo'shish → `@KiutAnonymous_bot`). Guruhda privacy mode yoqiq qolishi mumkin — bot faqat buyruqlarni ko'radi.

## Nima ishlaydi

Dizayn: **Liquid Glass** (iOS uslubi) — shaffof "shisha" yuzalar va yorug'lik qirralari, harakatlanuvchi fon, suzuvchi pastki menyu va undagi siljiydigan "linza", siljiydigan segment tugmalar, iOS sahifa o'tishlari (orqadagi sahifa siljiydi), chap chetdan surib orqaga qaytish, barmoq ostida yorug'lik, pastdan suzuvchi oynalar. Ranglar: #09090F fon, #8B5CF6 binafsha. Blur faqat suzuvchi elementlarda — uzun lentalar telefonlarda silliq aylanadi. `glass.css` va `glass.js`.

**Asosiy ekran**: vaqtga qarab salomlashish, "kampus pulsi" (hozir onlayn, bugungi suhbatlar va postlar — jonli raqamlar), **Trendda** — so'nggi 3 kunning eng ko'p like/izoh olgan postlari.

**Chat (v4 — ochiq profillar)** (WebSocket, real vaqt). Telegram ma'lumotlari (ism, username) hech qachon ko'rsatilmaydi, lekin har kim o'zining **ochiq chat profilini** to'ldiradi: taxallus, 20 xil avatar (4 tasi Premium), 8 rang, jins, kurs, fakultet, bio, 8 tagacha qiziqish; profil to'liqligi foizda ko'rinadi.
- **Aqlli qidiruv**: navbatdagi hamma mos odamlar baholanadi — onlayn bo'lganlar birinchi, umumiy qiziqishlar, (Premium) bir xil til, Premium ustunligi, kutish vaqti. **Fon qidiruvi**: ilovani yopsangiz ham navbatda qolasiz; kimdir topilsa bot xabar beradi va suhbat 3 daqiqa sizni kutadi. Endi ikkala tomon bir vaqtda qidirishi shart emas.
- **«Kimdir qidirsa, xabar bering»**: yoqilgan bo'lsa, onlayn hech kim qidirmayotganda bot sizga yozadi (30 daqiqada ko'pi bilan bir marta).
- Chat lobbisi: onlayn va qidirayotganlar soni, filtr, bugungi limit, **hozir onlayn odamlar** va **do'stlar** lentasi.
- **Odamlar sahifasi**: onlayn ochiq profillar (umumiy qiziqishlar bilan), profil kartasi, **suhbatga taklif** (2 daqiqa amal qiladi; oflayn bo'lsa bot xabar beradi, 10 daqiqa).
- **Do'stlar**: ikkala tomon rozi bo'lsa do'st; so'rovlar, onlayn/suhbatda holati, do'stni chatga taklif qilish (cheksiz).
- Suhbatda: suhbatdosh kartasi (umumiy qiziqishlar), sarlavhani bosib profilni ko'rish, **javob berish (reply)**, **6 xil reaksiya** (ikki marta bosish — ❤️), nusxalash, **xabarni hamma uchun o'chirish** (1 soat ichida), **tahrirlash** (hammaga 15 daqiqa, Premium — 48 soat), **bir martalik rasm** (Premium), **o'yinlar**: zar, tanga, tosh-qaychi-qog'oz (ikkalasi tanlagach natija), tasodifiy son; **30 ta savol-tashlash (icebreaker)**; tezkor emoji paneli; **kontakt almashish** (faqat ikkalasi rozi bo'lsa Telegram profili ochiladi); do'st qo'shish.
- Suhbat tugagach: 👍/👎 baho (profil reytingi, kamida 3 ovozdan keyin ko'rinadi), do'st qo'shish, shikoyat, bloklash.
- Bepul tarif: bir vaqtda 5 ta chat, soatiga 4 ta qidiruv (v7; kuniga ko'pi bilan 40), notanishlarga kuniga 3 taklif, 20 do'st, 60 soniyali ovozli xabar, kuniga 3 storis. Premium: 20 ta chat, 5 daqiqalik ovozli xabar, kuniga 15 storis, qolgani cheksiz (300 do'st), jins/kurs/fakultet filtrlari, navbatda ustunlik, inkognito.
- Xabar matnlari bazaga yozilmaydi.

**Birinchi kirish**: til tanlash bosqichi yo'q — har kim **ingliz tilida** boshlaydi; til Sozlamalar → Til (yoki qoidalar ekranidagi «Oʻzbekcha · Русский · English» tugmasi) orqali o'zgartiriladi.

**v5 «Luxe»** (`luxe.js`, `luxe.css`, `luxe_service.py`, migratsiya 0005):
- Profil: **kayfiyat** (12 xil), **status** (40 belgi), **«Nima izlayapman»** (do'stlar, suhbat, o'qish, tanishuv, o'yinlar, networking — 3 tagacha), **10 ta muqova** (5 tasi Premium), **avatar ramkalari** (oltin, neon, golo, olov, muz, olmos — Premium), **yorqin ism** (Premium). Premium tugasa, Premium ko'rinishlar o'z-o'zidan oddiyga qaytadi (server tomonida).
- **Darajalar va XP** (chat, xabar, 👍 va sovg'alardan), **10 ta nishon** (birinchi chat, suhbatdosh, afsona, yozuvchi, do'stona, sevimli, sovg'ali, mashhur, Premium, faxriy).
- **Profil ko'rishlar**: kuniga bir kishi bir marta hisoblanadi; son hammaga, **kim ko'rgani — Premium**. Premium + inkognito foydalanuvchi iz qoldirmaydi.
- **Sovg'alar** ball evaziga (atirgul 10 … toj 200; olmos va toj — Premium), **yashirin sovg'a** (Premium), qabul qiluvchiga jonli bildirishnoma va animatsiya, profilda sovg'alar javoni, «Sovg'alarim» sahifasi. Ball yechish atomar (bir vaqtda ikki bosish ortiqcha yechmaydi).
- **Spotlight boost**: 30 daqiqa «Hozir onlayn» ro'yxatida birinchi va oltin nur bilan (60 ball, Premium — 30).
- **Reyting**: baho (👍), chatlar soni, sovg'alar (30 kun) — faqat taxallusli ochiq profillar.
- **Shaxsiy eslatma** odam haqida (faqat o'zingiz ko'rasiz, Premium), do'stlarda **«oxirgi marta ko'rilgan»** (onlayn holatini yashirganlarda ko'rinmaydi).
- **Profilni ulashish** havolasi: `t.me/<bot>?start=p<ID>` — bot ilovani o'sha profil bilan ochadi (`BOT_USERNAME` kerak).
- **Omad g'ildiragi**: kuniga 1 marta (Premium 2), 5–100 ball; sovrin **serverda** tanlanadi. **Kun savoli** bosh sahifada — «Chatda muhokama qilish» savolni yangi suhbatga tayyorlab qo'yadi. Daraja oshganda tabrik animatsiyasi.
- Chatda: **Haqiqat yoki jasorat** (20+20), **«Qaysi birini tanlaysiz?»** (20 ta, ikkala tomon ovozi ko'rinadi), **mos kelish foizi** (qiziqishlar, maqsadlar, fakultet, kurs, til), **yashirin (spoiler) xabar**, **xabarni mahkamlash** (ikkalasiga ham), **super reaksiya** (ekran bo'ylab, Premium), **8 ta fon** (4 tasi Premium) va **xabar uslubi** (klassik, shisha, neon — Premium), **tayyor iboralar** (3 ta, Premium 15 ta — shu qurilmada), **emoji paneli**, **chatdan qidirish**, **suhbat taymeri**, **xabar effektlari** («tabrik», «haha», «❤️» …), **qoralama saqlanadi**, suhbat tugagach **yakun kartasi** (davomiylik, xabarlar, reaksiyalar, o'yinlar), suhbatdoshga sovg'a.

**v6** (`v6.js`, `v6.css`, `media_service.py`, `stories` API, `bot/engagement.py`, migratsiya 0006):
- **Bir nechta chat bir vaqtda**: Chat bo'limida «Mening chatlarim» ro'yxati (oxirgi xabar, o'qilmaganlar soni, onlayn belgisi). Bitta chatda o'tirganda boshqasiga kelgan xabarlar yo'qolmaydi — o'sha chat ochilganda ko'rsatiladi. Yangi suhbat qidirish mavjud chatlarni tugatmaydi. Bepul — 5 ta, Premium — 20 ta (limitga yetganda Premium taklifi chiqadi).
- **Chat ilova yopilganda tugamaydi**: suhbat 24 soat xabarsiz qolsagina o'zi yopiladi. Suhbatdosh oflayn bo'lsa, xabar unga **bot orqali** keladi (matnning qisqa ko'rinishi; rasm/ovozli xabar haqida faqat eslatma).
- **Ochiq qidiruv**: qidiruvda hozir qidirmayotgan, lekin yaqinda faol bo'lgan odamlar ham topiladi — ularga bot «kimdir siz bilan suhbat boshladi» deb yozadi. Bir kishi kuniga ko'pi bilan 3 ta shunday suhbat oladi; Sozlamalarda «Menga yozishlariga ruxsat» o'chirib qo'yilsa — umuman chiqmaydi.
- **Ovozli xabar**: mikrofon tugmasini bosib yozish, bekor qilish yoki yuborish; bepul 60 soniya, Premium 5 daqiqa. Serverda `ffmpeg` bo'lsa ovoz MP3 ga o'tkaziladi (barcha telefonlarda ijro etiladi). Ovoz bazaga yozilmaydi.
- **Xabarni tahrirlash**: hammaga 15 daqiqa, Premium bilan 48 soat.
- **Profil rasmi**: yuklangan rasm serverda qayta kodlanadi (JPEG, 720 px, EXIF/metama'lumotlar olib tashlanadi), emoji avatar zaxira sifatida qoladi.
- **Storis** (24 soat): rasm + izoh, bosh sahifa va chat lobbisida halqalar, to'liq ekranli ko'rish (bosib o'tish, ushlab to'xtatish), like, «Suhbat boshlash», shikoyat (3 ta turli shikoyat — avtomatik yashiriladi, moderatorlarga xabar). Ko'rishlar soni — hammaga, **kim ko'rgani — Premium**. Bepul kuniga 3 ta, Premium 15 ta. Bloklangan odamlar bir-birining storisini ko'rmaydi. Do'st storis joylasa bot xabar beradi.
- **7 kunlik sovg'a Premium**: har bir yangi Telegram akkaunt bir marta oladi (qoidalarni qabul qilganda tabrik oynasi va bot xabari).
- **Botdagi bildirishnomalar**: yangi versiya haqida bir martalik xabar, Premium tugashidan ~1 kun oldin va tugagach eslatma (har davr uchun bir marta), kechki (Toshkent 19:00) qisqa xulosa — «bugun profilingizni N kishi ko'rdi». Hammasi 10 daqiqalik fon jarayonida, bildirishnomalarni o'chirganlarga yuborilmaydi.
- **Daromad uchun**: Premium sahifasida yangi afzalliklar birinchi o'rinda, haftalik arzon tarif, limitlarga yetganda (chatlar, storis, tahrir muddati, ko'rganlar ro'yxati) aniq Premium taklifi, bosh sahifada «Premium tez orada tugaydi» banneri.

**v7** (`support.js`, `about.js`, `v7.css`, `support_service.py`, `api/support.py`, `bot/handlers/menu.py`, `core/release.py`, migratsiya 0007):
- **Qidiruv tartibi**: 1) onlayn va qidirayotganlar, 2) onlayn, lekin qidirmayotganlar (ochiq chat), 3) ilovani yopib qidirayotganlar (fon qidiruvi), 4) yaqinda faol bo'lganlar (bot xabar beradi). Onlayn bo'sh odam bo'lsa, oflayn navbatdagilar shu safar o'tkazib yuboriladi — ular navbatda qoladi.
- **Soatlik limit**: bepul tarifda Toshkent vaqti bo'yicha har soatda 4 ta qidiruv (`FREE_HOURLY_SEARCHES`), kuniga ko'pi bilan `FREE_DAILY_SEARCHES`; Premium — cheksiz. Chat lobbisida «bu soatda N / 4 qoldi» yoki «keyingi qidiruv HH:MM da».
- **«Onlayn» ro'yxati**: profil to'ldirmagan (taxallussiz) odamlar ham ko'rinadi («Anonim» nomi bilan); yashiringan va inkognito — ko'rinmaydi.
- **Storis halqasi**: storisi bor odamning avatari hamma joyda rangli halqa bilan.
- **Adminga murojaat**: Profil → «Adminga murojaat» (yoki Sozlamalar) — mavzu (shikoyat, taklif, savol, xato, boshqa), matn, «Mening murojaatlarim» (holat va jamoa javobi). Botda ham: `/contact` yoki «✉️ Adminga murojaat» tugmasi. Bloklangan foydalanuvchi faqat **apellyatsiya** yozishi mumkin (ban xabarida tugma bor). Limit: kuniga 6 ta, javobsiz 4 tagacha.
- Admin/moderator: yangi murojaat botga «Javob berish / Yopish» tugmalari bilan keladi; javobni botda yoki admin paneldagi **«Murojaatlar»** bo'limida yozish mumkin; foydalanuvchiga «KIUT Anonymous jamoasi» nomidan boradi (kim yozgani ko'rinmaydi). Ochiq murojaatlar soni qizil belgida.
- **Bot menyusi** (`/start`): Ilovani ochish, Yordam, Sozlamalar (til, bildirishnomalar 🔔/🔕), Adminga murojaat, Qoidalar, Premium, Profilim, Bot haqida, Maxfiylik. Buyruqlar: `/help`, `/contact`, `/settings`, `/about`, `/rules`, `/privacy`, `/cancel`.
- **Admin → Foydalanuvchilar** endi botga qo'shilgan **barcha profillar** ro'yxati: rasm/avatar, taxallus, Telegram ismi, @username, Telegram ID, onlayn holati, belgilar (rol, Premium, ban, yangi, botni bloklagan); filtrlar (hammasi, onlayn, yangi, Premium, rasmli, profilli, bloklangan, jamoa), qidiruv (ID, @username, Telegram ismi, taxallus), jami soni va «Yana yuklash». Foydalanuvchi sahifasi: katta sarlavha (rasm, ism, ID nusxalash, Telegramda ochish), «Telegram akkaunt», «Chat profili», «Faollik» bloklari. Telegram ismi/familiyasi, tili va Telegram Premium belgisi har `/start` va ilovaga kirishda yangilanadi; ular faqat jamoaga (admin va moderator) ko'rinadi, boshqa foydalanuvchilarga — hech qachon. Maxfiylik matnida bu ochiq yozilgan.
- **«Bot haqida»** (Profil → Bot haqida, versiya yozuvini bosish yoki botda `/about`): versiya, foydalanuvchilar/onlayn soni, «Nimalar yangi», yangilanishlar tarixi, **rejalar** («tayyorlanmoqda / rejada / g'oya» — va'da emas deb yozilgan), «G'oya taklif qilish» → murojaat. Matnlar `app/core/release.py` da; versiya o'zgarsa bot hammaga bir marta «yangiliklar» xabarini yuboradi.
- Statik fayllar `Cache-Control: no-cache` bilan beriladi — yangilanish telefonlarga darhol yetadi.

**Lenta** (Confessions · Community · Savol-javob · So'rovnomalar):
- Post yozish to'liq anonim; **har bir post va so'rovnoma avval moderatsiyadan o'tadi**.
- Community 9 bo'lim: universitet hayoti, fakultetlar, darslar, imtihonlar, o'qituvchilar, talabalar savollari, e'lonlar, IT, ish/amaliyot.
- Saralash: **Yangi** yoki **Top** (hafta davomida eng ko'p like va izoh olganlar).
- Like, anonim izohlar (muallifga bot orqali bildirishnoma), "Mening postlarim" (holati: kutilmoqda / chop etildi / rad etildi), o'z postini o'chirish.
- So'rovnoma: 2–6 variant, 1/3/7 kun yoki muddatsiz, bir kishi bir marta, natijalar ovozdan keyin ko'rinadi.
- Havola va `@username` bloklanadi; kunlik limit (5, Premium 15); 3 ta turli shikoyat — post/izoh avtomatik yashiriladi.
- Reklama faqat **«Reklama»** belgisi bilan, lentada 3-postdan keyin; Premium'da reklama yo'q.

**Tanishuv (18+)**: taxallus bilan profil (yosh 18–60, fakultet, qiziqishlar, bio), kartochkalar (like / o'tkazish), o'zaro like → «Match!» va **ilova ichida shaxsiy anonim chat**, matchlar ro'yxati, unmatch, bloklash, shikoyat, profilni yashirish/o'chirish. Premium: kim yoqtirganini ko'rish va filtrlar (yosh, fakultet).

**Bonuslar**: kunlik bonus (10 ball, har kuni +5, 7 kundan keyin 40; Premium ×2), streak; referral havola — do'st **ertasi kuni ham** ilovaga kirsa 100 ball (o'zini taklif qilish, takror va kuniga 20 tadan ko'pi hisoblanmaydi); 250 ball → 7 kun Premium.

**Premium**: 4 xil tarif — 1 hafta (15 ⭐, «sinab ko'ring»), 1 oy (50 ⭐), 3 oy (128 ⭐, −15%), 12 oy (360 ⭐, −40%); karta orqali oyiga 7 500 so'm. Narxlar `.env` dagi oylik narxdan (`PREMIUM_STARS_PRICE`) hisoblanadi. Telegram Stars hech qanday merchant akkauntsiz ishlaydi.
Premium imkoniyatlari: **ko'rinmas o'qish** (suhbatdosh «o'qildi» belgisini ko'rmaydi), **«yozmoqda» yashirin**, **o'z tilidagi suhbatdosh** (avval interfeys tili bir xil odam qidiriladi, topilmasa — istalgan), suhbatda **toj belgisi**, **tanishuvda birinchi o'rinda** ko'rinish, **6 xil ilova rangi**, kim yoqtirganini ko'rish, tanishuv filtrlari, kuniga 15 post, ×2 kunlik bonus, reklamasiz. Maxfiylik imkoniyatlari server tomonida tekshiriladi: Premium tugashi bilan o'z-o'zidan o'chadi. Karta orqali Payme/Click — `PAYMENT_PROVIDER_TOKEN` berilganda paydo bo'ladi. Premium **faqat Telegram to'lovni tasdiqlagandan keyin** (`successful_payment`) yoqiladi, bitta to'lov ikki marta hisoblanmaydi.

**Admin panel** (Profil → Admin panel; faqat `ADMIN_IDS` yoki admin bergan rol):
- Statistika: so'nggi 14 kun grafiklari (yangi foydalanuvchilar, postlar, suhbatlar, shikoyatlar; ustunni bosib kunlik qiymat, jadval ko'rinishi) va hozirgi holat: foydalanuvchilar, faollik, onlayn, chatlar, Premium, navbat, shikoyatlar, postlar, daromad.
- Kutayotgan ishlar soni qizil belgida: Profil → Admin panel qatorida va Moderatsiya/Shikoyatlar bo'limlarida.
- Moderatsiya navbati: tasdiqlash yoki tayyor sabablardan biri bilan rad etish (muallif sababni «Mening postlarim»da ko'radi). Yangi post kelganda moderatorlarga botda ham tugmali xabar keladi. Moderator lentadagi postni ⋯ menyusidan darhol olib tashlay oladi.
- Foydalanuvchi sahifasida uning so'nggi postlari va unga qilingan shikoyatlar.
- Shikoyatlar (chat, post, izoh, so'rovnoma, tanishuv profili): rad etish / o'chirish / 1 kun, 7 kun yoki doimiy ban.
- Foydalanuvchilar: ID yoki `#raqam` bo'yicha qidiruv, ban/unban, Premium berish (7/30/90/365 kun) yoki olish, rol (user / moderator / admin), **bot orqali shaxsiy xabar** («KIUT Anonymous jamoasi» nomidan, admin ismi ko'rinmaydi), **ballarni qo'shish/ayirish**.
- To'lovlar: so'nggi to'lovlar ro'yxati, 30 kunlik va umumiy tushum (bosilsa — to'lovchi sahifasi).
- E'lon: bosh sahifadagi banner (3 tilda, yoqish/o'chirish). Foydalanuvchi yopsa, matn o'zgarguncha qayta chiqmaydi.
- Postni lenta tepasiga **biriktirish** (⋯ menyusi, har bo'limda ko'pi bilan 3 ta).
- Reklama: yaratish, yoqish/o'chirish, ko'rishlar va bosishlar.
- Xabar yuborish: segment (hamma, 7 kunda faol, Premium, bepul, til bo'yicha) va har til uchun alohida matn; Telegram limitiga mos tezlikda yuboriladi, natija ko'rinadi.
- Jurnal: barcha admin amallari.
- Moderator faqat statistika, moderatsiya (biriktirish ham), shikoyat, foydalanuvchi, vaqtinchalik ban va shaxsiy xabarni ko'radi. To'lovlar, ballar, e'lon, Premium, rollar, reklama, ommaviy xabar va jurnal — faqat admin.

**Sozlamalar** (Profil → Sozlamalar): Premium maxfiylik (ko'rinmas o'qish, «yozmoqda» yashirin, o'z tilidagi suhbatdosh, toj belgisi — Premium bo'lmasa qulf bilan), asosiy rang (6 xil, Premium), tebranish va animatsiyani kamaytirish (shu qurilmada saqlanadi), bildirishnomalar, **bloklanganlar ro'yxati va blokdan chiqarish** (anonimlik uchun faqat sana), qoidalar, maxfiylik, til, ID nusxalash, barcha ma'lumotlarni o'chirish.

**Xavfsizlik**: Telegram `initData` HMAC imzosi har so'rovda; rate limit (API, WebSocket, bot); CSP; barcha matn `textContent` orqali (XSS yo'q); foydalanuvchi ID'lari lentada hech qachon ko'rsatilmaydi; tokenlar faqat `.env` da.

## Ishga tushirish (Windows 11, PowerShell)

### 1. Paketlar va baza (bir marta, yangilanishdan keyin ham)

```powershell
cd "$env:USERPROFILE\OneDrive\Desktop\kiut anonymus bot"
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m alembic upgrade head
```

`alembic upgrade head` yangi jadvallarni (postlar, tanishuv, to'lovlar…) qo'shadi, mavjud foydalanuvchilar saqlanib qoladi.

### 2. `.env` sozlamalari

`.env.example` dagi yangi bo'limlar: Community, Rewards, Premium, Broadcast. Eng muhimlari:

```
ADMIN_IDS=123456789
BOT_USERNAME=sizning_botingiz
```

`ADMIN_IDS` — sizning Telegram ID (@userinfobot dan bilib olasiz). `BOT_USERNAME` — referral havolalari uchun.

### 3. Brauzerda tezkor ko'rish (Telegram'siz, ixtiyoriy)

`.env` da `WEBAPP_DEV_MODE=true` qiling, botni ishga tushiring (5-qadam) va oching:

- http://127.0.0.1:8080/?dev_user=1
- http://127.0.0.1:8080/?dev_user=2

Sinab bo'lgach `WEBAPP_DEV_MODE=false` qiling. (Brauzerda to'lov oynasi ochilmaydi — u faqat Telegram ichida ishlaydi.)

### 4. HTTPS manzil (Telegram uchun majburiy)

```powershell
winget install --id Cloudflare.cloudflared
```

Yangi PowerShell oynasida:

```powershell
cloudflared tunnel --url http://localhost:8080
```

Chiqqan `https://xxxx.trycloudflare.com` manzilni `.env` ga yozing: `WEBAPP_URL=https://xxxx.trycloudflare.com`. Oynani yopmang. Tezkor tunnel manzili har safar o'zgaradi.

### 5. Botni ishga tushirish

Boshqa PowerShell oynasida:

```powershell
cd "$env:USERPROFILE\OneDrive\Desktop\kiut anonymus bot"
.\.venv\Scripts\python.exe run.py
```

Telegram'da botga `/start` → «Ilovani ochish». To'xtatish: `Ctrl+C`.

### 6. Karta orqali to'lov (Payme / Click) — ixtiyoriy

1. @BotFather → botingiz → **Payments** → Payme yoki Click'ni tanlang va provayder ko'rsatmalari bo'yicha ulaning (avval **TEST** token beriladi).
2. Berilgan tokenni `.env` ga yozing:
   ```
   PAYMENT_PROVIDER_TOKEN=bu_yerga_token
   PAYMENT_PROVIDER_NAME=payme
   PREMIUM_PRICE_UZS=15000
   ```
3. Botni qayta ishga tushiring — Premium sahifasida karta usuli paydo bo'ladi.

Token bo'lmasa ham **Telegram Stars** ishlaydi.

## Telegram'da sinash

1. **Lenta**: Confessions → «+» → post yozing → u «Mening postlarim»da «Kutilmoqda». Admin akkauntga botda tugmali xabar keladi → «Tasdiqlash» (yoki Profil → Admin panel → Moderatsiya). Post lentada paydo bo'ladi. Boshqa akkauntdan like va izoh qoldiring — muallifga bildirishnoma keladi.
2. **So'rovnoma**: Lenta → So'rovnomalar → «+» → tasdiqlang → ovoz bering.
3. **Tanishuv**: 2 akkauntda profil yarating → bir-biringizga like → «Match!» → «Yozish» → shaxsiy chat.
4. **Bonus**: Asosiy ekran → «Kunlik bonus». Profil → Bonuslar → referral havolani boshqa akkauntga yuboring.
5. **Premium**: Profil → Premium → Telegram Stars → to'lov oynasi. (Haqiqiy Stars yechiladi; sinov uchun admin panel → Foydalanuvchilar → Premium berish.)
6. **Admin**: Profil → Admin panel — statistika, shikoyatlar, foydalanuvchilar, reklama, xabar yuborish, jurnal. Botdagi `/admin`, `/stats`, `/reports`, `/user ID`, `/ban ID 7d sabab`, `/unban ID` ham ishlaydi.

## Testlar

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

132 ta test. v7 (`tests/test_v7.py`): initData'dan Telegram ism/familiya/Premium, ism-familiyani sinxronlash (dev rejim ma'lumotni o'chirmaydi), soatlik qidiruv limiti (yangi soatda qayta boshlanadi, kunlik chegara, Premium cheksiz, Toshkent vaqti), avval onlayn odamni topish (oflayn navbatdagi kutib turadi), hech kim onlayn bo'lmasa navbat ishlashi, taxallussiz onlayn odamlar, admin profillar ro'yxati (Telegram ismi, qidiruv, LIKE belgilari xavfsiz, filtrlar, onlayn, sahifalash, oddiy foydalanuvchiga 403), murojaat (qisqa matn 400, mavzu, admin inbox, javob → bot, boshqaning murojaati ko'rinmaydi, yopish/qayta ochish, limitlar, hisob o'chirilsa murojaat ham o'chadi), xodim xabari HTML-xavfsiz, bot menyu tugmalari, ban'dagi apellyatsiya, 3 tildagi matnlar, «Bot haqida» API va bot matni. v6 (`tests/test_v6.py`, `tests/test_webapp.py`, `tests/test_chat_service.py`): bir vaqtda bir nechta chat (har bir hodisada `match_id`), chat limiti (bepul/Premium), bitta chatni tugatish boshqalariga tegmasligi, ilova yopilganda chat saqlanishi, 24 soat xabarsiz chat yopilishi, ochiq qidiruv (oflayn odam topiladi; o'chirib qo'yganlar topilmaydi), ovozli xabar, hamma uchun tahrir, 7 kunlik sovg'a faqat bir marta, profil rasmi (qayta kodlash, noto'g'ri fayl rad etiladi, yo'l bilan hiyla — 404), storis (lenta, ko'rish bir marta hisoblanadi, like, kunlik limit — 402, havolalar bloklanadi, ko'rganlar ro'yxati faqat Premium, shikoyat → yashirish, faqat egasi o'chiradi), bloklanganlar storisi ko'rinmasligi, Premium eslatmalari va yangilik xabari bir martadan, kechki xulosa vaqti, migratsiya 0006 (yangilash → orqaga qaytarish → yangilash, ma'lumot yo'qolmaydi). v5 (`tests/test_luxe.py`): kayfiyat/status/maqsadlar validatsiyasi, Premium muqova/ramka/yorqin ism (402 Premium'siz), profil ko'rishlar (kuniga bir marta, ro'yxat faqat Premium), sovg'alar (ball yetmasa rad, Premium sovg'alar va yashirin sovg'a, jonli bildirishnoma, sovg'alar qutisi), boost (taxallus kerak, ball yechiladi), omad g'ildiragi (kuniga 1, Premium 2), shaxsiy eslatmalar (Premium), reyting, spoiler xabar, mahkamlash, super reaksiya (Premium), haqiqat yoki jasorat, «qaysi birini tanlaysiz» ovozlari. Yangi foydalanuvchi bootstrap'da avtomatik ingliz tilini oladi. v4 (`tests/test_social.py`): ochiq profil va inkognito, fon qidiruvi (oflayn odam bilan match → qaytib kirganda suhbat kutadi), reply/reaksiya/o'chirish/tahrirlash (Premium), bir martalik rasm (Premium), o'yinlar va tosh-qaychi-qog'oz natijasi, icebreaker, ikki tomonlama kontakt almashish, do'stlar, suhbat bahosi (ikki marta baholab bo'lmaydi), onlayn ro'yxat (yashiringanlar ko'rinmaydi), takliflar (rad etish, kunlik limit, Premium cheksiz, band odam), kunlik qidiruv limiti va Premium filtrlar. Oldingilar: Premium tariflar va narx tekshiruvi (eski to'lov payload'lari ham), Premium maxfiylik (402 Premium'siz; o'qildi/yozmoqda suhbatdoshga bormasligi; toj belgisi), bloklanganlar ro'yxati va blokdan chiqarish, admin xabari/ballar/biriktirish/to'lovlar/e'lon va jurnal, initData, trend/puls/Top saralash, admin grafiklari va kutayotgan ishlar soni, REST API, ikki foydalanuvchining to'liq WebSocket chati, post → moderatsiya → lenta, like/izoh/shikoyat va avtomatik yashirish, so'rovnoma (bir marta ovoz), tanishuv (validatsiya, match, shaxsiy chat, bloklash, yashirin profil), kunlik bonus va streak, referral (faqat ertasi kuni), Premium invoice va to'lovning ikki marta hisoblanmasligi, rollar va ruxsatlar, reklama, xabar yuborish segmentlari, lokalizatsiya.

## Zaxira nusxa

```powershell
.\.venv\Scripts\python.exe scripts\backup_sqlite.py
```

## Docker (PostgreSQL + Redis)

```powershell
docker compose up -d --build
```

**Docker bu kompyuterda sinab ko'rilmagan.**

## Loyiha tuzilishi

```
run.py                        kirish nuqtasi (bot + web-server bitta jarayonda)
app/
  core/                       config, logging, rate limit, matn yordamchilari (Toshkent vaqti)
  database/                   modellar (user, chat, content, social, billing), Alembic migratsiyalar
  services/                   biznes mantiq: user, chat, content, dating, rewards, billing, admin, moderation
  localization/locales/       uz.json, ru.json, en.json
  webapp/
    auth.py                   Telegram initData tekshiruvi
    hub.py                    real-time chat (WebSocket), tanishuv chatlari
    api/                      REST: content, dating, me (bonus, premium), admin, social (profil, odamlar, do'stlar, baho)
    server.py                 FastAPI ilova, bootstrap, xavfsizlik headerlari
    static/                   Mini App: index.html, styles.css, features.css,
                              glass.css, settings.css, app.js, pages.js, feed.js, dating.js,
                              me.js, admin.js, home.js, glass.js, settings.js, social.js, social.css,
                              luxe.js, luxe.css (v5), v6.js, v6.css (v6: storis, rasm)
    api/stories.py            v6: profil rasmi va storis
  services/media_service.py   v6: rasmni tozalash/saqlash, storis
  bot/                        /start, to'lovlar, moderatsiya tugmalari, bildirishnomalar
  bot/engagement.py           v6: yangilik xabari, Premium eslatmalari, kechki xulosa, tozalash
data/media/                   v6: profil rasmlari va storislar (MEDIA_DIR)
  core/release.py             v7: versiya, yangilanishlar tarixi, rejalar
  services/support_service.py v7: adminga murojaatlar
  webapp/api/support.py       v7: murojaat API (admin qismi — api/admin.py)
  bot/handlers/menu.py        v7: bot menyusi, yordam, sozlamalar, murojaat, xodim javobi
  webapp/static/support.js, about.js, v7.css   v7: murojaat va «Bot haqida» sahifalari
tests/                        pytest
scripts/                      setup.ps1, backup_sqlite.py
```

## VPS va domen tanlash (doimiy ishlashi uchun)

Hozir bot kompyuteringizda va cloudflared tezkor manzili orqali ishlaydi: kompyuter o'chsa bot ham to'xtaydi, manzil esa har safar o'zgaradi. Doimiy ishlashi uchun VPS va domen kerak.

**Qanday VPS kerak** (bot + web-server bitta jarayon, SQLite yoki PostgreSQL):

| Foydalanuvchilar | Minimal resurs |
|---|---|
| ~1 000 tagacha | 1 vCPU, 1–2 GB RAM, 20 GB SSD |
| 1 000 – 10 000 | 2 vCPU, 4 GB RAM, 40 GB SSD, PostgreSQL tavsiya |

- OS: **Ubuntu 22.04 yoki 24.04 LTS**. Python 3.12+, `systemd` orqali avtomatik qayta ishga tushirish.
- Joylashuv: Germaniya, Finlyandiya yoki Niderlandiya — Telegram serverlariga yaqin va O'zbekistondan tez ishlaydi.
- Mos variantlar (narxlar taxminiy, o'zgarishi mumkin — saytdan tekshiring):
  - **Hetzner Cloud** (CX22: 2 vCPU, 4 GB RAM) — oyiga taxminan 4–5 €. Narx/sifat bo'yicha eng yaxshi tanlov. Karta (Visa/Mastercard) kerak, ba'zan pasport tasdig'i so'raladi.
  - **DigitalOcean** yoki **Vultr** (1 vCPU, 1 GB) — oyiga taxminan 6 $. Ro'yxatdan o'tish oson.
  - **Contabo** — arzon va resursi ko'p, lekin disk/tarmoq sekinroq bo'lishi mumkin.
  - **O'zbekiston provayderlari** (masalan, ahost.uz) — so'mda to'lash mumkin; ma'lumotlar mamlakat ichida qoladi, lekin Telegram'ga ulanish tezligini avval sinab ko'ring.
- Uy kompyuteri yoki bepul hostinglar tavsiya etilmaydi: WebSocket chat doimiy ulanish talab qiladi.

**Qanday domen kerak**:
- Telegram Mini App **faqat HTTPS** bilan ochiladi, shuning uchun domen (yoki subdomen) shart.
- Variantlar: `.uz` (masalan `kiutanon.uz`, O'zbekiston registratorlari orqali, yiliga taxminan 50–100 ming so'm) yoki `.com` / `.app` (Cloudflare Registrar, Namecheap, Porkbun — yiliga taxminan 10–15 $).
- DNS uchun **Cloudflare** (bepul): domen → VPS IP manzili (`A` yozuv).
- HTTPS sertifikati bepul: **Caddy** (o'zi avtomatik Let's Encrypt sertifikati oladi) yoki Nginx + certbot.

**Ko'chirish qadamlari (qisqacha)**:
1. VPS oling, SSH bilan kiring, loyihani ko'chiring (`git` yoki `scp`), `.env` ni **qo'lda** yarating (tokenni hech qayerga yuklamang).
2. `python3 -m venv .venv`, `pip install -r requirements.txt`, `alembic upgrade head`.
3. Caddy: `sizning-domen.uz { reverse_proxy 127.0.0.1:8080 }` — WebSocket ham avtomatik o'tadi.
4. `.env` da `WEBAPP_URL=https://sizning-domen.uz`, keyin BotFather → Bot Settings → Menu Button / Mini App manzilini ham shu domenga o'zgartiring.
5. `systemd` xizmati bilan `run.py` ni ishga tushiring (server qayta yonganda ham avtomatik ishlaydi), kunlik zaxira nusxa uchun `scripts/backup_sqlite.py` ni `cron` ga qo'shing.

Eslatma: Docker fayllari bor, lekin bu kompyuterda sinab ko'rilmagan; VPS'da avval yuqoridagi oddiy usul tavsiya etiladi.

### Hozirgi server (ishlab turibdi)

Aniq manzil, port va kalit nomi ochiq repoda saqlanmaydi — ular `docs/SERVER.local.md` da (`.gitignore` da).

- Server: Ubuntu 24.04, SSH faqat kalit bilan, nostandart port (`<SSH_PORT>`).
- Mini App manzili: `https://<SERVER_DOMAIN>` (domen olinsa, Caddyfile va `.env` dagi `WEBAPP_URL` almashtiriladi; Menu tugmasi bot ishga tushganda o'zi yangilanadi).
- Kod: `/opt/kiut/app`, venv: `/opt/kiut/venv`, baza: `/opt/kiut/app/data/kiut.db`, zaxiralar: `/opt/kiut/backups` (har kuni 03:30, 14 kun saqlanadi).
- Xizmat: `kiut` (systemd) — har ishga tushishda avval `alembic upgrade head` bajaradi. HTTPS: Caddy (`/etc/caddy/Caddyfile`). Firewall: faqat SSH porti, 80, 443.

Kompyuterdan (PowerShell) boshqarish:

```powershell
# serverga kirish
ssh -p <SSH_PORT> -i $env:USERPROFILE\.ssh\<KEY> root@<SERVER_IP>
# holat va oxirgi loglar
ssh -p <SSH_PORT> -i $env:USERPROFILE\.ssh\<KEY> root@<SERVER_IP> "systemctl status kiut --no-pager; journalctl -u kiut -n 50 --no-pager"
# qayta ishga tushirish
ssh -p <SSH_PORT> -i $env:USERPROFILE\.ssh\<KEY> root@<SERVER_IP> "systemctl restart kiut"
```

v6 uchun serverda `ffmpeg` o'rnatilgan (ovozli xabarlarni MP3 ga o'tkazish); rasmlar va storislar `/opt/kiut/app/data/media` da.

Kodni yangilash: loyiha papkasida `tar -czf kiut_app.tar.gz --exclude=__pycache__ app scripts alembic.ini run.py requirements.txt README.md .env.example`, keyin `scp -P <SSH_PORT> -i $env:USERPROFILE\.ssh\<KEY> kiut_app.tar.gz root@<SERVER_IP>:/root/`, so'ng serverda `bash /root/deploy.sh && systemctl restart kiut`.

⚠️ Bitta token bilan bot faqat bitta joyda ishlay oladi: server ishlab turganda kompyuterda `python run.py` ni ishga tushirmang.

## Ma'lum cheklovlar

- **Doimiy HTTPS manzil yo'q**: cloudflared tezkor manzili har safar o'zgaradi. Real foydalanuvchilar uchun VPS + domen kerak.
- **Bitta jarayon**: chat ulanishlari xotirada. Bir nechta server nusxasi uchun Redis pub/sub kerak.
- **Karta to'lovi** faqat BotFather'dan Payme/Click provider token olingandan keyin ishlaydi; haqiqiy to'lov bilan sinab ko'rilmagan (Stars invoice yaratilishi testlarda tekshirilgan).
- **Avtomatik yangilanadigan obuna yo'q** — Premium muddati tugagach qayta sotib olinadi.
- Server to'satdan o'chsa, ketayotgan xabar yuborish (broadcast) davom ettirilmaydi — u «xato» deb belgilanadi, qayta yuborish kerak.
- Rang, tebranish va animatsiya sozlamalari brauzer xotirasida (localStorage) saqlanadi — boshqa qurilmada qayta tanlanadi.
- To'lovdan keyin toj belgisi joriy suhbatda suhbatdosh qayta ulanganda yoki sozlama o'zgarganda ko'rinadi.
- Video yo'q; postlarga rasm qo'shib bo'lmaydi (faqat matn).
- v6: server qayta ishga tushsa suhbatlar **saqlanadi** (bazada), lekin qidiruv navbati, takliflar va o'yin holatlari xotirada — ular tozalanadi.
- v6 ovozli xabar: telefon brauzeri `MediaRecorder` ni qo'llashi va Telegram mikrofon ruxsatini berishi kerak (eski iOS/Android WebView'larda mikrofon tugmasi ishlamasligi mumkin — ilova xato xabarini ko'rsatadi). Serverda `ffmpeg` bo'lmasa ovoz MP3 ga o'tkazilmaydi va ba'zi iPhone'larda ijro etilmasligi mumkin. Avtomatik testlar ovozni server orqali yuborishni tekshiradi; real telefonlarda qo'lda sinash kerak.
- v6 chat tarixi har bir qurilmada (localStorage) saqlanadi: boshqa telefonda yoki ma'lumotlar tozalansa eski xabarlar ko'rinmaydi. Suhbatdosh oflayn bo'lganda yuborilgan xabarlar server **xotirasida** kutib turadi va u ilovani ochganda yetkaziladi (bazaga yozilmaydi; har bir odam uchun oxirgi xabarlar soni va rasm/ovoz hajmi cheklangan). Server shu vaqt ichida qayta ishga tushsa, yetkazilmagan xabarlar yo'qoladi — faqat botdagi eslatma qoladi.
- Storis faqat rasm (video yo'q); rasmlar `data/media` da — kunlik zaxira nusxaga baza bilan birga kiritiladi.
- v5: chat fonlari, xabar uslubi, effektlar va tayyor iboralar shu qurilmada (localStorage) saqlanadi; mahkamlangan xabar, taymer va qoralama — joriy sessiyada (sessionStorage). «Mos kelish» foizi taxminiy (profil ma'lumotlaridan hisoblanadi), haqiqiy moslik o'lchovi emas.
- Profil havolasi bot orqali ochiladi (`?start=p<ID>`), shuning uchun `.env` da `BOT_USERNAME` to'g'ri bo'lishi kerak.
- Reaksiya, tahrir va o'chirish faqat suhbat ochiq turgan paytda ishlaydi (xabarlar serverda saqlanmaydi); v6 da har bir chatning xabarlari shu qurilmada (localStorage) saqlanadi, telefon xotirasi to'lsa avval rasm/ovozlar olib tashlanadi; bir martalik rasmlar umuman saqlanmaydi.
- Yangi Telegram akkaunt ochib ban yoki referral cheklovini chetlab o'tishni to'liq oldini olib bo'lmaydi.
