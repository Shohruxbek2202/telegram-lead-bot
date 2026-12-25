"""Vercel Python funksiyalari uchun umumiy yordamchilar."""
import hmac
import json
import logging
import os

logging.basicConfig(level=logging.INFO, format="%(name)s %(levelname)s %(message)s")
logging.getLogger("urllib3").setLevel(logging.WARNING)


def send(h, code: int, body):
    data = body.encode() if isinstance(body, str) else json.dumps(body, ensure_ascii=False).encode()
    h.send_response(code)
    h.send_header("Content-Type", "text/plain; charset=utf-8" if isinstance(body, str) else "application/json; charset=utf-8")
    h.send_header("Content-Length", str(len(data)))
    h.end_headers()
    h.wfile.write(data)


def body(h) -> bytes:
    return h.rfile.read(int(h.headers.get("Content-Length") or 0))


def same(a: str | None, b: str) -> bool:
    return bool(b) and hmac.compare_digest(a or "", b)


def env(name: str) -> str:
    return os.getenv(name, "").strip()
