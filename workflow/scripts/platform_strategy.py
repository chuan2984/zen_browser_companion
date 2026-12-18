#!/usr/bin/env python3
"""Cross-platform OS detection and platform-specific strategies for Zen Browser Companion."""

from __future__ import annotations

import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


APP_ID = "com.chuan2984.zenbrowsercompanion"
EXTENSION_ID = "zen-browser-companion@chuan2984.github.io"


def detect_os(platform_override: Optional[str] = None) -> str:
    """Return normalized OS identifier: 'macos', 'linux', or 'windows'."""
    plat = (platform_override or sys.platform).lower()
    if plat.startswith("darwin") or plat == "macos":
        return "macos"
    if plat.startswith("win") or plat in ("cygwin", "msys"):
        return "windows"
    if plat.startswith("linux"):
        return "linux"
    # Fallback via platform.system()
    sys_name = platform.system().lower()
    if sys_name == "darwin":
        return "macos"
    if sys_name == "windows":
        return "windows"
    return "linux"


class PlatformStrategy(ABC):
    """Abstract base strategy encapsulating OS-specific Zen Browser operations."""

    name: str = "generic"

    @abstractmethod
    def get_zen_data_dirs(self) -> List[Path]:
        """Return candidate Zen Browser user data directories containing profiles.ini."""

    @abstractmethod
    def get_default_cache_dir(self) -> Path:
        """Return default user cache directory when no launcher override is set."""

    def get_cache_dir(self) -> Path:
        """Return active cache directory (respecting Alfred or XDG overrides)."""
        env_dir = os.environ.get("alfred_workflow_cache") or os.environ.get(
            "ZEN_COMPANION_CACHE_DIR"
        )
        if env_dir:
            return Path(env_dir).expanduser()
        return self.get_default_cache_dir()

    def get_bridge_dir(self) -> Path:
        """Return private per-user runtime directory for the companion bridge."""
        env_dir = os.environ.get("ZEN_COMPANION_BRIDGE_DIR")
        if env_dir:
            return Path(env_dir).expanduser()
        return self.get_default_cache_dir()

    def uses_unix_socket(self) -> bool:
        """POSIX platforms use Unix domain sockets; Windows uses authenticated loopback TCP."""
        return hasattr(socket, "AF_UNIX") and self.name != "windows"

    def get_bridge_socket_path(self) -> Path:
        return self.get_bridge_dir() / "bridge.sock"

    def get_bridge_tcp_meta_path(self) -> Path:
        return self.get_bridge_dir() / "bridge.json"

    @abstractmethod
    def detect_zen_app(self, preferred: str = "auto") -> Optional[str]:
        """Detect the installed or running Zen Browser application name/command."""

    @abstractmethod
    def is_zen_running(self, app_name: Optional[str] = None) -> bool:
        """Check whether Zen Browser is currently running."""

    @abstractmethod
    def launch_zen(self, app_name: Optional[str] = None) -> bool:
        """Launch Zen Browser without blocking."""

    @abstractmethod
    def activate_zen(self, app_name: Optional[str] = None) -> bool:
        """Bring Zen Browser to the foreground."""

    @abstractmethod
    def focus_window(self, window_index: int, app_name: Optional[str] = None) -> bool:
        """Focus the specified Zen window by index (0 = frontmost)."""

    @abstractmethod
    def switch_space_fallback(
        self,
        space_name: str,
        space_index: int,
        active_space_name: str,
        window_index: int = 0,
        app_name: Optional[str] = None,
    ) -> bool:
        """Switch to a Zen Space without the companion extension."""

    @abstractmethod
    def switch_tab_fallback(
        self,
        url: str,
        title: str = "",
        window_index: int = 0,
        close_after: bool = False,
        app_name: Optional[str] = None,
    ) -> bool:
        """Switch to (and optionally close) a Zen tab without the companion extension."""

    @abstractmethod
    def show_quit_dialog(
        self, window_count: int, tab_count: int, app_name: Optional[str] = None
    ) -> bool:
        """Show a confirmation dialog with window/tab counts. Returns True if user confirms quit."""

    @abstractmethod
    def quit_zen(self, app_name: Optional[str] = None) -> bool:
        """Gracefully quit Zen Browser."""

    @abstractmethod
    def get_clipboard(self) -> Optional[str]:
        """Read current text clipboard contents (best-effort)."""

    @abstractmethod
    def set_clipboard(self, text: str) -> bool:
        """Write text to clipboard (best-effort)."""

    @abstractmethod
    def get_native_messaging_dirs(self) -> List[Path]:
        """Return directories where Firefox/Zen native messaging host manifests live."""


