#!/usr/bin/env python3
"""Does the letter bundle draw exactly the ink of the word bundle, word by word?

    python3 tools/audit_letter_ink.py WORD_PAGES LETTER_PAGES [--jobs N] [--json OUT] [FIRST LAST]

An independent gate on the letter layer: it reads both sets of pages as polygons (shapely), and
shares no code with the tools that build them. For every word it checks that

  * the union of the word's paths in the letter page is the union in the word page -- no ink
    lost and none added, down to strips WIDTH u wide (a seam between two cut pieces is at most
    0.012 u; the slits an eye can find start at 0.05 u);
  * no two letters of the word overlap by a strip that wide.

build_bundle's own proof tolerates 1/8 u and cannot see a slit; this can (2026-11-21: 12 words
with a 0.05-0.066 u slit passed that proof). Ink that only changes group between the page and a
word -- the hizb rosette, which the letter bundle files with its word -- is not a difference.
Exit status 1 if any word fails.

Two things it does NOT see: ink moved from a word to page level (build_bundle's proof sees
that), and a contour drawn twice in place (the proof sees it for an uncut path only;
tools/audit_letter_raster.py counts repeated paths). It shares its flattening and width test
with the join, so that tool also asks this file's question a second way.
"""
import argparse
import collections
import json
import os
import re
import sys

import numpy as np
import shapely
from fontTools.pens.basePen import decomposeQuadraticSegment
from fontTools.pens.recordingPen import RecordingPen
from fontTools.svgLib.path import parse_path
from shapely.ops import unary_union

WIDTH = 0.0125       # user units; just over the ordinary seam (0.012). It was 0.025 until a raster found
                     # 31 words with a slit of 0.016-0.024 u, and one of 0.014 u after that (2026-11-22,
                     # tools/audit_letter_raster.py)
AREA = 0.002         # square units. A difference WIDTH wide is a failure from this area up; smaller
                     # ones are counted as specks and printed in the summary line.
TAG = re.compile(r"<(/?)([A-Za-z][\w:-]*)((?:[^>\"']|\"[^\"]*\"|'[^']*')*?)(/?)>")
ATTR = re.compile(r'([\w:-]+)="([^"]*)"')
CHORD = 0.05         # user units: the longest chord a curve is flattened into (a fixed step count
                     # leaves a sagitta of up to 0.1 u on long sweeps, and reads as a difference)


def steps(*pts):
    n = int(np.ceil(sum(np.linalg.norm(q - p) for p, q in zip(pts, pts[1:])) / CHORD))
    return np.linspace(0, 1, min(max(n, 4), 400) + 1)[1:, None]


def matrix(t):
    M = np.eye(3)
    for name, args in re.findall(r"(\w+)\s*\(([^)]*)\)", t or ""):
        a = [float(x) for x in re.split(r"[\s,]+", args.strip()) if x]
        if name == "matrix":
            X = np.array([[a[0], a[2], a[4]], [a[1], a[3], a[5]], [0, 0, 1]])
        elif name == "translate":
            X = np.array([[1, 0, a[0]], [0, 1, a[1] if len(a) > 1 else 0], [0, 0, 1]])
        elif name == "scale":
            X = np.array([[a[0], 0, 0], [0, a[1] if len(a) > 1 else a[0], 0], [0, 0, 1]])
        else:
            raise SystemExit("transform %s not handled" % name)
        M = M @ X
    return M


