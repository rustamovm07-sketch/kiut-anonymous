"""v9: KIUT faculties and bachelor's programmes (kiut.uz/en/programs/bachelors-programs, 2026).

Profiles store the programme code in lower case ("ise"); the app shows it in upper case
("ISE") and the full name in the language of the reader. The codes are the short names
students use for their groups (ISE-23, BMA-24 ...); the university site shows no codes, so
the ones that were not in common use were made the same way (first letters of the name).
"""

from __future__ import annotations

# (faculty key, uz, ru, en)
FACULTY_GROUPS: tuple[tuple[str, str, str, str], ...] = (
    ("digital", "Raqamli texnologiyalar fakulteti", "Факультет цифровых технологий", "Faculty of Digital Technologies"),
    ("economics", "Iqtisodiyot fakulteti", "Экономический факультет", "Faculty of Economics"),
    ("engineering", "Muhandislik fakulteti", "Инженерный факультет", "Faculty of Engineering"),
    ("philology", "Filologiya fakulteti", "Филологический факультет", "Faculty of Philology"),
    ("education", "Taʼlim fakulteti", "Факультет образования", "Faculty of Education"),
    ("architecture", "Arxitektura, qurilish va sanʼat fakulteti", "Факультет архитектуры, строительства и искусств",
     "Faculty of Architecture, Construction and the Arts"),
    ("medicine", "Davolash ishi va pediatriya fakulteti", "Факультет лечебного дела и педиатрии",
     "Faculty of General Medicine and Pediatrics"),
    ("dentistry", "Stomatologiya va kosmetologiya fakulteti", "Факультет стоматологии и косметологии",
     "Faculty of Dentistry and Cosmetology"),
)

