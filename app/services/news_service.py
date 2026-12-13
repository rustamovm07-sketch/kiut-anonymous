"""v21 KIUT news: headlines from every official KIUT news source, refreshed automatically.

Sources (all public pages; their robots.txt allow them):
  - https://kiut.uz         - the main site, uz / ru / en news lists;
  - https://sam.kiut.uz     - Samarkand branch, uz / ru / en;
  - https://nam.kiut.uz     - Namangan branch, uz / ru / en;
  - https://t.me/kiut_official - the official Telegram channel (public web preview t.me/s/...).
Only the headline, a short excerpt, the date, the thumbnail address (KIUT sites only) and the link are
stored; the full article is opened at the source. Every card names its source. This is a reader of
public pages - it does not mean the university runs or endorses KIUT Anonymous.

The fetcher is defensive: size and time limits, html only, links accepted only on the source's own host.
If a page layout changes and nothing can be read, it logs a warning instead of failing silently.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database.base import utcnow
from app.database.models import NewsItem
from app.services.errors import ServiceError

logger = logging.getLogger(__name__)

LANGS = ("uz", "ru", "en")
ALL = "all"  # an item shown in every language (the Telegram channel writes in several at once)
SITE = "https://kiut.uz"
TELEGRAM = "https://t.me/s/kiut_official"


def _site_pages(host: str) -> dict[str, str]:
    return {"uz": f"https://{host}/uz/yangiliklar/", "ru": f"https://{host}/ru/novosti/", "en": f"https://{host}/en/news/"}


# (name, kind, {lang: url}); kind picks the parser
SOURCES: list[tuple[str, str, dict[str, str]]] = [
    ("kiut.uz", "main", _site_pages("kiut.uz")),
    ("sam.kiut.uz", "branch", _site_pages("sam.kiut.uz")),
    ("nam.kiut.uz", "branch", _site_pages("nam.kiut.uz")),
    ("t.me/kiut_official", "telegram", {ALL: TELEGRAM}),
]
PAGES = SOURCES[0][2]  # kept for older callers: the main site's pages
USER_AGENT = "Mozilla/5.0 (compatible; KIUTAnonymousNewsReader/1.0)"
MAX_BYTES = 3 * 1024 * 1024
TIMEOUT = 20
KEEP_PER_LANG = 400
EXCERPT_MAX = 400
TITLE_MAX = 300
PAGE = 20

KIUT_HOSTS = ("kiut.uz", "www.kiut.uz", "sam.kiut.uz", "nam.kiut.uz")
TG_HOSTS = ("t.me",)

# "08 Dek 2026" on the branch sites, in uz / ru / en (matched by prefix, longest first)
_MONTHS = {
    "yan": 1, "fev": 2, "mar": 3, "apr": 4, "may": 5, "iyun": 6, "iyul": 7, "avg": 8, "sen": 9, "okt": 10, "noy": 11, "dek": 12,
    "янв": 1, "фев": 2, "мар": 3, "апр": 4, "мая": 5, "май": 5, "июн": 6, "июл": 7, "авг": 8, "сен": 9, "окт": 10, "ноя": 11, "дек": 12,
    "jan": 1, "feb": 2, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


def _clean(text: str) -> str:
    return " ".join(unescape(text).split())


def _cut(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0] + "…"


class _MainParser(HTMLParser):
    """kiut.uz: <article class="news-card news-item"> cards: link, title, time, excerpt, image."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.items: list[dict] = []
        self._cur: dict | None = None
        self._depth = 0  # nesting inside the current <article>
        self._field: str | None = None
        self._buf: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: (v or "") for k, v in attrs}
        classes = a.get("class", "").split()
        if tag == "article" and "news-item" in classes and self._cur is None:
            self._cur, self._depth = {}, 0
            return
        if self._cur is None:
            return
        if tag == "article":
            self._depth += 1
        if tag == "img" and "image" not in self._cur and a.get("src"):
            self._cur["image"] = a["src"]
        elif tag == "time" and a.get("datetime"):
            self._cur["time"] = a["datetime"]
        elif tag == "h2" and "news-item__title" in classes:
            self._field, self._buf = "title", []
        elif tag == "a" and self._field == "title" and a.get("href"):
            self._cur["href"] = a["href"]
        elif tag == "p" and "news-item__excerpt" in classes:
            self._field, self._buf = "excerpt", []

    def handle_endtag(self, tag: str) -> None:
        if self._cur is None:
            return
        if (tag == "h2" and self._field == "title") or (tag == "p" and self._field == "excerpt"):
            self._cur[self._field] = "".join(self._buf)
            self._field = None
        elif tag == "article":
            if self._depth == 0:
                if self._cur.get("href") and self._cur.get("title"):
                    self.items.append(self._cur)
                self._cur = None
            else:
                self._depth -= 1

    def handle_data(self, data: str) -> None:
        if self._field is not None:
            self._buf.append(data)