def fill(d, M):
    """The even-odd fill of a path, in page space."""
    pen = RecordingPen()
    parse_path(d, pen)
    polys, pts, cur = [], [], None

    def flush():
        if len(pts) >= 3:
            polys.append(np.array(pts) @ M[:2, :2].T + M[:2, 2])
    for op, a in pen.value:
        if op == "moveTo":
            flush()
            pts, cur = [a[0]], np.array(a[0])
        elif op == "lineTo":
            pts.append(a[0])
            cur = np.array(a[0])
        elif op == "curveTo":
            p0, p1, p2, p3 = cur, np.array(a[0]), np.array(a[1]), np.array(a[2])
            T = steps(p0, p1, p2, p3)
            u = 1 - T
            pts += [tuple(x) for x in (u ** 3 * p0 + 3 * u * u * T * p1 + 3 * u * T * T * p2 + T ** 3 * p3)]
            cur = p3
        elif op == "qCurveTo":
            for q1, q2 in decomposeQuadraticSegment(a):
                p0, p1, p2 = cur, np.array(q1), np.array(q2)
                T = steps(p0, p1, p2)
                u = 1 - T
                pts += [tuple(x) for x in (u * u * p0 + 2 * u * T * p1 + T * T * p2)]
                cur = p2
    flush()
    g = None
    for P in polys:
        q = shapely.make_valid(shapely.Polygon(P))
        g = q if g is None else g.symmetric_difference(q)
    return g


def read(svg):
    """{word key, or '_page' for ink outside every word: [(letter ordinal or None, geometry)]}"""
    key = "data-word-key" if "data-word-key" in svg else "data-wid"
    out, loose = collections.defaultdict(list), []
    st, kinds, word, letter, nl = [np.eye(3)], [], None, None, 0
    for m in TAG.finditer(svg):
        close, name, attrs, _ = m.groups()
        if name == "g":
            if close:
                st.pop()
                k = kinds.pop()
                if k == "word":
                    word = None
                elif k == "letter":
                    letter = None
                continue
            a = dict(ATTR.findall(attrs))
            st.append(st[-1] @ matrix(a.get("transform")))
            c = a.get("class")
            if c == "word" and word is None:
                word, nl = a.get(key), 0
                kinds.append("word")
            elif c == "letter" and word is not None:
                letter, nl = nl, nl + 1
                kinds.append("letter")
            else:
                kinds.append("")
        elif name == "path":
            a = dict(ATTR.findall(attrs))
            if a.get("fill") == "none" or a.get("fill-opacity") == "0" or a.get("class") == "ayahPolygon":
                continue
            if word is None:
                loose.append((a["d"], st[-1].round(9).tobytes(), st[-1]))   # filled later, if at all
                continue
            g = fill(a["d"], st[-1])
            if g is not None and not g.is_empty:
                out[word].append((letter, g))
    return out, loose


def wide(g):
    """The part of a geometry at least WIDTH wide (None if there is none)."""
    if g.is_empty or g.area < 1e-6:
        return None
    core = g.buffer(-WIDTH / 2)
    return None if core.is_empty else core.buffer(WIDTH / 2)


