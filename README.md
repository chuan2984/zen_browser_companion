# <img src="workflow/icon.png" width="45" align="center" alt="Zen Browser Companion icon"> Zen Browser Companion

Search for tabs & Spaces in, and export sidebar bookmarks from, **Zen Browser** (supports both **Zen** and **Zen Twilight**).

Inspired by [Arc Browser Companion](https://github.com/April-June-August/Arc-Browser-Companion), built with a **cross-platform OS strategy architecture** (macOS, Linux, Windows), an **Alfred 5 workflow**, and an **optional real-time WebExtension bridge**.

---

## Highlights

1. **Instant Tab & Space Search**: Search across Spaces, Essentials, Pinned Tabs (including nested Zen Folders), and Unpinned Tabs with context-aware active-Space prioritization (`⭕️`).
2. **HTML Bookmark Export**: Export your entire Zen sidebar (Spaces, nested Folders, Essentials, Pinned & Unpinned tabs) to a standard Netscape Bookmark HTML file importable into any browser.
3. **Quit Confirmation**: Optional hotkey / CLI command showing live open window and tab counts before quitting Zen.
4. **Hybrid Architecture (Zero-Extension Default + Optional Real-Time Bridge)**:
   - **Works out of the box** with just the Alfred workflow — zero browser extensions and zero third-party Python dependencies (pure-Python `mozLz40` decoder reading `recovery.jsonlz4` & `zen-sessions.jsonlz4`).
   - **Optional Companion Extension** (`companion-extension/`) upgrades tab switching from URL-bar automation to direct `browser.tabs` control (~20 ms instant switching, 0 ms live tabs, and silent background tab closing).
5. **OS-Independent with Platform Strategies** (`workflow/scripts/platform_strategy.py`): Automatically detects **macOS**, **Linux** (X11 & Wayland, native & Flatpak/Snap), and **Windows**, selecting the right strategy for profile discovery, IPC transport, clipboard, window focus, tab/Space switching, and native dialogs.

---

## Features

- Search across multiple Zen windows, Spaces, and nested Folders
- Support for all Zen tab types: **Essentials**, **Pinned Tabs**, **Folder Tabs**, and **Unpinned Tabs**
- **Space navigation** support (empty query lists Spaces immediately)
- Context-aware ordering (active Space & its tabs prioritized on top with `⭕️`)
- Configurable **Tokenized** or **Substring** match mode with CJK & Japanese dakuten NFC normalization
- Optional result **caching** with configurable TTL and `⌘↩` cache flush
- Full **HTML bookmark export** preserving Spaces, nested Folders, Essentials, and Unpinned tabs
- Modifier shortcuts in Alfred:
  - `↩` Switch to tab or Space
  - `⌃↩` Copy URL
  - `⇧↩` Copy title
  - `⌥↩` Close tab
  - `⌘↩` Flush cache (when cache is enabled)
- **Quit confirmation** displaying open window & tab counts

---

## Quick Start

### macOS (Alfred 5 Workflow — Standalone, No Browser Extension Required)

1. Clone and build the `.alfredworkflow` package:
   ```bash
   git clone https://github.com/chuan2984/zen_browser_companion.git
   cd zen_browser_companion
   make workflow
   ```
2. Install it into Alfred:
   ```bash
   open dist/Zen-Browser-Companion.alfredworkflow
   ```
3. In Alfred's **Configure Workflow** dialog:
   - Choose a directory for **Back Up Tabs To** (e.g., `~/Downloads`).
   - Leave **Zen App** on **Auto-detect** (works with `Zen`, `Zen Browser`, and `Twilight`) and **Zen Profile Path** blank.
4. Grant **Alfred** Accessibility permission in **System Settings → Privacy & Security → Accessibility** (required for zero-extension Space and tab switching).

### Optional Upgrade: Instant (~20 ms) Tab Switching via Companion WebExtension

Unlike Arc, Zen (Firefox-based) does not expose an AppleScript API for tabs. Standalone mode switches tabs via Zen's URL bar (`⌘L` → `% <url>` → `↩`) and reads session files flushed every ~15s.

Installing the optional lightweight WebExtension removes both limitations:
- **~20 ms exact tab switching** via `browser.tabs.update()` (no URL-bar flash, handles duplicate URLs, auto-switches Spaces)
- **0 ms live tab discovery** (newly opened tabs appear immediately)
- **Silent background tab closing** (`⌥↩` closes tabs without switching focus)

Setup takes ~1 minute:
```bash
# 1. Build the extension package
make xpi

# 2. Register the native messaging host (macOS, Linux, Windows)
python3 companion-extension/native-host/install_host.py
```
Then load the extension in Zen:
- **Zen Twilight / unsigned allowed**: Open `about:config` → set `xpinstall.signatures.required` to `false` → open `about:addons` → drag-and-drop `dist/zen-companion-bridge.xpi`.
- **Quick temporary test**: Open `about:debugging#/runtime/this-firefox` → **Load Temporary Add-on…** → select `companion-extension/manifest.json`.

No Alfred changes are required — the workflow auto-detects the running bridge automatically. See [`companion-extension/README.md`](companion-extension/README.md) for details and uninstall steps.

---

## Cross-Platform CLI (macOS, Linux, Windows)

Every script in `workflow/scripts/` works directly as a standalone Python 3.8+ CLI tool with zero external packages — ready to plug into **Rofi**, **Wofi**, **Ulauncher**, **Flow Launcher**, or shell scripts:

```bash
# Search tabs & Spaces (plain text or Alfred JSON)
python3 workflow/scripts/list_tabs.py --format plain "github"
python3 workflow/scripts/list_tabs.py "github"

# Export Zen sidebar (Spaces, Folders, Essentials, Tabs) to Netscape HTML bookmarks
python3 workflow/scripts/backup.py -v -o ~/Downloads

# Show OS-native quit confirmation with open window & tab counts
python3 workflow/scripts/quit_confirm.py
```

---

## Platform Strategy Matrix

OS detection runs automatically via `platform_strategy.detect_os()` and dispatches to `MacOSStrategy`, `LinuxStrategy`, or `WindowsStrategy`:

| Concern | macOS (`MacOSStrategy`) | Linux (`LinuxStrategy`) | Windows (`WindowsStrategy`) |
|---|---|---|---|
| **Zen Profiles** | `~/Library/Application Support/zen` | `~/.zen`, `~/.config/zen`, Flatpak, Snap | `%APPDATA%\zen` |
| **Bridge IPC** | `0600` Unix domain socket | `0600` Unix domain socket | `127.0.0.1` TCP + 256-bit random token |
| **Window / App Focus** | `ps` + AppleScript / `System Events` | `hyprctl`, `swaymsg`, `wmctrl`, `xdotool` | PowerShell `AppActivate` |
| **Space Switch (Fallback)** | Zen `Spaces` menu bar click | `wtype` / `xdotool` workspace shortcut | PowerShell `SendKeys` workspace shortcut |
| **Tab Switch (Fallback)** | Clipboard-safe `⌘L` + `% <url>` | `wl-copy`/`xclip` + `Ctrl+L` `% <url>` | PowerShell clipboard + `Ctrl+L` `% <url>` |
| **Quit Confirmation Dialog** | Native `osascript` alert | `zenity` / `kdialog` / TTY fallback | Win32 `MessageBoxW` (`ctypes`) |
| **Native Messaging Install** | `~/Library/Application Support/Mozilla/NativeMessagingHosts` | `~/.mozilla/native-messaging-hosts` (+ Flatpak) | `HKCU\Software\Mozilla\NativeMessagingHosts` |

---

## Alfred Configuration

| Option | Description | Default |
|---|---|---|
| `Search Keyword` | Activation keyword for tab search | `zentabs` |
| `Include Essentials` | Include Zen Essentials | Enabled |
| `Include Pinned Tabs` | Include Pinned & Folder Tabs | Enabled |
| `Include Unpinned Tabs` | Include Unpinned Tabs | Enabled |
| `Include Spaces` | Show Spaces in results | Enabled |
| `Order of Tabs` | Natural sidebar order or alphabetical | As They Appear in Zen |
| `Match Mode` | Tokenized or Substring (great for CJK) | Tokenized |
| `Zen App` | Auto-detect, Zen, Zen Browser, or Twilight | Auto-detect |
| `Zen Profile Path` | Optional explicit profile directory | Auto-detect |
| `Use Cache` | Cache static tab data for faster searches | Disabled |
| `Delete Cache After (min)` | Cache lifespan | `10` |
| `Backup Keyword` | Activation keyword for HTML export | `backupzen` |
| `Back Up Tabs To` | Directory for HTML exports | User-defined |

---

## Usage

- Type `zentabs` (or press your configured search hotkey) to list Spaces and search open/pinned/essential tabs. Press `↩` to jump straight to the tab or Space.
- Type `backupzen` to export all Spaces, nested Folders, Essentials, Pinned and Unpinned tabs into a timestamped Netscape Bookmark `.html` file, with a **Show in Finder** prompt.
- Press your configured **Quit Zen** hotkey while Zen is focused to see an open window & tab count confirmation dialog before quitting.

---

## Development & Tests

```bash
make test      # Run unit test suite (pure Python stdlib unittest)
make workflow  # Package dist/Zen-Browser-Companion.alfredworkflow
make xpi       # Package dist/zen-companion-bridge.xpi
make clean     # Remove build artifacts and __pycache__
```

---

## Privacy

All operations run 100% locally on your machine. Zen session files (`recovery.jsonlz4` / `zen-sessions.jsonlz4`) are read locally in Python, and the optional companion extension communicates exclusively over a private local socket/loopback transport. No data ever leaves your computer.

## Credits

- Inspired by [Arc Browser Companion](https://github.com/April-June-August/Arc-Browser-Companion) by May June July (MIT License).
- HTML export workflow inspired by [arc-export](https://github.com/ivnvxd/arc-export).

## License

MIT License — see [LICENSE](LICENSE).
