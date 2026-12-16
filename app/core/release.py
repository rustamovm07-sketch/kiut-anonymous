"""Version, release notes and the public roadmap shown in the Mini App ("About") and the bot.

Bump APP_VERSION with every release that users should hear about: the bot then sends
"what's new" once (engagement.announce_release) and the app shows the new version.
Roadmap items are plans and ideas, not promises - the app labels them that way.
"""

from __future__ import annotations

APP_VERSION = "v24.3"
VERSION_LABEL = "24.3"
RELEASED = "2026-12-16"
RELEASE_GO = "voiceroom"  # the "what's new" message opens this part of the app ("" = the home screen)

# Newest first. "date" only where it is known exactly.
CHANGELOG: list[dict] = [
    {
        "version": "24.3",
        "date": "2026-12-16",
        "items": {
            "uz": [
                "🎙 Jonli ovozli chat: hamma tinglaydi, 6 kishigacha bir vaqtda gapiradi; hech narsa yozib olinmaydi",
                "🎁 Chatda sovgʻani koʻp sonda yuborish (×1 … ×99)",
                "🎤 Ovozli xabarlar ancha tiniq: shovqin tozalash, bir tekis balandlik",
                "🎭 Hamma boshlaydigan Mafia oʻyinlari sovrinsiz — faqat reyting",
            ],
            "ru": [
                "🎙 Живой голосовой чат: слушают все, говорят до 6 человек одновременно; ничего не записывается",
                "🎁 Подарки в чате пачкой (×1 … ×99)",
                "🎤 Голосовые сообщения намного чище: шумоподавление, ровная громкость",
                "🎭 Игры в Мафию, которые начинает любой, — без призов, только рейтинг",
            ],
            "en": [
                "🎙 Live voice chat: everyone listens, up to 6 people talk at once; nothing is recorded",
                "🎁 Send gifts in bulk in a chat (×1 … ×99)",
                "🎤 Much clearer voice messages: noise reduction, even loudness",
                "🎭 Mafia games anyone starts have no prizes — the leaderboard only",
            ],
        },
    },
    {
        "version": "24.2",
        "date": "2026-12-16",
        "items": {
            "uz": [
                "🎭 Mafia — endi hamma boshlay oladi: «Oʻynash»ni bosing, 4 kishi yigʻilsa bot oʻzi boshlaydi",
                "💃 Yangi rollar: Maʼshuqa, 🔪 Manyak, 🤡 Suitsid; Komissar aniq rolni biladi",
                "✨ Animatsiyalar: tun va tong, rol kartasi ochilishi, gʻalabada konfetti; soʻnggi soʻz, reyting /mafia_top",
                "👥 Guruhlarda: hamma /mafia bilan boshlaydi, mafiya tunda bot orqali yozishadi",
                "📩 Anonim savollar: shaxsiy havolangizni storisga qoʻying — doʻstlaringiz kimligini bildirmasdan savol yozadi",
                "👥 Havolangiz orqali qoʻshilgan har bir doʻstingiz uchun point",
                "🛡 Hujumlardan himoya kuchaytirildi (ilova va server)",
                "🛠 Adminlar uchun: «Xavfsizlik» boʻlimi, xabarni avval oʻziga sinash, jurnal qidiruvi",
            ],
            "ru": [
                "🎭 Мафия — теперь начать может каждый: нажмите «Играть», бот начнёт, когда соберутся 4 человека",
                "💃 Новые роли: Любовница, 🔪 Маньяк, 🤡 Самоубийца; Комиссар узнаёт точную роль",
                "✨ Анимации: ночь и утро, открытие карты роли, конфетти для победителей; последнее слово, рейтинг /mafia_top",
                "👥 В группах: любой начинает командой /mafia, мафия ночью переписывается через бота",
                "📩 Анонимные вопросы: поставьте свою ссылку в сторис — друзья спросят, не называя себя",
                "👥 Поинты за каждого друга, пришедшего по вашей ссылке",
                "🛡 Усилена защита от атак (приложение и сервер)",
                "🛠 Для админов: раздел «Безопасность», тестовая отправка рассылки себе, поиск по журналу",
            ],
            "en": [
                "🎭 Mafia — anyone can start it now: tap “Play”, the bot starts once 4 people are in",
                "💃 New roles: Lover, 🔪 Maniac, 🤡 Suicide; the Detective learns the exact role",
                "✨ Animations: night and morning, the role card flip, confetti for winners; last words, top players /mafia_top",
                "👥 In groups: anyone starts with /mafia, the mafia talks at night through the bot",
                "📩 Anonymous questions: put your link in a story — friends ask without saying who they are",
                "👥 Points for every friend who joins through your link",
                "🛡 Stronger protection against attacks (app and server)",
                "🛠 For admins: a “Security” section, test a broadcast on yourself, log search",
            ],
        },
    },
    {
        "version": "24.0",
        "date": "2026-12-15",
        "items": {
            "uz": [
                "🎭 Mafia oʻyini: Don, Mafiya, Doktor, Komissar, Tinch aholi — oʻyinni bot oʻzi boshqaradi",
                "🏆 Mafia gʻoliblariga point, Premium va sovgʻalar",
                "👥 Mafia guruhlarda ham: botni guruhga qoʻshing va /mafia yozing",
                "🧹 Har oʻyindan keyin faqat kim yutgani saqlanadi — qolgan hammasi oʻchiriladi",
                "🎓 Kabinet: «KIUT Cabinet» ilovasi boʻlsa, toʻgʻridan-toʻgʻri ilovada ochiladi",
            ],
            "ru": [
                "🎭 Игра «Мафия»: Дон, Мафия, Доктор, Комиссар, Мирные — игру ведёт сам бот",
                "🏆 Победителям «Мафии» — поинты, Premium и подарки",
                "👥 «Мафия» и в группах: добавьте бота в группу и напишите /mafia",
                "🧹 После каждой игры сохраняется только, кто победил, — остальное удаляется",
                "🎓 Кабинет: если есть приложение «KIUT Cabinet», открывается сразу в нём",
            ],
            "en": [
                "🎭 The Mafia game: Don, Mafia, Doctor, Detective, Civilians — the bot hosts it",
                "🏆 Points, Premium and gifts for the Mafia winners",
                "👥 Mafia in groups too: add the bot to a group and type /mafia",
                "🧹 After every game only who won is kept — everything else is deleted",
                "🎓 Cabinet: opens right in the “KIUT Cabinet” app when you have it",
            ],
        },
    },
    {
        "version": "23.0",
        "date": "2026-12-14",
        "items": {
            "uz": [
                "✅ Davomat: darsni bir bosishda belgilang, har fan boʻyicha qoldirilgan foiz va ogohlantirish",
                "🎓 Imtihongacha necha kun qolgani — kundalikda va /today da",
                "🤖 Botda: /hafta — haftalik jadval, /vazifalar — muddatlar, /davomat — darslarni belgilash",
                "🎁 Bonus vazifalar: bajaring va point, Premium, sovgʻalar yuting (/bonus)",
                "🛡 Xavfsizlik: chatlarni endi faqat administratorlar ocha oladi",
            ],
            "ru": [
                "✅ Посещаемость: отмечайте пару в одно касание, процент пропусков и предупреждение по каждому предмету",
                "🎓 Сколько дней до экзамена — в дневнике и в /today",
                "🤖 В боте: /week — расписание недели, /deadlines — дедлайны, /attendance — отметить пары",
                "🎁 Бонусные задания: выполняйте и получайте поинты, Premium и подарки (/bonus)",
                "🛡 Безопасность: открывать чаты теперь могут только администраторы",
            ],
            "en": [
                "✅ Attendance: mark a class in one tap, the missed share and a warning for every subject",
                "🎓 Days left until your exam — in the planner and in /today",
                "🤖 In the bot: /week — this week's timetable, /deadlines, /attendance — mark your classes",
                "🎁 Bonus quests: do them and win points, Premium and gifts (/bonus)",
                "🛡 Safety: only admins can open chats now",
            ],
        },
    },
    {
        "version": "22.0",
        "date": "2026-12-13",
        "items": {
            "uz": [
                "🎨 KIUT ranglaridagi yangi koʻrinish, kunduzgi va tungi rejim",
                "🗓 Talaba kundaligi: dars jadvali (toq/juft haftalar), guruhdoshlarga ulashish",
                "🔔 Dars oldidan eslatma va 07:00 dagi ertalabki xabar",
                "⏰ Muddatlar va imtihonlar: 1 kun va 2 soat oldin eslatma, botda «Bajarildi» tugmasi",
                "🎓 GPA kalkulyatori va KIUT xizmatlari havolalari",
                "🔎 Yoʻqolgan buyumlar: rasm, joy va sana, oʻxshash topilmalar haqida xabar",
                "🤖 Botda yangi menyu va /today, /news, /events buyruqlari",
            ],
            "ru": [
                "🎨 Новый вид в цветах KIUT, светлая и тёмная тема",
                "🗓 Дневник студента: расписание (чётные/нечётные недели), можно поделиться с группой",
                "🔔 Напоминание перед парой и утреннее сообщение в 07:00",
                "⏰ Дедлайны и экзамены: напоминания за день и за 2 часа, кнопка «Готово» в боте",
                "🎓 Калькулятор GPA и ссылки на сервисы KIUT",
                "🔎 Бюро находок: фото, место и дата, уведомления о похожих находках",
                "🤖 Новое меню в боте и команды /today, /news, /events",
            ],
            "en": [
                "🎨 A new look in KIUT colours, light and dark mode",
                "🗓 Student planner: timetable (odd/even weeks), share it with your group",
                "🔔 A reminder before each class and a 07:00 morning message",
                "⏰ Deadlines and exams: reminders a day and 2 hours before, a “Done” button in the bot",
                "🎓 GPA calculator and links to KIUT services",
                "🔎 Lost & found: photo, place and date, alerts about similar items",
                "🤖 A new bot menu and the /today, /news, /events commands",
            ],
        },
    },
    {
        "version": "21.0",
        "date": "2026-12-13",
        "items": {
            "uz": [
                "🏛 Yangi «Kampus» boʻlimi",
                "📰 KIUT yangiliklari: kiut.uz, Samarqand va Namangan filiallari saytlari va @kiut_official kanalidan avtomatik",
                "📣 Student Voice: taklif va shikoyatlarni anonim yuboring, holatini kuzating",
                "📅 Tadbirlar: rasmiy va talabalar tadbirlari, roʻyxatdan oʻtish va eslatma",
                "🛒 Talabalar bozori: kitoblar, buyumlar, yoʻqolgan va topilgan narsalar",
                "📚 Study Hub: fan guruhlari va foydali materiallar",
                "🎭 Taxallus endi majburiy, profilning qolgan qismi — ixtiyoriy",
                "💔 Tanishuv boʻlimi yopildi (maʼlumotlaringiz oʻchirilmagan)",
            ],
            "ru": [
                "🏛 Новый раздел «Кампус»",
                "📰 Новости KIUT: автоматически с kiut.uz, сайтов филиалов в Самарканде и Намангане и канала @kiut_official",
                "📣 Student Voice: анонимные предложения и жалобы, статус можно отслеживать",
                "📅 События: официальные и студенческие, запись и напоминание",
                "🛒 Студенческая барахолка: книги, вещи, потерянное и найденное",
                "📚 Study Hub: группы по предметам и полезные материалы",
                "🎭 Никнейм теперь обязателен, остальное в профиле — по желанию",
                "💔 Раздел знакомств закрыт (ваши данные не удалены)",
            ],
            "en": [
                "🏛 A new “Campus” section",
                "📰 KIUT news, automatically from kiut.uz, the Samarkand and Namangan branch sites and @kiut_official",
                "📣 Student Voice: send suggestions and complaints anonymously and follow their status",
                "📅 Events: official and student events, registration and reminders",
                "🛒 Student market: books, items, lost and found",
                "📚 Study Hub: subject groups and useful materials",
                "🎭 A nickname is now required; the rest of your profile is optional",
                "💔 The dating section is closed (your data has not been deleted)",
            ],
        },
    },
    {
        "version": "20.0",
        "date": "2026-12-11",
        "items": {
            "uz": [
                "↩️ Xabarni chapga suring — javob berasiz (chatlar va guruhlarda), xuddi Telegramdagidek",
                "🪙 «Ball» endi «point» deb ataladi",
                "🛍 Tariflar, stikerlar, boost va spinlarni pointga ham sotib olish mumkin",
                "🎁 Sovgʻalar faqat pointga, noyob sovgʻalar ham",
                "🐞 Xatolar tuzatildi",
            ],
            "ru": [
                "↩️ Смахните сообщение влево, чтобы ответить (в чатах и группах), как в Telegram",
                "🪙 «Баллы» теперь называются «поинты»",
                "🛍 Тарифы, стикеры, бусты и спины можно купить и за поинты",
                "🎁 Подарки — только за поинты, редкие тоже",
                "🐞 Исправлены ошибки",
            ],
            "en": [
                "↩️ Swipe a message left to reply (chats and groups), just like in Telegram",
                "🪙 Points are called points everywhere",
                "🛍 Plans, stickers, boosts and spins can be bought with points too",
                "🎁 Gifts are bought with points only, rare ones included",
                "🐞 Bug fixes",
            ],
        },
    },
    {
        "version": "17.0",
        "date": "2026-12-11",
        "items": {
            "uz": [
                "🛍 Doʻkon: Plus, Pro, Premium, Premium+, VIP va VIP+ tariflari, ballar, boostlar, spinlar — Telegram Stars bilan",
                "💎 VIP: cheksiz chatlar, yozishmalar chat davom etguncha saqlanadi, chatlar oʻz-oʻzidan tugamaydi",
                "🎨 Stikerlar: chatlarda va guruhlarda, bepul va maxsus toʻplamlar",
                "💰 Ball tikib oʻynash: ikkalangiz ball qoʻyasiz, yutgan hammasini oladi",
                "🎁 16 ta yangi sovgʻa, shu jumladan faqat Stars bilan olinadigan noyob sovgʻalar",
                "🎙 Ovozli xabarlar ancha tiniq va baland",
                "🛡 Administratsiya kerak boʻlsa sizga toʻgʻridan-toʻgʻri yozishi mumkin",
                "Xatolar tuzatildi: bot sozlamalari menyusi, profil yaratishdagi nosozlik",
            ],
            "ru": [
                "🛍 Магазин: тарифы Plus, Pro, Premium, Premium+, VIP и VIP+, баллы, бусты, спины — за Telegram Stars",
                "💎 VIP: безлимит чатов, переписка хранится, пока идёт чат, чаты не завершаются сами",
                "🎨 Стикеры в чатах и группах: бесплатные и особые наборы",
                "💰 Игры на баллы: оба ставят баллы, победитель забирает всё",
                "🎁 16 новых подарков, включая редкие — только за Stars",
                "🎙 Голосовые сообщения стали заметно чище и громче",
                "🛡 Администрация может написать вам напрямую, если нужно",
                "Исправлены ошибки: меню настроек бота, сбой при создании профиля",
            ],
            "en": [
                "🛍 Shop: Plus, Pro, Premium, Premium+, VIP and VIP+ plans, points, boosts and spins, paid with Telegram Stars",
                "💎 VIP: unlimited chats, history kept for as long as the chat lasts, chats never end on their own",
                "🎨 Stickers in chats and groups: free and special packs",
                "💰 Play for points: both put points in, the winner takes it all",
                "🎁 16 new gifts, including rare Stars-only ones",
                "🎙 Voice messages are much clearer and louder",
                "🛡 The administration can write to you directly when needed",
                "Bug fixes: the bot settings menu, a profile creation error",
            ],
        },
    },
    {
        "version": "10.5",
        "date": "2026-12-09",
        "items": {
            "uz": [
                "Doʻstlar bilan 2–4 kishilik guruhlar: matn, rasm va ovozli xabarlar (guruh yaratish — Premium uchun)",
                "Chatlarni tanlab oʻchirish: «Tanlash» yoki chatni bosib turing",
                "Xabarlarni tanlab oʻchirish — oʻzim uchun yoki hamma uchun",
                "Yozishmani bir bosishda tozalash",
                "Ovoz yozishda mikrofon ruxsati endi har safar soʻralmaydi",
            ],
            "ru": [
                "Группы с друзьями на 2–4 человека: текст, фото и голосовые (создание группы — для Premium)",
                "Удаление нескольких чатов: «Выбрать» или долгое нажатие на чат",
                "Выбор и удаление сообщений — у себя или у всех",
                "Очистка переписки в одно нажатие",
                "Доступ к микрофону больше не спрашивается при каждой записи",
            ],
            "en": [
                "Groups of 2–4 friends with text, photos and voice messages (creating a group needs Premium)",
                "Delete several chats at once: tap “Select” or long-press a chat",
                "Select messages and delete them for you or for everyone",
                "Clear a whole conversation in one tap",
                "The microphone permission is no longer asked for every recording",
            ],
        },
    },
    {
        "version": "10.0",
        "date": "2026-12-09",
        "items": {
            "uz": [
                "Yangi oʻyin «Juftini top»: bir xil 2 ta meva yoki stikerni toping — bellashuv yoki birgalikda",
                "Yangi Minimal dizayn: ilova tezroq, telefon qizimaydi va zaryad kamroq ketadi",
                "Premium uchun Shisha va AMOLED dizaynlari",
                "8 ta yangi sovgʻa: shokolad, shar, guldasta, raketa, kubok, yagona shox, uzuk, qasr",
                "Fonda (ilova yopiq turganda) animatsiyalar toʻxtaydi — batareya tejaladi",
                "Viktorinada toʻgʻri javob endi koʻrsatiladi va kim topgani hisoblanadi",
                "Rasm yuborishdagi xato va boshqa kamchiliklar tuzatildi",
            ],
            "ru": [
                "Новая игра «Найди пару»: найдите 2 одинаковых фрукта или стикера — соревнование или вместе",
                "Новый дизайн «Минимал»: приложение быстрее, телефон не греется и меньше тратит заряд",
                "Дизайны «Стекло» и AMOLED для Premium",
                "8 новых подарков: шоколад, шарик, букет, ракета, кубок, единорог, кольцо, замок",
                "В фоне анимации останавливаются — батарея садится медленнее",
                "В викторине снова показан правильный ответ и кто угадал",
                "Исправлены ошибка отправки фото и другие недочёты",
            ],
            "en": [
                "New game “Find the pair”: find 2 matching fruits or stickers, as rivals or together",
                "New Minimal design: faster app, a cooler phone and longer battery life",
                "Glass and AMOLED designs for Premium",
                "8 new gifts: chocolate, balloon, bouquet, rocket, trophy, unicorn, ring, castle",
                "Animations stop while the app is in the background to save battery",
                "The quiz shows the right answer again and who got it",
                "Fixed sending photos and other bugs",
            ],
        },
    },
    {
        "version": "9.0",
        "date": "2026-12-07",
        "items": {
            "uz": [
                "Yozishmalar saqlanadi: 1 kun (Premium — 5 kun), boshqa telefondan ham koʻrinadi",
                "Bir yoʻla 10 tagacha rasm; rasmlar endi telefonda «muddati oʻtmaydi»",
                "Yuborilmagan xabarni bir bosishda qayta yuborish, internet uzilsa — navbat",
                "Profilda barcha 47 ta KIUT yoʻnalishi qisqartmalari bilan (ISE, BMA, BAN, IER, UZB…)",
                "Koʻp soʻraladigan savollar boʻlimi — ilovada va botda (/faq)",
                "Storis oʻchirish, rasm tanlash va chatdagi xatolar tuzatildi",
                "Postlarga «Javob berish» tugmasi va izohlarga javob (iqtibos bilan)",
                "Yangi oʻyinlar: Moslik testi, Meni qanchalik bilasan?, Qaysi birimiz…?, Men hech qachon…, Yaqinroq (3 bosqich), Kompliment",
                "Duel oʻyinlar: X-O, 4 ta qator, Sonni top, Kim tezroq?, Viktorina, Emoji topishmoq",
            ],
            "ru": [
                "Переписка сохраняется: 1 день (Premium — 5 дней), видна и с другого телефона",
                "До 10 фото за раз; старые фото больше не «истекают» на телефоне",
                "Неотправленное сообщение — снова в одно касание, без интернета — очередь",
                "В профиле все 47 направлений KIUT с сокращениями (ISE, BMA, BAN, IER, UZB…)",
                "Раздел частых вопросов — в приложении и в боте (/faq)",
                "Исправлены удаление историй, выбор фото и ошибки в чате",
                "Кнопка «Ответить» у постов и ответы на комментарии (с цитатой)",
                "Новые игры: тест совместимости, «Насколько ты меня знаешь?», «Кто из нас…?», «Я никогда не…», «Ближе» (3 этапа), комплимент",
                "Дуэли: крестики-нолики, 4 в ряд, «Угадай число», «Кто быстрее?», викторина, эмодзи-загадки",
            ],
            "en": [
                "Chats are saved: 1 day (Premium: 5 days), and you see them on any phone",
                "Up to 10 photos at once; old photos no longer “expire” on the phone",
                "Send a failed message again with one tap; messages wait while you are offline",
                "All 47 KIUT programmes with their short names in your profile (ISE, BMA, BAN, IER, UZB…)",
                "A FAQ section — in the app and in the bot (/faq)",
                "Fixes for deleting stories, picking photos and chat bugs",
                "A “Reply” button on posts and replies to comments (with a quote)",
                "New games: compatibility test, How well do you know me?, Which of us…?, Never have I ever…, Closer (3 levels), compliments",
                "Duels: tic-tac-toe, four in a row, guess the number, who's faster?, a quiz, emoji riddles",
            ],
        },
    },
    {
        "version": "8.0",
        "date": "2026-12-07",
        "items": {
            "uz": [
                "Olov 🔥: suhbatdoshingiz bilan har kuni yozishsangiz, olov kattalashadi",
                "Doʻstlarni taklif qiling — 1, 3, 5 va 10 ta doʻst uchun Premium sovgʻa",
                "Istalgan chatda @KiutAnonymous_bot deb yozing: taklif kartasi va anonim soʻrovnoma",
                "Botni kurs guruhingizga qoʻshing: guruhga anonim xabar, /poll va /top",
                "Eng yaxshi postlar KIUT kanalida ham chiqadi (muallif koʻrsatilmaydi)",
                "Postlar endi darhol lentada chiqadi; doʻstingiz qoidalarga rozi boʻlishi bilan taklif hisoblanadi",
            ],
            "ru": [
                "Огонёк 🔥: пишите собеседнику каждый день — огонёк растёт",
                "Приглашайте друзей — Premium в подарок за 1, 3, 5 и 10 друзей",
                "Напишите @KiutAnonymous_bot в любом чате: приглашение и анонимный опрос",
                "Добавьте бота в группу курса: анонимные сообщения, /poll и /top",
                "Лучшие посты выходят и в канале KIUT (автор не указывается)",
                "Посты сразу появляются в ленте; приглашение засчитывается, как только друг примет правила",
            ],
            "en": [
                "Streaks 🔥: write to your chat partner every day and the flame grows",
                "Invite friends — Premium gifts for 1, 3, 5 and 10 friends",
                "Type @KiutAnonymous_bot in any chat: an invite card and anonymous polls",
                "Add the bot to your course group: anonymous messages, /poll and /top",
                "The best posts also appear in the KIUT channel (author never shown)",
                "Posts now appear in the feed at once; an invite counts as soon as your friend accepts the rules",
            ],
        },
    },
    {
        "version": "7.0",
        "date": "2026-12-07",
        "items": {
            "uz": [
                "Qidiruv avval onlayn odamlarni topadi",
                "Bepul tarifda soatiga 4 ta qidiruv, Premium bilan — cheksiz",
                "Adminga murojaat: shikoyat, taklif, savol — ilovada va botda",
                "Botda yangi menyu: yordam, sozlamalar, qoidalar, maxfiylik",
                "Storisi bor odamlar avatarida rangli halqa",
                "«Bot haqida» boʻlimi: versiya, yangiliklar va rejalar",
                "Koʻplab kichik xatolar tuzatildi",
            ],
            "ru": [
                "Поиск сначала находит тех, кто онлайн",
                "Бесплатно — 4 поиска в час, с Premium — без ограничений",
                "Обращение к администрации: жалобы, идеи, вопросы — в приложении и в боте",
                "Новое меню в боте: помощь, настройки, правила, приватность",
                "Цветное кольцо на аватаре у тех, у кого есть сторис",
                "Раздел «О боте»: версия, новости и планы",
                "Исправлено много мелких ошибок",
            ],
            "en": [
                "Search finds people who are online first",
                "Free plan: 4 searches an hour; Premium is unlimited",
                "Contact the team: complaints, ideas, questions — in the app and in the bot",
                "New bot menu: help, settings, rules, privacy",
                "A colour ring on the avatar of people with a story",
                "“About” page: version, news and plans",
                "Lots of small fixes",
            ],
        },
    },
    {
        "version": "6.0",
        "date": "2026-12-06",
        "items": {
            "uz": ["Bir vaqtda bir nechta chat", "Ovozli xabarlar va xabarni tahrirlash",
                   "Profil rasmi va 24 soatlik storislar", "Yangi xabarlar botga ham keladi",
                   "Yangi foydalanuvchilarga 7 kunlik Premium sovgʻa"],
            "ru": ["Несколько чатов одновременно", "Голосовые сообщения и редактирование",
                   "Фото профиля и сторис на 24 часа", "Новые сообщения приходят и в бот",
                   "7 дней Premium в подарок новым пользователям"],
            "en": ["Several chats at once", "Voice messages and message editing",
                   "Profile photo and 24-hour stories", "New messages also arrive in the bot",
                   "7 days of Premium as a welcome gift"],
        },
    },
    {
        "version": "5.0",
        "date": None,
        "items": {
            "uz": ["Hashamatli profil: kayfiyat, status, muqova, ramkalar", "Sovgʻalar va profilni koʻtarish (Spotlight)",
                   "Chatda oʻyinlar va muz yorar savollar"],
            "ru": ["Роскошный профиль: настроение, статус, обложка, рамки", "Подарки и продвижение профиля (Spotlight)",
                   "Игры и вопросы-ледоколы в чате"],
            "en": ["Luxury profile: mood, status, cover, frames", "Gifts and profile Spotlight",
                   "Games and icebreakers in chat"],
        },
    },
    {
        "version": "4.0",
        "date": None,
        "items": {
            "uz": ["Ochiq profillar va onlayn odamlar roʻyxati", "Doʻstlar, takliflar va suhbat reytingi",
                   "Premium filtrlar: jins, kurs, fakultet"],
            "ru": ["Открытые профили и список людей онлайн", "Друзья, приглашения и оценка чатов",
                   "Premium-фильтры: пол, курс, факультет"],
            "en": ["Open profiles and the online list", "Friends, invites and chat ratings",
                   "Premium filters: gender, course, faculty"],
        },
    },
    {
        "version": "1.0–3.0",
        "date": None,
        "items": {
            "uz": ["Anonim tasodifiy chat", "Confessions, community, savol-javob va soʻrovnomalar",
                   "Tanishuv boʻlimi (18+)", "Ballar, referal va Premium", "Moderatsiya va admin panel"],
            "ru": ["Анонимный случайный чат", "Признания, сообщество, вопросы и опросы",
                   "Знакомства (18+)", "Баллы, рефералы и Premium", "Модерация и админ-панель"],
            "en": ["Anonymous random chat", "Confessions, community, Q&A and polls",
                   "Dating (18+)", "Points, referrals and Premium", "Moderation and admin panel"],
        },
    },
]

