#!/usr/bin/env python3
"""
Cross-platform Native Messaging Host for Zen Browser Companion.

- macOS & Linux: listens on a per-user 0600 Unix domain socket (bridge.sock)
- Windows: listens on 127.0.0.1 ephemeral TCP port with a per-session secret token (bridge.json)
"""

from __future__ import annotations

import atexit
import json
import os
import secrets
import socket
import struct
import sys
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

# Ensure we can import platform_strategy when invoked directly by Zen/Firefox
REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS_DIR = REPO_ROOT / "workflow" / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from platform_strategy import get_platform_strategy


class NativeBridgeServer:
    def __init__(self) -> None:
        self.strategy = get_platform_strategy()
        self.bridge_dir = self.strategy.get_bridge_dir()
        self.bridge_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.bridge_dir, 0o700)
        except OSError:
            pass

        self.use_unix = self.strategy.uses_unix_socket()
        self.socket_path = self.strategy.get_bridge_socket_path()
        self.tcp_meta_path = self.strategy.get_bridge_tcp_meta_path()
        self.auth_token: Optional[str] = None

        self._stdout_lock = threading.Lock()
        self._pending_lock = threading.Lock()
        self._pending: Dict[str, TupleEvent] = {}
        self._running = True
        self._server_sock: Optional[socket.socket] = None

    def send_native_message(self, payload: Dict[str, Any]) -> None:
        encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        header = struct.pack("<I", len(encoded))
        with self._stdout_lock:
            sys.stdout.buffer.write(header)
            sys.stdout.buffer.write(encoded)
            sys.stdout.buffer.flush()

    def read_native_message(self) -> Optional[Dict[str, Any]]:
        raw_len = sys.stdin.buffer.read(4)
        if not raw_len or len(raw_len) < 4:
            return None
        msg_len = struct.unpack("<I", raw_len)[0]
        if msg_len == 0 or msg_len > 32 * 1024 * 1024:
            return None
        data = sys.stdin.buffer.read(msg_len)
        if len(data) < msg_len:
            return None
        return json.loads(data.decode("utf-8"))

    def forward_to_extension(self, req: Dict[str, Any], timeout: float = 3.0) -> Dict[str, Any]:
        req_id = str(uuid.uuid4())
        req["id"] = req_id
        waiter = TupleEvent()
        with self._pending_lock:
            self._pending[req_id] = waiter

        try:
            self.send_native_message(req)
            if waiter.event.wait(timeout=timeout):
                return waiter.response or {"ok": False, "error": "Empty extension response"}
            return {"ok": False, "error": "Timed out waiting for Zen extension"}
        finally:
            with self._pending_lock:
                self._pending.pop(req_id, None)

    def _handle_client(self, conn: socket.socket) -> None:
        with conn:
            conn.settimeout(3.0)
            chunks = []
            try:
                while True:
                    chunk = conn.recv(65536)
                    if not chunk:
                        break
                    chunks.append(chunk)
                    if b"\n" in chunk:
                        break
                if not chunks:
                    return
                line = b"".join(chunks).split(b"\n", 1)[0]
                req = json.loads(line.decode("utf-8"))
                if self.auth_token is not None:
                    if not secrets.compare_digest(str(req.pop("token", "")), self.auth_token):
                        resp = {"ok": False, "error": "Unauthorized"}
                        conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))
                        return
                resp = self.forward_to_extension(req)
                conn.sendall((json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8"))
            except Exception as exc:
                try:
                    err = {"ok": False, "error": str(exc)}
                    conn.sendall((json.dumps(err) + "\n").encode("utf-8"))
                except Exception:
                    pass

    def _serve_socket(self) -> None:
        if self.use_unix:
            if self.socket_path.exists():
                try:
                    self.socket_path.unlink()
                except OSError:
                    pass
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            srv.bind(str(self.socket_path))
            try:
                os.chmod(self.socket_path, 0o600)
            except OSError:
                pass
        else:
            self.auth_token = secrets.token_hex(32)
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.bind(("127.0.0.1", 0))
            port = srv.getsockname()[1]
            meta = {"port": port, "token": self.auth_token, "pid": os.getpid()}
            self.tcp_meta_path.write_text(json.dumps(meta), encoding="utf-8")

        srv.listen(16)
        srv.settimeout(0.5)
        self._server_sock = srv

        while self._running:
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle_client, args=(conn,), daemon=True).start()

    def cleanup(self) -> None:
        self._running = False
        if self._server_sock:
            try:
                self._server_sock.close()
            except OSError:
                pass
        if self.use_unix and self.socket_path.exists():
            try:
                self.socket_path.unlink()
            except OSError:
                pass
        if not self.use_unix and self.tcp_meta_path.exists():
            try:
                self.tcp_meta_path.unlink()
            except OSError:
                pass

    def run(self) -> None:
        atexit.register(self.cleanup)
        server_thread = threading.Thread(target=self._serve_socket, daemon=True)
        server_thread.start()

        try:
            while self._running:
                msg = self.read_native_message()
                if msg is None:
                    break
                req_id = msg.get("id")
                if req_id:
                    with self._pending_lock:
                        waiter = self._pending.get(req_id)
                    if waiter:
                        waiter.response = msg
                        waiter.event.set()
        finally:
            self.cleanup()


class TupleEvent:
    __slots__ = ("event", "response")

    def __init__(self) -> None:
        self.event = threading.Event()
        self.response: Optional[Dict[str, Any]] = None


if __name__ == "__main__":
    NativeBridgeServer().run()