class _DivCards(HTMLParser):
    """Base for layouts where a card is a <div class="CARD"> and its parts are nested divs/anchors."""

    CARD = ""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.items: list[dict] = []
        self._cur: dict | None = None
        self._depth = 0  # open <div>s inside the current card
        self._field: str | None = None
        self._field_depth = 0
        self._buf: list[str] = []

    def start_field(self, name: str) -> None:
        self._field, self._field_depth, self._buf = name, self._depth, []

    def on_start(self, tag: str, a: dict, classes: list[str]) -> None:  # pragma: no cover - overridden
        pass

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = {k: (v or "") for k, v in attrs}
        classes = a.get("class", "").split()
        if self._cur is None:
            if tag == "div" and self.CARD in classes:
                self._cur, self._depth = {"_attrs": a}, 0
            return
        if tag == "br" and self._field is not None:
            self._buf.append("\n")
            return
        self.on_start(tag, a, classes)
        if tag == "div":
            self._depth += 1

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        if tag == "div":  # <div/> opens and closes at once
            self.handle_endtag(tag)

    def handle_endtag(self, tag: str) -> None:
        if self._cur is None or tag != "div":
            if self._cur is not None and tag == "p" and self._field is not None:
                self._buf.append("\n")
            return
        if self._depth == 0:  # the card itself closes
            if self._field is not None:
                self._cur[self._field] = "".join(self._buf)
                self._field = None
            self.items.append(self._cur)
            self._cur = None
            return
        self._depth -= 1
        # a field opened at depth d (before its own <div> was counted) ends when we are back at d
        if self._field is not None and self._depth == self._field_depth:
            self._cur[self._field] = "".join(self._buf)
            self._field = None

    def handle_data(self, data: str) -> None:
        if self._field is not None:
            self._buf.append(data)


class _BranchParser(_DivCards):
    """sam.kiut.uz / nam.kiut.uz: <div class="row news-list-item"> with .news-date, .news-list-headline,
    .news-list-content and a "read more" link to the article."""

    CARD = "news-list-item"

    def on_start(self, tag: str, a: dict, classes: list[str]) -> None:
        cur = self._cur
        if tag == "img" and "image" not in cur and a.get("src"):
            cur["image"] = a["src"]
        elif tag == "div" and "news-date" in classes:
            self.start_field("date")
        elif tag == "div" and "news-list-headline" in classes:
            self.start_field("title")
        elif tag == "div" and "news-list-content" in classes:
            self.start_field("excerpt")
        elif tag == "a" and self._field is None and a.get("href") and re.search(r"/(yangiliklar|novosti|news)/[^/?#]+/?$", a["href"]):
            cur.setdefault("href", a["href"])


class _TelegramParser(_DivCards):
    """t.me/s/<channel>: <div class="tgme_widget_message" data-post="channel/123"> with the text in
    .tgme_widget_message_text and the time in <a class="tgme_widget_message_date"><time datetime=...>."""

    CARD = "tgme_widget_message"

    def on_start(self, tag: str, a: dict, classes: list[str]) -> None:
        cur = self._cur
        if tag == "div" and "tgme_widget_message_text" in classes and "text" not in cur:
            self.start_field("text")
        elif tag == "a" and "tgme_widget_message_date" in classes and a.get("href"):
            cur["href"] = a["href"]
        elif tag == "time" and a.get("datetime") and "time" not in cur:
            cur["time"] = a["datetime"]


