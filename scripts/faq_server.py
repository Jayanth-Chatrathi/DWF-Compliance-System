"""Standalone static server for the FAQ page, independent of the API (:8000)
and frontend dev server (:5173).

Run: python scripts/faq_server.py
"""
from __future__ import annotations

import http.server
from pathlib import Path

PORT = 8001
FAQ_DIR = Path(__file__).resolve().parent.parent / "static"


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(FAQ_DIR), **kwargs)

    def do_GET(self):
        if self.path == "/":
            self.path = "/faq.html"
        return super().do_GET()


if __name__ == "__main__":
    with http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Handler) as httpd:
        print(f"FAQ page: http://localhost:{PORT}/")
        httpd.serve_forever()
