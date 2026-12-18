#!/usr/bin/env python3
"""Alfred Script Filter (and cross-platform CLI) to search Zen Browser tabs and Spaces."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from platform_strategy import get_platform_strategy
from zen_data import (
    BridgeClient,
    collect_zen_snapshot,
    convert_dakuten,
    find_zen_profile,
    match_item,
    read_static_cache,
    write_static_cache,
)


def _env_bool(name: str, default: bool = True) -> bool:
    val = os.environ.get(name)
    if val is None:
        return default
    return val.strip().lower() in ("1", "true", "yes", "on")


def _icon_obj(filename: str) -> Dict[str, str]:
    return {"path": f"./script-filter-item-icons/{filename}"}


def _create_subtitle(
    num_windows: int,
    window_index: int,
    item_type: str,
    space_title: str,
    folder_path: str,
    url: str,
    window_active_spaces: Dict[int, str],
) -> str:
    active_space = window_active_spaces.get(window_index, "Default")
    win_suffix = f" in window ‘{active_space}’" if num_windows > 1 else ""

    if item_type == "space":
        return f"Space{win_suffix}"
    if item_type == "essential":
        label = f"Essential{win_suffix}"
    elif item_type == "pinned":
        label = f"Pinned Tab{win_suffix}"
    else:
        label = f"Unpinned Tab{win_suffix}"

    location_parts: List[str] = []
    if space_title:
        location_parts.append(space_title)
    if folder_path:
        location_parts.append(folder_path)

    if location_parts:
        return f"{label} in ‘{' › '.join(location_parts)}’: {url}"
    return f"{label}: {url}"


def _build_alfred_items(
    filtered_items: List[Dict[str, Any]],
    dynamic: Dict[str, Any],
    keyword: str,
    use_cache: bool,
) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    num_windows = dynamic.get("numberOfWindows", 1)
    window_ids = dynamic.get("windowIds", [0])
    active_spaces = dynamic.get("windowActiveSpaces", {})
    trimmed_kw = keyword.strip()

    cmd_mod = {
        "subtitle": "Flush cache" if use_cache else "",
        "valid": use_cache,
        "arg": trimmed_kw,
        "icon": _icon_obj("reloadCache.png") if use_cache else {},
    }

    for w_idx in range(num_windows):
        active_space_name = active_spaces.get(w_idx, "")
        win_id = window_ids[w_idx] if w_idx < len(window_ids) else w_idx

        for item in filtered_items:
            itype = item["type"]
            if itype == "space":
                is_ctx = bool(active_space_name and active_space_name == item["title"])
                title = f"⭕️ {item['title']}" if is_ctx else item["title"]
                subtitle = _create_subtitle(
                    num_windows, w_idx, "space", "", "", "", active_spaces
                )
                arg = json.dumps(
                    {
                        "type": "space",
                        "windowIndex": w_idx,
                        "windowId": win_id,
                        "spaceName": item["title"],
                        "spaceIndex": item.get("spaceIndex", 0),
                        "spaceUuid": item.get("spaceUuid", ""),
                        "activeSpaceName": active_space_name,
                    },
                    ensure_ascii=False,
                )
                mods = {
                    "cmd": cmd_mod,
                    "alt": {"subtitle": "You cannot close a Space", "valid": False},
                }
                results.append(
                    {
                        "title": title,
                        "subtitle": subtitle,
                        "arg": arg,
                        "icon": _icon_obj("iconSpace.png"),
                        "mods": mods,
                        "_isContextMatch": is_ctx,
                        "_isSpace": True,
                        "_windowIndex": w_idx,
                    }
                )
            else:
                is_ctx = bool(
                    active_space_name
                    and item.get("spaceTitle")
                    and active_space_name == item["spaceTitle"]
                )
                title = f"⭕️ {item['title']}" if is_ctx else item["title"]
                subtitle = _create_subtitle(
                    num_windows,
                    w_idx,
                    itype,
                    item.get("spaceTitle", ""),
                    item.get("folderPath", ""),
                    item.get("url", ""),
                    active_spaces,
                )
                arg = json.dumps(
                    {
                        "type": "tab",
                        "tabType": itype,
                        "windowIndex": w_idx,
                        "windowId": item.get("windowId") if item.get("windowId") is not None else win_id,
                        "tabId": item.get("tabId"),
                        "url": item.get("url", ""),
                        "title": item.get("title", ""),
                        "spaceTitle": item.get("spaceTitle", ""),
                    },
                    ensure_ascii=False,
                )
                if itype == "essential":
                    icon_file = "iconTabTop.png"
                elif itype == "pinned":
                    icon_file = "iconTabPinned.png"
                else:
                    icon_file = "iconTabUnpinned.png"

                mods = {
                    "ctrl": {"arg": item.get("url", ""), "subtitle": "Copy URL"},
                    "shift": {"arg": item.get("title", ""), "subtitle": "Copy title"},
                    "cmd": cmd_mod,
                    "alt": {"subtitle": "Close tab", "valid": True},
                }
                results.append(
                    {
                        "title": title,
                        "subtitle": subtitle,
                        "arg": arg,
                        "icon": _icon_obj(icon_file),
                        "mods": mods,
                        "_isContextMatch": is_ctx,
                        "_isSpace": False,
                        "_windowIndex": w_idx,
                    }
                )

    return results


def _error_item(title: str, subtitle: str, keyword: str = "", use_cache: bool = False) -> Dict[str, Any]:
    mods: Dict[str, Any] = {}
    if use_cache:
        mods["cmd"] = {
            "subtitle": "Flush cache",
            "valid": True,
            "arg": keyword.strip(),
            "icon": _icon_obj("reloadCache.png"),
        }
    return {
        "title": title,
        "subtitle": subtitle,
        "arg": json.dumps({"type": "error"}),
        "icon": _icon_obj("iconAlert.png"),
        "mods": mods,
    }


def run_search(
    query: str,
    output_format: str = "alfred",
    profile_override: str | None = None,
) -> str:
    keyword = convert_dakuten(query or "")
    strategy = get_platform_strategy()

    include_essentials = _env_bool("includeEssentials", True)
    include_pinned = _env_bool("includePinnedTabs", True)
    include_unpinned = _env_bool("includeUnpinnedTabs", True)
    include_spaces = _env_bool("includeSpaces", True)
    display_order = os.environ.get("displayOrder", "as_they_appear")
    search_method = os.environ.get("search_method", "tokenized")
    use_cache = _env_bool("use_cache", False)
    cache_life = int(os.environ.get("cache_life", "10") or "10") * 60

    profile_dir = find_zen_profile(strategy, explicit_path=profile_override)
    if not profile_dir:
        err = _error_item(
            "Zen Browser profile not found",
            "Install Zen Browser or set Zen Profile Path in workflow configuration.",
        )
        return json.dumps({"items": [err]}, ensure_ascii=False)

    cache_dir = strategy.get_cache_dir()
    cache_path = cache_dir / "static_tabs.cache"
    bridge = BridgeClient(strategy)

    # Always collect dynamic state (fast, <10ms), use cache for static items if configured
    cached_items = (
        read_static_cache(cache_path, cache_life)
        if (use_cache and keyword.strip() != "")
        else None
    )

    if cached_items is not None:
        snapshot = collect_zen_snapshot(
            profile_dir,
            include_essentials=False,
            include_pinned=False,
            include_unpinned=False,
            include_spaces=False,
            bridge=None,
        )
        all_items = cached_items
        dynamic = snapshot["dynamic"]
    else:
        snapshot = collect_zen_snapshot(
            profile_dir,
            include_essentials=include_essentials,
            include_pinned=include_pinned,
            include_unpinned=include_unpinned,
            include_spaces=include_spaces,
            bridge=bridge,
        )
        all_items = snapshot["items"]
        dynamic = snapshot["dynamic"]
        if use_cache and keyword.strip() != "":
            write_static_cache(cache_path, all_items)

    # Filter items
    if keyword.strip() == "":
        filtered = [i for i in all_items if i["type"] == "space"] if include_spaces else all_items
    else:
        filtered = [i for i in all_items if match_item(i, keyword, search_method)]

    if output_format == "plain":
        lines = []
        for it in filtered:
            tag = it["type"].upper()
            loc = f" [{it['spaceTitle']}]" if it.get("spaceTitle") and it["type"] != "space" else ""
            url = f" — {it['url']}" if it.get("url") else ""
            lines.append(f"[{tag}]{loc} {it['title']}{url}")
        return "\n".join(lines)

    alfred_items = _build_alfred_items(filtered, dynamic, keyword, use_cache)

    if not alfred_items:
        title = "No tabs or Spaces found"
        if keyword.strip():
            title += f" for ‘{keyword.strip()}’"
        return json.dumps(
            {
                "items": [
                    _error_item(
                        title,
                        "Be sure to configure the workflow to include tabs and/or Spaces.",
                        keyword,
                        use_cache,
                    )
                ]
            },
            ensure_ascii=False,
        )

    if display_order == "sorted_alphabetically":
        alfred_items.sort(
            key=lambda x: (x["title"].lstrip("⭕️ ").lower(), x["_windowIndex"])
        )

    # Context-aware prioritization: Spaces on top, active-Space context matches first within each group
    space_items = [x for x in alfred_items if x["_isSpace"]]
    tab_items = [x for x in alfred_items if not x["_isSpace"]]

    space_items = [x for x in space_items if x["_isContextMatch"]] + [
        x for x in space_items if not x["_isContextMatch"]
    ]
    tab_items = [x for x in tab_items if x["_isContextMatch"]] + [
        x for x in tab_items if not x["_isContextMatch"]
    ]

    ordered = space_items + tab_items
    for item in ordered:
        item.pop("_isContextMatch", None)
        item.pop("_isSpace", None)
        item.pop("_windowIndex", None)

    return json.dumps({"items": ordered}, ensure_ascii=False)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Search Zen Browser tabs and Spaces (Alfred Script Filter & CLI)."
    )
    parser.add_argument("query", nargs="*", default=[], help="Search query")
    parser.add_argument(
        "--format",
        choices=("alfred", "plain"),
        default="alfred",
        help="Output format (default: alfred JSON)",
    )
    parser.add_argument("--profile", default=None, help="Optional Zen profile path override")
    args = parser.parse_args()

    query_str = " ".join(args.query)
    sys.stdout.write(run_search(query_str, output_format=args.format, profile_override=args.profile))


if __name__ == "__main__":
    main()
