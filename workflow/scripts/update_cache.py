#!/usr/bin/env python3
"""Refresh Zen Browser Companion static tab cache."""

from __future__ import annotations

import os
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from platform_strategy import get_platform_strategy
from zen_data import BridgeClient, collect_zen_snapshot, find_zen_profile, write_static_cache


def _env_bool(name: str, default: bool = True) -> bool:
    val = os.environ.get(name)
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


def main() -> None:
    strategy = get_platform_strategy()
    profile_dir = find_zen_profile(strategy)
    if not profile_dir:
        return

    snapshot = collect_zen_snapshot(
        profile_dir,
        include_essentials=_env_bool("includeEssentials", True),
        include_pinned=_env_bool("includePinnedTabs", True),
        include_unpinned=_env_bool("includeUnpinnedTabs", True),
        include_spaces=_env_bool("includeSpaces", True),
        bridge=BridgeClient(strategy),
    )
    cache_path = strategy.get_cache_dir() / "static_tabs.cache"
    write_static_cache(cache_path, snapshot["items"])


if __name__ == "__main__":
    main()
