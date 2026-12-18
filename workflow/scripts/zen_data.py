#!/usr/bin/env python3
"""Core Zen Browser session parser, mozLz4 decoder, companion bridge client, and search engine."""

from __future__ import annotations

import configparser
import json
import os
import sqlite3
import struct
import time
import unicodedata
import socket
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from platform_strategy import PlatformStrategy, get_platform_strategy


MOZLZ4_MAGIC = b"mozLz40\x00"


# ---------------------------------------------------------------------------
# Pure-Python mozLz40 Decompressor (zero third-party dependencies)
# ---------------------------------------------------------------------------

def decompress_mozlz4(raw: bytes) -> bytes:
    """Decompress Mozilla's mozLz40 format (8-byte magic + 4-byte LE size + raw LZ4 block)."""
    if len(raw) < 12 or raw[:8] != MOZLZ4_MAGIC:
        raise ValueError("Invalid mozLz40 header")
    expected_size = struct.unpack("<I", raw[8:12])[0]
    src = raw[12:]
    out = bytearray()
    i = 0
    n = len(src)

    while i < n:
        token = src[i]
        i += 1
        lit_len = token >> 4
        if lit_len == 15:
            while i < n:
                b = src[i]
                i += 1
                lit_len += b
                if b != 255:
                    break
        out.extend(src[i : i + lit_len])
        i += lit_len
        if i >= n:
            break

        if i + 2 > n:
            raise ValueError("Truncated LZ4 match offset")
        offset = src[i] | (src[i + 1] << 8)
        i += 2
        if offset == 0 or offset > len(out):
            raise ValueError(f"Invalid LZ4 offset: {offset}")

        match_len = (token & 0x0F) + 4
        if match_len == 19:
            while i < n:
                b = src[i]
                i += 1
                match_len += b
                if b != 255:
                    break

        start = len(out) - offset
        # Byte-by-byte copy handles overlapping matches (offset < match_len)
        for j in range(match_len):
            out.append(out[start + j])

    if len(out) != expected_size:
        raise ValueError(
            f"Decompressed size mismatch: got {len(out)}, expected {expected_size}"
        )
    return bytes(out)


def read_mozlz4_json(path: Path) -> Dict[str, Any]:
    """Read and parse a .jsonlz4 / .mozlz4 file."""
    raw = path.read_bytes()
    return json.loads(decompress_mozlz4(raw).decode("utf-8"))


# ---------------------------------------------------------------------------
# Cross-Platform Zen Profile Discovery
# ---------------------------------------------------------------------------

def _session_freshness(profile_dir: Path) -> Tuple[int, float]:
    """Score a Zen profile directory by (is_actively_locked, newest_session_mtime)."""
    is_locked = int(
        (profile_dir / ".parentlock").exists() or (profile_dir / "lock").exists()
    )
    newest = 0.0
    for rel in (
        "sessionstore-backups/recovery.jsonlz4",
        "zen-sessions.jsonlz4",
        "sessionstore.jsonlz4",
        "sessionstore-backups/previous.jsonlz4",
    ):
        p = profile_dir / rel
        if p.exists():
            try:
                newest = max(newest, p.stat().st_mtime)
            except OSError:
                pass
    return (is_locked, newest)


