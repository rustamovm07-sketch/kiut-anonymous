import string

from app.localization import SUPPORTED_LANGUAGES, load_locale, public_strings, resolve_language, t


def _placeholders(text: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


def test_all_languages_have_same_keys():
    base = set(load_locale("uz"))
    for lang in SUPPORTED_LANGUAGES:
        assert set(load_locale(lang)) == base, lang


def test_placeholders_match_between_languages():
    base = load_locale("uz")
    for lang in SUPPORTED_LANGUAGES:
        locale = load_locale(lang)
        for key, text in base.items():
            assert _placeholders(locale[key]) == _placeholders(text), (lang, key)


def test_every_text_formats():
    for lang in SUPPORTED_LANGUAGES:
        for key, text in load_locale(lang).items():
            values = {name: "x" for name in _placeholders(text)}
            assert t(lang, key, **values)


def test_public_strings_have_no_admin_texts():
    strings = public_strings("ru")
    assert "app_start_chat" in strings and "reason_spam" in strings and "privacy" in strings
    assert not any(k.startswith(("admin_", "btn_ban")) for k in strings)


def test_resolve_language():
    assert resolve_language("ru-RU") == "ru"
    assert resolve_language("en") == "en"
    assert resolve_language("de") == "uz"
    assert resolve_language(None) == "uz"


def test_unknown_language_falls_back():
    assert t("xx", "btn_open_app") == t("uz", "btn_open_app")