def _escape_applescript(text: str) -> str:
    return text.replace("\\", "\\\\").replace('"', '\\"')


class MacOSStrategy(PlatformStrategy):
    name = "macos"

    APP_CANDIDATES = ("Zen", "Zen Browser", "Twilight")

    def get_zen_data_dirs(self) -> List[Path]:
        base = Path.home() / "Library" / "Application Support"
        return [base / "zen", base / "Zen"]

    def get_default_cache_dir(self) -> Path:
        return Path.home() / "Library" / "Caches" / APP_ID

    def _running_apps(self) -> List[str]:
        """Fast process scan via `ps` (~30ms) instead of slow System Events AppleScript (~150ms)."""
        try:
            proc = subprocess.run(
                ["/bin/ps", "-axo", "comm"],
                capture_output=True,
                text=True,
                timeout=2,
            )
            if proc.returncode == 0:
                found: List[str] = []
                out = proc.stdout
                for candidate in self.APP_CANDIDATES:
                    if f"/{candidate}.app/" in out:
                        found.append(candidate)
                return found
        except Exception:
            pass
        return []

    def _app_bundle_exists(self, app_name: str) -> bool:
        for root in (Path("/Applications"), Path.home() / "Applications"):
            if (root / f"{app_name}.app").exists():
                return True
        return False

    def detect_zen_app(self, preferred: str = "auto") -> Optional[str]:
        if preferred and preferred.lower() != "auto":
            return preferred
        running = self._running_apps()
        for candidate in self.APP_CANDIDATES:
            if candidate in running:
                return candidate
        for candidate in self.APP_CANDIDATES:
            if self._app_bundle_exists(candidate):
                return candidate
        return None

    def is_zen_running(self, app_name: Optional[str] = None) -> bool:
        running = self._running_apps()
        if app_name:
            return app_name in running
        return any(c in running for c in self.APP_CANDIDATES)

    def launch_zen(self, app_name: Optional[str] = None) -> bool:
        target = app_name or self.detect_zen_app()
        if not target:
            return False
        if self.is_zen_running(target):
            return True
        try:
            subprocess.run(
                ["/usr/bin/open", "-g", "-a", target],
                check=False,
                capture_output=True,
                timeout=5,
            )
            return True
        except Exception:
            return False

    def activate_zen(self, app_name: Optional[str] = None) -> bool:
        target = app_name or self.detect_zen_app()
        if not target:
            return False
        script = f'tell application "{_escape_applescript(target)}" to activate'
        res = subprocess.run(
            ["/usr/bin/osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return res.returncode == 0

    def focus_window(self, window_index: int, app_name: Optional[str] = None) -> bool:
        target = app_name or self.detect_zen_app()
        if not target:
            return False
        ax_idx = window_index + 1  # AppleScript is 1-based
        escaped = _escape_applescript(target)
        script = f'''
tell application "System Events"
    tell process "{escaped}"
        if (count of windows) >= {ax_idx} then
            perform action "AXRaise" of window {ax_idx}
        end if
    end tell
end tell
'''
        res = subprocess.run(
            ["/usr/bin/osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=5,
        )
        return res.returncode == 0

    def switch_space_fallback(
        self,
        space_name: str,
        space_index: int,
        active_space_name: str,
        window_index: int = 0,
        app_name: Optional[str] = None,
    ) -> bool:
        target = app_name or self.detect_zen_app()
        if not target:
            return False
        if active_space_name and active_space_name == space_name:
            if window_index > 0:
                self.activate_zen(target)
                self.focus_window(window_index, target)
            else:
                self.activate_zen(target)
            return True

        escaped_app = _escape_applescript(target)
        escaped_space = _escape_applescript(space_name)
        raise_snippet = (
            f'\n        if (count of windows) >= {window_index + 1} then perform action "AXRaise" of window {window_index + 1}'
            if window_index > 0
            else ""
        )
        # Single osascript call: activate + raise window + click Spaces menu item
        script = f'''
tell application "{escaped_app}" to activate
tell application "System Events"
    tell process "{escaped_app}"
        set frontmost to true{raise_snippet}
        set spacesMenuItem to missing value
        repeat with mbi in menu bar items of menu bar 1
            if name of mbi is "Spaces" or name of mbi is "Workspaces" then
                set spacesMenuItem to mbi
                exit repeat
            end if
        end repeat
        if spacesMenuItem is missing value then
            error "Spaces menu not found in Zen menu bar"
        end if
        click spacesMenuItem
        delay 0.04
        set foundItem to missing value
        repeat with mi in menu items of menu 1 of spacesMenuItem
            try
                if name of mi is "{escaped_space}" then
                    set foundItem to mi
                    exit repeat
                end if
            end try
        end repeat
        if foundItem is not missing value then
            click foundItem
            return "switched"
        else
            key code 53 -- Escape (space is already active)
            return "already_active"
        end if
    end tell
end tell
'''
        res = subprocess.run(
            ["/usr/bin/osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=8,
        )
        return res.returncode == 0

    def switch_tab_fallback(
        self,
        url: str,
        title: str = "",
        window_index: int = 0,
        close_after: bool = False,
        app_name: Optional[str] = None,
    ) -> bool:
        target = app_name or self.detect_zen_app()
        if not target:
            return False

        prev_clip = self.get_clipboard()
        # Firefox/Zen URL bar '%' prefix filters exclusively to open tabs ("Switch to Tab").
        # Using clipboard paste avoids IME / non-Latin keyboard layout corruption.
        query = f"% {url}" if url else f"% {title}"
        self.set_clipboard(query)

        escaped_app = _escape_applescript(target)
        raise_snippet = (
            f'\n        if (count of windows) >= {window_index + 1} then perform action "AXRaise" of window {window_index + 1}'
            if window_index > 0
            else ""
        )
        close_snippet = (
            '\n        delay 0.12\n        keystroke "w" using {command down}' if close_after else ""
        )
        # Single osascript call: activate + raise window + focus URL bar + paste + select top Switch-to-Tab result
        script = f'''
tell application "{escaped_app}" to activate
tell application "System Events"
    tell process "{escaped_app}"
        set frontmost to true{raise_snippet}
        delay 0.03
        keystroke "l" using {{command down}}
        delay 0.03
        keystroke "v" using {{command down}}
        delay 0.12
        key code 125 -- Down arrow selects the top Switch-to-Tab result
        delay 0.02
        key code 36 -- Return{close_snippet}
    end tell
end tell
'''
        res = subprocess.run(
            ["/usr/bin/osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=10,
        )
        # Restore clipboard asynchronously so tab switching doesn't block on cleanup
        if prev_clip is not None:
            try:
                restore = subprocess.Popen(
                    ["/bin/sh", "-c", "sleep 0.15 && /usr/bin/pbcopy"],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                if restore.stdin:
                    restore.stdin.write(prev_clip.encode("utf-8"))
                    restore.stdin.close()
            except Exception:
                self.set_clipboard(prev_clip)
        return res.returncode == 0

    def show_quit_dialog(
        self, window_count: int, tab_count: int, app_name: Optional[str] = None
    ) -> bool:
        target = app_name or self.detect_zen_app() or "Zen"
        w_label = "window" if window_count == 1 else "windows"
        t_label = "tab" if tab_count == 1 else "tabs"
        msg = f"{window_count} {w_label} containing {tab_count} {t_label}."
        escaped_app = _escape_applescript(target)
        escaped_msg = _escape_applescript(msg)
        script = f'''
tell application "{escaped_app}"
    display alert "Are you sure you want to quit {escaped_app}?" message "{escaped_msg}" buttons {{"Cancel", "Quit"}} giving up after 60
    return button returned of result
end tell
'''
        res = subprocess.run(
            ["/usr/bin/osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=65,
        )
        return res.returncode == 0 and res.stdout.strip() == "Quit"

    def quit_zen(self, app_name: Optional[str] = None) -> bool:
        target = app_name or self.detect_zen_app()
        if not target:
            return False
        script = f'tell application "{_escape_applescript(target)}" to quit'
        res = subprocess.run(
            ["/usr/bin/osascript", "-e", script],
            capture_output=True,
            text=True,
            timeout=10,
        )
        return res.returncode == 0

    def get_clipboard(self) -> Optional[str]:
        try:
            res = subprocess.run(["/usr/bin/pbpaste"], capture_output=True, text=True, timeout=2)
            return res.stdout if res.returncode == 0 else None
        except Exception:
            return None

    def set_clipboard(self, text: str) -> bool:
        try:
            res = subprocess.run(
                ["/usr/bin/pbcopy"], input=text, text=True, capture_output=True, timeout=2
            )
            return res.returncode == 0
        except Exception:
            return False

    def get_native_messaging_dirs(self) -> List[Path]:
        return [
            Path.home()
            / "Library"
            / "Application Support"
            / "Mozilla"
            / "NativeMessagingHosts"
        ]


class LinuxStrategy(PlatformStrategy):
    name = "linux"

    BIN_CANDIDATES = ("zen-browser", "zen", "zen-twilight")

    def get_zen_data_dirs(self) -> List[Path]:
        home = Path.home()
        return [
            home / ".zen",
            home / ".config" / "zen",
            home / ".var" / "app" / "app.zen_browser.zen" / ".zen",
            home / ".var" / "app" / "io.github.zen_browser.zen" / ".zen",
            home / "snap" / "zen-browser" / "common" / ".zen",
        ]

    def get_default_cache_dir(self) -> Path:
        xdg = os.environ.get("XDG_CACHE_HOME")
        base = Path(xdg).expanduser() if xdg else Path.home() / ".cache"
        return base / "zen-browser-companion"

    def _is_wayland(self) -> bool:
        return bool(os.environ.get("WAYLAND_DISPLAY")) or (
            os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland"
        )

    def detect_zen_app(self, preferred: str = "auto") -> Optional[str]:
        if preferred and preferred.lower() != "auto":
            return preferred
        for binary in self.BIN_CANDIDATES:
            if shutil.which(binary):
                return binary
        if shutil.which("flatpak"):
            for app_id in ("app.zen_browser.zen", "io.github.zen_browser.zen"):
                res = subprocess.run(
                    ["flatpak", "info", app_id], capture_output=True, timeout=3
                )
                if res.returncode == 0:
                    return f"flatpak:{app_id}"
        return None

    def is_zen_running(self, app_name: Optional[str] = None) -> bool:
        try:
            res = subprocess.run(
                ["pgrep", "-f", "zen-bin|zen-browser|/zen($| )"],
                capture_output=True,
                timeout=2,
            )
            return res.returncode == 0
        except Exception:
            return False

    def launch_zen(self, app_name: Optional[str] = None) -> bool:
        target = app_name or self.detect_zen_app()
        if not target:
            return False
        if self.is_zen_running(target):
            return True
        cmd = (
            ["flatpak", "run", target.split(":", 1)[1]]
            if target.startswith("flatpak:")
            else [target]
        )
        try:
            subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return True
        except Exception:
            return False

    def activate_zen(self, app_name: Optional[str] = None) -> bool:
        # Try Wayland compositors first, then X11 tools
        if shutil.which("hyprctl") and os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
            res = subprocess.run(
                ["hyprctl", "dispatch", "focuswindow", "class:zen"],
                capture_output=True,
                timeout=3,
            )
            if res.returncode == 0:
                return True
        if shutil.which("swaymsg") and os.environ.get("SWAYSOCK"):
            res = subprocess.run(
                ["swaymsg", '[app_id="zen.*"] focus'],
                capture_output=True,
                timeout=3,
            )
            if res.returncode == 0:
                return True
        if shutil.which("wmctrl"):
            for pattern in ("Zen Browser", "Zen Twilight", "Zen"):
                res = subprocess.run(
                    ["wmctrl", "-a", pattern], capture_output=True, timeout=3
                )
                if res.returncode == 0:
                    return True
        if shutil.which("xdotool"):
            res = subprocess.run(
                ["xdotool", "search", "--class", "zen", "windowactivate"],
                capture_output=True,
                timeout=3,
            )
            if res.returncode == 0:
                return True
        return False

    def focus_window(self, window_index: int, app_name: Optional[str] = None) -> bool:
        if shutil.which("xdotool"):
            res = subprocess.run(
                ["xdotool", "search", "--class", "zen"],
                capture_output=True,
                text=True,
                timeout=3,
            )
            wids = [w.strip() for w in res.stdout.splitlines() if w.strip()]
            if 0 <= window_index < len(wids):
                subprocess.run(
                    ["xdotool", "windowactivate", wids[window_index]],
                    capture_output=True,
                    timeout=3,
                )
                return True
        return self.activate_zen(app_name)

    def _send_keys_linux(self, combos: List[str]) -> bool:
        if self._is_wayland() and shutil.which("wtype"):
            for combo in combos:
                if combo == "ctrl+l":
                    subprocess.run(["wtype", "-M", "ctrl", "-k", "l", "-m", "ctrl"], timeout=2)
                elif combo == "ctrl+v":
                    subprocess.run(["wtype", "-M", "ctrl", "-k", "v", "-m", "ctrl"], timeout=2)
                elif combo == "ctrl+w":
                    subprocess.run(["wtype", "-M", "ctrl", "-k", "w", "-m", "ctrl"], timeout=2)
                elif combo == "Down":
                    subprocess.run(["wtype", "-k", "Down"], timeout=2)
                elif combo == "Return":
                    subprocess.run(["wtype", "-k", "Return"], timeout=2)
                elif combo.startswith("alt+"):
                    digit = combo.split("+", 1)[1]
                    subprocess.run(["wtype", "-M", "alt", "-k", digit, "-m", "alt"], timeout=2)
                time.sleep(0.12)
            return True
        if shutil.which("xdotool"):
            for combo in combos:
                subprocess.run(["xdotool", "key", "--clearmodifiers", combo], timeout=2)
                time.sleep(0.12)
            return True
        return False

    def switch_space_fallback(
        self,
        space_name: str,
        space_index: int,
        active_space_name: str,
        window_index: int = 0,
        app_name: Optional[str] = None,
    ) -> bool:
        self.focus_window(window_index, app_name)
        if active_space_name and active_space_name == space_name:
            return True
        # Zen supports 1-based workspace switch shortcuts when configured; fallback via Alt+digit (1..9)
        if 0 <= space_index < 9:
            return self._send_keys_linux([f"alt+{space_index + 1}"])
        return False

    def switch_tab_fallback(
        self,
        url: str,
        title: str = "",
        window_index: int = 0,
        close_after: bool = False,
        app_name: Optional[str] = None,
    ) -> bool:
        self.focus_window(window_index, app_name)
        prev_clip = self.get_clipboard()
        query = f"% {url}" if url else f"% {title}"
        self.set_clipboard(query)
        try:
            keys = ["ctrl+l", "ctrl+v", "Down", "Return"]
            if close_after:
                keys.append("ctrl+w")
            return self._send_keys_linux(keys)
        finally:
            if prev_clip is not None:
                time.sleep(0.1)
                self.set_clipboard(prev_clip)

    def show_quit_dialog(
        self, window_count: int, tab_count: int, app_name: Optional[str] = None
    ) -> bool:
        w_label = "window" if window_count == 1 else "windows"
        t_label = "tab" if tab_count == 1 else "tabs"
        msg = f"Are you sure you want to quit Zen?\n\n{window_count} {w_label} containing {tab_count} {t_label}."
        if shutil.which("zenity"):
            res = subprocess.run(
                ["zenity", "--question", "--title=Quit Zen", f"--text={msg}", "--ok-label=Quit", "--cancel-label=Cancel"],
                timeout=65,
            )
            return res.returncode == 0
        if shutil.which("kdialog"):
            res = subprocess.run(
                ["kdialog", "--title", "Quit Zen", "--yesno", msg],
                timeout=65,
            )
            return res.returncode == 0
        # Non-GUI terminal fallback
        if sys.stdin.isatty():
            ans = input(f"{msg} [y/N]: ").strip().lower()
            return ans in ("y", "yes")
        return False

    def quit_zen(self, app_name: Optional[str] = None) -> bool:
        res = subprocess.run(
            ["pkill", "-TERM", "-f", "zen-bin|zen-browser"],
            capture_output=True,
            timeout=5,
        )
        return res.returncode == 0

    def get_clipboard(self) -> Optional[str]:
        cmds = (
            [["wl-paste", "--no-newline"]]
            if self._is_wayland()
            else [["xclip", "-selection", "clipboard", "-o"], ["xsel", "--clipboard", "--output"]]
        )
        for cmd in cmds:
            if shutil.which(cmd[0]):
                try:
                    res = subprocess.run(cmd, capture_output=True, text=True, timeout=2)
                    if res.returncode == 0:
                        return res.stdout
                except Exception:
                    pass
        return None

    def set_clipboard(self, text: str) -> bool:
        cmds = (
            [["wl-copy"]]
            if self._is_wayland()
            else [["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"]]
        )
        for cmd in cmds:
            if shutil.which(cmd[0]):
                try:
                    res = subprocess.run(cmd, input=text, text=True, capture_output=True, timeout=2)
                    if res.returncode == 0:
                        return True
                except Exception:
                    pass
        return False

    def get_native_messaging_dirs(self) -> List[Path]:
        home = Path.home()
        dirs = [home / ".mozilla" / "native-messaging-hosts"]
        flatpak_dir = home / ".var" / "app" / "app.zen_browser.zen" / ".mozilla" / "native-messaging-hosts"
        if (home / ".var" / "app" / "app.zen_browser.zen").exists():
            dirs.append(flatpak_dir)
        return dirs


class WindowsStrategy(PlatformStrategy):
    name = "windows"

    def get_zen_data_dirs(self) -> List[Path]:
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return [base / "zen", base / "Zen"]

    def get_default_cache_dir(self) -> Path:
        local = os.environ.get("LOCALAPPDATA")
        base = Path(local) if local else Path.home() / "AppData" / "Local"
        return base / "ZenBrowserCompanion" / "Cache"

    def detect_zen_app(self, preferred: str = "auto") -> Optional[str]:
        if preferred and preferred.lower() != "auto":
            return preferred
        candidates = []
        for env_key in ("PROGRAMFILES", "LOCALAPPDATA", "PROGRAMFILES(X86)"):
            root = os.environ.get(env_key)
            if root:
                candidates.extend(
                    [
                        Path(root) / "Zen Browser" / "zen.exe",
                        Path(root) / "Zen Twilight" / "zen.exe",
                        Path(root) / "Twilight" / "zen.exe",
                    ]
                )
        for path in candidates:
            if path.exists():
                return str(path)
        for exe in ("zen.exe", "twilight.exe"):
            found = shutil.which(exe)
            if found:
                return found
        return None

    def is_zen_running(self, app_name: Optional[str] = None) -> bool:
        try:
            res = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq zen.exe", "/NH"],
                capture_output=True,
                text=True,
                timeout=3,
            )
            return "zen.exe" in res.stdout.lower()
        except Exception:
            return False

    def launch_zen(self, app_name: Optional[str] = None) -> bool:
        target = app_name or self.detect_zen_app()
        if not target:
            return False
        if self.is_zen_running(target):
            return True
        try:
            subprocess.Popen([target], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except Exception:
            return False

    def _run_powershell(self, script: str, timeout: int = 8) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            timeout=timeout,
        )

    def activate_zen(self, app_name: Optional[str] = None) -> bool:
        ps = (
            "$wshell = New-Object -ComObject wscript.shell; "
            "$p = Get-Process -Name zen -ErrorAction SilentlyContinue | "
            "Where-Object { $_.MainWindowHandle -ne 0 } | Select-Object -First 1; "
            "if ($p) { $wshell.AppActivate($p.Id) | Out-Null; exit 0 } else { exit 1 }"
        )
        return self._run_powershell(ps).returncode == 0

    def focus_window(self, window_index: int, app_name: Optional[str] = None) -> bool:
        ps = (
            "$wshell = New-Object -ComObject wscript.shell; "
            "$procs = @(Get-Process -Name zen -ErrorAction SilentlyContinue | "
            "Where-Object { $_.MainWindowHandle -ne 0 }); "
            f"if ($procs.Count -gt {window_index}) {{ $wshell.AppActivate($procs[{window_index}].Id) | Out-Null; exit 0 }} "
            "elseif ($procs.Count -gt 0) { $wshell.AppActivate($procs[0].Id) | Out-Null; exit 0 } else { exit 1 }"
        )
        return self._run_powershell(ps).returncode == 0

    def switch_space_fallback(
        self,
        space_name: str,
        space_index: int,
        active_space_name: str,
        window_index: int = 0,
        app_name: Optional[str] = None,
    ) -> bool:
        self.focus_window(window_index, app_name)
        if active_space_name and active_space_name == space_name:
            return True
        if 0 <= space_index < 9:
            ps = (
                "$wshell = New-Object -ComObject wscript.shell; "
                "Start-Sleep -Milliseconds 100; "
                f"$wshell.SendKeys('%{space_index + 1}')"
            )
            return self._run_powershell(ps).returncode == 0
        return False

    def switch_tab_fallback(
        self,
        url: str,
        title: str = "",
        window_index: int = 0,
        close_after: bool = False,
        app_name: Optional[str] = None,
    ) -> bool:
        self.focus_window(window_index, app_name)
        prev_clip = self.get_clipboard()
        query = f"% {url}" if url else f"% {title}"
        self.set_clipboard(query)
        close_cmd = "; Start-Sleep -Milliseconds 200; $wshell.SendKeys('^w')" if close_after else ""
        ps = (
            "$wshell = New-Object -ComObject wscript.shell; "
            "Start-Sleep -Milliseconds 100; "
            "$wshell.SendKeys('^l'); Start-Sleep -Milliseconds 100; "
            "$wshell.SendKeys('^v'); Start-Sleep -Milliseconds 250; "
            "$wshell.SendKeys('{DOWN}'); Start-Sleep -Milliseconds 60; "
            f"$wshell.SendKeys('{{ENTER}}'){close_cmd}"
        )
        try:
            return self._run_powershell(ps, timeout=10).returncode == 0
        finally:
            if prev_clip is not None:
                time.sleep(0.1)
                self.set_clipboard(prev_clip)

    def show_quit_dialog(
        self, window_count: int, tab_count: int, app_name: Optional[str] = None
    ) -> bool:
        w_label = "window" if window_count == 1 else "windows"
        t_label = "tab" if tab_count == 1 else "tabs"
        msg = f"Are you sure you want to quit Zen?\n\n{window_count} {w_label} containing {tab_count} {t_label}."
        try:
            import ctypes

            MB_OKCANCEL = 0x01
            MB_ICONQUESTION = 0x20
            IDOK = 1
            result = ctypes.windll.user32.MessageBoxW(
                0, msg, "Quit Zen Browser", MB_OKCANCEL | MB_ICONQUESTION
            )
            return result == IDOK
        except Exception:
            return False

    def quit_zen(self, app_name: Optional[str] = None) -> bool:
        ps = "Get-Process -Name zen -ErrorAction SilentlyContinue | ForEach-Object { $_.CloseMainWindow() | Out-Null }"
        return self._run_powershell(ps).returncode == 0

    def get_clipboard(self) -> Optional[str]:
        res = self._run_powershell("Get-Clipboard -Raw")
        return res.stdout if res.returncode == 0 else None

    def set_clipboard(self, text: str) -> bool:
        encoded = json.dumps(text)
        res = self._run_powershell(f"Set-Clipboard -Value ({encoded} | ConvertFrom-Json)")
        return res.returncode == 0

    def get_native_messaging_dirs(self) -> List[Path]:
        return [self.get_default_cache_dir().parent / "NativeMessagingHosts"]


def get_platform_strategy(platform_override: Optional[str] = None) -> PlatformStrategy:
    """Factory returning the PlatformStrategy for the detected (or overridden) OS."""
    os_name = detect_os(platform_override)
    if os_name == "macos":
        return MacOSStrategy()
    if os_name == "windows":
        return WindowsStrategy()
    return LinuxStrategy()