# (code, faculty key, uz, ru, en)
PROGRAMS: tuple[tuple[str, str, str, str, str], ...] = (
    # Digital Technologies
    ("ise", "digital", "Axborot tizimlari muhandisligi", "Инженерия информационных систем", "Information Systems Engineering"),
    ("ist", "digital", "Axborot tizimlari va texnologiyalari", "Информационные системы и технологии", "Information Systems and Technologies"),
    ("se", "digital", "Dasturiy injiniring", "Программная инженерия", "Software Engineering"),
    ("ai", "digital", "Sunʼiy intellekt", "Искусственный интеллект", "Artificial Intelligence"),
    ("cen", "digital", "Kompyuter injiniringi", "Компьютерная инженерия", "Computer Engineering"),
    ("am", "digital", "Amaliy matematika", "Прикладная математика", "Applied Mathematics"),
    # Economics
    ("bma", "economics", "Biznes menejmenti", "Бизнес-менеджмент", "Business Management"),
    ("ban", "economics", "Bank ishi", "Банковское дело", "Banking"),
    ("fin", "economics", "Moliya", "Финансы", "Finance"),
    ("acc", "economics", "Buxgalteriya hisobi", "Бухгалтерский учёт", "Accounting"),
    ("ier", "economics", "Xalqaro iqtisodiy munosabatlar", "Международные экономические отношения", "International Economic Relations"),
    ("ir", "economics", "Xalqaro munosabatlar", "Международные отношения", "International Relations"),
    ("im", "economics", "Xalqaro marketing", "Международный маркетинг", "International Marketing"),
    ("tou", "economics", "Turizm", "Туризм", "Tourism"),
    # Engineering
    ("ee", "engineering", "Elektr muhandisligi", "Электротехника", "Electrical Engineering"),
    ("me", "engineering", "Mashinasozlik", "Машиностроение", "Mechanical Engineering"),
    ("mct", "engineering", "Mexatronika", "Мехатроника", "Mechatronics"),
    ("iem", "engineering", "Sanoat muhandisligi va menejmenti", "Промышленная инженерия и менеджмент", "Industrial Engineering and Management"),
    ("bio", "engineering", "Biotexnologiya", "Биотехнология", "Biotechnology"),
    ("re", "engineering", "Qayta tiklanuvchi energetika", "Возобновляемая энергетика", "Renewable Energy"),
    ("st", "engineering", "Kosmik texnologiyalar", "Космические технологии", "Space Technologies"),
    ("le", "engineering", "Lift muhandisligi", "Лифтовая инженерия", "Lift Engineering"),
    ("str", "engineering", "Barqaror transport", "Устойчивый транспорт", "Sustainable Transport"),
    ("tm", "engineering", "Yoʻl harakatini boshqarish", "Управление дорожным движением", "Traffic Management"),
    # Philology
    ("eng", "philology", "Ingliz tili taʼlimi", "Английский язык (образование)", "English Education"),
    ("uzb", "philology", "Oʻzbek tili va adabiyoti", "Узбекский язык и литература", "Uzbek Language and Literature"),
    ("rus", "philology", "Filologiya va tillarni oʻqitish (rus tili)", "Филология и преподавание языков (русский)",
     "Philology and Language Teaching (Russian)"),
    ("kor", "philology", "Koreys filologiyasi", "Корейская филология", "Korean Philology"),
    ("jpn", "philology", "Filologiya va tillarni oʻqitish (yapon tili)", "Филология и преподавание языков (японский)",
     "Philology and Language Teaching (Japanese)"),
    ("trs", "philology", "Tarjimashunoslik (xitoy, ingliz)", "Переводоведение (китайский, английский)",
     "Translation Studies (Chinese, English)"),
    # Education
    ("psy", "education", "Psixologiya", "Психология", "Psychology"),
    ("pre", "education", "Boshlangʻich taʼlim", "Начальное образование", "Primary Education"),
    ("pse", "education", "Maktabgacha taʼlim", "Дошкольное образование", "Preschool Education"),
    ("spe", "education", "Maxsus pedagogika", "Специальная педагогика", "Special Pedagogy"),
    ("his", "education", "Tarix", "История", "History"),
    ("pc", "education", "Jismoniy madaniyat", "Физическая культура", "Physical Culture"),
    # Architecture, Construction and the Arts
    ("aud", "architecture", "Arxitektura va shaharsozlik", "Архитектура и градостроительство", "Architecture and Urban Design"),
    ("ce", "architecture", "Qurilish muhandisligi", "Гражданское строительство", "Civil Engineering"),
    ("ecc", "architecture", "Muhandislik kommunikatsiyalari qurilishi va montaji",
     "Строительство и монтаж инженерных коммуникаций", "Engineering Communications Construction and Installation"),
    ("id", "architecture", "Interyer dizayni", "Дизайн интерьера", "Interior Design"),
    ("fd", "architecture", "Moda dizayni", "Дизайн одежды", "Fashion Design"),
    ("pnt", "architecture", "Rangtasvir", "Живопись", "Painting"),
    # General Medicine and Pediatrics
    ("gm", "medicine", "Davolash ishi", "Лечебное дело", "General Medicine"),
    ("ped", "medicine", "Pediatriya", "Педиатрия", "Pediatrics"),
    ("nur", "medicine", "Hamshiralik ishi", "Сестринское дело", "Nursing"),
    # Dentistry and Cosmetology
    ("den", "dentistry", "Stomatologiya", "Стоматология", "Dentistry"),
    ("cos", "dentistry", "Kosmetologiya", "Косметология", "Cosmetology"),
)

OTHER = "other"
PROGRAM_CODES: tuple[str, ...] = tuple(p[0] for p in PROGRAMS)
# Shown in pickers: every programme, then "other" (masters, other universities ...).
FACULTY_CHOICES: tuple[str, ...] = PROGRAM_CODES + (OTHER,)
# Values saved before v9 (broad areas): still valid, so old profiles keep working.
LEGACY_FACULTIES = ("it", "business", "economics", "law", "engineering", "languages", "design", "medicine")
VALID_FACULTIES = frozenset(FACULTY_CHOICES + LEGACY_FACULTIES)


def is_valid_faculty(value: object) -> bool:
    return isinstance(value, str) and value in VALID_FACULTIES


def group_of(code: str) -> str | None:
    for program in PROGRAMS:
        if program[0] == code:
            return program[1]
    return None


def groups_payload() -> list[dict]:
    """For the app's picker: [{key, items: [codes]}] in display order."""
    return [{"key": key, "items": [p[0] for p in PROGRAMS if p[1] == key]} for key, *_ in FACULTY_GROUPS]
