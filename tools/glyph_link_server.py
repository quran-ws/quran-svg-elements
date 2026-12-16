#!/usr/bin/env python3
"""Browse the KFGQPC glyph link across all 604 pages.

    python3 tools/glyph_link_server.py            # then open http://127.0.0.1:8778/
    python3 tools/glyph_link_server.py --port 9000 --page 350

Navigate to a page, see it, click a word, and read it character by character: each card shows
one character of the word's KFGQPC spelling and the ink the decomposition cut for it, drawn in
place against the rest of the word so what you see is the CUT.

Why a server rather than one file: a page is about a megabyte of inlined SVG, so 604 of them
cannot live in a single document. Each page is rendered on request from
`.cache/letters-svg/<edition>/NNN.svg`, which means it always shows the CURRENT build -- unlike
`review_server.py`, which serves a cached SVG per page and will happily keep showing the
previous pipeline's output after a change (see CLAUDE.md, "Reviewing with a human").

The one thing it writes is his verdict. Each page lists the words that do not come out clean
-- a geometry flag, a character still sharing ink, or a character with none -- and he marks
what is wrong with a pick. Answers are appended to `docs/defects/eye_flags.jsonl`, one line
per answer; nothing is ever rewritten and no code is changed by an answer.
"""
import argparse
import json
import os
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import letters_lib as L                     # noqa: E402
from tools import build_glyph_link_page as P           # noqa: E402

NAV = {"href": "/?page={p}", "last": P.LAST}
# His verdicts, appended and never rewritten -- the same contract as every other sheet in
# this project: human input is captured as DATA, one line per answer, so a re-answer is a
# new record and the history of what he thought stays readable.
FLAGS = os.path.join(L.ROOT, "docs", "defects", "eye_flags.jsonl")
_LOCK = threading.Lock()
VERDICTS = {"cut", "letter", "unsure", "fine"}


def _read_flags(page):
    """{wid: verdict} for one page -- the LAST answer he gave for each word."""
    out = {}
    if not os.path.exists(FLAGS):
        return out
    with open(FLAGS, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("page") == page and r.get("wid"):
                out[r["wid"]] = r.get("verdict")
    return out


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        url = urlparse(self.path)
        if url.path != "/api/flag":
            return self.send_error(404, "no such endpoint")
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0 or n > 65536:
                raise ValueError("bad length")
            r = json.loads(self.rfile.read(n).decode("utf-8"))
            page, wid, v = int(r["page"]), str(r["wid"]), str(r["verdict"])
            if v not in VERDICTS:
                raise ValueError("unknown verdict %r" % v)
        except Exception as e:
            return self._send(400, "text/plain; charset=utf-8", str(e)[:200].encode("utf-8"))
        rec = {"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "page": page, "wid": wid,
               "verdict": v, "qpc": r.get("qpc", ""), "checks": r.get("checks") or [],
               "joined": r.get("joined", 0), "noink": r.get("noink", 0),
               "build": os.path.basename(L.LETTERS_SVG)}
        with _LOCK:
            os.makedirs(os.path.dirname(FLAGS), exist_ok=True)
            with open(FLAGS, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        self._send(200, "application/json", b'{"ok":true}')

    def do_GET(self):
        url = urlparse(self.path)
        if url.path == "/api/flags":
            try:
                page = int((parse_qs(url.query).get("page") or ["1"])[0])
            except ValueError:
                page = 1
            return self._send(200, "application/json",
                              json.dumps(_read_flags(page)).encode("utf-8"))
        if url.path not in ("/", "/index.html"):
            return self.send_error(404, "only / is served")
        try:
            page = int((parse_qs(url.query).get("page") or ["1"])[0])
        except ValueError:
            page = 1
        page = max(1, min(P.LAST, page))
        svg = os.path.join(L.LETTERS_SVG, "%03d.svg" % page)
        if not os.path.exists(svg):
            return self._send(503, "text/html; charset=utf-8", _missing(page, svg))
        try:
            body = P.render(page, NAV).encode("utf-8")
        except Exception:
            traceback.print_exc()
            return self._send(500, "text/plain; charset=utf-8",
                              traceback.format_exc().encode("utf-8"))
        self._send(200, "text/html; charset=utf-8", body)

    def _send(self, code, ctype, body):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")     # always the current build
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        sys.stderr.write("  %s\n" % (fmt % args))


def _missing(page, path):
    return ("<meta charset=utf-8><body style=\"font:15px system-ui;padding:40px;max-width:60ch\">"
            "<h1>Page %d is not built</h1><p><code>%s</code> does not exist. Build it with:</p>"
            "<pre>python3 tools/emit_letters.py %d</pre></body>"
            % (page, path, page)).encode("utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8778)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--page", type=int, default=1, help="the page to print a link for")
    a = ap.parse_args()
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    print("glyph link: http://%s:%d/?page=%d   (ctrl-c to stop)" % (a.host, a.port, a.page))
    print("serving %s" % L.LETTERS_SVG)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")


if __name__ == "__main__":
    main()