# status: "next" (being prepared) | "planned" | "idea" (depends on your feedback)
ROADMAP: list[dict] = [
    {"status": "next", "icon": "users", "title": {
        "uz": "Fakultet xonalari", "ru": "Комнаты факультетов", "en": "Faculty rooms"}, "text": {
        "uz": "Oʻz fakultetingiz talabalari bilan anonim guruh suhbati.",
        "ru": "Анонимный групповой чат со студентами вашего факультета.",
        "en": "An anonymous group chat with students of your faculty."}},
    {"status": "planned", "icon": "sparkle", "title": {
        "uz": "Kunning savoli", "ru": "Вопрос дня", "en": "Question of the day"}, "text": {
        "uz": "Har kuni bitta savol — javoblar anonim lentada.",
        "ru": "Каждый день один вопрос — ответы в анонимной ленте.",
        "en": "One question a day — answers in an anonymous feed."}},
    {"status": "planned", "icon": "bell", "title": {
        "uz": "Aqlli bildirishnomalar", "ru": "Умные уведомления", "en": "Smart notifications"}, "text": {
        "uz": "Qaysi xabar qachon kelishini oʻzingiz tanlaysiz (tungi rejim).",
        "ru": "Сами выбираете, что и когда приходит (ночной режим).",
        "en": "Choose what arrives and when (quiet hours)."}},
    {"status": "idea", "icon": "shield", "title": {
        "uz": "KIUT talabasi belgisi", "ru": "Значок студента KIUT", "en": "KIUT student badge"}, "text": {
        "uz": "Anonimlikni saqlagan holda talaba ekanini tasdiqlash.",
        "ru": "Подтверждение, что вы студент, без потери анонимности.",
        "en": "Confirm you are a student without losing anonymity."}},
]


def _pick(texts: dict, lang: str):
    return texts.get(lang) or texts.get("en") or next(iter(texts.values()))


def about(lang: str) -> dict:
    return {
        "version": VERSION_LABEL,
        "released": RELEASED,
        "changelog": [
            {"version": r["version"], "date": r["date"], "items": _pick(r["items"], lang)} for r in CHANGELOG
        ],
        "roadmap": [
            {"status": r["status"], "icon": r["icon"], "title": _pick(r["title"], lang), "text": _pick(r["text"], lang)}
            for r in ROADMAP
        ],
    }
