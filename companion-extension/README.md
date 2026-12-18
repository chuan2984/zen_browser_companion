# Optional Companion Extension (Real-Time Bridge)

Zen Browser Companion works **out of the box without any extension** by reading Zen's local session files (`recovery.jsonlz4` and `zen-sessions.jsonlz4`) and using OS-specific automation strategies.

Installing this optional lightweight Firefox/Zen WebExtension + Native Messaging host unlocks:
- **0 ms real-time tab state** (sees newly opened tabs immediately instead of waiting for Firefox's ~15s sessionstore flush)
- **Exact tab switching by `tabId`** (no URL bar / clipboard flicker, handles duplicate URLs cleanly, and auto-switches Zen Spaces)
- **Silent background tab closing** (`⌥↩` closes the tab without switching focus to it)

## Security & Transport
- **macOS & Linux**: Communicates over a private per-user Unix domain socket (`0600` permissions inside a `0700` cache folder). No network ports are opened.
- **Windows**: Communicates over an ephemeral `127.0.0.1` loopback TCP port protected by a per-session 256-bit random token stored in a user-private metadata file.
- Zero external dependencies — pure Python 3 standard library.

## Setup

### 1. Install the Native Messaging Host
Works on macOS, Linux (native & Flatpak), and Windows:
```bash
python3 companion-extension/native-host/install_host.py
```

### 2. Load the Extension in Zen Browser
- **Temporary (quick test)**: Open `about:debugging#/runtime/this-firefox` in Zen → **Load Temporary Add-on…** → select `companion-extension/manifest.json`.
- **Permanent (Zen Twilight / unsigned allowed)**: Set `xpinstall.signatures.required` to `false` in `about:config`, zip the contents of `companion-extension/` (with `manifest.json` at the zip root) into `zen-companion-bridge.xpi`, and drag-and-drop it into `about:addons` (or sign it unlisted via Mozilla `web-ext sign`).

### Uninstall
```bash
python3 companion-extension/native-host/install_host.py --uninstall
```
