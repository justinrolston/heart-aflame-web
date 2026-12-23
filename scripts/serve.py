#!/usr/bin/env python3
"""Local preview that behaves like GitHub Pages (/today works, unknown pages get 404.html)."""
import http.server
import os
import sys
from pathlib import Path

os.chdir(Path(__file__).resolve().parent.parent)


class Handler(http.server.SimpleHTTPRequestHandler):
    def translate_path(self, path):
        p = super().translate_path(path)
        return p + ".html" if not os.path.exists(p) and os.path.exists(p + ".html") else p

    def send_error(self, code, message=None, explain=None):
        if code != 404:
            return super().send_error(code, message, explain)
        body = Path("404.html").read_bytes()
        self.send_response(404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


port = int(sys.argv[1]) if len(sys.argv) > 1 else 4322
http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