def find_zen_profile(
    strategy: Optional[PlatformStrategy] = None,
    explicit_path: Optional[str] = None,
) -> Optional[Path]:
    """Locate the active Zen Browser profile directory across macOS, Linux, and Windows."""
    override = explicit_path or os.environ.get("zen_profile_path") or os.environ.get(
        "ZEN_PROFILE_PATH"
    )
    if override:
        p = Path(override).expanduser()
        if p.is_dir():
            return p

    strat = strategy or get_platform_strategy()
    candidates: List[Path] = []
    install_defaults: List[Path] = []
    seen = set()

    for data_dir in strat.get_zen_data_dirs():
        if not data_dir.is_dir():
            continue
        profiles_ini = data_dir / "profiles.ini"
        if profiles_ini.is_file():
            cp = configparser.RawConfigParser()
            try:
                cp.read(profiles_ini, encoding="utf-8")
            except Exception:
                cp = None
            if cp:
                for section in cp.sections():
                    if section.startswith("Install") and cp.has_option(section, "Default"):
                        rel = cp.get(section, "Default")
                        resolved = (data_dir / rel).resolve()
                        if resolved.is_dir():
                            install_defaults.append(resolved)
                    if cp.has_option(section, "Path"):
                        raw_path = cp.get(section, "Path")
                        is_rel = cp.get(section, "IsRelative", fallback="1") == "1"
                        resolved = (
                            (data_dir / raw_path).resolve()
                            if is_rel
                            else Path(raw_path).expanduser().resolve()
                        )
                        if resolved.is_dir() and resolved not in seen:
                            seen.add(resolved)
                            candidates.append(resolved)

        # Also scan Profiles/ directly in case profiles.ini is missing or stale
        for sub_root in (data_dir / "Profiles", data_dir):
            if sub_root.is_dir():
                for child in sub_root.iterdir():
                    if child.is_dir():
                        resolved = child.resolve()
                        if resolved not in seen and (
                            (resolved / "zen-sessions.jsonlz4").exists()
                            or (resolved / "sessionstore-backups" / "recovery.jsonlz4").exists()
                            or (resolved / "sessionstore.jsonlz4").exists()
                        ):
                            seen.add(resolved)
                            candidates.append(resolved)

    if not candidates:
        return None

    # Prefer locked profile with active session data, then install defaults with session data,
    # then most recently updated session file.
    def sort_key(p: Path) -> Tuple[int, int, float]:
        is_locked, newest = _session_freshness(p)
        has_data = 1 if newest > 0 else 0
        is_install_default = 1 if p in install_defaults else 0
        return (has_data, is_locked * 2 + is_install_default, newest)

    candidates.sort(key=sort_key, reverse=True)
    best = candidates[0]
    if _session_freshness(best)[1] == 0 and install_defaults:
        return install_defaults[0]
    return best


# ---------------------------------------------------------------------------
# Companion Bridge Client (POSIX Unix Socket / Windows Authenticated TCP)
# ---------------------------------------------------------------------------