def page(arg):
    p, wd, ld = arg
    W, wl = read(open("%s/%03d.svg" % (wd, p), encoding="utf-8").read())
    B, bl = read(open("%s/%03d.svg" % (ld, p), encoding="utf-8").read())
    # Ink outside every word (frames, headers, ayah marks) is the same path in both files nearly
    # always, and a surah-header ornament is thousands of points: identical paths are dropped
    # unread, and only what differs is turned into polygons (a header page took over 2 GB).
    cw = collections.Counter((d, m) for d, m, _ in wl)
    cb = collections.Counter((d, m) for d, m, _ in bl)
    for side, mine, other in ((W, wl, cb), (B, bl, cw)):
        left = collections.Counter(other)
        for d, m, M in mine:
            if left[(d, m)] > 0:
                left[(d, m)] -= 1
                continue
            g = fill(d, M)
            if g is not None and not g.is_empty:
                side["_page"].append((None, g))
    res = {"page": p, "words": 0, "lost": [], "added": [], "overlap": [], "specks": [],
           "only_in_words": sorted(set(W) - set(B) - {"_page"}),
           "only_in_letters": sorted(set(B) - set(W) - {"_page"})}
    U = lambda d, k: unary_union([g for _, g in d[k]]) if k in d else shapely.Polygon()
    miss, extra = {}, {}
    for k in set(W) | set(B):
        a, b = U(W, k), U(B, k)
        miss[k], extra[k] = a.difference(b), b.difference(a)
        res["words"] += k != "_page"
    # ink that moved between the page and a word is the same ink
    pm, pe = miss.get("_page", shapely.Polygon()), extra.get("_page", shapely.Polygon())
    wm = unary_union([v for k, v in miss.items() if k != "_page"])
    we = unary_union([v for k, v in extra.items() if k != "_page"])
    for k in miss:
        m = miss[k].difference(we.buffer(1e-3)) if k == "_page" else miss[k].difference(pe.buffer(1e-3))
        e = extra[k].difference(wm.buffer(1e-3)) if k == "_page" else extra[k].difference(pm.buffer(1e-3))
        for name, d in (("lost", m), ("added", e)):
            w = wide(d)
            if w is not None:
                (res[name] if w.area >= AREA else res["specks"]).append([k, round(w.area, 4)])
    for k in B:
        if k == "_page":
            continue
        by = collections.defaultdict(list)
        for li, g in B[k]:
            if li is not None:
                by[li].append(g)
        L = {li: unary_union(v) for li, v in by.items()}
        ks = sorted(L)
        for i in range(len(ks)):
            for j in range(i + 1, len(ks)):
                if L[ks[i]].intersects(L[ks[j]]):
                    w = wide(L[ks[i]].intersection(L[ks[j]]))
                    if w is not None:
                        res["overlap"].append([k, ks[i], ks[j], round(w.area, 4)])
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("words")
    ap.add_argument("letters")
    ap.add_argument("first", type=int, nargs="?", default=1)
    ap.add_argument("last", type=int, nargs="?", default=604)
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--json")
    ap.add_argument("--one", type=int, help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.one:                                   # a child of the run below: one page, its result on stdout
        print(json.dumps(page((a.one, a.words, a.letters))))
        return 0
    # One fresh interpreter per page. A page takes about 1 GB at its peak (measured on p300), and a
    # pool of long-lived workers does not give it back: 14 of them took 26 GB on 2026-11-21.
    import subprocess
    from concurrent.futures import ThreadPoolExecutor

    def run(p):
        out = subprocess.run([sys.executable, os.path.abspath(__file__), a.words, a.letters, "--one", str(p)],
                             capture_output=True, text=True)
        if out.returncode != 0:
            raise SystemExit("page %d: the check itself failed\n%s" % (p, out.stderr[-2000:]))
        return json.loads(out.stdout.strip().splitlines()[-1])
    R = []
    with ThreadPoolExecutor(a.jobs) as ex:
        for r in ex.map(run, range(a.first, a.last + 1)):
            R.append(r)
            if r["lost"] or r["added"] or r["overlap"] or r["only_in_words"] or r["only_in_letters"]:
                print("p%03d lost %s added %s overlap %s keys %s %s" % (
                    r["page"], r["lost"][:4], r["added"][:4], r["overlap"][:4],
                    r["only_in_words"][:3], r["only_in_letters"][:3]), flush=True)
            elif r["page"] % 50 == 0:
                print("p%03d reached, clean so far" % r["page"] if not any(x["lost"] or x["added"] or x["overlap"] for x in R)
                      else "p%03d reached" % r["page"], flush=True)
    if a.json:
        json.dump(R, open(a.json, "w"))
    n = {k: sum(len(r[k]) for r in R) for k in ("lost", "added", "overlap", "only_in_words", "only_in_letters")}
    print("pages %d words %d | ink lost in %d words, added in %d, letters overlapping in %d pairs, "
          "words only in the word pages %d, only in the letter pages %d (strips of %g u and wider, "
          "%.3f square units and more); %d specks under that area"
          % (len(R), sum(r["words"] for r in R), n["lost"], n["added"], n["overlap"],
             n["only_in_words"], n["only_in_letters"], WIDTH, AREA, sum(len(r["specks"]) for r in R)))
    return 1 if any(n.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
