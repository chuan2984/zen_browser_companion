#!/usr/bin/env python3
"""Cross-platform Quit Confirmation dialog showing open Zen Browser window & tab counts."""

from __future__ import annotations

import os
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from platform_strategy import get_platform_strategy
from zen_data import BridgeClient, collect_zen_snapshot, find_zen_profile


def main() -> None:
    strategy = get_platform_strategy()
    preferred_app = os.environ.get("zen_app_name", "auto")
    app_name = strategy.detect_zen_app(preferred=preferred_app)

    if not strategy.is_zen_running(app_name):
        return

    window_count = 1
    tab_count = 0
    profile_dir = find_zen_profile(strategy)
    if profile_dir:
        snap = collect_zen_snapshot(
            profile_dir,
            include_essentials=True,
            include_pinned=True,
            include_unpinned=True,
            include_spaces=False,
            bridge=BridgeClient(strategy),
        )
        window_count = snap["dynamic"]["numberOfWindows"]
        tab_count = snap["dynamic"]["totalTabs"]

    if strategy.show_quit_dialog(window_count, tab_count, app_name=app_name):
        strategy.quit_zen(app_name)


if __name__ == "__main__":
    main()
