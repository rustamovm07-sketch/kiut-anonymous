import json
import time

import pytest

from app.webapp.auth import InitDataError, sign_init_data, validate_init_data
from app.webapp.hub import contains_link, detect_image

TOKEN = "123456:TEST-TOKEN"


def _fields(**over):
    fields = {
        "auth_date": str(int(time.time())),
        "query_id": "AAH",
        "user": json.dumps({"id": 42, "first_name": "A", "username": "alice", "language_code": "ru"}),
    }
    fields.update(over)
    return fields


def test_valid_init_data():
    ident = validate_init_data(sign_init_data(_fields(start_param="ref_abc"), TOKEN), TOKEN, 3600)
    assert ident.telegram_id == 42
    assert ident.username == "alice"
    assert ident.language_code == "ru"
    assert ident.start_param == "ref_abc"


def test_tampered_user_is_rejected():
    signed = sign_init_data(_fields(), TOKEN)
    tampered = signed.replace("%22id%22%3A+42", "%22id%22%3A+43").replace("%22id%22%3A%2042", "%22id%22%3A%2043")
    assert tampered != signed
    with pytest.raises(InitDataError):
        validate_init_data(tampered, TOKEN, 3600)


def test_wrong_token_and_expired_are_rejected():
    signed = sign_init_data(_fields(), TOKEN)
    with pytest.raises(InitDataError):
        validate_init_data(signed, "999:OTHER", 3600)
    old = sign_init_data(_fields(auth_date=str(int(time.time()) - 7200)), TOKEN)
    with pytest.raises(InitDataError):
        validate_init_data(old, TOKEN, 3600)


@pytest.mark.parametrize("bad", ["", "hash=abc", "a=1&a=2&hash=x", "%%%", "x" * 9000])
def test_garbage_is_rejected(bad):
    with pytest.raises(InitDataError):
        validate_init_data(bad, TOKEN, 3600)


def test_link_detection():
    for text in ["https://x.y", "go to www.site", "t.me/joinchat", "visit spam.com now", "kiut.uz"]:
        assert contains_link(text), text
    for text in ["salom, qalaysan?", "3.14 is pi", "ok...fine"]:
        assert not contains_link(text), text


def test_image_detection():
    assert detect_image(b"\xff\xd8\xff\xe0rest") == "image/jpeg"
    assert detect_image(b"\x89PNG\r\n\x1a\nrest") == "image/png"
    assert detect_image(b"RIFF\x00\x00\x00\x00WEBPVP8") == "image/webp"
    assert detect_image(b"<svg onload=alert(1)>") is None
