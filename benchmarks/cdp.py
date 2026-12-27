"""Minimal Chrome DevTools Protocol client (stdlib only, loopback only)."""
import base64
import json
import os
import socket
import struct
import time


class CDPError(RuntimeError):
    pass


class CDP:
    def __init__(self, port, path, timeout=30):
        self.sock = socket.create_connection(("127.0.0.1", port), timeout)
        self.reader = self.sock.makefile("rb")
        self.next_id = 0
        key = base64.b64encode(os.urandom(16)).decode()
        # No Origin header, so the browser needs no --remote-allow-origins.
        self.sock.sendall(
            (f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
             "Upgrade: websocket\r\nConnection: Upgrade\r\n"
             f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        status = self.reader.readline()
        if b" 101 " not in status:
            raise CDPError(f"WebSocket upgrade failed: {status!r}")
        while self.reader.readline() not in (b"\r\n", b""):
            pass

    def _read(self, size):
        data = self.reader.read(size)
        if len(data) != size:
            raise CDPError("browser closed the DevTools connection")
        return data

    def _send_frame(self, opcode, payload):
        size = len(payload)
        if size < 126:
            header = struct.pack("!BB", 0x80 | opcode, 0x80 | size)
        elif size < 65536:
            header = struct.pack("!BBH", 0x80 | opcode, 0x80 | 126, size)
        else:
            header = struct.pack("!BBQ", 0x80 | opcode, 0x80 | 127, size)
        mask = os.urandom(4)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self.sock.sendall(header + mask + masked)

    def _recv_message(self):
        message = b""
        while True:
            first, second = self._read(2)
            size = second & 0x7F
            if size == 126:
                size = struct.unpack("!H", self._read(2))[0]
            elif size == 127:
                size = struct.unpack("!Q", self._read(8))[0]
            payload = self._read(size)
            opcode = first & 0x0F
            if opcode == 8:
                raise CDPError("browser closed the DevTools connection")
            if opcode == 9:
                self._send_frame(10, payload)
            elif opcode in (0, 1):
                message += payload
                if first & 0x80:
                    return json.loads(message)

    def call(self, method, params=None, session=None, timeout=30):
        """Send a command and return its result. Events are discarded."""
        self.next_id += 1
        request = {"id": self.next_id, "method": method, "params": params or {}}
        if session:
            request["sessionId"] = session
        self.sock.settimeout(timeout)
        self._send_frame(1, json.dumps(request).encode())
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            reply = self._recv_message()
            if reply.get("id") == self.next_id:
                if "error" in reply:
                    raise CDPError(f"{method}: {reply['error']}")
                return reply.get("result", {})
        raise CDPError(f"{method}: timed out")

    def evaluate(self, expression, session, timeout=60):
        result = self.call(
            "Runtime.evaluate",
            {"expression": expression, "awaitPromise": True, "returnByValue": True},
            session, timeout)
        if "exceptionDetails" in result:
            raise CDPError(f"script failed: {result['exceptionDetails'].get('text')}")
        return result["result"].get("value")

    def close(self):
        self.reader.close()
        self.sock.close()
