#!/usr/bin/env python3
"""Unit and integration tests for Zen Browser Companion."""

from __future__ import annotations

import json
import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "workflow" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from backup import build_bookmark_tree, convert_bookmarks_to_html, export_zen_bookmarks
from list_tabs import run_search
from platform_strategy import (
    LinuxStrategy,
    MacOSStrategy,
    WindowsStrategy,
    detect_os,
    get_platform_strategy,
)
from zen_data import (
    collect_zen_snapshot,
    convert_dakuten,
    decompress_mozlz4,
    find_zen_profile,
    match_item,
    read_static_cache,
    write_static_cache,
)


def compress_mozlz4_literals_only(data: bytes) -> bytes:
    """Create a valid mozLz40 payload using raw literal blocks (for deterministic tests)."""
    out = bytearray()
    n = len(data)
    if n < 15:
        out.append(n << 4)
    else:
        out.append(0xF0)
        rem = n - 15
        while rem >= 255:
            out.append(255)
            rem -= 255
        out.append(rem)
    out.extend(data)
    return b"mozLz40\x00" + struct.pack("<I", n) + bytes(out)


def make_sample_session() -> dict:
    return {
        "windows": [
            {
                "zIndex": 1,
                "activeZenSpace": "sp-work",
                "spaces": [
                    {"uuid": "sp-work", "name": "Work", "containerTabId": 0},
                    {"uuid": "sp-personal", "name": "Personal", "containerTabId": 2},
                ],
                "folders": [
                    {
                        "id": "f-projects",
                        "name": "Projects",
                        "parentId": None,
                        "workspaceId": "sp-work",
                        "pinned": True,
                        "essential": False,
                    },
                    {
                        "id": "f-alpha",
                        "name": "Alpha <Core>",
                        "parentId": "f-projects",
                        "workspaceId": "sp-work",
                        "pinned": True,
                        "essential": False,
                    },
                ],
                "tabs": [
                    {
                        "zenEssential": True,
                        "pinned": True,
                        "zenWorkspace": None,
                        "zenIsEmpty": False,
                        "index": 1,
                        "entries": [{"url": "https://mail.example.com", "title": "Inbox"}],
                    },
                    {
                        "zenEssential": False,
                        "pinned": True,
                        "zenWorkspace": "sp-work",
                        "groupId": "f-alpha",
                        "zenStaticLabel": "Alpha Spec",
                        "zenIsEmpty": False,
                        "index": 1,
                        "entries": [{"url": "https://docs.example.com/alpha?a=1&b=2", "title": "Original"}],
                    },
                    {
                        "zenEssential": False,
                        "pinned": False,
                        "zenWorkspace": "sp-personal",
                        "zenIsEmpty": False,
                        "index": 1,
                        "entries": [{"url": "https://tokyo.example.jp", "title": "公式ページ東京大学"}],
                    },
                    {
                        "zenEssential": False,
                        "pinned": False,
                        "zenWorkspace": "sp-work",
                        "zenIsEmpty": True,
                        "index": 1,
                        "entries": [{"url": "about:blank", "title": ""}],
                    },
                ],
            }
        ]
    }


class TestPlatformStrategy(unittest.TestCase):
    def test_detect_os_and_factory(self):
        self.assertEqual(detect_os("darwin"), "macos")
        self.assertEqual(detect_os("linux"), "linux")
        self.assertEqual(detect_os("win32"), "windows")

        self.assertIsInstance(get_platform_strategy("darwin"), MacOSStrategy)
        self.assertIsInstance(get_platform_strategy("linux"), LinuxStrategy)
        self.assertIsInstance(get_platform_strategy("win32"), WindowsStrategy)

    def test_transport_selection(self):
        self.assertFalse(WindowsStrategy().uses_unix_socket())
        self.assertTrue(MacOSStrategy().uses_unix_socket())
        self.assertTrue(LinuxStrategy().uses_unix_socket())


