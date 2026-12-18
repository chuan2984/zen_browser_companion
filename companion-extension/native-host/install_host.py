#!/usr/bin/env python3
"""Cross-platform installer/uninstaller for the Zen Browser Companion native messaging host."""

from __future__ import annotations

import argparse
import json
import os
import stat
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = REPO_ROOT / "workflow" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from platform_strategy import APP_ID, EXTENSION_ID, detect_os, get_platform_strategy


def install() -> None:
    os_name = detect_os()
    strategy = get_platform_strategy(os_name)
    host_script = (Path(__file__).resolve().parent / "zen_companion_host.py").resolve()

    if os_name != "windows":
        # Ensure executable bit on POSIX
        mode = host_script.stat().st_mode
        host_script.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        host_path = str(host_script)
    else:
        # Windows native messaging requires an executable / .bat launcher
        bat_path = host_script.with_suffix(".bat")
        bat_path.write_text(f'@echo off\r\n"{sys.executable}" "{host_script}" %*\r\n', encoding="utf-8")
        host_path = str(bat_path)

    manifest = {
        "name": APP_ID,
        "description": "Zen Browser Companion Native Messaging Bridge",
        "path": host_path,
        "type": "stdio",
        "allowed_extensions": [EXTENSION_ID],
    }

    written = []
    for target_dir in strategy.get_native_messaging_dirs():
        target_dir.mkdir(parents=True, exist_ok=True)
        manifest_path = target_dir / f"{APP_ID}.json"
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        written.append(manifest_path)

    if os_name == "windows":
        import winreg  # type: ignore

        key_path = rf"Software\Mozilla\NativeMessagingHosts\{APP_ID}"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            winreg.SetValueEx(key, "", 0, winreg.REG_SZ, str(written[0]))
        print(f"Registered HKCU\\{key_path} -> {written[0]}")

    for p in written:
        print(f"Installed native messaging manifest: {p}")


def uninstall() -> None:
    os_name = detect_os()
    strategy = get_platform_strategy(os_name)
    for target_dir in strategy.get_native_messaging_dirs():
        manifest_path = target_dir / f"{APP_ID}.json"
        if manifest_path.exists():
            manifest_path.unlink()
            print(f"Removed manifest: {manifest_path}")

    if os_name == "windows":
        import winreg  # type: ignore

        key_path = rf"Software\Mozilla\NativeMessagingHosts\{APP_ID}"
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key_path)
            print(f"Removed registry key: HKCU\\{key_path}")
        except FileNotFoundError:
            pass


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Install or uninstall the Zen Browser Companion native messaging host."
    )
    parser.add_argument("--uninstall", action="store_true", help="Remove installed manifests")
    args = parser.parse_args()
    if args.uninstall:
        uninstall()
    else:
        install()


if __name__ == "__main__":
    main()