def _on_hosts(url: str, hosts: tuple[str, ...]) -> bool:
    parts = urlsplit(url)
    return parts.scheme == "https" and parts.netloc in hosts


def _on_site(url: str) -> bool:
    return _on_hosts(url, KIUT_HOSTS)


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone(timedelta(hours=5)))
    return dt.astimezone(timezone.utc)


def _parse_branch_date(text: str | None) -> datetime | None:
    """'08 Dek 2026' / '13 Ноя 2025' / '3 Nov 2025' -> that day, 09:00 Tashkent time."""
    m = re.search(r"(\d{1,2})\s+([^\W\d_]+)\.?\s+(\d{4})", " ".join((text or "").split()))
    if not m:
        return None
    word = m.group(2).lower()
    month = next((n for key, n in sorted(_MONTHS.items(), key=lambda kv: -len(kv[0])) if word.startswith(key)), None)
    if month is None:
        return None
    try:
        local = datetime(int(m.group(3)), month, int(m.group(1)), 9, 0, tzinfo=timezone(timedelta(hours=5)))
    except ValueError:
        return None
    return local.astimezone(timezone.utc)


def _item(url: str, title: str, excerpt: str, image: str | None, published: datetime | None) -> dict:
    return {
        "url": url[:400],
        "title": _cut(title, TITLE_MAX),
        "excerpt": _cut(excerpt, EXCERPT_MAX),
        "image": image[:400] if image and len(image) <= 400 and _on_site(image) else None,
        "published_at": published,
    }


def parse(html: str, base: str, kind: str = "main") -> list[dict]:
    """Cards from a news list page -> [{url, title, excerpt, image, published_at}] (own-host links only)."""
    out: list[dict] = []
    if kind == "telegram":
        parser = _TelegramParser()
        parser.feed(html)
        for raw in parser.items:
            url = raw.get("href") or ""
            if not url and raw["_attrs"].get("data-post"):
                url = "https://t.me/" + raw["_attrs"]["data-post"]
            text = unescape(raw.get("text") or "")
            lines = [" ".join(x.split()) for x in text.split("\n")]
            lines = [x for x in lines if x]
            if not url or not _on_hosts(url, TG_HOSTS) or not lines:
                continue  # a post with only a photo / video has nothing to show as a headline
            out.append(_item(url, lines[0], " ".join(lines[1:]), None, _parse_time(raw.get("time"))))
        out.reverse()  # the channel page lists the oldest first
        return out
    parser = _BranchParser() if kind == "branch" else _MainParser()
    parser.feed(html)
    host = urlsplit(base).netloc
    for raw in parser.items:
        if not raw.get("href") or not raw.get("title"):
            continue
        url = urljoin(base, raw["href"])
        if urlsplit(url).netloc != host or not _on_site(url):
            continue
        image = urljoin(base, raw["image"]) if raw.get("image") else None
        published = _parse_branch_date(raw.get("date")) if kind == "branch" else _parse_time(raw.get("time"))
        out.append(_item(url, _clean(raw["title"]), _clean(raw.get("excerpt", "")), image, published))
    return out


async def _download(url: str, hosts: tuple[str, ...]) -> str:
    import aiohttp

    timeout = aiohttp.ClientTimeout(total=TIMEOUT)
    async with aiohttp.ClientSession(timeout=timeout, headers={"User-Agent": USER_AGENT}) as http:
        async with http.get(url, allow_redirects=True, max_redirects=3) as resp:
            if resp.status != 200 or "html" not in resp.headers.get("Content-Type", ""):
                raise RuntimeError(f"HTTP {resp.status} {resp.headers.get('Content-Type', '')}")
            if not _on_hosts(str(resp.url), hosts):
                raise RuntimeError("redirected away from the source")
            # read to the end: a single read() returns only what has arrived so far
            chunks, size = [], 0
            async for chunk in resp.content.iter_chunked(64 * 1024):
                size += len(chunk)
                if size > MAX_BYTES:
                    raise RuntimeError("page too large")
                chunks.append(chunk)
            return b"".join(chunks).decode(resp.charset or "utf-8", errors="replace")


