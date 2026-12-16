"""v24 admin "Security": the health of the server and the bot in one place (read only).

Uptime, memory of the bot process, disk, database size, the nightly backups, open sockets, live
Mafia games, the protection counters (app/core/guard.py) and the last errors of this process
(bot token masked). Nothing here reads message contents or personal data.
"""

from __future__ import annotations

import os
import platform
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path

from app.core import release
from app.core.config import Settings


def _db_path(settings: Settings) -> Path | None:
    url = settings.database_url
    if not url.startswith("sqlite"):
        return None
    raw = url.split(":///", 1)[-1].split("?", 1)[0]
    return Path(raw) if raw and raw != ":memory:" else None


def _rss_mb() -> float | None:
    try:
        with open("/proc/self/status", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("VmRSS:"):
                    return round(int(line.split()[1]) / 1024, 1)
    except OSError:
        return None
    return None


def _mem_total_mb() -> float | None:
    try:
        with open("/proc/meminfo", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("MemAvailable:"):
                    return round(int(line.split()[1]) / 1024, 1)
    except OSError:
        return None
    return None


def _backups(path: str) -> dict:
    folder = Path(path)
    try:
        files = [f for f in folder.iterdir() if f.is_file() and f.suffix == ".db"]
    except OSError:
        return {"available": False}
    if not files:
        return {"available": True, "count": 0, "last": None, "bytes": 0}
    last = max(files, key=lambda f: f.stat().st_mtime)
    age_h = (time.time() - last.stat().st_mtime) / 3600
    return {
        "available": True, "count": len(files), "bytes": sum(f.stat().st_size for f in files),
        "last": datetime.fromtimestamp(last.stat().st_mtime, tz=timezone.utc).isoformat(), "last_age_hours": round(age_h, 1),
        "ok": age_h < 30,  # the nightly backup ran
    }


def status(settings: Settings, hub, guard, errors) -> dict:
    db = _db_path(settings)
    disk_target = db.parent if db is not None and db.parent.exists() else Path(".")
    usage = shutil.disk_usage(disk_target)
    count, recent = errors.recent(24, 30) if errors is not None else (0, [])
    engine = getattr(hub, "mafia", None)
    sockets = sum(len(v) for v in getattr(hub, "_conns", {}).values())
    started = getattr(guard, "started", time.time())
    return {
        "version": release.VERSION_LABEL, "python": platform.python_version(), "pid": os.getpid(),
        "uptime_seconds": int(time.time() - started),
        "memory_mb": _rss_mb(), "memory_available_mb": _mem_total_mb(),
        "disk": {"free": usage.free, "total": usage.total, "used_percent": round(usage.used * 100 / usage.total, 1)},
        "database_bytes": db.stat().st_size if db is not None and db.exists() else None,
        "backups": _backups(settings.backup_dir),
        "online": hub.online_count() if hub is not None else 0, "sockets": sockets,
        "mafia_rooms": len([r for r in engine.rooms.values() if r.live]) if engine is not None else 0,
        "guard": guard.stats() if guard is not None else None,
        "errors_24h": count, "errors": recent,
        "settings": {"dev_mode": settings.webapp_dev_mode, "block_links": settings.chat_block_links,
                     "premoderation": settings.post_premoderation, "redis": bool(settings.redis_url)},
    }
