#!/usr/bin/env python3
"""rs-agent 桌面壳的本地计算 sidecar（第一刀静态冒烟版）。

只用 Python 标准库，不导入 rasterio，也不复用 PySide6 桌面入口。
启动后会在 stdout 打印一行 JSON，告诉父进程实际监听端口：

    {"event": "listening", "host": "127.0.0.1", "port": 43127}

健康检查：

    GET /health -> {"ok": true, "service": "rs-agent-sidecar", ...}
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class HealthHandler(BaseHTTPRequestHandler):
    server_version = "rs-agent-sidecar/0.1"

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        path = self.path.split("?", 1)[0].rstrip("/") or "/"
        if path == "/health":
            self._send_json(
                200,
                {
                    "ok": True,
                    "service": "rs-agent-sidecar",
                    "mode": "static-smoke",
                    "pid": os.getpid(),
                    "time": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                },
            )
            return
        self._send_json(404, {"ok": False, "error": "not_found", "path": path})

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args: object) -> None:
        # Electron 只关心启动握手，访问日志写到 stderr，避免弄脏 stdout。
        sys.stderr.write("[sidecar] " + (fmt % args) + "\n")
        sys.stderr.flush()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="rs-agent desktop shell sidecar")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0, help="0 表示由系统分配空闲端口")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    server = ThreadingHTTPServer((args.host, args.port), HealthHandler)
    host, port = server.server_address[:2]

    print(
        json.dumps({"event": "listening", "host": host, "port": port}, ensure_ascii=False),
        flush=True,
    )
    try:
        server.serve_forever(poll_interval=0.25)
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