class TestMozLz4AndMatching(unittest.TestCase):
    def test_mozlz4_literals_and_overlapping_match(self):
        # Craft LZ4 block with literal "AB" + match offset=2, len=6 -> "ABABABAB"
        raw_block = bytes([(2 << 4) | 2]) + b"AB" + struct.pack("<H", 2)
        payload = b"mozLz40\x00" + struct.pack("<I", 8) + raw_block
        self.assertEqual(decompress_mozlz4(payload), b"ABABABAB")

    def test_dakuten_and_match_modes(self):
        self.assertEqual(convert_dakuten("ハ\u309B"), "バ")
        item = {
            "type": "unpinned",
            "title": "My Family Photos",
            "url": "https://photos.example.com",
            "spaceTitle": "Personal",
            "folderPath": "",
        }
        self.assertTrue(match_item(item, "Photos Family", "tokenized"))
        self.assertTrue(match_item(item, "ph fa", "tokenized"))
        self.assertFalse(match_item(item, "Photos Family", "substring"))
        self.assertTrue(match_item(item, "family photos", "substring"))

        cjk = {
            "type": "unpinned",
            "title": "公式ページ東京大学",
            "url": "https://example.jp",
            "spaceTitle": "Personal",
            "folderPath": "",
        }
        self.assertTrue(match_item(cjk, "東京大学", "substring"))
        self.assertFalse(match_item(cjk, "東京理科大学", "substring"))


class TestSessionParsingAndBackup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._prev_bridge_dir = os.environ.get("ZEN_COMPANION_BRIDGE_DIR")
        os.environ["ZEN_COMPANION_BRIDGE_DIR"] = self.tmp.name
        self.profile_dir = Path(self.tmp.name) / "profile"
        (self.profile_dir / "sessionstore-backups").mkdir(parents=True)
        session = make_sample_session()
        raw = json.dumps(session).encode("utf-8")
        (self.profile_dir / "sessionstore-backups" / "recovery.jsonlz4").write_bytes(
            compress_mozlz4_literals_only(raw)
        )

    def tearDown(self):
        if self._prev_bridge_dir is None:
            os.environ.pop("ZEN_COMPANION_BRIDGE_DIR", None)
        else:
            os.environ["ZEN_COMPANION_BRIDGE_DIR"] = self._prev_bridge_dir
        self.tmp.cleanup()

    def test_snapshot_filters_empty_tabs_and_resolves_folders(self):
        snap = collect_zen_snapshot(self.profile_dir)
        types = [i["type"] for i in snap["items"]]
        self.assertEqual(types.count("space"), 2)
        self.assertEqual(types.count("essential"), 1)
        self.assertEqual(types.count("pinned"), 1)
        self.assertEqual(types.count("unpinned"), 1)
        self.assertEqual(snap["dynamic"]["totalTabs"], 3)

        pinned = next(i for i in snap["items"] if i["type"] == "pinned")
        self.assertEqual(pinned["title"], "Alpha Spec")
        self.assertEqual(pinned["folderPath"], "Projects › Alpha <Core>")

    def test_alfred_search_context_prioritization(self):
        # Empty query lists Spaces only, with active Space 'Work' first and marked with ⭕️
        out = json.loads(run_search("", output_format="alfred", profile_override=str(self.profile_dir)))
        titles = [it["title"] for it in out["items"]]
        self.assertEqual(titles, ["⭕️ Work", "Personal"])

        # Query matching folder path finds pinned tab inside nested folder
        out2 = json.loads(run_search("Projects Alpha", output_format="alfred", profile_override=str(self.profile_dir)))
        self.assertEqual(len(out2["items"]), 1)
        self.assertEqual(out2["items"][0]["title"], "⭕️ Alpha Spec")
        self.assertIn("Projects › Alpha <Core>", out2["items"][0]["subtitle"])

    def test_html_backup_preserves_nested_folders_and_escapes_html(self):
        out_dir = Path(self.tmp.name) / "exports"
        exported = export_zen_bookmarks(out_dir, profile_override=str(self.profile_dir))
        self.assertTrue(exported.is_file())
        content = exported.read_text(encoding="utf-8")
        self.assertIn("<!DOCTYPE NETSCAPE-Bookmark-file-1>", content)
        self.assertIn("<H3>Work</H3>", content)
        self.assertIn("<H3>Projects</H3>", content)
        self.assertIn("<H3>Alpha &lt;Core&gt;</H3>", content)
        self.assertIn("https://docs.example.com/alpha?a=1&amp;b=2", content)
        self.assertIn("<H3>Essentials</H3>", content)
        self.assertIn("<H3>Unpinned</H3>", content)

    def test_cache_roundtrip_and_expiry(self):
        cache_file = Path(self.tmp.name) / "static_tabs.cache"
        sample = [{"type": "space", "title": "Work"}]
        write_static_cache(cache_file, sample)
        self.assertEqual(read_static_cache(cache_file, 60), sample)
        self.assertIsNone(read_static_cache(cache_file, -1))


if __name__ == "__main__":
    unittest.main()
