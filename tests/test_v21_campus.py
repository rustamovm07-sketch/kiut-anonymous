"""v21 campus: Student Voice privacy and workflow, narrow staff roles, events, market, study hub, KIUT news,
and the dating section hidden from the app (its data stays)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from app.services import news_service
from tests.test_webapp import H, make_web, register

ADMIN = 900
STATIC = Path(__file__).resolve().parents[1] / "app" / "webapp" / "static"
LOCALES = Path(__file__).resolve().parents[1] / "app" / "localization" / "locales"


def _soon(days: int = 2) -> str:
    return (datetime.now() + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M")


def _set_role(client, uid_db: int, role: str) -> None:
    r = client.post(f"/api/admin/users/{uid_db}/role", headers=H(ADMIN), json={"role": role})
    assert r.status_code == 200, r.text


def test_voice_privacy_and_workflow(tmp_path):
    app, _ = make_web(tmp_path, admin_ids=str(ADMIN))
    with TestClient(app) as client:
        register(client, 1)
        register(client, 2)
        register(client, ADMIN)

        assert client.post("/api/voice", headers=H(1), json={"title": "abc", "text": "x" * 30}).json()["detail"] == "voice_title_short"
        assert client.post("/api/voice", headers=H(1), json={"title": "Wi-Fi", "text": "short"}).json()["detail"] == "voice_text_short"
        r = client.post("/api/voice", headers=H(1), json={
            "kind": "issue", "category": "it", "title": "Wi-Fi in block B",
            "text": "The Wi-Fi in block B drops every ten minutes during lectures.", "anonymous": True})
        assert r.status_code == 200, r.text
        case = r.json()["case"]
        assert case["status"] == "new" and case["code"].startswith("V")

        # staff see the case but never the author's account
        inbox = client.get("/api/admin/voice", headers=H(ADMIN)).json()["items"]
        staff_card = next(c for c in inbox if c["id"] == case["id"])
        assert staff_card["author"] is None
        assert not {"user_id", "telegram_id", "owner", "username"} & set(staff_card)

        # only the owner sees and answers their own case
        assert client.get("/api/voice", headers=H(2)).json()["items"] == []
        assert client.post(f"/api/voice/{case['id']}/info", headers=H(2), json={"text": "more details here"}).status_code == 404
        assert client.get("/api/admin/voice", headers=H(2)).status_code == 403

        # workflow: new -> (response not allowed yet) -> under_review -> needs_info (text required) -> student reply
        url = f"/api/admin/voice/{case['id']}/status"
        assert client.post(url, headers=H(ADMIN), json={"status": "response_provided", "text": "ok"}).json()["detail"] == "voice_bad_status"
        assert client.post(url, headers=H(ADMIN), json={"status": "under_review"}).status_code == 200
        assert client.post(url, headers=H(ADMIN), json={"status": "needs_info"}).json()["detail"] == "voice_need_text"
        assert client.post(url, headers=H(ADMIN), json={"status": "needs_info", "text": "Which room exactly?"}).status_code == 200
        r = client.post(f"/api/voice/{case['id']}/info", headers=H(1), json={"text": "Room B-204 and B-210."})
        assert r.status_code == 200 and r.json()["case"]["status"] == "under_review"
        r = client.post(url, headers=H(ADMIN), json={"status": "response_provided", "text": "The router was replaced."})
        assert r.status_code == 200
        mine = client.get("/api/voice", headers=H(1)).json()["items"][0]
        assert mine["status"] == "response_provided" and mine["response"] == "The router was replaced."
        assert [u["author"] for u in mine["timeline"]][:2] == ["student", "staff"]

        # a named case shows the nickname label only
        r = client.post("/api/voice", headers=H(2), json={"title": "Canteen queue", "text": "The canteen queue is too long at noon.", "anonymous": False})
        named = next(c for c in client.get("/api/admin/voice", headers=H(ADMIN)).json()["items"] if c["id"] == r.json()["case"]["id"])
        assert named["author"] and "900" not in str(named["author"])

        stats = client.get("/api/admin/voice/stats", headers=H(ADMIN)).json()
        assert stats["total"] == 2 and stats["by_category"] and "Wi-Fi" not in json.dumps(stats)
        csv = client.get("/api/admin/voice/export.csv", headers=H(ADMIN))
        assert csv.status_code == 200 and "Wi-Fi in block B" not in csv.text  # anonymised export has no texts


def test_narrow_roles_reach_only_their_part(tmp_path):
    app, _ = make_web(tmp_path, admin_ids=str(ADMIN))
    with TestClient(app) as client:
        register(client, ADMIN)
        uni = register(client, 3)
        org = register(client, 4)
        viewer = register(client, 5)
        _set_role(client, uni["id"], "university")
        _set_role(client, org["id"], "organizer")
        _set_role(client, viewer["id"], "uni_viewer")

        me = client.get("/api/admin/me", headers=H(3)).json()
        assert me["role"] == "university" and set(me["permissions"]) == {"voice", "voice_stats"}
        boot = client.post("/api/bootstrap", headers=H(3), json={}).json()["user"]
        assert boot["staff"] and "moderate" not in boot["perms"] and "chats" not in boot["perms"]
        for path in ("/api/admin/users", "/api/admin/stats", "/api/admin/chats", "/api/admin/events", "/api/admin/market"):
            assert client.get(path, headers=H(3)).status_code == 403, path
        assert client.get("/api/admin/voice", headers=H(3)).status_code == 200

        for path in ("/api/admin/voice", "/api/admin/voice/stats", "/api/admin/users", "/api/admin/chats"):
            assert client.get(path, headers=H(4)).status_code == 403, path
        assert client.get("/api/admin/events", headers=H(4)).status_code == 200

        assert client.get("/api/admin/voice/stats", headers=H(5)).status_code == 200
        assert client.get("/api/admin/voice", headers=H(5)).status_code == 403

        # a plain student has no admin panel at all
        register(client, 6)
        assert client.get("/api/admin/me", headers=H(6)).status_code == 403


def test_events_publish_capacity_and_registration(tmp_path):
    app, _ = make_web(tmp_path, admin_ids=str(ADMIN))
    with TestClient(app) as client:
        register(client, ADMIN)
        register(client, 1)
        register(client, 2)

        assert client.post("/api/events", headers=H(1), json={"title": "IT", "starts_at": _soon()}).json()["detail"] == "event_title_short"
        assert client.post("/api/events", headers=H(1), json={"title": "IT meetup", "starts_at": "2001-01-01T10:00"}).json()["detail"] == "event_bad_time"
        r = client.post("/api/events", headers=H(1), json={"title": "IT club meetup", "starts_at": _soon(), "capacity": 1, "official": True})
        assert r.status_code == 200, r.text
        ev = r.json()["event"]
        assert ev["status"] == "pending" and ev["official"] is False  # students cannot mark their event official
        assert client.get("/api/events", headers=H(2)).json()["items"] == []
        assert client.post(f"/api/events/{ev['id']}/register", headers=H(2), json={}).status_code == 404

        assert client.post(f"/api/admin/events/{ev['id']}/status", headers=H(ADMIN), json={"status": "published"}).status_code == 200
        assert [e["id"] for e in client.get("/api/events", headers=H(2)).json()["items"]] == [ev["id"]]
        r = client.post(f"/api/events/{ev['id']}/register", headers=H(1), json={})
        assert r.status_code == 200 and r.json()["event"]["mine"] and r.json()["event"]["going"] == 1
        again = client.post(f"/api/events/{ev['id']}/register", headers=H(1), json={})
        assert again.status_code == 200 and again.json()["event"]["going"] == 1  # no double registration
        assert client.post(f"/api/events/{ev['id']}/register", headers=H(2), json={}).json()["detail"] == "event_full"
        client.post(f"/api/events/{ev['id']}/cancel", headers=H(1), json={})
        assert client.post(f"/api/events/{ev['id']}/register", headers=H(2), json={}).status_code == 200

        csv = client.get(f"/api/admin/events/{ev['id']}/attendance.csv", headers=H(ADMIN))
        assert csv.status_code == 200 and csv.text.count("\n") >= 2  # header + the one attendee


async def test_event_reminders_are_sent_once(session):
    from app.database.base import utcnow
    from app.services import events_service
    from tests.conftest import make_user

    staff = await make_user(session)
    student = await make_user(session)
    starts = (utcnow() + timedelta(hours=1)).isoformat()
    event = await events_service.create(session, staff, {"title": "Career fair", "starts_at": starts, "venue": "Hall"})
    await events_service.register(session, student, event.id)
    due = await events_service.due_reminders(session)
    assert [(uid, e.id) for uid, e in due] == [(student.id, event.id)]
    assert await events_service.due_reminders(session) == []


def test_market_blocks_contacts_and_hides_after_reports(tmp_path):
    app, _ = make_web(tmp_path, admin_ids=str(ADMIN))
    with TestClient(app) as client:
        register(client, ADMIN)
        for uid in (1, 2, 3, 4):
            register(client, uid)
        base = {"category": "books", "title": "Economics textbook", "price": 50000}
        assert client.post("/api/market", headers=H(1), json={**base, "description": "call +998 90 123 45 67"}).json()["detail"] == "market_no_phone"
        assert client.post("/api/market", headers=H(1), json={**base, "description": "see https://example.com"}).json()["detail"] == "links_not_allowed"
        r = client.post("/api/market", headers=H(1), json={**base, "description": "Good condition, block A."})
        assert r.status_code == 200, r.text
        lid = r.json()["id"]
        item = client.get("/api/market", headers=H(2)).json()["items"][0]
        assert item["id"] == lid and item["seller"]["id"] and "telegram_id" not in item["seller"]

        for uid in (2, 3, 4):
            assert client.post(f"/api/market/{lid}/report", headers=H(uid), json={}).status_code == 200
        assert client.get("/api/market", headers=H(2)).json()["items"] == []
        queue = client.get("/api/admin/market", headers=H(ADMIN)).json()["items"]
        assert queue[0]["id"] == lid and queue[0]["status"] == "hidden"
        assert client.post(f"/api/admin/market/{lid}", headers=H(ADMIN), json={"action": "restore"}).status_code == 200
        assert client.get("/api/market", headers=H(2)).json()["items"][0]["id"] == lid


def test_study_links_https_only(tmp_path):
    app, _ = make_web(tmp_path, admin_ids=str(ADMIN))
    with TestClient(app) as client:
        register(client, 1)
        bad = client.post("/api/study/resources", headers=H(1), json={"kind": "link", "title": "Lecture slides", "url": "http://example.com/x"})
        assert bad.json()["detail"] == "study_bad_link"
        js = client.post("/api/study/resources", headers=H(1), json={"kind": "link", "title": "Lecture slides", "url": "javascript:alert(1)"})
        assert js.status_code == 400
        ok = client.post("/api/study/resources", headers=H(1), json={"kind": "link", "title": "Lecture slides", "url": "https://example.com/x"})
        assert ok.status_code == 200, ok.text
        res = client.get("/api/study/resources", headers=H(1)).json()["items"][0]
        assert res["domain"] == "example.com"

        g = client.post("/api/study/groups", headers=H(1), json={"name": "Statistics exam prep", "subject": "Statistics"}).json()["group"]
        register(client, 2)
        assert client.post("/api/study/resources", headers=H(2), json={"kind": "note", "title": "Tips", "body": "Formula sheet on page 3.", "group_id": g["id"]}).json()["detail"] == "study_join_first"
        assert client.post(f"/api/study/groups/{g['id']}/join", headers=H(2), json={}).json()["group"]["members"] == 2


SAMPLE = """
<div class="news-list">
  <article class="news-card news-item">
    <a href="/uz/yangiliklar/open-day/"><img src="/media/filer_public_thumbnails/a.jpg" alt=""></a>
    <time datetime="2026-12-10T09:00:00">10.12.2026</time>
    <h2 class="news-item__title"><a href="/uz/yangiliklar/open-day/">Ochiq eshiklar &amp; kuni</a></h2>
    <p class="news-item__excerpt">  KIUT   ochiq eshiklar kunini oʻtkazadi. </p>
  </article>
  <article class="news-card news-item">
    <h2 class="news-item__title"><a href="https://evil.example/x">Foreign</a></h2>
  </article>