class BridgeClient:
    """Fast fail-closed client for the optional Zen Companion WebExtension native host."""

    def __init__(self, strategy: Optional[PlatformStrategy] = None, timeout: float = 0.25):
        self.strategy = strategy or get_platform_strategy()
        self.timeout = timeout

    def is_available(self) -> bool:
        if self.strategy.uses_unix_socket():
            return self.strategy.get_bridge_socket_path().exists()
        return self.strategy.get_bridge_tcp_meta_path().exists()

    def request(self, action: str, payload: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
        if not self.is_available():
            return None

        msg: Dict[str, Any] = {"action": action}
        if payload:
            msg.update(payload)

        try:
            if self.strategy.uses_unix_socket():
                sock_path = str(self.strategy.get_bridge_socket_path())
                sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                sock.settimeout(self.timeout)
                sock.connect(sock_path)
            else:
                meta = json.loads(
                    self.strategy.get_bridge_tcp_meta_path().read_text(encoding="utf-8")
                )
                msg["token"] = meta["token"]
                sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                sock.settimeout(self.timeout)
                sock.connect(("127.0.0.1", int(meta["port"])))

            with sock:
                raw_out = (json.dumps(msg) + "\n").encode("utf-8")
                sock.sendall(raw_out)
                chunks: List[bytes] = []
                while True:
                    chunk = sock.recv(65536)
                    if not chunk:
                        break
                    chunks.append(chunk)
                    if b"\n" in chunk:
                        break
                if not chunks:
                    return None
                line = b"".join(chunks).split(b"\n", 1)[0]
                return json.loads(line.decode("utf-8"))
        except Exception:
            return None


# ---------------------------------------------------------------------------
# Zen Session Extraction (recovery.jsonlz4 + zen-sessions.jsonlz4 + legacy SQLite)
# ---------------------------------------------------------------------------

def _extract_tab_title_url(tab: Dict[str, Any]) -> Tuple[str, str]:
    """Resolve the best display title and URL for a Zen/Firefox session tab."""
    entries = tab.get("entries") or []
    idx = (tab.get("index") or len(entries)) - 1
    entry: Dict[str, Any] = {}
    if 0 <= idx < len(entries):
        entry = entries[idx]
    elif entries:
        entry = entries[-1]

    pinned_init = (tab.get("_zenPinnedInitialState") or {}).get("entry") or {}
    url = entry.get("url") or pinned_init.get("url") or ""
    title = (
        tab.get("zenStaticLabel")
        or entry.get("title")
        or pinned_init.get("title")
        or ""
    ).strip()

    if not title and url:
        parsed = urlparse(url)
        title = parsed.netloc or url

    return title, url


def _load_legacy_sqlite_spaces(profile_dir: Path) -> List[Dict[str, Any]]:
    """Fallback for older Zen versions that stored workspaces in places.sqlite."""
    db_path = profile_dir / "places.sqlite"
    if not db_path.is_file():
        return []
    try:
        uri = f"file:{db_path}?immutable=1"
        conn = sqlite3.connect(uri, uri=True, timeout=1.0)
        try:
            cur = conn.execute(
                "SELECT uuid, name, container_id FROM zen_workspaces ORDER BY position ASC"
            )
            return [
                {"uuid": row[0], "name": row[1] or "Space", "containerTabId": row[2] or 0}
                for row in cur.fetchall()
            ]
        finally:
            conn.close()
    except Exception:
        return []


def load_session_files(profile_dir: Path) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """Load (recovery_or_sessionstore, zen_sessions) JSON dicts from a Zen profile."""
    recovery_data: Optional[Dict[str, Any]] = None
    for rel in (
        "sessionstore-backups/recovery.jsonlz4",
        "sessionstore.jsonlz4",
        "sessionstore-backups/recovery.baklz4",
        "sessionstore-backups/previous.jsonlz4",
    ):
        p = profile_dir / rel
        if p.is_file():
            try:
                recovery_data = read_mozlz4_json(p)
                break
            except Exception:
                continue

    zen_sessions: Optional[Dict[str, Any]] = None
    zs_path = profile_dir / "zen-sessions.jsonlz4"
    if zs_path.is_file():
        try:
            zen_sessions = read_mozlz4_json(zs_path)
        except Exception:
            zen_sessions = None

    return recovery_data, zen_sessions


def collect_zen_snapshot(
    profile_dir: Path,
    include_essentials: bool = True,
    include_pinned: bool = True,
    include_unpinned: bool = True,
    include_spaces: bool = True,
    bridge: Optional[BridgeClient] = None,
) -> Dict[str, Any]:
    """
    Collect full structured snapshot of Zen Spaces, Folders, Tabs, and Windows.

    Merges local session metadata (Spaces, Essentials, Folders, custom labels)
    with optional live WebExtension Bridge data (0ms freshness, exact tabIds).
    """
    recovery, zen_sessions = load_session_files(profile_dir)

    # 1. Resolve canonical Spaces and Folders
    raw_windows = (recovery or {}).get("windows") or []
    spaces: List[Dict[str, Any]] = []
    folders: List[Dict[str, Any]] = []

    if zen_sessions and zen_sessions.get("spaces"):
        spaces = zen_sessions["spaces"]
    elif raw_windows and raw_windows[0].get("spaces"):
        spaces = raw_windows[0]["spaces"]
    else:
        spaces = _load_legacy_sqlite_spaces(profile_dir)

    if zen_sessions and zen_sessions.get("folders"):
        folders = zen_sessions["folders"]
    elif raw_windows and raw_windows[0].get("folders"):
        folders = raw_windows[0]["folders"]

    space_by_uuid: Dict[str, Dict[str, Any]] = {}
    space_index_by_uuid: Dict[str, int] = {}
    for idx, sp in enumerate(spaces):
        uid = sp.get("uuid")
        if uid:
            space_by_uuid[uid] = sp
            space_index_by_uuid[uid] = idx

    folder_by_id: Dict[str, Dict[str, Any]] = {
        f["id"]: f for f in folders if isinstance(f, dict) and f.get("id")
    }

    def folder_path(group_id: Optional[str]) -> str:
        parts: List[str] = []
        seen_ids = set()
        cur = group_id
        while cur and cur in folder_by_id and cur not in seen_ids:
            seen_ids.add(cur)
            f = folder_by_id[cur]
            name = (f.get("name") or "").strip()
            if name:
                parts.append(name)
            cur = f.get("parentId")
        parts.reverse()
        return " › ".join(parts)

    # 2. Build dynamic window state from recovery windows (sorted front-to-back by zIndex if present)
    ordered_windows = list(raw_windows)
    if ordered_windows and all("zIndex" in w for w in ordered_windows):
        ordered_windows.sort(key=lambda w: w.get("zIndex", 0))

    window_active_spaces: Dict[int, str] = {}
    window_active_space_uuids: Dict[int, str] = {}
    if ordered_windows:
        for w_idx, w in enumerate(ordered_windows):
            active_uuid = w.get("activeZenSpace") or ""
            sp = space_by_uuid.get(active_uuid)
            window_active_space_uuids[w_idx] = active_uuid
            window_active_spaces[w_idx] = (
                (sp.get("name") or "Space") if sp else ("Private" if w.get("isPrivate") else "Default")
            )
    else:
        default_name = (spaces[0].get("name") or "Space") if spaces else "Default"
        window_active_space_uuids[0] = spaces[0].get("uuid", "") if spaces else ""
        window_active_spaces[0] = default_name

    # 3. Extract static items from primary session source
    # Build lookup index of session tabs for enriching live bridge tabs
    source_tabs: List[Dict[str, Any]] = []
    if ordered_windows:
        source_tabs = ordered_windows[0].get("tabs") or []
    elif zen_sessions:
        source_tabs = zen_sessions.get("tabs") or []

    session_meta_by_url: Dict[str, List[Dict[str, Any]]] = {}
    items: List[Dict[str, Any]] = []

    # Add Spaces
    if include_spaces:
        for s_idx, sp in enumerate(spaces):
            s_name = (sp.get("name") or f"Space {s_idx + 1}").strip()
            items.append(
                {
                    "type": "space",
                    "title": s_name,
                    "url": "",
                    "spaceUuid": sp.get("uuid", ""),
                    "spaceIndex": s_idx,
                    "spaceTitle": s_name,
                    "folderPath": "",
                    "tabId": None,
                    "windowId": None,
                }
            )

    # Parse session tabs
    parsed_session_tabs: List[Dict[str, Any]] = []
    for t_idx, tab in enumerate(source_tabs):
        if tab.get("zenIsEmpty"):
            continue
        title, url = _extract_tab_title_url(tab)
        if not url and not title:
            continue

        is_essential = bool(tab.get("zenEssential"))
        is_pinned = bool(tab.get("pinned")) and not is_essential
        tab_type = "essential" if is_essential else ("pinned" if is_pinned else "unpinned")

        ws_uuid = tab.get("zenWorkspace") or ""
        sp = space_by_uuid.get(ws_uuid)
        space_title = (sp.get("name") or "").strip() if sp else ""
        space_idx = space_index_by_uuid.get(ws_uuid)
        f_path = folder_path(tab.get("groupId"))

        record = {
            "type": tab_type,
            "title": title,
            "url": url,
            "spaceUuid": ws_uuid,
            "spaceIndex": space_idx,
            "spaceTitle": space_title,
            "folderPath": f_path,
            "tabIndex": t_idx,
            "tabId": None,
            "windowId": None,
        }
        parsed_session_tabs.append(record)
        if url:
            session_meta_by_url.setdefault(url, []).append(record)

    # 4. Try optional live Companion Bridge for 0ms real-time tabs + exact tabIds
    live_response = bridge.request("list_tabs") if bridge else None
    bridge_active = bool(live_response and live_response.get("ok") and "windows" in live_response)

    if bridge_active:
        live_windows = live_response["windows"]
        # Sort focused window first
        live_windows.sort(key=lambda w: (0 if w.get("focused") else 1, w.get("id", 0)))
        num_windows = max(len(live_windows), 1)
        window_ids = [w.get("id") for w in live_windows]

        # Track consumed metadata entries so duplicate URLs map cleanly 1-to-1
        used_meta: Dict[str, int] = {}
        live_tab_items: List[Dict[str, Any]] = []
        primary_tabs = live_windows[0].get("tabs", []) if live_windows else []

        for t_idx, lt in enumerate(primary_tabs):
            url = lt.get("url") or ""
            if url in ("about:blank", "about:newtab") and not lt.get("title"):
                continue
            meta_list = session_meta_by_url.get(url) or []
            pos = used_meta.get(url, 0)
            meta = meta_list[pos] if pos < len(meta_list) else (meta_list[-1] if meta_list else None)
            if meta:
                used_meta[url] = pos + 1

            if meta:
                tab_type = meta["type"]
                space_uuid = meta["spaceUuid"]
                space_idx = meta["spaceIndex"]
                space_title = meta["spaceTitle"]
                f_path = meta["folderPath"]
                title = meta["title"] if meta.get("title") and lt.get("discarded") else (lt.get("title") or meta["title"])
            else:
                tab_type = "pinned" if lt.get("pinned") else "unpinned"
                space_uuid = window_active_space_uuids.get(0, "")
                space_idx = space_index_by_uuid.get(space_uuid)
                space_title = window_active_spaces.get(0, "")
                f_path = ""
                title = (lt.get("title") or url).strip()

            if (
                (tab_type == "essential" and include_essentials)
                or (tab_type == "pinned" and include_pinned)
                or (tab_type == "unpinned" and include_unpinned)
            ):
                live_tab_items.append(
                    {
                        "type": tab_type,
                        "title": title,
                        "url": url,
                        "spaceUuid": space_uuid,
                        "spaceIndex": space_idx,
                        "spaceTitle": space_title,
                        "folderPath": f_path,
                        "tabIndex": t_idx,
                        "tabId": lt.get("id"),
                        "windowId": lt.get("windowId"),
                    }
                )
        items.extend(live_tab_items)
    else:
        num_windows = max(len(ordered_windows), 1)
        window_ids = list(range(num_windows))
        for rec in parsed_session_tabs:
            tab_type = rec["type"]
            if (
                (tab_type == "essential" and include_essentials)
                or (tab_type == "pinned" and include_pinned)
                or (tab_type == "unpinned" and include_unpinned)
            ):
                items.append(rec)

    # Compute total open tab counts across windows (for quit confirmation)
    total_tabs = 0
    if bridge_active:
        for w in live_response["windows"]:
            total_tabs += len(w.get("tabs", []))
    elif ordered_windows:
        for w in ordered_windows:
            total_tabs += sum(1 for t in (w.get("tabs") or []) if not t.get("zenIsEmpty"))
    else:
        total_tabs = len(parsed_session_tabs)

    return {
        "items": items,
        "spaces": spaces,
        "folders": folders,
        "dynamic": {
            "numberOfWindows": num_windows,
            "windowIds": window_ids,
            "windowActiveSpaces": window_active_spaces,
            "windowActiveSpaceUuids": window_active_space_uuids,
            "bridgeActive": bridge_active,
            "totalTabs": total_tabs,
        },
    }


# ---------------------------------------------------------------------------
# Search Normalization & Matching (parity with Arc Browser Companion)
# ---------------------------------------------------------------------------

def convert_dakuten(text: str) -> str:
    """Normalize Japanese dakuten/handakuten combining marks and convert to NFC."""
    if not isinstance(text, str):
        return ""
    text = text.replace("\u309B", "\u3099").replace("\u309C", "\u309A")
    return unicodedata.normalize("NFC", text)


def match_item(item: Dict[str, Any], keyword: str, search_method: str = "tokenized") -> bool:
    """Match a tab/space record against a query in tokenized or substring mode."""
    query = convert_dakuten(keyword).strip().lower()
    if not query:
        return item.get("type") == "space"

    title = convert_dakuten(item.get("title", "")).lower()
    url = (item.get("url") or "").lower()
    space_title = convert_dakuten(item.get("spaceTitle", "")).lower()
    folder_path = convert_dakuten(item.get("folderPath", "")).lower()

    if search_method == "tokenized":
        tokens = query.split()
        return all(
            (tok in title) or (tok in url) or (tok in space_title) or (tok in folder_path)
            for tok in tokens
        )
    return (
        (query in title)
        or (query in url)
        or (query in space_title)
        or (query in folder_path)
    )


# ---------------------------------------------------------------------------
# Static Cache Helpers
# ---------------------------------------------------------------------------

def read_static_cache(cache_path: Path, max_age_seconds: float) -> Optional[List[Dict[str, Any]]]:
    if not cache_path.is_file():
        return None
    try:
        raw = cache_path.read_text(encoding="utf-8")
        lines = raw.splitlines()
        if len(lines) < 2:
            return None
        timestamp = float(lines[-1])
        if (time.time() - timestamp) > max_age_seconds:
            return None
        return json.loads("\n".join(lines[:-1]))
    except Exception:
        return None


def write_static_cache(cache_path: Path, items: List[Dict[str, Any]]) -> None:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(items, ensure_ascii=False) + "\n" + str(time.time())
    tmp = cache_path.with_suffix(".tmp")
    tmp.write_text(payload, encoding="utf-8")
    tmp.replace(cache_path)
