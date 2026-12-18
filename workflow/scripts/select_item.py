#!/usr/bin/env python3
"""Activate a Zen Browser Space or Tab, or close a Tab (hybrid bridge + OS strategy fallback)."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from platform_strategy import get_platform_strategy
from zen_data import BridgeClient


def handle_selection(payload: Dict[str, Any], close_tab: bool = False) -> None:
    item_type = payload.get("type")
    if item_type == "error":
        return

    strategy = get_platform_strategy()
    preferred_app = os.environ.get("zen_app_name", "auto")
    app_name = strategy.detect_zen_app(preferred=preferred_app)
    bridge = BridgeClient(strategy, timeout=1.0)

    if item_type == "space":
        space_name = payload.get("spaceName", "")
        space_index = int(payload.get("spaceIndex", 0))
        active_space = payload.get("activeSpaceName", "")
        window_index = int(payload.get("windowIndex", 0))

        # Focus window via bridge if available, then switch Space via OS strategy
        win_id = payload.get("windowId")
        if win_id is not None and bridge.is_available():
            bridge.request("focus_window", {"windowId": win_id})

        ok = strategy.switch_space_fallback(
            space_name=space_name,
            space_index=space_index,
            active_space_name=active_space,
            window_index=window_index,
            app_name=app_name,
        )
        if not ok:
            raise RuntimeError(
                f"Could not switch to Space '{space_name}'. "
                "On macOS, ensure Alfred has Accessibility permission in System Settings."
            )
        return

    if item_type == "tab":
        tab_id = payload.get("tabId")
        window_id = payload.get("windowId")
        window_index = int(payload.get("windowIndex", 0))
        url = payload.get("url", "")
        title = payload.get("title", "")

        # Fast exact path: Companion WebExtension Bridge
        if tab_id is not None and bridge.is_available():
            if close_tab:
                resp = bridge.request("close_tab", {"tabId": tab_id})
                if resp and resp.get("ok"):
                    return
            else:
                resp = bridge.request(
                    "select_tab", {"tabId": tab_id, "windowId": window_id}
                )
                if resp and resp.get("ok"):
                    strategy.activate_zen(app_name)
                    return

        # Zero-extension cross-platform fallback
        ok = strategy.switch_tab_fallback(
            url=url,
            title=title,
            window_index=window_index,
            close_after=close_tab,
            app_name=app_name,
        )
        if not ok:
            raise RuntimeError(
                f"Could not {'close' if close_tab else 'switch to'} tab '{title or url}'. "
                "Ensure Zen Browser is running and Accessibility / UI automation is enabled, "
                "or install the optional Zen Companion Extension."
            )
        return

    raise ValueError(f"Unknown Zen result type: {item_type!r}. Run the search again.")


def main() -> None:
    if len(sys.argv) < 2 or not sys.argv[1].strip():
        return
    try:
        payload = json.loads(sys.argv[1])
    except json.JSONDecodeError as exc:
        raise SystemExit(f"Invalid selection payload: {exc}")

    close_tab = os.environ.get("close_tab", "0") == "1"
    handle_selection(payload, close_tab=close_tab)


if __name__ == "__main__":
    main()
