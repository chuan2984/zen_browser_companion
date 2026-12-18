#!/usr/bin/env python3
"""Export Zen Browser Spaces, Essentials, Pinned Tabs, Folders, and Unpinned Tabs to Netscape HTML bookmarks."""

from __future__ import annotations

import argparse
import html
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from platform_strategy import get_platform_strategy
from zen_data import (
    _extract_tab_title_url,
    find_zen_profile,
    load_session_files,
)


SILENT = False
VERBOSE = False


def log_info(message: str) -> None:
    if not SILENT:
        sys.stdout.write(message + "\n")


def log_debug(message: str) -> None:
    if not SILENT and VERBOSE:
        sys.stdout.write(message + "\n")


def log_critical(message: str) -> None:
    if not SILENT:
        sys.stdout.write(message + "\n")


def get_version() -> Tuple[Optional[str], Optional[datetime]]:
    try:
        commit_hash = (
            subprocess.check_output(["git", "rev-parse", "--short", "HEAD"], cwd=SCRIPT_DIR)
            .decode("utf-8")
            .strip()
        )
        commit_ts = (
            subprocess.check_output(["git", "log", "-1", "--format=%ct"], cwd=SCRIPT_DIR)
            .decode("utf-8")
            .strip()
        )
        return commit_hash, datetime.fromtimestamp(int(commit_ts))
    except Exception:
        return None, None


