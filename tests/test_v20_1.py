"""v20.1 regression tests (static checks, no server needed).

- Every WebSocket action whose hub handler finds the chat with `_chat_of` must be in the client's
  ROOM_ACTIONS, otherwise `match_id` is not attached and the server silently drops the action for a
  person with more than one open chat (the "stake accept / decline does nothing" bug).
- The profile shop button is built before the texts arrive, so it must use data-i18n
  (it showed the raw key "app_shop").
- The Uzbek "ball -> point" rename must not leave broken plurals ("pointar").
"""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "app" / "webapp" / "static"
HUB = ROOT / "app" / "webapp" / "hub.py"


def _room_actions() -> set[str]:
    app = (STATIC / "app.js").read_text(encoding="utf-8")
    found = re.search(r"ROOM_ACTIONS = new Set\(\[(.*?)\]\)", app, re.S)
    assert found, "ROOM_ACTIONS not found in app.js"
    return set(re.findall(r"'([a-z_]+)'", found.group(1)))


def _hub_handlers() -> dict[str, str]:
    """WS action -> source of its handler method."""
    hub = HUB.read_text(encoding="utf-8")
    block = re.search(r"handlers = \{(.*?)\n        \}", hub, re.S)
    assert block, "handler table not found in hub.py"
    pairs = dict(re.findall(r'"([a-z_]+)":\s*self\.(_[a-z_]+)', block.group(1)))
    pairs.update(typing="_typing", read="_read")  # handled before the table
    methods = {m.group(1): m.group(0) for m in
               re.finditer(r"\n    async def (_[a-z_]+)\(self.*?(?=\n    (?:async )?def |\Z)", hub, re.S)}
    return {kind: methods.get(name, "") for kind, name in pairs.items()}


def test_chat_actions_carry_match_id():
    room = _room_actions()
    handlers = _hub_handlers()
    assert "stake_answer" in handlers
    missing = sorted(kind for kind, src in handlers.items() if "_chat_of(" in src and kind not in room)
    assert not missing, f"add to ROOM_ACTIONS in app.js (match_id is dropped otherwise): {missing}"


def test_stake_answer_is_a_room_action():
    assert "stake_answer" in _room_actions()


def test_shop_entry_uses_data_i18n():
    src = (STATIC / "shop.js").read_text(encoding="utf-8")
    entry = src[src.index("function entry("):]
    assert "dataset.i18n = 'app_shop'" in entry
    assert "dataset.i18n = 'app_shop_entry_sub'" in entry


def test_uzbek_point_plurals():
    uz = json.loads((ROOT / "app" / "localization" / "locales" / "uz.json").read_text(encoding="utf-8"))
    bad = sorted(k for k, v in uz.items() if re.search(r"\b[Pp]oint(ar|ik)\b|\b[Pp]ointar", v))
    assert not bad, f"broken 'point' plurals in uz.json: {bad}"