</div>
"""


def test_news_parser_reads_cards_and_keeps_only_kiut_links():
    items = news_service.parse(SAMPLE, news_service.PAGES["uz"])
    assert len(items) == 1
    it = items[0]
    assert it["url"] == "https://kiut.uz/uz/yangiliklar/open-day/"
    assert it["title"] == "Ochiq eshiklar & kuni"
    assert it["excerpt"] == "KIUT ochiq eshiklar kunini oʻtkazadi."
    assert it["image"] == "https://kiut.uz/media/filer_public_thumbnails/a.jpg"
    assert it["published_at"].utcoffset().total_seconds() == 0 and it["published_at"].hour == 4  # Tashkent 09:00


BRANCH = """
<div class="col-md-12"><div class="row news-list-item bg-light"><div class="col-sm-4"><div class="thumb p-2">
<img src="/media/filer_public_thumbnails/b.jpg" alt=""/></div></div><div class="col-sm-8"><div
 class="news-date text-uppercase"><i class="fa-solid fa-calendar-days"></i> 08 <span class="text-primary">Dek</span> 2026
</div><div class="p-15 pt-0"><div class="news-list-headline"> Malayziyadan xabar </div><hr/>
<div class="news-list-content"><p>Talabalarimiz <a href="https://sam.kiut.uz/media/x.pdf">dasturni</a> tamomlashdi.</p></div>
<a href="/uz/yangiliklar/malayziyadan-xabar/" class="sky-color">Batafsil</a></div></div></div></div>
"""

TELEGRAM = """
<div class="tgme_widget_message_wrap js-widget_message_wrap"><div class="tgme_widget_message js-widget_message" data-post="kiut_official/16184">
<div class="tgme_widget_message_bubble"><div class="tgme_widget_message_text js-message_text" dir="auto">
<i class="emoji"><b>🇺🇿</b></i> Grant yutib olgan talabalarimiz<br/><br/>Tabriklaymiz &amp; omad!</div>
<div class="tgme_widget_message_footer"><span class="tgme_widget_message_meta">
<a class="tgme_widget_message_date" href="https://t.me/kiut_official/16184"><time datetime="2026-12-12T13:14:31+00:00">13:14</time></a></span></div>
</div></div></div>
<div class="tgme_widget_message_wrap"><div class="tgme_widget_message" data-post="kiut_official/16185"><div class="tgme_widget_message_bubble">
<a class="tgme_widget_message_photo_wrap" href="https://t.me/kiut_official/16185"></a></div></div></div>
"""


def test_news_reads_branch_sites_and_the_telegram_channel():
    items = news_service.parse(BRANCH, "https://sam.kiut.uz/uz/yangiliklar/", "branch")
    assert len(items) == 1
    it = items[0]
    assert it["url"] == "https://sam.kiut.uz/uz/yangiliklar/malayziyadan-xabar/"
    assert it["title"] == "Malayziyadan xabar" and it["excerpt"] == "Talabalarimiz dasturni tamomlashdi."
    assert it["image"] == "https://sam.kiut.uz/media/filer_public_thumbnails/b.jpg"
    assert (it["published_at"].year, it["published_at"].month, it["published_at"].day) == (2026, 12, 8)
    assert news_service._parse_branch_date("13 Ноя 2025").month == 11
    assert news_service._parse_branch_date("3 Iyul 2025").month == 7 and news_service._parse_branch_date("3 Iyun 2025").month == 6

    tg = news_service.parse(TELEGRAM, news_service.TELEGRAM, "telegram")
    assert len(tg) == 1  # the photo-only post has no headline
    assert tg[0]["url"] == "https://t.me/kiut_official/16184"
    assert tg[0]["title"] == "🇺🇿 Grant yutib olgan talabalarimiz" and tg[0]["excerpt"] == "Tabriklaymiz & omad!"
    assert tg[0]["image"] is None and tg[0]["published_at"].hour == 13
    assert {name for name, _, _ in news_service.SOURCES} == {"kiut.uz", "sam.kiut.uz", "nam.kiut.uz", "t.me/kiut_official"}
    assert news_service.source_of("https://t.me/kiut_official/1") == "t.me/kiut_official"
    assert news_service.source_of("https://sam.kiut.uz/uz/yangiliklar/x/") == "sam.kiut.uz"


async def test_news_telegram_items_show_in_every_language(session):
    from datetime import timezone

    await news_service.store(session, "all", [{"url": "https://t.me/kiut_official/1", "title": "Channel post", "excerpt": "",
                                               "image": None, "published_at": datetime(2026, 12, 1, tzinfo=timezone.utc)}])
    await news_service.store(session, "ru", [{"url": "https://kiut.uz/ru/novosti/a/", "title": "Новость", "excerpt": "",
                                              "image": None, "published_at": datetime(2026, 12, 2, tzinfo=timezone.utc)}])
    uz = (await news_service.latest(session, "uz"))["items"]
    ru = (await news_service.latest(session, "ru"))["items"]
    assert [x["source"] for x in uz] == ["t.me/kiut_official"]
    assert [x["title"] for x in ru] == ["Новость", "Channel post"]


def test_dating_hidden_campus_shown_and_strings_exist():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    assert "dating.js" not in html and 'id="tab-dating"' not in html and 'data-tab="dating"' not in html
    assert 'id="tab-campus"' in html and "campus.js" in html and "campus_admin.js" in html
    for lang in ("uz", "ru", "en"):
        d = json.loads((LOCALES / f"{lang}.json").read_text(encoding="utf-8"))
        for key in ("app_nav_campus", "app_voice_title", "app_news_title", "notify_voice_status", "app_role_university"):
            assert d.get(key), (lang, key)
        assert "kiut.uz" in d["privacy"]


def test_nickname_is_required_but_the_rest_is_optional(tmp_path):
    app, _ = make_web(tmp_path)
    with TestClient(app) as client:
        register(client, 1)
        assert client.post("/api/bootstrap", headers=H(1), json={}).json()["profile"]["nickname"] == ""  # -> the app shows the gate
        assert client.put("/api/me/profile", headers=H(1), json={"nickname": "   "}).json()["detail"] == "nickname_required"
        assert client.put("/api/me/profile", headers=H(1), json={"nickname": "a"}).json()["detail"] == "nickname"
        r = client.put("/api/me/profile", headers=H(1), json={"nickname": "  Tungi   boyqush "})
        assert r.status_code == 200 and r.json()["profile"]["nickname"] == "Tungi boyqush"
        assert client.put("/api/me/profile", headers=H(1), json={"nickname": ""}).json()["detail"] == "nickname_required"
        # other fields stay optional and can be saved without touching the nickname
        assert client.put("/api/me/profile", headers=H(1), json={"bio": ""}).status_code == 200
        assert client.post("/api/bootstrap", headers=H(1), json={}).json()["profile"]["nickname"] == "Tungi boyqush"
    assert "nickname_gate.js" in (STATIC / "index.html").read_text(encoding="utf-8")


def test_dating_api_switched_off(tmp_path):
    app, _ = make_web(tmp_path)
    with TestClient(app) as client:
        register(client, 1)
        assert client.get("/api/dating/profile", headers=H(1)).status_code == 404
