#!/usr/bin/env python3
"""Join the DigitalKhatt analyzer's letter split onto OUR word decomposition.

    python3 tools/join_dk_letters.py FIRST LAST --words DIR --dk DIR --out DIR [--jobs N]

Ours (the word build of the quran-svg artwork) decides: which ink is on the page, which word
holds it, what every mark is called, and the text. The analyzer (DigitalKhatt
medinamushafanalyzer, MIT, run on the same 1441H vectors; credit it wherever this output goes)
decides where a connected run of ink is cut into letters and which letter each mark belongs to.

Every contour is matched by geometry between the two files (same vectors; the analyzer's frame
is ours scaled by 4 plus an offset fitted per page). An element the analyzer does not cut is
copied byte for byte into its letter. An element it cuts is replaced by the analyzer's pieces,
mapped into our frame.

These things here are NOT the analyzer's. Each is counted in the page's notes file and in the
TOTAL line of the run (the key in brackets):

  placement a cut piece is moved by the offset measured between its own nodes and the outline it
            was cut from (hundredths of a unit: the two files round differently).
  slivers   ink of a cut contour that no piece covers (wider than a seam) is given to the piece
            it touches most -- Abdullah's rule, 2026-11-21. A cut is kept only if nothing is
            left over. [cuts-completed-by-strips]
  fills     a run takes the pieces recorded in the fills file (QSVG_DK_FILL): cuts of another
            letter build that Abdullah picked by eye, per word, for runs the analyzer left uncut
            [runs-filled-by-his-pick] or cut wrongly [analyzer-cuts-replaced-by-his-pick].
  moves     a mark he moved to another letter of its word, same file [marks-moved-by-his-correction].
  position  a mark the analyzer gives to no letter of our word goes to the nearest letter of it
            [marks-placed-by-position, marks-kept-in-our-word].
  count     one mark without a character and one sign without a mark, in one word, are linked
            [marks-linked-by-count].
  dust      a contour under 0.05 square units that the analyzer drops stays with the nearest
            letter [dust-contours].
  seats     a sign the analyzer names as a letter of its own, seated on a kashida it has already
            given, is that kashida's mark [signs-folded-into-their-kashida].
  body      a letter with no body path takes the path stamped with its own character as its body:
            the dagger alif stroke, and the hamza-alif at 21:28:4 and 22:76:4
            [letters-whose-own-stroke-is-their-body, letters-given-their-ink-from-a-neighbour].
  maddah    the maddah of a hamza-alif is named maddah [maddah-of-hamza-alif].

The pieces are the analyzer's re-drawing of our outlines, so a cut letter's edge can differ from
the artwork by a hairline (under SEAM); tools/audit_letter_ink.py and tools/audit_letter_raster.py
measure what is left. build_bundle proves the ink of every word again.
Needs shapely, and the tables letters_lib reads from the data root (.cache/glyph_map.json,
glyph_widths.json, qpc_mark_labels.json): it stops if one of them is empty. A correction of the
fills file that finds nothing to apply to stops the page, and the run exits 1.
"""
import argparse
import collections
import json
import os
import re
import sys
import time
import unicodedata
from concurrent.futures import ProcessPoolExecutor

import numpy as np
from fontTools.pens.recordingPen import RecordingPen
from fontTools.svgLib.path import parse_path

# the pipeline's tools find their data root from their own path: import them through the data
# root's `tools`, never through the code checkout, or every table reads as empty
sys.path.insert(0, os.environ.get("QSVG_ROOT") or os.getcwd())

TOL = 0.035          # user units (viewBox): our paths are rounded to 3 decimals and written relative
AREA_TOL = 0.01      # a cut's pieces against the contour they replace, relative. Over the 89,844 cuts of the
                     # 2026-11-22 run the largest error is 0.93% and none is refused; it is the coarse gate,
                     # strips() is the fine one


# ---------------------------------------------------------------- geometry
def subpaths(d):
    pen = RecordingPen()
    parse_path(d, pen)
    out, cur = [], None
    for op, pts in pen.value:
        if op == "moveTo":
            cur = [("M", [pts[0]])]
            out.append(cur)
        elif op == "lineTo":
            cur.append(("L", [pts[0]]))
        elif op == "curveTo":
            cur.append(("C", list(pts)))
        elif op == "qCurveTo":
            cur.append(("Q", list(pts)))
        elif op in ("closePath", "endPath"):
            cur.append(("Z", []))
    return out


def pts_of(sp):
    return np.array([p for _, ps in sp for p in ps], dtype=float)


def apply(M, P):
    return P @ M[:, :2].T + M[:, 2]


def mul(A, B):
    """A after B, both 2x3."""
    return np.column_stack([A[:, :2] @ B[:, :2], A[:, :2] @ B[:, 2] + A[:, 2]])


def inv(M):
    L = np.linalg.inv(M[:, :2])
    return np.column_stack([L, -L @ M[:, 2]])


