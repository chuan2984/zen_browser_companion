# <img src="workflow/icon.png" width="45" align="center" alt="Zen Browser Companion icon"> Zen Browser Companion

Search for tabs & Spaces in, and export sidebar bookmarks from, **Zen Browser** (supports both **Zen** and **Zen Twilight**).

Inspired by [Arc Browser Companion](https://github.com/April-June-August/Arc-Browser-Companion), built with a **cross-platform OS strategy architecture** (macOS, Linux, Windows), an **Alfred 5 workflow**, and an **optional real-time WebExtension bridge**.

## Highlights

1. **Instant Tab & Space Search**: Search across Spaces, Essentials, Pinned Tabs (including nested Zen Folders), and Unpinned Tabs with context-aware active-Space prioritization (`⭕️`).
2. **HTML Bookmark Export**: Export your entire Zen sidebar (Spaces, nested Folders, Essentials, Pinned & Unpinned tabs) to a standard Netscape Bookmark HTML file importable into any browser.
3. **Quit Confirmation**: Optional hotkey / CLI command showing live open window and tab counts before quitting Zen.
4. **Hybrid Architecture (Zero-Extension + Optional Real-Time Bridge)**:
   - **Works out of the box** with zero browser extensions and zero third-party Python dependencies (pure-Python `mozLz40` decoder reading `recovery.jsonlz4` & `zen-sessions.jsonlz4`).
   - **Optional Companion Extension** (`companion-extension/`) upgrades to 0 ms live tab state, exact tab-ID switching, and silent background tab closing.
5. **OS-Independent with Platform Strategies** (`workflow/scripts/platform_strategy.py`): Automatically detects **macOS**, **Linux** (X11 & Wayland, native & Flatpak/Snap), and **Windows**, selecting the right strategy for profile discovery, IPC transport, clipboard, window focus, tab/Space switching, and native dialogs.

## Features

- Search across multiple Zen windows, Spaces, and nested Folders
- Support for all Zen tab types: **Essentials**, **Pinned Tabs**, **Folder Tabs**, and **Unpinned Tabs**
- **Space navigation** support (empty query lists Spaces immediately)
- Context-aware ordering (active Space & its tabs prioritized with `⭕️`)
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

## Installation

### macOS (Alfred 5 Workflow)

1. Build the `.alfredworkflow` package (or download from Releases):
   ```bash
   make workflow
   ```
2. Double-click `dist/Zen-Browser-Companion.alfredworkflow` to install in Alfred 5.
3. For zero-extension Space & Tab switching on macOS, grant **Alfred** Accessibility permission in **System Settings → Privacy & Security → Accessibility**.
4. *(Optional)* Install the [Companion Extension](companion-extension/README.md) for 0 ms live tab tracking and silent background tab closing.

### Cross-Platform CLI (macOS, Linux, Windows)

All scripts in `workflow/scripts/` work directly as standalone Python 3.8+ CLI tools with zero pip dependencies (easily hooked into **Rofi**, **Wofi**, **Ulauncher**, **Flow Launcher**, or shell scripts):

```bash
# Search tabs & Spaces (plain text or Alfred JSON)
python3 workflow/scripts/list_tabs.py --format plain "github"
python3 workflow/scripts/list_tabs.py "github"

# Export Zen sidebar (Spaces, Folders, Essentials, Tabs) to Netscape HTML bookmarks
python3 workflow/scripts/backup.py -v -o ~/Downloads

# Show OS-native quit confirmation with open window & tab counts
python3 workflow/scripts/quit_confirm.py
```

## Platform Strategy Matrix

OS detection runs automatically via `platform_strategy.detect_os()` and dispatches to `MacOSStrategy`, `LinuxStrategy`, or `WindowsStrategy`:

| Concern | macOS (`MacOSStrategy`) | Linux (`LinuxStrategy`) | Windows (`WindowsStrategy`) |
|---|---|---|---|
| **Zen Profiles** | `~/Library/Application Support/zen` | `~/.zen`, `~/.config/zen`, Flatpak, Snap | `%APPDATA%\zen` |
| **Bridge IPC** | `0600` Unix domain socket | `0600` Unix domain socket | `127.0.0.1` TCP + 256-bit random token |
| **Window / App Focus** | AppleScript / `System Events` | `hyprctl`, `swaymsg`, `wmctrl`, `xdotool` | PowerShell `AppActivate` |
| **Space Switch (Fallback)** | Zen `Spaces` menu bar click | `wtype` / `xdotool` workspace shortcut | PowerShell `SendKeys` workspace shortcut |
| **Tab Switch (Fallback)** | Clipboard-safe `⌘L` + `% <url>` | `wl-copy`/`xclip` + `Ctrl+L` `% <url>` | PowerShell clipboard + `Ctrl+L` `% <url>` |
| **Quit Confirmation Dialog** | Native `osascript` alert | `zenity` / `kdialog` / TTY fallback | Win32 `MessageBoxW` (`ctypes`) |
| **Native Messaging Install** | `~/Library/Application Support/Mozilla/NativeMessagingHosts` | `~/.mozilla/native-messaging-hosts` (+ Flatpak) | `HKCU\Software\Mozilla\NativeMessagingHosts` |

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

## Development & Tests

```bash
make test      # Run unit test suite (pure Python unittest)
make workflow  # Package dist/Zen-Browser-Companion.alfredworkflow
make xpi       # Package dist/zen-companion-bridge.xpi
```

## Privacy

All operations run 100% locally on your machine. Zen session files (`recovery.jsonlz4` / `zen-sessions.jsonlz4`) are read locally in Python, and the optional companion extension communicates exclusively over a private local socket/loopback transport. No data ever leaves your computer.

## Credits

- Inspired by [Arc Browser Companion](https://github.com/April-June-August/Arc-Browser-Companion) by May June July (MIT License).
- HTML export workflow inspired by [arc-export](https://github.com/ivnvxd/arc-export).

## License

MIT License — see [LICENSE](LICENSE).
