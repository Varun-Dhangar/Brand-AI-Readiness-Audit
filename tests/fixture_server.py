#!/usr/bin/env python3
"""Tiny static server for the fixture site: maps /about -> about.html, / -> index.html."""
import functools
import os
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer


class Handler(SimpleHTTPRequestHandler):
    def log_message(self, *a):  # silence
        pass

    def translate_path(self, path):
        p = path.split("?", 1)[0].split("#", 1)[0]
        rel = p.lstrip("/")
        root = self.directory
        cand = os.path.join(root, rel)
        if rel in ("", "/"):
            return os.path.join(root, "index.html")
        if os.path.isdir(cand):
            return os.path.join(cand, "index.html")
        if os.path.exists(cand):
            return cand
        if os.path.exists(cand + ".html"):
            return cand + ".html"
        return cand  # -> 404


CHALLENGE_HTML = (
    "<!doctype html><html><head><title>Just a moment...</title></head><body>"
    "<h2>Checking your browser before accessing the site.</h2>"
    "<p>Please enable JavaScript and cookies to continue.</p></body></html>"
)


class ChallengeHandler(SimpleHTTPRequestHandler):
    """Serves an anti-bot interstitial for every request, like a CDN with bot
    protection turned all the way up. Used to test that the audit reports the wall
    instead of inventing findings about the pages behind it."""

    def log_message(self, *a):
        pass

    def do_GET(self):
        body = CHALLENGE_HTML.encode()
        self.send_response(403)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_HEAD = do_GET


def serve_challenge(port=0):
    httpd = ThreadingHTTPServer(("127.0.0.1", port), ChallengeHandler)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    return httpd, "http://127.0.0.1:%d" % httpd.server_address[1]


def serve(directory, port=0):
    handler = functools.partial(Handler, directory=directory)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    return httpd, "http://127.0.0.1:%d" % httpd.server_address[1]