def area(P):
    x, y = P[:, 0], P[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


CHORD = 0.05         # user units: the longest chord a curve is flattened into. A fixed 16 steps left a
                     # sagitta of up to 0.1 u on the long sweeps (a 1.5 u chord on a 3 u radius), which
                     # is wider than the slits the polygons are there to find.


def _steps(a, b, c, d):
    n = int(np.ceil((np.linalg.norm(b - a) + np.linalg.norm(c - b) + np.linalg.norm(d - c)) / CHORD))
    return np.linspace(0, 1, min(max(n, 4), 400) + 1)[1:, None]


def flat(sp, M):
    """The contour as a polygon, its curves followed."""
    out, cur = [], None
    for op, ps in sp:
        if op == "Z":
            continue
        q = apply(M, np.array(ps, dtype=float))
        if op == "M":
            cur = q[0]
            out.append(q)
        elif op == "L":
            out.append(q)
            cur = q[0]
        elif op == "C":
            a, b, c, d = cur, q[0], q[1], q[2]
            t = _steps(a, b, c, d)
            u = 1 - t
            out.append(u ** 3 * a + 3 * u * u * t * b + 3 * u * t * t * c + t ** 3 * d)
            cur = d
        else:
            out.append(q)
            cur = q[-1]
    return np.vstack(out)


def inside(pt, poly):
    x, y = pt
    x1, y1 = poly[:, 0], poly[:, 1]
    x2, y2 = np.roll(x1, -1), np.roll(y1, -1)
    c = ((y1 > y) != (y2 > y)) & (x < (x2 - x1) * (y - y1) / np.where(y2 == y1, 1e-12, y2 - y1) + x1)
    return bool(c.sum() & 1)


def net_area(polys):
    """What an even-odd path of these contours fills: a contour inside an odd number of the
    others is a hole. A cut changes the control points, not the ink, and a cut through a loop
    turns a hole into part of two outlines -- so cuts are compared on this, nothing simpler."""
    tot = 0.0
    for i, P in enumerate(polys):
        # nested = most of its points are inside the other; two pieces that only share a cut
        # edge have a few points ON each other's outline and the rest outside
        probe = P[::max(1, len(P) // 12)]
        depth = sum(1 for j, Q in enumerate(polys)
                    if j != i and sum(inside(pt, Q) for pt in probe) >= 0.75 * len(probe))
        tot += (-1) ** depth * abs(area(P))
    return tot


def parse_transform(t):
    M = np.array([[1.0, 0, 0], [0, 1.0, 0]])
    for name, args in re.findall(r"(\w+)\s*\(([^)]*)\)", t or ""):
        a = [float(x) for x in re.split(r"[\s,]+", args.strip()) if x]
        if name == "matrix":
            T = np.array([[a[0], a[2], a[4]], [a[1], a[3], a[5]]])
        elif name == "translate":
            T = np.array([[1, 0, a[0]], [0, 1, a[1] if len(a) > 1 else 0]])
        elif name == "scale":
            T = np.array([[a[0], 0, 0], [0, a[1] if len(a) > 1 else a[0], 0]])
        else:
            raise SystemExit("transform %s not handled" % name)
        M = mul(M, T)
    return M


def serial(sps, M):
    """Subpaths written absolute in the frame M maps them into, 6 decimals like the cut pieces."""
    out = []
    for sp in sps:
        for op, ps in sp:
            if op == "Z":
                out.append("Z")
                continue
            q = apply(M, np.array(ps, dtype=float))
            out.append(op + " ".join("%.6f %.6f" % (x, y) for x, y in q))
    return "".join(out)


class Shape:
    __slots__ = ("sp", "P", "bb", "area", "n", "owner", "hit", "F", "M")

    def __init__(self, sp, M):
        self.sp = sp
        self.P = apply(M, pts_of(sp))
        self.bb = np.array([self.P[:, 0].min(), self.P[:, 1].min(), self.P[:, 0].max(), self.P[:, 1].max()])
        self.F = flat(sp, M)
        self.area = abs(area(self.F))
        self.n = len(self.P)
        self.owner = None
        self.hit = None


# ---------------------------------------------------------------- our page
TAG = re.compile(r"<(/?)([A-Za-z][\w:-]*)((?:[^>\"']|\"[^\"]*\"|'[^']*')*?)(/?)>")
ATTR = re.compile(r'([\w:-]+)="([^"]*)"')


def read_ours(svg):
    """[{wid, qpc, start, end, ctm, els:[{raw, attrs, shapes}]}] and the word spans in the file."""
    words, stack, cur = [], [np.array([[1.0, 0, 0], [0, 1.0, 0]])], None
    depth_word = None
    for m in TAG.finditer(svg):
        close, name, attrs, selfc = m.group(1), m.group(2), m.group(3), m.group(4)
        if name == "g":
            if close:
                stack.pop()
                if cur is not None and len(stack) == depth_word:
                    cur["end"] = m.start()
                    words.append(cur)
                    cur = None
                continue
            a = dict(ATTR.findall(attrs))
            stack.append(mul(stack[-1], parse_transform(a.get("transform"))))
            if a.get("class") == "word" and cur is None:
                depth_word = len(stack) - 1
                cur = {"attrs": a, "open": m.group(0), "start": m.end(), "els": []}
        elif name == "path" and cur is not None:
            a = dict(ATTR.findall(attrs))
            if "transform" in a:
                raise SystemExit("a path carries a transform")
            M = stack[-1]
            cur["els"].append({"raw": m.group(0), "attrs": a, "ctm": M,
                               "shapes": [Shape(sp, M) for sp in subpaths(a["d"])]})
    return words


# ---------------------------------------------------------------- the analyzer's page
def read_dk(svg):
    defs = {m.group(1): m.group(2) for m in re.finditer(r'<path id="(p\d+)" d="([^"]*)"', svg)}
    # the word groups nest letter groups one level deep: walk the tags instead of a regex
    words, w, l, depth = [], None, None, 0
    for m in TAG.finditer(svg):
        close, name, attrs = m.group(1), m.group(2), m.group(3)
        if name == "g":
            if close:
                depth -= 1
                if l is not None and depth == l["depth"]:
                    l = None
                elif w is not None and depth == w["depth"]:
                    words.append(w)
                    w = None
                continue
            a = dict(ATTR.findall(attrs))
            if a.get("class") == "word":
                w = {"id": a.get("data-word"), "depth": depth, "letters": []}
            elif w is not None and a.get("class") in ("letter", "waqf"):
                l = {"cls": a["class"], "ch": a.get("data-character", ""), "q": a.get("data-quality", ""),
                     "owner": a.get("data-owner"), "depth": depth, "uses": []}
                w["letters"].append(l)
            depth += 1
        elif name == "use" and l is not None:
            a = dict(ATTR.findall(attrs))
            l["uses"].append((a.get("data-part"), a["href"].lstrip("#")))
    return defs, words


def fit(ours, theirs):
    """analyzer = a * ours + t, both in page space. Voted on the big contours, then least squares."""
    o = sorted(ours, key=lambda s: -s.area)[:400]
    t = sorted(theirs, key=lambda s: -s.area)[:120]
    votes = collections.Counter()
    for s in t:
        w, h = (s.bb[2] - s.bb[0]) / 4, (s.bb[3] - s.bb[1]) / 4
        for q in o:
            if abs(q.bb[2] - q.bb[0] - w) < 0.02 and abs(q.bb[3] - q.bb[1] - h) < 0.02 and q.n == s.n:
                votes[(round(s.bb[0] - 4 * q.bb[0], 1), round(s.bb[1] - 4 * q.bb[1], 1))] += 1
    if not votes:
        raise SystemExit("no contour of the two files has the same size")
    (tx, ty), n = votes.most_common(1)[0]
    M = np.array([[4.0, 0, tx], [0, 4.0, ty]])
    for _ in range(2):                        # refine on every contour that now lands on one of ours
        src, dst = [], []
        idx = Index(ours)
        Mi = inv(M)
        for s in theirs:
            q = idx.find(apply(Mi, s.P), s.n)
            if q is not None:
                src.append(q.P)
                dst.append(s.P)
        if len(src) < 20:
            raise SystemExit("too few contours match after the vote (%d)" % len(src))
        A, B = np.vstack(src), np.vstack(dst)
        a = float(np.sum((A - A.mean(0)) * (B - B.mean(0))) / np.sum((A - A.mean(0)) ** 2))
        tt = B.mean(0) - a * A.mean(0)
        M = np.array([[a, 0, tt[0]], [0, a, tt[1]]])
    return M, len(src)


class Index:
    def __init__(self, shapes):
        self.cells = collections.defaultdict(list)
        for s in shapes:
            self.cells[self.key(s.bb[0], s.bb[1])].append(s)

    @staticmethod
    def key(x, y):
        return (int(np.floor(x / 0.5)), int(np.floor(y / 0.5)))

    def find(self, P, n):
        bb = np.array([P[:, 0].min(), P[:, 1].min(), P[:, 0].max(), P[:, 1].max()])
        kx, ky = self.key(bb[0], bb[1])
        best = None
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for s in self.cells.get((kx + dx, ky + dy), ()):
                    if s.n == n and np.abs(s.bb - bb).max() < TOL:
                        e = np.abs(s.P - P).max()
                        if e < 2 * TOL and (best is None or e < best[0]):
                            best = (e, s)
        return best[1] if best else None


def _eo(polys):
    """The even-odd fill of some contours, as a shapely geometry."""
    from shapely.geometry import Polygon
    g = None
    for P in polys:
        q = Polygon(P).buffer(0)
        g = q if g is None else g.symmetric_difference(q)
    return g


def strips(original, per_letter):
    """The ink of a contour that no letter's pieces cover, as polygons. Run on every cut."""
    from shapely.ops import unary_union
    left = _eo(original).difference(unary_union([_eo(ps) for ps in per_letter if ps]))
    # The pieces are the analyzer's own re-drawing of the outline, so `left` also holds hairlines
    # all along it. An opening removes them and keeps the slits. Measured 2026-11-21 over all
    # 89,846 cuts: ordinary seams are at most 0.012 u wide (2 in a sample of 1,500 pass 0.02), the
    # slits an eye can find start at 0.05 u, and a second look found 109 words with strips of
    # 0.025-0.05 u. A third look (a raster at 160 px per unit, 2026-11-22) found 31 more at
    # 0.016-0.024 u, most of them the thin tail of a slit whose wide part had been given away.
    # So SEAM sits just over the ordinary seam, and a strip takes the whole leftover that hangs
    # on its core (within one SEAM of it), not the core alone. 0.0125 and not 0.015: at 0.015 one
    # strip 0.014 u wide and 1.6 u long stayed bare (p330 21:96:4). tools/audit_letter_raster.py
    # needs three pixels (0.019 u) to fail a word, so every strip that gate can see is taken
    # here. 180 cuts take a strip.
    core = left.buffer(-SEAM / 2, join_style=2).buffer(SEAM / 2, join_style=2).intersection(left)
    if not core.is_empty:
        core = core.buffer(SEAM, join_style=2).intersection(left)
    out = []
    for g in getattr(core, "geoms", [core]):
        if g.geom_type == "Polygon" and g.area > 1e-4:
            out.append(g)
    return out


class Strip:
    """Ink between two pieces that the analyzer's cut gave to neither."""
    def __init__(self, poly):
        self.F = np.array(poly.exterior.coords[:-1], dtype=float)
        self.rings = [self.F] + [np.array(r.coords[:-1], dtype=float) for r in poly.interiors]
        self.sp = [x for R in self.rings
                   for x in [("M", [tuple(R[0])])] + [("L", [tuple(q)]) for q in R[1:]] + [("Z", [])]]
        self.bb = np.array([self.F[:, 0].min(), self.F[:, 1].min(), self.F[:, 0].max(), self.F[:, 1].max()])


SEAM = float(os.environ.get("QSVG_DK_SEAM", "0.0125"))   # user units; see strips()
STRIP_MAX = 0.4      # user units. The widest slit measured is 0.32 u (a raster of all 89,820 cuts,
                     # 2026-11-20); ink wider than this in no letter is a missing piece, not a slit
_HIS = json.load(open(os.environ["QSVG_DK_FILL"], encoding="utf-8")) if os.environ.get("QSVG_DK_FILL") else {}
FILL, MARKS = _HIS.get("words", {}), _HIS.get("marks", {})
KASHIDA_ON = os.environ.get("QSVG_DK_KASHIDA", "1") != "0"

# ---------------------------------------------------------------- one page
SEATED = ("\u0654", "\u06e7", "\u06e8", "\u06e2")   # signs the analyzer names as letters; our text seats them on a tatweel
ALEF_HAMZA_MADDA = "\u0623\u0653"
TATWEEL = "\u0640"
DUST = 0.05          # ink area. Measured on the 39 body elements the analyzer has nothing for: 32 are
                     # at or under 0.005 and the other 7 at or over 20.5 -- nothing in between


def chord_inside(piece, shapes):
    """How much of a piece lies inside an element: the share of its chords' midpoints that the
    element's even-odd outline holds. A piece is part of the contour it was cut from, so its
    chords run through that contour's ink."""
    F = piece.F
    n = len(F)
    if n < 4:
        return 0.0
    mids = [(F[i] + F[(i + n // 2) % n]) / 2 for i in range(0, n // 2, max(1, n // 16))]
    # inside ANY contour of the element, not its even-odd fill: a piece can be the element's
    # own counter (the eye of a fa or a meem), whose chords run through no ink at all
    hit = sum(1 for m in mids if any(inside(m, q.F) for q in shapes))
    return hit / len(mids)



def join_page(page, words_dir, dk_dir, out_dir):
    from tools import letters_lib as L
    from tools import emit_letters as EL
    t0 = time.time()
    src = open(os.path.join(words_dir, "%03d.svg" % page), encoding="utf-8").read()
    dsvg = open(os.path.join(dk_dir, "%03d.svg" % page), encoding="utf-8").read()
    ours = read_ours(src)
    defs, dwords = read_dk(dsvg)
    I = np.array([[1.0, 0, 0], [0, 1.0, 0]])
    stat = collections.Counter()
    fixed = []                                  # cuts completed by giving their leftover strips to a piece: [wid, eid, strips]
    applied = []                                   # his corrections applied on this page: ["words"|"marks", wid, key]
    placed = []                                 # marks the join put on a letter itself: [wid, eid, why]
    notes, errs = [], []                        # errs: kept cuts whose area is off by more than 300 ppm

    all_ours = []
    for wi, w in enumerate(ours):
        for ei, e in enumerate(w["els"]):
            for s in e["shapes"]:
                s.owner = (wi, ei)
                all_ours.append(s)
    # every analyzer shape, tagged with its letter. One outline can be `use`d by two letters of a
    # word (the stretch under a hamza and the dagger alif beside it): it is ink once, so it is
    # taken once, by the first letter that names it.
    letters, theirs = [], []
    for dwi, dw in enumerate(dwords):
        taken = set()
        seat = None                               # the kashida letter a following seated sign sits on
        for l in dw["letters"]:
            if l["cls"] == "waqf":
                li = None                         # a word-level sign: ours already holds it at word level
            elif l["q"] == "tatweel letter" and seat is not None:
                # a sign seated on a kashida the analyzer has ALREADY given as a letter of its
                # own (52:19:3: one kashida carries the hamza and the iqlab meem): the sign is
                # that kashida's mark, as the text writes it -- one character, one letter
                li = seat
                stat["signs-folded-into-their-kashida"] += 1
            else:
                li = len(letters)
                letters.append({"ch": l["ch"], "aword": dwi, "q": l["q"]})
                seat = li if l["ch"] == TATWEEL else None
            for part, pid in l["uses"]:
                if pid in taken:
                    stat["outlines-named-twice"] += 1
                    continue
                taken.add(pid)
                for sp in subpaths(defs[pid]):
                    s = Shape(sp, I)
                    s.owner = (li, part)
                    theirs.append(s)
    M, nfit = fit(all_ours, theirs)
    Mi = inv(M)
    idx = Index(all_ours)
    pieces = []                                   # analyzer shapes that are no contour of ours: the cuts
    # One scale and offset per page is not the whole registration: our artwork's numbers are
    # rounded where they were drawn, so ink sits up to 0.033 u off the page fit (measured on
    # p162; 0.012 u on most pages), and the offset can change inside one word. Cut pieces are
    # moved by what is measured below, or they stick out of the outline on one side and leave a
    # strip of it bare on the other.
    drift = collections.defaultdict(list)
    for s in theirs:
        P = apply(Mi, s.P)
        q = idx.find(P, s.n)
        if q is not None and q.hit is None:
            q.hit = s.owner[0] if s.owner[0] is not None else -1
            stat["contours-matched"] += 1
            drift[q.owner[0]].append((P - q.P).mean(0))
        else:
            s.P = P
            s.bb = np.array([P[:, 0].min(), P[:, 1].min(), P[:, 0].max(), P[:, 1].max()])
            s.F = flat(s.sp, Mi)
            s.area = abs(area(s.F))
            pieces.append(s)
    open_els = collections.defaultdict(list)       # (wi, ei) -> its contours no analyzer contour equals
    for s in all_ours:
        if s.hit is None:
            open_els[s.owner].append(s)
    cut_of = collections.defaultdict(list)         # (wi, ei) -> [piece]
    for p in pieces:
        if p.owner[0] is None:
            stat["analyzer-word-level-unmatched"] += 1
            continue
        cand = []
        for key, shapes in open_els.items():
            if any(q.bb[0] - TOL <= p.bb[0] and q.bb[1] - TOL <= p.bb[1]
                   and q.bb[2] + TOL >= p.bb[2] and q.bb[3] + TOL >= p.bb[3] for q in shapes):
                cand.append(key)
        if not cand:
            stat["pieces-without-a-contour"] += 1
            continue
        if len(cand) > 1:
            # boxes of neighbouring runs overlap: the piece lies INSIDE the contour it was cut from
            stat["pieces-chosen-by-containment"] += 1
            key = max(cand, key=lambda k: chord_inside(p, open_els[k]))
        else:
            key = cand[0]
        cut_of[key].append(p)
    # A cut piece keeps the nodes of the outline it was cut from, so the piece itself says where it
    # sits: the median offset from its nodes to the element's own nodes. That is measured on the
    # very contour being replaced. The word's matched contours are the fallback only -- inside one
    # word they can disagree (p87 4:52:5: -0.012 and +0.018 u in x), and their median then fits
    # neither part (three words drew pieces 0.011-0.015 u off their outline that way).
    for key, ps in cut_of.items():
        E = np.vstack([q.P for q in open_els[key]])
        offs = []
        for p in ps:
            D = p.P[:, None, :] - E[None, :, :]
            dist = np.abs(D).max(2)
            j = dist.argmin(1)
            near = dist[np.arange(len(j)), j] < 2 * TOL
            offs.append(D[np.arange(len(j)), j][near])
        offs = np.vstack(offs)
        if len(offs) >= 4:
            d = np.median(offs, axis=0)
            stat["elements-placed-by-their-own-nodes"] += 1
            if os.environ.get("QSVG_DK_DRIFT_DBG"):
                wd = np.median(np.array(drift[key[0]]), axis=0) if drift.get(key[0]) else np.zeros(2)
                print("drift p%03d %s nodes %d own %.4f %.4f spread %.4f word %.4f %.4f" % (
                    page, ours[key[0]]["attrs"].get("data-wid"), len(offs), d[0], d[1],
                    float(np.abs(offs - d).max(1).mean()), wd[0], wd[1]), flush=True)
        elif drift.get(key[0]):
            d = np.median(np.array(drift[key[0]]), axis=0)
            stat["elements-placed-by-their-word"] += 1
        else:
            d = np.zeros(2)
            stat["elements-placed-by-the-page-fit-alone"] += 1
        stat["drift-max-micro"] = max(stat["drift-max-micro"], int(1e6 * float(np.abs(d).max())))
        for p in ps:
            p.P, p.F, p.bb = p.P - d, p.F - d, p.bb - np.array([d[0], d[1], d[0], d[1]])
            p.M = np.column_stack([Mi[:, :2], Mi[:, 2] - d])

    # where each analyzer word mostly lives among ours (for its letters that hold no body ink)
    home_votes = collections.defaultdict(collections.Counter)
    for s in all_ours:
        if s.hit is not None and s.hit >= 0:
            home_votes[letters[s.hit]["aword"]][s.owner[0]] += 1
    for (wi, ei), ps in cut_of.items():
        for p in ps:
            home_votes[letters[p.owner[0]]["aword"]][wi] += 1
    home = {aw: c.most_common(1)[0][0] for aw, c in home_votes.items()}
    of_aword = collections.defaultdict(list)
    for li, l in enumerate(letters):
        of_aword[l["aword"]].append(li)

    def of_aword_here(wi_):
        return [li for aw, h in home.items() if h == wi_ for li in of_aword[aw]]

    out, pos = [], 0
    for wi, w in enumerate(ours):
        out.append(src[pos:w["start"]])
        pos = w["end"]
        wid = w["attrs"].get("data-wid")
        qpc = w["attrs"].get("data-qpc") or ""
        body = collections.defaultdict(list)       # letter -> [raw body path]
        marks = collections.defaultdict(list)      # letter -> [mark element]
        loose_marks, word_level, dust = [], [], []
        unsplit = []                               # [(element, {letters})]
        run_of, has_body = {}, set()
        xs = collections.defaultdict(list)         # letter -> x extents of its ink, for "nearest"
        for ei, e in enumerate(w["els"]):
            a = e["attrs"]
            hits = [s.hit for s in e["shapes"]]
            cuts = cut_of.get((wi, ei), [])
            owners = [h for h in hits if h is not None and h >= 0]
            if a.get("data-kind") == "mark":
                if EL._is_word_level(a.get("data-mark")):
                    word_level.append(e["raw"])
                elif owners:
                    marks[collections.Counter(owners).most_common(1)[0][0]].append(e)
                else:
                    loose_marks.append(e)
                continue
            if not cuts and owners and len(set(owners)) == 1 and None not in hits:
                li = owners[0]
                body[li].append(e["raw"])          # uncut: our own element, byte for byte
                run_of.setdefault(li, ei)
                has_body.add(li)
                xs[li] += [x for s in e["shapes"] for x in (s.bb[0], s.bb[2])]
                stat["elements-verbatim"] += 1
                continue
            if not cuts and not owners:
                if sum(s.area for s in e["shapes"]) < DUST:
                    dust.append(e)                 # a speck the analyzer drops: ink of ours, not a run
                else:
                    unsplit.append((e, None))      # a real run the analyzer has nothing for (its own pending)
                continue
            per = collections.defaultdict(lambda: {"ours": [], "theirs": []})
            for s in e["shapes"]:
                if s.hit is not None and s.hit >= 0:
                    per[s.hit]["ours"].append(s)
            for p in cuts:
                per[p.owner[0]]["theirs"].append(p)
            if a.get("data-eid") in FILL.get(wid, {}):
                # his pick replaces the analyzer's cut of this run too (21:70:5, where one letter
                # was drawn inside its neighbour); the fills block below applies and gates it
                unsplit.append((e, set(per)))
                stat["analyzer-cuts-replaced-by-his-pick"] += 1
                continue
            lost = [s for s in e["shapes"] if s.hit == -1]
            want = net_area([s.F for s in e["shapes"]])
            got = sum(net_area([s.F for s in v["ours"]] + [p.F for p in v["theirs"]]) for v in per.values())
            err = abs(want - got) / max(abs(want), 1e-9)
            if err > AREA_TOL or lost or not per:
                unsplit.append((e, set(per)))
                stat["cuts-refused-area"] += 1
                notes.append("%s %s refused, area %.3f vs %.3f (%.2f%%)" % (wid, a.get("data-eid"), want, got, 100 * err))
                continue
            # Ink of this contour that no piece covers. `strips` returns everything wider than a
            # seam (SEAM), as polygons, so a slit of any length is seen.
            orig = [s.F for s in e["shapes"]]

            def covered():
                return [[s.F for s in v["ours"]] + [p.F for p in v["theirs"]]
                        + [r for t in v.get("strips", []) for r in t.rings] for v in per.values()]
            left = strips(orig, covered())
            if left and KASHIDA_ON:
                # Measured on the 2026-11-22 run: 180 strips, median width 0.054 u, the widest 0.18 u.
                # Every one lies between two neighbouring letters and touches both almost equally
                # (within 10% on all 180), so WHICH of the two takes it is close to a coin toss; no
                # ink is lost either way. The kashida clause below fired on none of them.
                # Abdullah, 2026-11-21: ink the cut leaves in no letter goes to the
                # connecting stroke (the analyzer's `kashida` part) it touches, and where it touches
                # none, to the letter piece it touches most. A kashida that only brushes a strip
                # lying along another letter does not take it: it needs half that letter's contact.
                from shapely.geometry import Polygon
                ks = [(li, p.owner[1] == "kashida", Polygon(p.F).buffer(0)) for li, v in per.items() for p in v["theirs"]]
                ks += [(li, False, Polygon(q.F).buffer(0)) for li, v in per.items() for q in v["ours"]]
                given = []
                for g in left:
                    if not g.buffer(-STRIP_MAX / 2).is_empty:
                        continue                      # not a slit: a whole piece is missing, and that is not placed
                    touch = [(g.buffer(0.03).intersection(kp).area, li, isk) for li, isk, kp in ks if g.distance(kp) < 0.03]
                    if not touch:
                        continue
                    top = max(t[0] for t in touch)
                    kas = [t for t in touch if t[2] and t[0] >= 0.5 * top]
                    best = max(kas) if kas else max(touch)
                    given.append((best[1], best[2], Strip(g), g.area))
                if len(given) == len(left):
                    for li, isk, st, ar in given:
                        per[li].setdefault("strips", []).append(st)
                    left = strips(orig, covered())
                    if not left:
                        stat["cuts-completed-by-strips"] += 1
                        for li, isk, st, ar in given:
                            stat["strips-to-kashida" if isk else "strips-to-letter"] += 1
                            stat["strip-area-max-milli"] = max(stat["strip-area-max-milli"], int(ar * 1000))
                        fixed.append([wid, a.get("data-eid"), len(given)])
                    else:
                        for v in per.values():
                            v.pop("strips", None)
            if not left:
                # The other side of the same coin: a piece that reaches OUTSIDE the contour it was
                # cut from by more than a seam. Such a letter's ink is replaced by its intersection
                # with the original contour. A guard: it fired at 112 cuts while pieces were placed
                # by the page fit, and at none since they are placed by their own nodes.
                og = _eo(orig)
                for li, v in per.items():
                    lg = _eo([s.F for s in v["ours"]] + [q.F for q in v["theirs"]])
                    for t in v.get("strips", []):
                        from shapely.geometry import Polygon as _P
                        lg = lg.union(_P(t.rings[0], t.rings[1:]).buffer(0))
                    out_of = lg.difference(og)
                    if out_of.is_empty or out_of.buffer(-SEAM / 2).is_empty:
                        continue
                    inside_ = lg.intersection(og)
                    v["ours"], v["theirs"] = [], []
                    v["strips"] = [Strip(g) for g in getattr(inside_, "geoms", [inside_])
                                   if g.geom_type == "Polygon" and g.area > 1e-5]
                    stat["letters-clipped-to-their-contour"] += 1
                left = strips(orig, covered())
            if left:
                unsplit.append((e, set(per)))
                stat["cuts-refused-gap"] += 1
                notes.append("%s %s refused: %d strip(s) of its ink, %.3f square units, are in no piece"
                             % (wid, a.get("data-eid"), len(left), sum(g.area for g in left)))
                continue
            stat["elements-cut"] += 1
            stat["area-err-max-ppm"] = max(stat["area-err-max-ppm"], int(err * 1e6))
            if err > 0.0003:
                errs.append([wid, a.get("data-eid"), int(err * 1e6)])
            Minv = inv(e["ctm"])
            for k, li in enumerate(sorted(per)):
                d = serial([s.sp for s in per[li]["ours"]], I) + "".join(serial([p.sp], mul(Minv, p.M)) for p in per[li]["theirs"])
                if d:
                    body[li].append('<path data-eid="%s-%d" data-kind="body" d="%s" fill="%s" fill-rule="evenodd" data-cut="1"/>'
                                    % (a.get("data-eid"), k, d, a.get("fill", "#231f20")))
                if per[li].get("strips"):
                    # a path of its own: drawn inside the piece's path, any overlap with it would
                    # cancel under even-odd
                    body[li].append('<path data-eid="%s-%ds" data-kind="body" d="%s" fill="%s" fill-rule="evenodd" data-cut="1"/>'
                                    % (a.get("data-eid"), k, serial([t.sp for t in per[li]["strips"]], Minv), a.get("fill", "#231f20")))
                run_of.setdefault(li, ei)
                has_body.add(li)
                xs[li] += [x for s in per[li]["ours"] for x in (s.bb[0], s.bb[2])]
                xs[li] += [x for p in per[li]["theirs"] for x in (p.bb[0], p.bb[2])]
                xs[li] += [x for t in per[li].get("strips", []) for x in (t.bb[0], t.bb[2])]
        # ---- his picks: a run left uncut here takes the pieces recorded for it in the fills file
        # (QSVG_DK_FILL: {word: {element: [[piece paths of one letter]...]}}, cut by another letter
        # build and picked by Abdullah on the review sheet). They are taken only if there is one
        # group per letter of the run and they pass the same area and coverage gates as any cut.
        filled = set()
        if unsplit and wid in FILL:
            for e, ls in unsplit:
                eid = e["attrs"].get("data-eid")
                run = sorted(ls) if ls else sorted(li for li in of_aword_here(wi) if letters[li]["q"] == "pending")
                groups = FILL[wid].get(eid) or []
                ok = bool(groups) and len(groups) == len(run)
                if ok:
                    polys = [[Shape(sp, e["ctm"]).F for raw in ps for sp in subpaths(re.search(r' d="([^"]*)"', raw).group(1))]
                             for ps in groups]
                    want = net_area([q.F for q in e["shapes"]])
                    got = sum(net_area(pl) for pl in polys)
                    ok = abs(want - got) / max(abs(want), 1e-9) <= AREA_TOL and not strips([q.F for q in e["shapes"]], polys)
                if not ok:
                    raise SystemExit("p%03d %s %s: the fill recorded for this run does not fit it (%d groups for %d "
                                     "letters, or it fails the area/coverage gate); the word build has changed under it"
                                     % (page, wid, eid, len(groups), len(run)))
                applied.append(["words", wid, eid])
                for li, ps, pl in zip(run, groups, polys):
                    body[li] += list(ps)
                    run_of.setdefault(li, w["els"].index(e))
                    has_body.add(li)
                    filled.add(li)
                    xs[li] += [x for P in pl for x in (P[:, 0].min(), P[:, 0].max())]
                stat["runs-filled-by-his-pick"] += 1
            unsplit = []
        # ---- which letters does this word hold
        order = set(has_body)
        for e, ls in unsplit:
            order |= ls or set()
        # letters that hold no body ink of their own and still are letters of this word: any the
        # analyzer gave marks to -- the dagger alif, a sign seated on a kashida the print does not
        # draw, and at 21:28:4 and 22:76:4 the hamza-alif whose seat the ya's stroke draws (their
        # ink is marks of ours) -- and the letters of a run the analyzer left pending
        awords = {letters[li]["aword"] for li in order} | {aw for aw, h in home.items() if h == wi}
        for aw in awords:
            if home.get(aw, wi) != wi:
                continue
            for li in of_aword[aw]:
                l = letters[li]
                if li in order:
                    continue
                if l["q"] == "pending" or li in marks:
                    order.add(li)
        pending = {li for li in order if letters[li]["q"] == "pending"}
        if not order and not unsplit and not dust:
            out.append(src[w["start"]:w["end"]])       # nothing of the analyzer here: the word as it was
            stat["words-untouched"] += 1
            continue
        order = sorted(order)
        cx = {li: (min(v) + max(v)) / 2 for li, v in xs.items() if v}

        def nearest(e):
            bb = np.array([s.bb for s in e["shapes"]])
            x = (bb[:, 0].min() + bb[:, 2].max()) / 2
            return min(cx, key=lambda k: abs(cx[k] - x)) if cx else None

        # a mark the analyzer filed under a letter that is not of this word, or under none: ours
        # decides the word, and within it the mark goes to the letter it is nearest to
        for li in list(marks):
            if li not in order:
                for e in marks.pop(li):
                    k = nearest(e)
                    if k is None:
                        word_level.append(e["raw"])
                    else:
                        marks[k].append(e)
                        stat["marks-kept-in-our-word"] += 1
                        placed.append([wid, e["attrs"].get("data-eid"), "kept-in-our-word"])
        for e in loose_marks:
            k = nearest(e)
            if k is None:
                word_level.append(e["raw"])
            else:
                marks[k].append(e)
                stat["marks-placed-by-position"] += 1
                placed.append([wid, e["attrs"].get("data-eid"), "by-position"])
        for e in dust:
            k = nearest(e)
            stat["dust-contours"] += 1
            if k is None:
                word_level.append(e["raw"])
            else:
                body[k].append(e["raw"])
        # ---- his corrections: a mark the analyzer filed under the wrong letter of the word goes to
        # the letter he named (tools/data/dk_fills.json "marks": the mark by where its outline
        # starts, the letter by its place in the word). A correction that no longer finds its
        # mark or its letter stops the build: the word has changed under it.
        for start, to in MARKS.get(wid, {}).items():
            hit = [(li, e) for li, es in marks.items() for e in es if e["attrs"]["d"].startswith("M" + start)]
            if len(hit) != 1 or not 0 <= to < len(order):
                raise SystemExit("p%03d %s: the mark correction at %s does not fit the word any more" % (page, wid, start))
            marks[hit[0][0]].remove(hit[0][1])
            marks[order[to]].append(hit[0][1])
            applied.append(["marks", wid, start])
            stat["marks-moved-by-his-correction"] += 1
        # ---- the text: ours. Each letter is paired with a character of the word's own string.
        def text_ch(li):
            ch = letters[li]["ch"]
            if ch in SEATED:
                return TATWEEL
            return L.HAMZA_MAP[ch][0] if ch in L.HAMZA_MAP else ch
        let = [{"ch": text_ch(li)} for li in order]
        at_of = dict(enumerate(L.align_to_qpc(let, qpc))) if qpc else {}

        def shown(k):
            g = at_of.get(k)
            return qpc[g["at"]] if g else letters[order[k]]["ch"]
        # ---- unsplit runs: one group for the letters whose ink could not be divided
        group_of = {}                                 # letter -> unsplit group number
        ugroups = []
        for e, ls in unsplit:
            ls = set(ls) if ls else set(pending)
            merged = None
            for gi, g in enumerate(ugroups):
                if g["letters"] & ls or (not ls and not g["letters"]):
                    merged = gi
                    break
            if merged is None:
                ugroups.append({"letters": set(ls), "els": [e]})
            else:
                ugroups[merged]["letters"] |= ls
                ugroups[merged]["els"].append(e)
        for gi, g in enumerate(ugroups):
            for li in g["letters"]:
                group_of[li] = gi
        runs, parts, emitted = {}, [], set()
        for k, li in enumerate(order):
            if li in group_of:
                gi = group_of[li]
                if gi in emitted:
                    continue
                emitted.add(gi)
                g = ugroups[gi]
                span = [j for j, x in enumerate(order) if x in g["letters"]]
                ats = [at_of[j]["at"] for j in span if at_of.get(j)]
                ri = runs.setdefault(("u", gi), len(runs))
                parts.append('<g class="letter" data-text="%s" data-index="%d" data-run="%d" data-unsplit="1"%s>'
                             % ("".join(shown(j) for j in span), span[0], ri,
                                ' data-at="%s"' % " ".join(str(x) for x in ats) if ats else ""))
                parts += [e["raw"] for e in g["els"]]
                for j in span:
                    parts += body.get(order[j], [])
                    parts += EL._marks_at([e["raw"] for e in marks.get(order[j], [])], at_of.get(j))
                parts.append("</g>")
                stat["runs-unsplit"] += 1
                stat["letters-in-unsplit-runs"] += len(span)
                continue
            g = at_of.get(k)
            if g:
                stat["letters-linked"] += 1
            ri = runs.setdefault(run_of.get(li, ("m", li)), len(runs))
            parts.append('<g class="letter" data-text="%s" data-index="%d" data-run="%d" data-src="%s" '
                         'data-conf="1.00"%s>' % (shown(k), k, ri, "fill" if li in filled else "dk",
                                                  ' data-at="%d"' % g["at"] if g else ""))
            parts += body.get(li, [])
            raws = [e["raw"] for e in marks.get(li, [])]
            if g and qpc[g["at"]:g["at"] + 2] == ALEF_HAMZA_MADDA:
                # hamza + alif is written U+0623 U+0653 in this text, and the print draws the
                # U+0653 as a fatha-shaped stroke: that stroke is the text's maddah, as the bundle
                # has named it since the first letter release (bundle_letters, "madda-linked")
                for j, r in enumerate(raws):
                    if 'data-mark="fatha"' in r:
                        raws[j] = r.replace('data-mark="fatha"', 'data-mark="maddah"', 1)
                        stat["maddah-of-hamza-alif"] += 1
                        break
            parts += EL._marks_at(raws, g)
            parts.append("</g>")
            stat["letters"] += 1
        for gi, g in enumerate(ugroups):               # a run with no letter to name it (no pending letters known)
            if gi not in emitted:
                ri = runs.setdefault(("u", gi), len(runs))
                parts.append('<g class="letter" data-text="" data-index="%d" data-run="%d" data-unsplit="1">' % (len(order), ri))
                parts += [e["raw"] for e in g["els"]]
                parts.append("</g>")
                stat["runs-unsplit"] += 1
                stat["runs-unsplit-unnamed"] += 1
                notes.append("%s unsplit run with no letters to name it" % wid)
        parts += word_level
        parts = EL._stamp_word(parts, qpc)
        # Every letter holds its ink (Abdullah, 2026-11-21). A letter with no body path takes as
        # its body the path the text link has stamped with the letter's OWN character: the small
        # alif stroke of a dagger alif (1,668 letters: the stroke IS that letter), and at 21:28:4
        # and 22:76:4 the hamza-alif the print draws as one small shape, which the analyzer files
        # under the next letter. The path keeps its name (data-mark); only its kind changes, so
        # the word-level release, where the same path is a mark, can still be matched to it.
        k = 0
        while k < len(parts):
            t = parts[k]
            if not (t.startswith("<g ") and 'class="letter"' in t):
                k += 1
                continue
            end = parts.index("</g>", k)
            at = re.search(r'data-at="(\d+)"', t)
            if at and not any('data-kind="body"' in x for x in parts[k + 1:end]):
                own = [j for j, x in enumerate(parts) if x.startswith("<path ") and 'data-kind="mark"' in x
                       and 'data-at="%s"' % at.group(1) in x[:x.find(" d=")]]
                if len(own) == 1:
                    j = own[0]
                    path = parts[j].replace('data-kind="mark"', 'data-kind="body"', 1)
                    if k < j < end:
                        parts[j] = path
                        stat["letters-whose-own-stroke-is-their-body"] += 1
                    else:
                        parts.pop(j)
                        if j < k:
                            k -= 1
                        parts.insert(k + 1, path)
                        stat["letters-given-their-ink-from-a-neighbour"] += 1
            k += 1
        for k, t in enumerate(parts):
            if t.startswith("<g ") and 'class="letter"' in t \
                    and not any('data-kind="body"' in x for x in parts[k + 1:parts.index("</g>", k)]):
                stat["letters-with-no-body"] += 1
                notes.append("%s letter %s holds no body ink" % (wid, (re.search(r'data-text="([^"]*)"', t) or [0, "?"])[1]))
        # One mark left without a character and one combining character left without a mark: they
        # are each other's. (The reading signs -- saktah, imalah, ishmam, tashil, the small noon --
        # are in this text under code points the mark table, built on the older text, does not
        # know; the count settles it without a table.) Two or more of either are left alone.
        used = {int(x) for t in parts for m in re.finditer(r'data-at="([\d ]+)"', t[:t.find(" d=") if " d=" in t else len(t)]) for x in m.group(1).split()}
        free = [i for i, c in enumerate(qpc) if unicodedata.category(c) == "Mn" and i not in used]
        loose = [k for k, t in enumerate(parts) if t.startswith("<path ") and 'data-kind="mark"' in t
                 and "data-at=" not in t[:t.find(" d=")] and not EL._is_word_level((re.search(r'data-mark="([^"]*)"', t) or [0, None])[1])]
        if len(free) == 1 and len(loose) == 1:
            parts[loose[0]] = parts[loose[0]].replace("<path ", '<path data-at="%d" ' % free[0], 1)
            stat["marks-linked-by-count"] += 1
            placed.append([wid, (re.search(r'data-eid="([^"]*)"', parts[loose[0]]) or [0, ""])[1], "linked-by-count"])
        done = "".join(parts)
        # the word-scale pass stamps a letter it links late at the FRONT of the tag; every reader
        # of these pages matches `<g class="letter"`, so the offset goes where the others are
        done = re.sub(r'<g data-at="([\d ]+)" class="letter"([^>]*)>', r'<g class="letter"\2 data-at="\1">', done)
        out.append(done)
        stat["words"] += 1
    out.append(src[pos:])
    res = "".join(out).replace('data-decomposition="word"', 'data-decomposition="letter"', 1)
    os.makedirs(out_dir, exist_ok=True)
    # every correction recorded for a word of this page must have been applied. One that finds
    # nothing to apply to (its element id is stale: ids are running numbers, and any change to the
    # word build renumbers them) would otherwise drop out without a word, and the cut he rejected
    # would come back.
    here = {w["attrs"].get("data-wid") for w in ours}
    owed = [["words", wid, eid] for wid in FILL if wid in here for eid in FILL[wid]]
    owed += [["marks", wid, start] for wid in MARKS if wid in here for start in MARKS[wid]]
    missed = [o for o in owed if o not in applied]
    if missed:
        raise SystemExit("p%03d: corrections of the fills file that found nothing to apply to: %s; the word build has "
                         "changed under them" % (page, missed))
    open(os.path.join(out_dir, "%03d.svg" % page), "w", encoding="utf-8").write(res)
    stat["our-contours"] = len(all_ours)
    stat["our-contours-unmatched"] = sum(1 for s in all_ours if s.hit is None)
    stat["analyzer-contours"] = len(theirs)
    stat["analyzer-letters"] = len(letters)
    stat["fit-contours"] = nfit
    rec = {"page": page, "fit": [round(float(x), 6) for x in (M[0, 0], M[0, 2], M[1, 2])],
           "stat": dict(stat), "notes": notes, "marks_placed": placed, "strips_given": fixed, "corrections_applied": applied,
           "area_errors_ppm": errs, "secs": round(time.time() - t0, 1)}
    json.dump(rec, open(os.path.join(out_dir, "%03d.notes.json" % page), "w"), ensure_ascii=False)
    return rec


def _job(a):
    try:
        return join_page(*a)
    except (Exception, SystemExit) as e:        # a page that fails says so, the rest go on, and main exits 1
        return {"page": a[0], "error": "%s: %s" % (type(e).__name__, e)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("first", type=int)
    ap.add_argument("last", type=int, nargs="?")
    ap.add_argument("--words", required=True)
    ap.add_argument("--dk", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--jobs", type=int, default=1)
    a = ap.parse_args()
    # the text tables load as EMPTY when their file is missing, and then nothing is linked and
    # nothing complains (2026-11-20: 8,700 marks lost their link that way). Stop instead.
    from tools import letters_lib as L
    for name in ("glyph_map", "glyph_widths", "qpc_mark_labels"):
        if not getattr(L, name)():
            raise SystemExit("join: letters_lib.%s() is empty -- its file is missing from %s/.cache" % (name, L.ROOT))
    pages = range(a.first, (a.last or a.first) + 1)
    for p in pages:
        for d in (a.words, a.dk):
            if not os.path.exists(os.path.join(d, "%03d.svg" % p)):
                raise SystemExit("join: %s has no page %03d" % (d, p))
    jobs = [(p, a.words, a.dk, a.out) for p in pages]
    total = collections.Counter()
    bad, applied = [], set()
    with ProcessPoolExecutor(a.jobs) as ex:
        for r in (ex.map(_job, jobs) if a.jobs > 1 else map(_job, jobs)):
            if "error" in r:
                bad.append(r)
                print("p%03d ERROR %s" % (r["page"], r["error"]), flush=True)
                continue
            applied |= {(o[0], o[1]) for o in r["corrections_applied"]}
            for k, v in r["stat"].items():
                total[k] = max(total[k], v) if "-max-" in k else total[k] + v
            print("p%03d %s fit %s %.1fs" % (r["page"], json.dumps(r["stat"], sort_keys=True), r["fit"], r["secs"]), flush=True)
    print("TOTAL", json.dumps(dict(total), sort_keys=True))
    print("FAILED pages:", [r["page"] for r in bad])
    # over the whole mushaf, every word the fills file names must have been met on some page
    if not bad and (pages[0], pages[-1]) == (1, 604):
        absent = sorted(({("words", w) for w in FILL} | {("marks", w) for w in MARKS}) - applied)
        if absent:
            print("ERROR corrections of the fills file whose word is on no page:", absent)
            return 1
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