async def store(session: AsyncSession, lang: str, items: list[dict]) -> int:
    """Insert new headlines (by url); update the text of known ones. Returns how many were new."""
    new = 0
    for item in items:
        row = await session.scalar(select(NewsItem).where(NewsItem.url == item["url"]))
        if row is None:
            session.add(NewsItem(lang=lang, **item))
            try:
                await session.flush()
                new += 1
            except IntegrityError:
                await session.rollback()
        else:
            row.title, row.excerpt, row.image = item["title"], item["excerpt"], item["image"]
            if item["published_at"]:
                row.published_at = item["published_at"]
    await session.commit()
    # keep the table small: the newest KEEP_PER_LANG per language
    old = (await session.execute(
        select(NewsItem.id).where(NewsItem.lang == lang)
        .order_by(func.coalesce(NewsItem.published_at, NewsItem.fetched_at).desc()).offset(KEEP_PER_LANG)
    )).scalars().all()
    if old:
        for row_id in old:
            row = await session.get(NewsItem, row_id)
            if row is not None:
                await session.delete(row)
        await session.commit()
    return new


async def refresh(session_factory: async_sessionmaker[AsyncSession]) -> dict[str, int]:
    """Fetch every page of every source once. Errors are logged per page and never raised.
    Result: {"source:lang": new items, 0 = nothing new, -1 = failed}."""
    result: dict[str, int] = {}
    for name, kind, pages in SOURCES:
        hosts = TG_HOSTS if kind == "telegram" else KIUT_HOSTS
        for lang, url in pages.items():
            key = f"{name}:{lang}"
            try:
                items = parse(await _download(url, hosts), url, kind)
                if not items:
                    logger.warning("kiut news: no items found on %s (page layout changed?)", url)
                    result[key] = 0
                    continue
                async with session_factory() as session:
                    result[key] = await store(session, lang, items)
            except Exception as exc:  # network / site problems must not stop the maintenance loop
                logger.warning("kiut news: %s failed: %s", url, exc)
                result[key] = -1
    if any(n > 0 for n in result.values()):
        logger.info("kiut news refreshed: %s", result)
    return result


def source_of(url: str) -> str:
    parts = urlsplit(url)
    if parts.netloc == "t.me":
        return "t.me/" + parts.path.strip("/").split("/")[0]
    return parts.netloc.removeprefix("www.")


def card(item: NewsItem) -> dict:
    return {"id": item.id, "lang": item.lang, "url": item.url, "title": item.title, "excerpt": item.excerpt,
            "image": item.image, "published": item.published_at.isoformat() if item.published_at else None,
            "source": source_of(item.url)}


async def latest(session: AsyncSession, lang: str, offset: int = 0, limit: int = PAGE, staff: bool = False) -> dict:
    lang = lang if lang in LANGS else "uz"
    offset, limit = max(0, offset), max(1, min(limit, 50))
    conds = [or_(NewsItem.lang == lang, NewsItem.lang == ALL)]
    if not staff:
        conds.append(NewsItem.hidden.is_(False))
    rows = list((await session.execute(
        select(NewsItem).where(*conds)
        .order_by(func.coalesce(NewsItem.published_at, NewsItem.fetched_at).desc(), NewsItem.id.desc())
        .offset(offset).limit(limit + 1))).scalars())
    more = len(rows) > limit
    items = []
    for r in rows[:limit]:
        c = card(r)
        if staff:
            c["hidden"] = r.hidden
        items.append(c)
    return {"items": items, "next": offset + limit if more else None}


async def set_hidden(session: AsyncSession, item_id: int, hidden: bool) -> NewsItem:
    row = await session.get(NewsItem, item_id)
    if row is None:
        raise ServiceError("not_found", 404)
    row.hidden = hidden
    await session.commit()
    return row