def build_bookmark_tree(
    spaces: List[Dict[str, Any]],
    folders: List[Dict[str, Any]],
    tabs: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Convert Zen spaces, nested folders, essentials, pinned & unpinned tabs into a bookmark tree."""
    log_info("Converting Zen sidebar to bookmarks...")

    folder_by_id: Dict[str, Dict[str, Any]] = {
        f["id"]: f for f in folders if isinstance(f, dict) and f.get("id")
    }
    child_folders_by_parent: Dict[Optional[str], List[Dict[str, Any]]] = {}
    for f in folders:
        if not isinstance(f, dict) or not f.get("id"):
            continue
        parent_id = f.get("parentId")
        child_folders_by_parent.setdefault(parent_id, []).append(f)

    tabs_by_folder: Dict[str, List[Dict[str, Any]]] = {}
    pinned_by_space: Dict[str, List[Dict[str, Any]]] = {}
    unpinned_by_space: Dict[str, List[Dict[str, Any]]] = {}
    essentials: List[Dict[str, Any]] = []
    bookmark_count = 0

    for tab in tabs:
        if tab.get("zenIsEmpty"):
            continue
        title, url = _extract_tab_title_url(tab)
        if not url:
            continue
        bm = {"type": "bookmark", "title": title or url, "url": url}
        bookmark_count += 1

        if tab.get("zenEssential"):
            essentials.append(bm)
            continue

        gid = tab.get("groupId")
        if gid and gid in folder_by_id:
            tabs_by_folder.setdefault(gid, []).append(bm)
            continue

        ws_uuid = tab.get("zenWorkspace") or ""
        if tab.get("pinned"):
            pinned_by_space.setdefault(ws_uuid, []).append(bm)
        else:
            unpinned_by_space.setdefault(ws_uuid, []).append(bm)

    def build_folder_node(folder_dict: Dict[str, Any], visited: set) -> Dict[str, Any]:
        fid = folder_dict["id"]
        children: List[Dict[str, Any]] = []
        if fid in visited:
            return {"type": "folder", "title": folder_dict.get("name") or "Folder", "children": children}
        visited.add(fid)

        # Nested subfolders first or alongside direct tabs
        for sub in child_folders_by_parent.get(fid, []):
            children.append(build_folder_node(sub, visited))
        children.extend(tabs_by_folder.get(fid, []))

        return {
            "type": "folder",
            "title": folder_dict.get("name") or "Untitled Folder",
            "children": children,
        }

    top_level: List[Dict[str, Any]] = []
    seen_space_uuids = set()

    for idx, sp in enumerate(spaces):
        uid = sp.get("uuid") or ""
        seen_space_uuids.add(uid)
        space_name = (sp.get("name") or f"Space {idx + 1}").strip()

        space_children: List[Dict[str, Any]] = []
        # Root folders belonging to this space
        root_folders = [
            f
            for f in child_folders_by_parent.get(None, [])
            if (f.get("workspaceId") or "") == uid and not f.get("essential")
        ]
        for rf in root_folders:
            space_children.append(build_folder_node(rf, set()))

        # Top-level pinned tabs in this space
        space_children.extend(pinned_by_space.get(uid, []))

        # Unpinned tabs in this space
        unpinned = unpinned_by_space.get(uid, [])
        if unpinned:
            space_children.append(
                {"type": "folder", "title": "Unpinned", "children": unpinned}
            )

        top_level.append(
            {"type": "folder", "title": space_name, "children": space_children}
        )

    # Catch any orphan tabs whose workspace UUID isn't in spaces[]
    orphan_pinned = [
        bm for uid, lst in pinned_by_space.items() if uid not in seen_space_uuids for bm in lst
    ]
    orphan_unpinned = [
        bm for uid, lst in unpinned_by_space.items() if uid not in seen_space_uuids for bm in lst
    ]
    if orphan_pinned or orphan_unpinned:
        orphan_children = list(orphan_pinned)
        if orphan_unpinned:
            orphan_children.append(
                {"type": "folder", "title": "Unpinned", "children": orphan_unpinned}
            )
        top_level.append(
            {"type": "folder", "title": "Other Tabs", "children": orphan_children}
        )

    if essentials:
        top_level.append(
            {"type": "folder", "title": "Essentials", "children": essentials}
        )

    log_debug(f"Found {len(spaces)} spaces and {bookmark_count} bookmarks.")
    return {"bookmarks": top_level}


def convert_bookmarks_to_html(bookmarks: Dict[str, Any]) -> str:
    """Serialize bookmark tree to standard Netscape Bookmark HTML format."""
    log_info("Converting bookmarks to HTML...")
    lines = [
        "<!DOCTYPE NETSCAPE-Bookmark-file-1>",
        '<META HTTP-EQUIV="Content-Type" CONTENT="text/html; charset=UTF-8">',
        "<TITLE>Bookmarks</TITLE>",
        "<H1>Bookmarks</H1>",
        "<DL><p>",
    ]

    def walk(nodes: List[Dict[str, Any]], level: int) -> None:
        indent = "\t" * level
        for node in nodes:
            if node["type"] == "folder":
                title = html.escape(node.get("title") or "", quote=True)
                lines.append(f"{indent}<DT><H3>{title}</H3>")
                lines.append(f"{indent}<DL><p>")
                walk(node.get("children", []), level + 1)
                lines.append(f"{indent}</DL><p>")
            elif node["type"] == "bookmark":
                url = html.escape(node.get("url") or "", quote=True)
                title = html.escape(node.get("title") or url, quote=False)
                lines.append(f'{indent}<DT><A HREF="{url}">{title}</A>')

    walk(bookmarks.get("bookmarks", []), 1)
    lines.append("</DL><p>")
    log_debug("HTML converted.")
    return "\n".join(lines) + "\n"


def export_zen_bookmarks(
    output_dir: Path,
    profile_override: Optional[str] = None,
) -> Path:
    strategy = get_platform_strategy()
    profile_dir = find_zen_profile(strategy, explicit_path=profile_override)
    if not profile_dir:
        log_critical("Zen Browser profile not found.")
        raise FileNotFoundError("Zen Browser profile directory not found")

    log_info("Reading Zen session data...")
    log_debug(f"Using Zen profile: {profile_dir}")
    recovery, zen_sessions = load_session_files(profile_dir)

    windows = (recovery or {}).get("windows") or []
    spaces: List[Dict[str, Any]] = []
    folders: List[Dict[str, Any]] = []
    tabs: List[Dict[str, Any]] = []

    if zen_sessions:
        spaces = zen_sessions.get("spaces") or []
        folders = zen_sessions.get("folders") or []
        tabs = zen_sessions.get("tabs") or []
    if windows:
        if not spaces:
            spaces = windows[0].get("spaces") or []
        if not folders:
            folders = windows[0].get("folders") or []
        # Prefer live recovery window tabs so unpinned tabs in open windows are captured too
        rec_tabs = windows[0].get("tabs") or []
        if rec_tabs:
            tabs = rec_tabs

    if not tabs and not spaces:
        log_critical("No Zen spaces or tabs found in profile.")
        raise ValueError("No Zen session data available to export")

    tree = build_bookmark_tree(spaces, folders, tabs)
    html_content = convert_bookmarks_to_html(tree)

    out_dir = Path(output_dir).expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d %H-%M-%S")
    output_file = out_dir / f"Zen Browser Tabs {stamp}.html"

    log_info("Writing HTML...")
    output_file.write_text(html_content, encoding="utf-8")
    # Keep exact phrase "HTML written to <path>." so Alfred's Show in Finder regex extracts it cleanly
    log_debug(f"HTML written to {output_file}.")
    log_info("Done!")
    return output_file


def main() -> None:
    global SILENT, VERBOSE

    parser = argparse.ArgumentParser(
        description="Reads Zen Browser session data, converts it to Netscape Bookmark HTML, and writes it to a directory."
    )
    parser.add_argument("-s", "--silent", action="store_true", help="Silence output")
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        required=False,
        help="Specify the output directory path",
    )
    parser.add_argument(
        "-p",
        "--profile",
        type=str,
        default=None,
        help="Optional explicit Zen Browser profile path",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        default=False,
        help="Enable verbose output",
    )
    parser.add_argument(
        "--version",
        action="store_true",
        help="Print the git short hash and commit time",
    )

    args = parser.parse_args()
    SILENT = args.silent
    VERBOSE = args.verbose

    if args.version:
        commit_hash, commit_time = get_version()
        if not commit_hash or not commit_time:
            log_critical("Could not fetch Git metadata.")
            return
        sys.stdout.write(
            f"GIT TIME | {commit_time.strftime('%Y-%m-%d')} [{int(commit_time.timestamp())}]\n"
        )
        sys.stdout.write(f"GIT HASH | {commit_hash}\n")
        return

    if not args.output:
        parser.error("the following arguments are required: -o/--output")

    export_zen_bookmarks(args.output, profile_override=args.profile)


if __name__ == "__main__":
    main()
