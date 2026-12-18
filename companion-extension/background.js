/* Zen Browser Companion Bridge — Firefox / Zen WebExtension background script */
"use strict";

const HOST_NAME = "com.chuan2984.zenbrowsercompanion";
let port = null;
let reconnectTimer = null;

async function handleRequest(msg) {
  const { id, action } = msg || {};
  try {
    switch (action) {
      case "ping":
        return { id, ok: true, version: "1.0.0" };

      case "list_tabs": {
        const windows = await browser.windows.getAll({
          populate: true,
          windowTypes: ["normal"]
        });
        const formatted = windows.map((win) => ({
          id: win.id,
          focused: Boolean(win.focused),
          incognito: Boolean(win.incognito),
          tabs: (win.tabs || []).map((tab) => ({
            id: tab.id,
            windowId: tab.windowId,
            index: tab.index,
            title: tab.title || "",
            url: tab.url || "",
            pinned: Boolean(tab.pinned),
            active: Boolean(tab.active),
            hidden: Boolean(tab.hidden),
            discarded: Boolean(tab.discarded),
            cookieStoreId: tab.cookieStoreId || "firefox-default"
          }))
        }));
        return { id, ok: true, windows: formatted };
      }

      case "select_tab": {
        const { tabId, windowId } = msg;
        if (typeof windowId === "number") {
          await browser.windows.update(windowId, { focused: true });
        }
        // Selecting a tab in Zen automatically switches to its Space via ZenSpaceManager.onLocationChange
        await browser.tabs.update(tabId, { active: true });
        return { id, ok: true };
      }

      case "close_tab": {
        const { tabId } = msg;
        await browser.tabs.remove(tabId);
        return { id, ok: true };
      }

      case "focus_window": {
        const { windowId } = msg;
        await browser.windows.update(windowId, { focused: true });
        return { id, ok: true };
      }

      default:
        return { id, ok: false, error: `Unknown action: ${action}` };
    }
  } catch (err) {
    return { id, ok: false, error: String(err && err.message ? err.message : err) };
  }
}

function connectNativeHost() {
  if (reconnectTimer) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }

  try {
    port = browser.runtime.connectNative(HOST_NAME);
  } catch (err) {
    scheduleReconnect();
    return;
  }

  port.onMessage.addListener(async (msg) => {
    const response = await handleRequest(msg);
    if (port) {
      try {
        port.postMessage(response);
      } catch (_) {
        // Port closed mid-request
      }
    }
  });

  port.onDisconnect.addListener(() => {
    port = null;
    scheduleReconnect();
  });
}

function scheduleReconnect() {
  if (!reconnectTimer) {
    reconnectTimer = setTimeout(connectNativeHost, 3000);
  }
}

connectNativeHost();
