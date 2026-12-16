#!/usr/bin/env python3
"""Cut a run into its letters in the browser, without Inkscape.

    python3 tools/cut_sheet.py docs/defects/cut-by-hand-ny --port 8798

Abdullah, 2026-09-20: "I dont have any way to cut in the 2 pages you built" — Inkscape is
not on this machine, and the exported SVGs were only viewable.

**His hand never places geometry.** He drags a rough chord across the ink; the server keeps
only that chord and hands it to `letters_lib.cut_run`, the same function the pipeline cuts
with, which returns pieces whose every boundary curve is the run's own contour. The chord
acts only inside the painted strip it crosses. So a mouse tremor moves WHERE the crossing
happens by a fraction of a unit and cannot deform a letter — which is the standing rule in
CLAUDE.md ("let him set only that and re-derive the geometry from the ink").

**He may draw as many lines as a joint needs** (Abdullah, 2026-10-05: "improve the tool so I
can create more than one line for a signle split"). Two letters can meet at two or three
places — كا is the founding case: the kaf's arm and its lower loop both meet the alef's stem —
and one line can only close one bridge. So the lines are not counted against the letters any
more. The INK is counted: after the lines, it falls into connected pieces, each piece gets a
letter, and a letter may hold several pieces (in كا the kaf is the arm plus the loop, joined
only through the alef). Fewer pieces than letters is "not finished yet", never a refusal.

What it writes is byte-for-byte the shape `tools/ingest_run_svgs.py` already reads: one
<path> per letter inside <g id="artwork">, filled with that letter's legend colour, same
root attributes, same frame. A letter of several pieces is one path of several subpaths.
Nothing downstream changes.

A run that no chord can part (كا is the founding case) is saved with the `cannot-part`
button instead: the file is left whole and the reason recorded, which is a real answer about
the print, not a gap.
"""
import argparse
import hashlib
import json
import math
import os
import time
import traceback
import re
import sys
import threading

import numpy as np
import pathops
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import letters_lib as L            # noqa: E402
from tools import build_letter_labels as B    # noqa: E402

# The cut page names every piece: a bare ء the word build files in another group is its own letter here
# (QSVG_HAMZA_PIECE, `build_letter_cuts._regroup_by_pieces`). On for the cut page and its export/ingest whatever the
# build uses (=0 turns it off): p567 ٱلسَّمَآءُ showed 5 pieces under 4 names, and the ء took the ا's colour.
from tools import build_letter_cuts as _BLC  # noqa: E402
_BLC.HAMZAPIECE = os.environ.get("QSVG_HAMZA_PIECE", "1") != "0"
from tools.export_run_svgs import COLORS, PX, export as export_run  # noqa: E402

DIRS = []
NOTES = None          # <data>/cannot_part.json
DATA = None           # where volunteer answers, comments and logs live — never a run folder


def run_of(page, wid, text):
    """The run's body ink as one evenodd path in PAGE coordinates, and its letters."""
    words, _ = L.read_words(page)
    w = next((x for x in words if x["wid"] == wid), None)
    if w is None:
        return None
    letters, runs = B.align_runs(w)
    got = next(((lig, idx) for lig, idx in (runs or []) if lig["text"] == text), None)
    if got is None:
        return None
    lig, idx = got
    d = " ".join(p["d"] for p in lig["paths"] if p["kind"] == "body" and p["d"])
    return d, [letters[i]["ch"] for i in idx]


def read_head(path):
    s = open(path, encoding="utf-8").read()
    at = L.parse_attrs(re.search(r"<svg\b([^>]*)>", s, re.S).group(1))
    return at


def local_d(d, x0, y1, prec=4):
    """Page-coordinate path -> the file's own frame (x - x0, y1 - y), flattened."""
    out = []
    for poly in L.flatten(d):
        out.append("M" + " L".join("%.*f %.*f" % (prec, px - x0, prec, y1 - py)
                                   for px, py in poly) + " Z")
    return " ".join(out)


def to_page(pts, x0, y1):
    return [(p[0] + x0, y1 - p[1]) for p in pts]



def walk_out(cut, polys, z=16, step=0.04, clear=0.15, margin=0.12, maxin=5.0):
    """Push a drawn chord's two ends outward along its own direction until each has LEFT
    the ink — and if an end never leaves, do not push it at all.

    `cut_run` paints the chord as drawn (plus a third of a unit) and then labels what is
    left, so a line that stops inside the ink leaves a bridge around its tip and the two
    sides never separate. That is what a hand drag naturally does: the stroke ends where
    the mouse button came up, not where the letter ends. CLAUDE.md states the remedy —
    he sets the crossing, "the endpoints walk out to the contour, they are never placed
    by hand". So the position and angle are his; where it stops is the ink's.

    The stop condition is EXIT, not distance, and that distinction was paid for. A chord
    drawn nearly ALONG a stroke never exits, so any distance cap just decides how much of
    that stroke gets sliced lengthwise: on نحن p40 (Abdullah, 2026-09-20, "why does it
    extend the cut") a flat 4u cap turned his 0.72u chord into 5.10u, cut the ح's top arm
    down its length and handed it to the ن, whose piece then reached x -98.30 where its
    own ink ends at -93.89. A cap of a quarter of the run diagonal was worse still: at 9u
    the walk reached the next stroke and rejoined, and the run stopped parting at all.
    Capping to the chord's own length fixed his case and broke the opposite one — a 0.11u
    stub across a neck no longer reached daylight.

    So: walk while inside the ink, and stop `clear` past the last ink seen. If an end is
    still inside after `maxin` units of travel, it is running along a stroke rather than
    across one — leave that end where he put it, plus the bare `margin` that lets the
    painted strip close. An honest refusal to extend beats a confident wrong cut.
    """
    x0b, y0b, x1b, y1b = L.bbox(polys)
    pad = maxin + 1.0
    x0, y0 = x0b - pad, y0b - pad
    ink = L.raster(polys, x0, y0, (x1b - x0b) + 2 * pad, (y1b - y0b) + 2 * pad, z)
    H, W = ink.shape

    def solid(px, py):
        c, r = int((px - x0) * z), int((py - y0) * z)
        return 0 <= r < H and 0 <= c < W and bool(ink[r, c])

    if len(cut) < 2:
        raise L.CutError("degenerate chord")
    A, B = cut[0], cut[-1]
    dx, dy = B[0] - A[0], B[1] - A[1]
    n = math.hypot(dx, dy) or 1e-9
    out = []
    def near_ink(px, py, rad=0.10):
        r = max(1, int(rad * z))
        c0, r0 = int((px - x0) * z), int((py - y0) * z)
        for rr in range(r0 - r, r0 + r + 1):
            for cc in range(c0 - r, c0 + r + 1):
                if 0 <= rr < H and 0 <= cc < W and ink[rr, cc]:
                    return True
        return False

    for end, (ux, uy) in ((A, (-dx / n, -dy / n)), (B, (dx / n, dy / n))):
        # An end already in open air has no bridge to cut, so it must not move. Walking on
        # to "the next exit" makes the walk hunt for ink further along the line and step
        # past THAT — on لحمد p556 it turned a 3.04u chord into 8.15u while the other two
        # chords of the same cut grew 0.24u (Abdullah, 2026-09-21, "why my cut is
        # extended"). A small disc, not a single pixel: whether one sample lands on ink
        # flips with the raster origin, which is the instability that broke نى p6.
        if not near_ink(end[0], end[1]):
            out.append((end[0] + ux * margin, end[1] + uy * margin))
            continue
        # Walk the whole allowance and remember the LAST ink seen. Breaking at the first
        # empty sample is wrong: an end that came up inside a counter or a hollow is
        # already "not on ink" while the stroke it has to cross is still ahead of it. It
        # is also unstable — whether the very first sample lands on ink flips with a
        # one-pixel change in the raster origin, which is how نى p6 parted at one padding
        # and refused at another with the same chord.
        t, last_ink = 0.0, None
        while t <= maxin:
            if solid(end[0] + ux * t, end[1] + uy * t):
                last_ink = t
            elif last_ink is not None and t - last_ink >= clear:
                break
            t += step
        if last_ink is None:
            t_end = margin                         # nothing ahead: he ended in open air
        elif last_ink >= maxin - 2 * step:
            t_end = margin                         # still in ink at the end: along a stroke
        else:
            t_end = last_ink + clear + margin      # out in the clear, just past the ink
        out.append((end[0] + ux * t_end, end[1] + uy * t_end))
    return [out[0], out[1]]


REFUSALS = None          # <data>/refused.jsonl


def _log(row):
    """Every refusal, with the chords exactly as drawn.

    Abdullah, 2026-09-21: "why not accepting my input". The answer had to be reconstructed
    from a screenshot, by eye, in viewBox units — which tests a chord I invented, not the one
    he drew. A tool that refuses a person's work owes a record of what it refused.
    """
    try:
        with open(REFUSALS, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except Exception as e:                               # noqa: BLE001
        # the log must never break a save, but a lost refusal record must not be silent either
        print("cut_sheet: could not log a refusal to %s: %s" % (REFUSALS, e), file=sys.stderr)


def _append(name, row):
    """One JSON line into <data>/<name>. Every save and every comment carries who made it."""
    with open(os.path.join(DATA, name), "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def comments():
    f = os.path.join(DATA, "comments.jsonl")
    out = {}
    if os.path.exists(f):
        for line in open(f, encoding="utf-8"):
            r = json.loads(line)
            out.setdefault(r["f"], []).append(r)
    return out


def existing(path):
    """What a file already holds: its letter pieces if it has been cut, else nothing.

    A volunteer who comes back to a run must see their own answer, not the whole ink again —
    otherwise the only way to check a saved cut is to redo it.
    """
    s = open(path, encoding="utf-8").read()
    art = re.search(r'<g id="artwork">(.*?)</g>', s, re.S)
    ps = re.findall(r'<path id="L(\d+)" d="([^"]*)"', art.group(1) if art else "")
    if len(ps) < 2:
        return None, None
    return [d for _, d in ps], [int(k) for k, _ in ps]


def rewind_evenodd(d):
    """Re-wind a run's contours so NON-ZERO winding agrees with EVEN-ODD: outlines one way,
    the holes inside them the other.

    `letters_lib.to_path` builds a path with fillType NON-ZERO, while every raster in this
    project reads the same contours EVEN-ODD. They agree until a counter happens to be wound
    the same way as the outline it sits in — then the boolean ops treat that counter as
    filled and the rasters treat it as a hole. `cut_run`'s closing guard compares the two and
    refuses the cut.

    Measured on لحكمة p37 (Abdullah, 2026-09-21, "pieces do not reproduce the run"): the ة's
    piece claimed 428 px outside the run against 15-45 px of ordinary edge noise on the other
    four letters, and the guard's blob read 392 px at 48 px/u. His four chords were right the
    whole time. Re-wound, the same chords part the run.

    Done here and NOT in `to_path`, which the emitter shares: changing how every run in the
    pipeline is wound is a build change, and it needs the bench and the pixel audit behind it
    before it goes anywhere near the artwork.
    """
    polys = [list(q) for q in L.flatten(d)]
    out = []
    for i, q in enumerate(polys):
        pt = q[0]
        depth = sum(1 for j, r in enumerate(polys) if j != i and L._pip(pt, r))
        area = L._shoelace(q)
        want_ccw = (depth % 2 == 0)              # outline, hole, island, ...
        if (area > 0) != want_ccw:
            q = q[::-1]
        out.append(q)
    return " ".join("M" + " L".join("%.6f %.6f" % (x, y) for x, y in q) + " Z" for q in out)


def _cut_minimal(dw, cuts, step=0.2, most=1.5):
    """Cut with the SHORTEST chords that work, growing only the one that fails.

    Abdullah, 2026-09-21, on لجلا p545: "لا cut should not extend". He is right, and the old
    rule was wrong in principle: it walked both ends outward until they left the ink, whether
    or not that was needed, so a chord that already parted the run was still lengthened and
    the line he saw was not the line he drew.

    Extension is not a matter of taste — it is forced, or it is unwanted. `cut_run` paints the
    chord as given, so a chord stopping inside the ink leaves a bridge and parts nothing; that
    is the only reason to grow one. So: start from what he drew plus the bare margin that lets
    the painted strip close, and grow ONLY the chord `cut_run` names, a fifth of a unit at a
    time, stopping the moment the run parts. What comes back is the shortest chord through his
    own crossing, at his own angle, that does the job.

    `most` is the furthest EACH END may travel, and it is deliberately small. Let it run and
    the loop stops being a repair and starts being a search: on an early لحمد p556 attempt it
    grew three 7u chords to 16-19u, well outside the run, and called that a cut. A chord that
    needs to double in length is not his crossing any more. Refuse and say so.

    This also subsumes the two failures the old walk produced: it cannot run 5u down a stroke
    on لحمد p556, and it cannot slice the ح's arm on نحن p40, because it never grows a chord
    that is already working.
    """
    if not cuts:
        return [dw], cuts
    grown = [_extend(c, 0.12) for c in cuts]
    if most <= 0:                        # as drawn plus the margin, nothing grown
        return L.cut_run(dw, grown), grown
    tries = 0
    while True:
        try:
            return L.cut_run(dw, grown), grown
        except L.CutError as e:
            k = e.info.get("piece")
            tries += 1
            if k is None or not (0 <= k < len(grown)) or tries > int(most / step) * len(grown):
                raise _explain(e, grown, dw)
            A, B = grown[k][0], grown[k][-1]
            if math.hypot(B[0] - A[0], B[1] - A[1]) > math.hypot(
                    cuts[k][-1][0] - cuts[k][0][0], cuts[k][-1][1] - cuts[k][0][1]) + 2 * most:
                raise _explain(e, grown, dw)
            grown[k] = _extend(grown[k], step)


def _cut_by_solid(d, cuts, most=1.5):
    """Cut a run whose ink is ALREADY in several solids one solid at a time.

    `cut_run` names chords + 1 pieces, so across two solids it finds one component more than
    it has names for and hands the spare to the nearest named one. On لربه p600 (two solids,
    ل|ر and ب|ه, two chords) the ر is nearest the ل across the chord's own painted strip, so
    the chord between them "does not separate its letters" and a correct answer was refused
    (Abdullah, 2026-10-05, "why is not accepting my cut"). Each chord alone parts its solid.
    So every chord goes to the solid it crosses and each solid is cut by itself; a solid no
    chord crosses is already whole. Tried only after the whole-run cut has refused, so a run
    that was accepted before is cut exactly as before.
    """
    import numpy as np
    parts = split_solids(d)
    polys = [L.flatten(p) for p in parts]
    x0b, y0b, x1b, y1b = L.bbox([q for ps in polys for q in ps])
    x0, y0, z = x0b - 1.0, y0b - 1.0, 16
    inks = [L.raster(ps, x0, y0, (x1b - x0b) + 2, (y1b - y0b) + 2, z) for ps in polys]
    mine = [[] for _ in parts]
    for k, c in enumerate(cuts):
        A, B = c[0], c[-1]
        hits = []
        for ink in inks:
            H, W = ink.shape
            n = 0
            for t in np.linspace(0.0, 1.0, 41):
                r = int((A[1] + (B[1] - A[1]) * t - y0) * z)
                cc = int((A[0] + (B[0] - A[0]) * t - x0) * z)
                n += bool(0 <= r < H and 0 <= cc < W and ink[r, cc])
            hits.append(n)
        if max(hits) == 0:
            raise L.CutError("chord off the ink", piece=k)
        mine[hits.index(max(hits))].append(k)
    pieces, grown = [], list(cuts)
    for p, ks in zip(parts, mine):
        if not ks:
            pieces.append(p)
            continue
        got, used = _cut_minimal(rewind_evenodd(p), [cuts[k] for k in ks], most=most)
        pieces.extend(got)
        for k, u in zip(ks, used):
            grown[k] = u
    return pieces, grown


def _extend(c, by):
    A, B = c[0], c[-1]
    dx, dy = B[0] - A[0], B[1] - A[1]
    n = math.hypot(dx, dy) or 1e-9
    ux, uy = dx / n, dy / n
    return [(A[0] - ux * by, A[1] - uy * by), (B[0] + ux * by, B[1] + uy * by)]


def _explain(e, cuts, dw):
    """Name the chord that failed and, when the ink can settle it, say why."""
    k = e.info.get("piece")
    if k is None or not (0 <= k < len(cuts)):
        return e
    where = ("the rightmost chord" if k == 0 else
             "the leftmost chord" if k == len(cuts) - 1 else
             "chord %d from the right" % (k + 1))
    flanks = e.info.get("letters")
    if not (isinstance(flanks, (list, tuple)) and len(set(flanks)) == 1):
        return L.CutError("%s: %s" % (where, e.why))
    # both flanks in one piece: it is running ALONG a stroke. Does crossing it work?
    A, B = cuts[k][0], cuts[k][-1]
    mx, my = (A[0] + B[0]) / 2.0, (A[1] + B[1]) / 2.0
    dx, dy = B[0] - A[0], B[1] - A[1]
    n = math.hypot(dx, dy) or 1e-9
    px, py = -dy / n, dx / n
    perp = False
    for half in (n / 2.0, n, n * 1.5):
        trial = list(cuts)
        trial[k] = [(mx - px * half, my - py * half), (mx + px * half, my + py * half)]
        try:
            L.cut_run(dw, trial)
            perp = True
            break
        except L.CutError:
            continue
    return L.CutError(
        "%s does not part the ink — both its sides are still the same piece, so it is running "
        "along a stroke rather than across one.%s"
        % (where, "  A chord across it, at the same spot, does part the run."
           if perp else "  Try a different crossing."))


def split_solids(d, z=16):
    """Split one piece into its CONNECTED solids, as separate paths.

    `cut_run` returns one piece per chord plus one, but a run whose ink already lies in
    two separate solids needs fewer chords than it has letters: لحيوة p480 is five letters
    in two solids, and three chords part it into four pieces holding five solids. Counting
    chords therefore refuses a complete answer (Abdullah, 2026-09-20, "I draw correct cuts
    for all but some it didnt accept"); counting solids accepts it. That is his own rule
    from CLAUDE.md — a cut is owed only where the solids are FEWER than the letters.
    """
    import numpy as np
    from scipy import ndimage
    polys = L.flatten(d)
    if not polys:
        return []
    x0b, y0b, x1b, y1b = L.bbox(polys)
    x0, y0 = x0b - 1.0, y0b - 1.0
    ink = L.raster(polys, x0, y0, (x1b - x0b) + 2, (y1b - y0b) + 2, z)
    lab, n = ndimage.label(ink, structure=np.ones((3, 3), bool))
    if n <= 1:
        return [d]
    H, W = lab.shape
    keep = max(20, int(0.005 * ink.sum()))
    sizes = np.bincount(lab.ravel())
    groups = {}
    for poly in polys:
        best = None
        for px, py in poly:                      # a contour sits on its solid's boundary
            c, r = int((px - x0) * z), int((py - y0) * z)
            for dr in (0, -1, 1):
                for dc in (0, -1, 1):
                    rr, cc = r + dr, c + dc
                    if 0 <= rr < H and 0 <= cc < W and lab[rr, cc]:
                        best = int(lab[rr, cc])
                        break
                if best:
                    break
            if best:
                break
        groups.setdefault(best or 0, []).append(poly)
    out = []
    for cid, ps in groups.items():
        if cid and sizes[cid] < keep:
            continue
        out.append(" ".join("M" + " L".join("%.4f %.4f" % (x, y) for x, y in q) + " Z" for q in ps))
    return out or [d]


MARGIN = 0.12        # what every line starts with: the bare margin that lets its strip close
GROW_STEP = 0.2      # `_cut_minimal`'s step and limit, per END of a line
GROW_MOST = 1.5
GAP_PX = 3.0         # air this long along a line, at the cutter's zoom, parts two crossings


def _ink_frame(d, z=8):
    """The raster `cut_run` draws for `d` — same flatten, frame and zoom — so a component
    found here is exactly the component the cutter will find."""
    polys = L.flatten(d)
    bx0, by0, bx1, by1 = L.bbox(polys)
    x0, y0 = bx0 - 1.0, by0 - 1.0
    return L.raster(polys, x0, y0, bx1 - bx0 + 2.0, by1 - by0 + 2.0, z), x0, y0, z


def _touch_ink(d, lines):
    """A line that touches no ink is not an answer about any joint. Refused by number, so the
    page can drop that line and keep the others."""
    ink, x0, y0, z = _ink_frame(d)
    H, W = ink.shape
    for i, c in enumerate(lines):
        if not (L._paint(_extend(c, MARGIN), x0, y0, z, W, H) & ink).any():
            raise L.CutError("line %d touches no ink" % (i + 1), line=i)


def _cut_as_before(d, lines, S, n):
    """One line per owed joint, cut in one pass: the rule every saved answer was cut under.

    Tried first whenever he has drawn exactly as many lines as the old rule asked for, so an
    answer that was accepted before re-cuts to the same ink, byte for byte (178 of 178 saves
    replayed, 2026-10-05). Anything this refuses goes to `_cut_components`.

    It no longer GROWS a chord. Not one of those 178 needed more than the 0.12 margin, and
    growth here answers "which chord fails", not "which joint did he draw": on كا p566 a lone
    line down the loop's top joint, which parts nothing while the loop still meets the stem at
    its foot, grew 1.5u up the stem's edge, cut the ARM off instead, and was accepted as a
    finished two-letter cut. `_cut_components` grows only an end that stops inside the ink,
    and keeps the growth only when the part he drew then parts.
    """
    # cut k lies between letter k and k+1, and letter 0 is the RIGHTMOST: reading order is
    # right to left, so the chords go in by descending midpoint x
    order = sorted(range(len(lines)), key=lambda i: -sum(p[0] for p in lines[i]) / len(lines[i]))
    cuts = [lines[i] for i in order]
    dw = rewind_evenodd(d)
    try:
        pieces, grown = _cut_minimal(dw, cuts, most=0)
    except L.CutError as e:
        if S == 1:
            raise
        try:
            pieces, grown = _cut_by_solid(d, cuts, most=0)
        except L.CutError:
            raise e
    if S == 1:
        solids = pieces                      # fragments of a letter stay with their letter
    else:
        solids = [q for p in pieces for q in split_solids(p)]
        if len(solids) != n:
            raise L.CutError("that gives %d pieces for %d letters" % (len(solids), n))
    used = [None] * len(lines)
    for k, i in enumerate(order):
        used[i] = grown[k]
    return solids, used, []


class _Solid:
    """One connected solid of the run, rastered the way `cut_run` will raster it."""

    def __init__(self, d):
        self.d = d
        self.dw = rewind_evenodd(d)
        self.ink, self.x0, self.y0, self.z = _ink_frame(self.dw)
        self.min_px = max(20, int(0.02 * self.ink.sum()))     # `cut_run`'s own floor

    def crossings(self, A, u, t0, t1):
        """Where the line A + u·t (t0 ≤ t ≤ t1) crosses this solid's ink, as (lo, hi) spans of
        t: one per stretch of ink, padded half-way into the air on each side, never past the
        line's own ends. A line that crosses two strokes is two crossings — two bridges, which
        may be one joint or two — and each acts only across its own stroke."""
        H, W = self.ink.shape
        P0 = (A[0] + u[0] * t0, A[1] + u[1] * t0)
        P1 = (A[0] + u[0] * t1, A[1] + u[1] * t1)
        rr, cc = np.nonzero(L._paint([P0, P1], self.x0, self.y0, self.z, W, H) & self.ink)
        if not len(rr):
            return []
        t = np.sort((self.x0 + (cc + 0.5) / self.z - A[0]) * u[0]
                    + (self.y0 + (rr + 0.5) / self.z - A[1]) * u[1])
        brk = np.nonzero(np.diff(t) > GAP_PX / self.z)[0]
        spans, s0 = [], 0
        for b in brk:
            spans.append((float(t[s0]), float(t[b])))
            s0 = b + 1
        spans.append((float(t[s0]), float(t[-1])))
        out = []
        for k, (a, b) in enumerate(spans):
            lo = a - (min(0.5, (a - spans[k - 1][1]) / 2.0) if k else 0.5)
            hi = b + (min(0.5, (spans[k + 1][0] - b) / 2.0) if k + 1 < len(spans) else 0.5)
            lo, hi = max(lo, t0), min(hi, t1)
            if hi - lo < 2.0 / self.z:                      # too short to carry a normal
                mid = (lo + hi) / 2.0
                lo, hi = max(t0, mid - 1.0 / self.z), min(t1, mid + 1.0 / self.z)
            out.append((lo, hi))
        return out

    def label(self, polys):
        """Paint every crossing at once, label what is left, and find each crossing's two
        flanks exactly as `cut_run` does. A flank pair is None when the crossing alone does
        not part the ink it crosses."""
        from scipy import ndimage
        H, W = self.ink.shape
        free = self.ink.copy()
        for pl in polys:
            free &= ~L._paint(pl, self.x0, self.y0, self.z, W, H)
        lab, _ = ndimage.label(free, structure=L._FOUR)
        sizes = np.bincount(lab.ravel())
        return lab, [self.flank(pl, free, lab, sizes) for pl in polys], free, sizes

    def flank(self, pl, free, lab, sizes):
        """`cut_run`'s own test of one polyline: the components either side of it at its
        middle, then further out, the first pair that differs and is not a crumb."""
        H, W = free.shape
        z = self.z

        def rc(p):
            return (min(H - 1, max(0, int((p[1] - self.y0) * z))),
                    min(W - 1, max(0, int((p[0] - self.x0) * z))))

        A, B = pl[0], pl[-1]
        nn = math.hypot(B[0] - A[0], B[1] - A[1]) or 1e-9
        nrm = (-(B[1] - A[1]) / nn, (B[0] - A[0]) / nn)
        for mid in L._along(pl, [0.5, 0.4, 0.6, 0.3, 0.7, 0.2, 0.8, 0.1, 0.9]):
            pair = []
            for sgn in (1, -1):
                q = L._nearest_true(free, rc((mid[0] + nrm[0] * sgn * 3.0 / z,
                                              mid[1] + nrm[1] * sgn * 3.0 / z)), 3)
                pair.append(int(lab[q]) if q else 0)
            if pair[0] and pair[1] and pair[0] != pair[1] \
                    and sizes[pair[0]] >= self.min_px and sizes[pair[1]] >= self.min_px:
                return tuple(sorted(pair))
        return None

    def in_ink(self, p):
        H, W = self.ink.shape
        r, c = int((p[1] - self.y0) * self.z), int((p[0] - self.x0) * self.z)
        return bool(self.ink[max(0, r - 1):min(H, r + 2), max(0, c - 1):min(W, c + 2)].any())

    def anchor(self, mask):
        """A point deep inside one component: what `cut_run`'s refs name it by."""
        from scipy import ndimage
        dt = ndimage.distance_transform_edt(mask)
        r, c = np.unravel_index(int(np.argmax(dt)), dt.shape)
        return (self.x0 + (c + 0.5) / self.z, self.y0 + (r + 0.5) / self.z)


def _unit(c):
    A, B = c[0], c[-1]
    n = math.hypot(B[0] - A[0], B[1] - A[1]) or 1e-9
    return A, ((B[0] - A[0]) / n, (B[1] - A[1]) / n), n


def _state(solids, lines, ext):
    """Every solid's crossings, with all of them painted: [(crossings, labels, flanks)].
    A crossing is (line, lo, hi, polyline)."""
    out = []
    for s in solids:
        cr = []
        for i, c in enumerate(lines):
            A, u, ln = _unit(c)
            for lo, hi in s.crossings(A, u, -ext[i][0], ln + ext[i][1]):
                cr.append((i, lo, hi, [(A[0] + u[0] * lo, A[1] + u[1] * lo),
                                       (A[0] + u[0] * hi, A[1] + u[1] * hi)]))
        lab, fl, free, sizes = s.label([c[3] for c in cr])
        out.append((cr, lab, fl, free, sizes))
    return out


def _parts_within(solids, st, i, a, b):
    """Does line i part the ink somewhere along the stretch a..b of itself — the part he DREW?

    Asked of a grown line about its drawn stretch only: growth that parts a different stroke
    out at the grown tip has found some other joint, not closed the bridge around his own."""
    for s, (cr, lab, _fl, free, sizes) in zip(solids, st):
        for c in cr:
            if c[0] != i:
                continue
            lo, hi = max(c[1], a), min(c[2], b)
            if hi - lo < 2.0 / s.z:
                continue
            P, Q = c[3]
            n = (c[2] - c[1]) or 1e-9
            pl = [(P[0] + (Q[0] - P[0]) * (lo - c[1]) / n, P[1] + (Q[1] - P[1]) * (lo - c[1]) / n),
                  (P[0] + (Q[0] - P[0]) * (hi - c[1]) / n, P[1] + (Q[1] - P[1]) * (hi - c[1]) / n)]
            if s.flank(pl, free, lab, sizes):
                return True
    return False


def _grow(solids, lines):
    """Lengthen only the line ends that stop INSIDE the ink and leave their crossing joined.

    The rule `_cut_minimal` set, per end instead of per chord: extension is forced or it is
    unwanted. An end in open air has no bridge around its tip and never moves; an end that
    came up inside a stroke grows a fifth of a unit at a time, at most `GROW_MOST`, and the
    growth is kept only when the stretch he DREW then parts the ink. Two short lines at one
    joint cannot part it one at a time — each leaves the other's bridge — so those grow
    together, and only the ones whose drawn stretch parts keep the growth.
    """
    ext = [[MARGIN, MARGIN] for _ in lines]
    cap = MARGIN + GROW_MOST + 1e-9
    drawn = [_unit(c)[2] for c in lines]

    def parts(st, i):
        return _parts_within(solids, st, i, 0.0, drawn[i])

    st = _state(solids, lines, ext)
    for _ in range(4 * len(lines) + 4):
        stuck = {}
        for s, (cr, _lab, fl, _free, _sz) in zip(solids, st):
            for (i, lo, hi, _pl), f in zip(cr, fl):
                if f:
                    continue
                A, u, ln = _unit(lines[i])
                for e, t in enumerate((-ext[i][0], ln + ext[i][1])):
                    if abs((lo, hi)[e] - t) < 1e-9 and ext[i][e] + GROW_STEP <= cap \
                            and s.in_ink((A[0] + u[0] * t, A[1] + u[1] * t)):
                        stuck.setdefault(i, set()).add(e)
        stuck = {i: es for i, es in stuck.items() if not parts(st, i)}
        if not stuck:
            break
        moved = False
        for i, ends in sorted(stuck.items()):          # one line at a time
            keep = list(ext[i])
            while all(ext[i][e] + GROW_STEP <= cap for e in ends):
                for e in ends:
                    ext[i][e] += GROW_STEP
                st2 = _state(solids, lines, ext)
                if parts(st2, i):
                    st, moved = st2, True
                    break
            else:
                ext[i] = keep
            if moved:
                break
        if not moved and len(stuck) > 1:                 # several short lines at one joint
            keep = {i: list(ext[i]) for i in stuck}
            while all(ext[i][e] + GROW_STEP <= cap for i, es in stuck.items() for e in es):
                for i, es in stuck.items():
                    for e in es:
                        ext[i][e] += GROW_STEP
                st2 = _state(solids, lines, ext)
                won = [i for i in stuck if parts(st2, i)]
                if won:
                    for i in stuck:
                        if i not in won:
                            ext[i] = keep[i]
                    st, moved = _state(solids, lines, ext), True
                    break
            else:
                for i in stuck:
                    ext[i] = keep[i]
        if not moved:
            break
    return ext, st


def _chain(nodes, joints):
    """The nodes in order along a path of joints, or None when the joints do not form one."""
    if len(nodes) == 1:
        return list(nodes)
    nb = {v: [] for v in nodes}
    for j in joints:
        a, b = tuple(j)
        nb[a].append(b)
        nb[b].append(a)
    ends = [v for v in nodes if len(nb[v]) == 1]
    if len(joints) != len(nodes) - 1 or any(len(x) > 2 for x in nb.values()) or len(ends) != 2:
        return None
    seq, prev = [min(ends)], None
    while len(seq) < len(nodes):
        nxt = [w for w in nb[seq[-1]] if w != prev]
        if not nxt:
            return None
        prev = seq[-1]
        seq.append(nxt[0])
    return seq if len(set(seq)) == len(nodes) else None


def _cut_run_safe(dw, cuts, refs):
    """`L.cut_run`, with skia's refusal turned into a refusal of ours.

    skia's boolean op can fail outright ("operation did not succeed") when a chord end lands on
    a vertex it cannot resolve -- فكيف p88 on 2026-10-07, the ك|ي line, every try. Raised as
    `PathOpsError` it escaped both fallbacks in `_cut_graph` and reached the page as a blank
    "could not cut". A hair of growth along the chord's own direction moves the end off the
    vertex and the same cut goes through; only then is it a `CutError` like any other.
    """
    import pathops
    last = None
    for by in (0.0, 0.03, -0.03, 0.07):
        try:
            grown = cuts if by == 0.0 else [[_extend(pl, by) for pl in c] for c in cuts]
            return L.cut_run(dw, grown, refs=refs)
        except pathops.PathOpsError as e:
            last = e
    raise L.CutError("boolean op failed", detail=str(last))


def _connected(nodes, joints):
    """Do the joints link every node to every other?"""
    nb = {v: set() for v in nodes}
    for j in joints:
        a, b = tuple(j)
        nb[a].add(b)
        nb[b].add(a)
    seen, todo = {nodes[0]}, [nodes[0]]
    while todo:
        for w in nb[todo.pop()] - seen:
            seen.add(w)
            todo.append(w)
    return len(seen) == len(nodes)


def _cut_graph(dw, nodes, joints, anchors):
    """{component: piece} for one solid. Along a chain this is ONE `cut_run`, every component
    its own 'letter' named by an anchor (`refs`), every joint a chord set — the cutter's own
    mechanism for two letters that meet at more than one place. A component touching three
    others has no chain through it, so it is taken off by itself first: one cut along all of
    its crossings, the rest of the solid as one region of several anchors."""
    if len(nodes) == 1:
        return {nodes[0]: dw}
    if not _connected(nodes, joints):
        # Pieces no joint links can never be parted from each other, whatever is taken off
        # first: every branch below ends on two pieces and no line. Taking off a MIDDLE piece
        # of a chain leaves two such halves, and the search below used to try every order of
        # taking off the rest before saying so -- 3,587 cuts and 74 s on لمستضعفين p90 with
        # his 7 lines (2026-10-16), refused as "too slow" seven times. Said at once instead.
        raise L.CutError("a piece is cut off from the others by no line")
    seq = _chain(nodes, joints)
    if seq:
        cuts = [joints[frozenset((seq[k], seq[k + 1]))] for k in range(len(seq) - 1)]
        try:
            return dict(zip(seq, _cut_run_safe(dw, cuts, refs=[[anchors[v]] for v in seq])))
        except L.CutError:
            if len(seq) == 2:
                raise
    # One joint at a time. Where three pieces meet at a point — the kaf's arm, its loop and the
    # alef's stem on كا p566 — two lines meet there too, their painted strips overlap, and a
    # one-pass cut gives that ink to both sides ("area not conserved", 0.19 u² of 25.3). Taken
    # off one piece at a time, each cut sees only its own strips.
    deg = {v: sum(1 for j in joints if v in j) for v in nodes}
    first = None
    for v in sorted(nodes, key=lambda w: (deg[w], w)):
        if not deg[v]:
            continue
        rest = [w for w in nodes if w != v]
        own = [pl for j, pls in joints.items() if v in j for pl in pls]
        try:
            a, b = _cut_run_safe(dw, [own], refs=[[anchors[v]], [anchors[w] for w in rest]])
            out = {v: a}
            out.update(_cut_graph(rewind_evenodd(b), rest,
                                  {j: p for j, p in joints.items() if v not in j}, anchors))
            return out
        except L.CutError as e:
            first = first or e
    raise first or L.CutError("a piece is cut off from the others by no line")


def _cut_components(d, parts, lines):
    """Cut along every line, however many there are, and return the ink's pieces.

    Each line is split at the air into its CROSSINGS. A crossing parts the ink when its two
    flanks fall in different components with every crossing painted; crossings whose flanks
    fall in the same PAIR of components are one joint — two or three bridges between the same
    two pieces, which `cut_run` takes as one chord set. A crossing that parts nothing yet (the
    first of two bridges, or a line along a stroke) is left out of the cut and reported, not
    refused. The solid of each piece comes from `split_solids`, so a run already in several
    solids is cut solid by solid (`_cut_by_solid`'s rule).

    Returns (pieces, used, idle): page-coordinate pieces, each drawn line as it was used (None
    where it parts nothing) and the numbers of the lines that part nothing.
    """
    solids = [_Solid(p) for p in parts]
    ext, st = _grow(solids, lines)
    pieces, active = [], set()
    for s, (cr, _lab, fl, _free, _sz) in zip(solids, st):
        keep = [c for c, f in zip(cr, fl) if f]
        while True:                      # without the idle crossings' paint, re-check the rest
            lab, fl2, _free, _sz = s.label([c[3] for c in keep])
            if all(fl2):
                break
            keep = [c for c, f in zip(keep, fl2) if f]
        # A line drawn again over a bridge another line already closes adds nothing, and two
        # strips over the same ink make the cutter give that ink to both sides ("area not
        # conserved"). So each line that shares its joint is tried without, oldest first — a
        # redrawn line is his correction and is the one kept — and dropped when the ink still
        # falls the same way.
        shape = lambda fl: (all(fl), len({v for f in fl if f for v in f}), len(set(fl)))
        for c in sorted(keep, key=lambda c: c[0]):
            if sum(1 for f in fl2 if f == fl2[keep.index(c)]) < 2:
                continue
            trial = [x for x in keep if x is not c]
            lab_t, fl_t, _f, _s = s.label([x[3] for x in trial])
            if shape(fl_t) == shape(fl2):
                keep, lab, fl2 = trial, lab_t, fl_t
        if not keep:
            pieces.append(s.d)
            continue
        joints = {}
        for c, f in zip(keep, fl2):
            joints.setdefault(frozenset(f), []).append(c[3])
            active.add(c[0])
        nodes = sorted({v for f in fl2 for v in f})
        anchors = {v: s.anchor(lab == v) for v in nodes}
        try:
            got = _cut_graph(s.dw, nodes, joints, anchors)
        except L.CutError as e:
            # skia refused the curve split outright (فكيف p88, the ك|ي line, 2026-10-07; one run
            # in 158,182 in the pipeline too). The pixels already say which ink is whose: the
            # painted components. So cut from THAT ownership, the way a hand cut or a copy is
            # realised -- exact where the curves allow it, the pixel staircase where they do not.
            seq = _chain(nodes, joints) if e.why == "boolean op failed" else None
            if not seq:
                raise
            masks = [lab == v for v in seq]
            chords = [joints[frozenset((seq[k], seq[k + 1]))] for k in range(len(seq) - 1)]
            got = dict(zip(seq, L.cut_run_masks(s.dw, masks, chords, (s.x0, s.y0, s.z))))
        pieces.extend(got[v] for v in nodes)
    used = []
    for i, c in enumerate(lines):
        if i not in active:
            used.append(None)
            continue
        A, u, ln = _unit(c)
        used.append([(A[0] - u[0] * ext[i][0], A[1] - u[1] * ext[i][0]),
                     (A[0] + u[0] * (ln + ext[i][1]), A[1] + u[1] * (ln + ext[i][1]))])
    return pieces, used, [i for i in range(len(lines)) if i not in active]


# ---------------------------------------------------------------- naming the pieces
# Both thresholds sit inside an EMPTY band of the 178 saved cuts (2026-10-05), measured over
# the 603 pairs of pieces that share a solid. Shared boundary at z=16: 0 px on 242 pairs, one
# pair at 5 px (two pieces touching at a point), then nothing until 12 px, and 12-122 px on the
# other 360. Two-piece solids (73): x-overlap 0.00-0.29 on 71, then 0.73 and 1.00 — the two
# stacked ones. Rightmost-first was right on all 73 by his saved colours.
CONTACT = 8          # boundary pixels (z=16) two pieces must share to be neighbours along a cut
STACKED = 0.5        # x-overlap, as a share of the narrower piece, past which "further right"
                     # cannot tell two pieces apart: one is drawn above the other


def _contact(a, b):
    """Shared boundary of two piece masks: overlapping or 4-neighbouring pixel pairs."""
    return int((a & b).sum() + (a[:, :-1] & b[:, 1:]).sum() + (a[:, 1:] & b[:, :-1]).sum()
               + (a[:-1, :] & b[1:, :]).sum() + (a[1:, :] & b[:-1, :]).sum())


def _xover(a, b):
    w = min(a[1] - a[0], b[1] - b[0])
    return max(0.0, min(a[1], b[1]) - max(a[0], b[0])) / w if w > 1e-9 else 0.0


# A detached solid can be a whole letter (the ة of لحيوة, the ه of لربه) or part of one (the
# small inner stroke of a final ك). Of the 4,222 exported runs, 139 are in two solids; the
# left one is the kaf's stroke in 90 of them. Counts cannot tell the two apart — before any
# line, ذلك's لك is 2 solids for 2 letters, and naming the solids right to left calls the
# kaf's stroke "ك" and the whole body "ل".
#
# SIZE can, measured against the pipeline's own table of letter areas by form
# (.cache/letters/letter_sizes.pinned.json, n in the thousands per form). Area / that median:
#   the 90 kaf strokes, as the ك they would be named:  0.146-0.150 (4, pages 1-2, whose
#       frame is smaller), then 0.236-0.237 (86: the stroke is one glyph, 6.1 u²)
#   the other 49 detached solids, as the letter they would be named: 0.364 (a ء that p130's
#       لقر export carries), then 0.579-1.818 (ة 30, ه 13, ز 3, د 1, ا 1)
#   every letter in every saved cut (1,688, cut page and Inkscape): lowest 0.356, after three
#       hand records whose letter holds no ink (0.003-0.014, broken cuts) and the three سميع
#       files whose saved "ع" is the ي piece (0.26 as ع, 1.03 as the ي it is)
# Nothing between 0.237 and 0.356. TINY sits inside that band.
TINY = 0.30

# Which letter a detached part belongs to, by ink-to-ink distance. NO saved cut holds one yet
# (0 of 556 saved records has a letter owning a detached solid as well as other ink), so this
# was measured on the exported runs against the BUILD's own letters (.cache/letters-svg), the
# nearest stand-in: the 93 detached solids whose letter there also owns other ink (83 kaf
# strokes), second-nearest letter's ink / nearest letter's ink, sorted:
#   1.02 1.06 1.09 1.14 1.14 1.20 1.24 1.28 1.30 1.30 1.34 1.37 1.37 1.38 1.45 1.48 1.60 1.64
#   1.71 | 2.04 2.22 2.40 2.44 ... (and 5 below 1, where the build's own ك is the far one)
# The widest gap below the main mass is 1.71-2.04; NEAR sits in it. Below it, unsure.
NEAR = 1.85

SIZES = None


def _sizes():
    """{"letter|form": median area} from the pipeline's pinned table, or {} without it."""
    global SIZES
    if SIZES is None:
        f = os.path.join(L.ROOT, ".cache", "letters", "letter_sizes.pinned.json")
        try:
            SIZES = {k: v["median"] for k, v in json.load(open(f, encoding="utf-8"))["sizes"].items()}
        except (OSError, ValueError, KeyError):
            print("cut_sheet: %s unreadable — no size test on detached pieces" % f, file=sys.stderr)
            SIZES = {}
    return SIZES


def _expected(chars, k):
    """The median area of letter k of this run in its form (first/middle/last/only)."""
    n = len(chars)
    form = "only" if n == 1 else "first" if k == 0 else "last" if k == n - 1 else "middle"
    return _sizes().get("%s|%s" % (chars[k], form))


def _tiny(area, chars, k):
    e = _expected(chars, k)
    return bool(e) and area / e < TINY


def _layout(pieces, parts, z=16):
    """The pieces rastered in one frame, their x extents, and which solid of the run each is in."""
    polys = [L.flatten(p) for p in pieces]
    bx0, by0, bx1, by1 = L.bbox([q for ps in polys for q in ps])
    fr = (bx0 - 1.0, by0 - 1.0, bx1 - bx0 + 2.0, by1 - by0 + 2.0)
    masks = [L.raster(ps, *fr, z) for ps in polys]
    xr = [(min(x for q in ps for x, _ in q), max(x for q in ps for x, _ in q)) for ps in polys]
    if len(parts) == 1:
        grp = [0] * len(pieces)
    else:
        sm = [L.raster(L.flatten(p), *fr, z) for p in parts]
        grp = [int(np.argmax([int((mk & s).sum()) for s in sm])) for mk in masks]
    return polys, masks, xr, grp


def propose(pieces, parts, chars, z=16):
    """Which letter each piece is: a PROPOSAL he sees in colour and can change by clicking.

    Returns (order, assign, unsure, whole): the pieces in proposed reading order, the letter
    of each (None while the cut is not finished), the positions the ink cannot decide, and how
    many pieces can stand as a letter on their own.

    Rightmost edge was the old rule, and it fails on every stacked pair: the ح's body reaches
    further right than the ل drawn above it, so the tall stem was named ح and the bowl ل (p480
    لحيوة, p7 يحز). The pieces of one solid that share a cut edge are neighbours; they form a
    CHAIN, and reading order is that chain walked from whichever END lies further right.
    Separate solids stay right to left. Two pieces are both ends of their chain, so for them
    this is still rightmost-first — and when they overlap heavily in x, one above the other,
    that is a guess and is returned as unsure. So is any chain whose two ends are stacked, a
    solid whose pieces branch, and every piece whose letter the counts cannot fix: with more
    pieces than letters (the kaf of كا is two pieces joined only through the alef) the chain
    does not say which pieces belong together, and a confident wrong colour is worse than an
    honest question.

    A solid no line has cut is either a letter or a PART of one. When the chains of the cut
    solids already hold one piece per letter, every uncut solid is a part: ذلك's لك cut once
    is ل | ك-body, and the kaf's detached stroke goes to the letter whose INK is nearest
    (Abdullah, 2026-10-05: the page had called both body pieces ل and the stroke ك). Otherwise
    the solids are named as before, except that a detached solid far smaller than the letter
    it would be named (`TINY`) is not counted as that letter: it is a part, and when that leaves
    fewer pieces than letters the cut is not finished.
    """
    n = len(chars)
    m = len(pieces)
    polys, masks, xr, grp = _layout(pieces, parts, z)
    nb = {i: set() for i in range(m)}
    for i in range(m):
        for j in range(i + 1, m):
            if grp[i] == grp[j] and _contact(masks[i], masks[j]) >= CONTACT:
                nb[i].add(j)
                nb[j].add(i)
    groups = {}
    for i in range(m):
        groups.setdefault(grp[i], []).append(i)
    glist = sorted(groups.values(), key=lambda g: (-max(xr[i][1] for i in g), g[0]))

    def walk(g):
        """(reading order, is it a guess) for one solid's pieces."""
        if len(g) == 1:
            return list(g), False
        ends = [i for i in g if len(nb[i]) == 1]
        edges = sum(len(nb[i]) for i in g) // 2
        if len(ends) == 2 and edges == len(g) - 1 and all(len(nb[i]) <= 2 for i in g):
            a, b = sorted(ends, key=lambda i: (-xr[i][1], i))
            seq, prev = [a], None
            while len(seq) < len(g):
                nxt = [w for w in nb[seq[-1]] if w != prev]
                if not nxt:
                    break
                prev = seq[-1]
                seq.append(nxt[0])
            if len(seq) == len(g):
                return seq, _xover(xr[a], xr[b]) >= STACKED
        return sorted(g, key=lambda i: (-xr[i][1], i)), True

    area = {}

    def area_of(i):
        if i not in area:
            area[i] = L.area(polys[i])
        return area[i]

    def attach(parts_, order, assign, unsure):
        """Give each detached part the letter of the nearest ink; unsure when the next letter's
        ink is not clearly further (`NEAR`)."""
        from scipy import ndimage
        named = list(zip(order, assign))
        dts = {}
        for i in parts_:
            near = {}
            for j, a in named:
                if j not in dts:
                    dts[j] = ndimage.distance_transform_edt(~masks[j]) / z
                dd = float(dts[j][masks[i]].min()) if masks[i].any() else float("inf")
                near[a] = min(near.get(a, dd), dd)
            ranked = sorted(near.items(), key=lambda kv: kv[1])
            order.append(i)
            assign.append(ranked[0][0])
            if len(ranked) > 1 and ranked[1][1] < NEAR * max(ranked[0][1], 1.0 / z):
                unsure.append(len(order) - 1)

    def by_solids(gl):
        """The rule for separate solids: right to left, each holding as many letters as the
        counts allow; spare pieces to the earlier letters, as unsure."""
        walks = [walk(g) for g in gl]
        mm = sum(len(g) for g in gl)
        ms, R = [len(g) for g in gl], len(gl)
        lo = [max(1, n - (mm - mj)) for mj in ms]
        hi = [max(1, min(mj, n - (R - 1))) for mj in ms]
        held, left = list(lo), n - sum(lo)
        for j in range(R):
            add = max(0, min(hi[j] - held[j], left))
            held[j] += add
            left -= add
        # Where the counts cannot decide, the spare pieces go to the EARLIER letters in reading
        # order: a letter cut into several pieces is one that wraps the letter after it, as the
        # kaf of كا reaches past the alef above and below. A guess, and returned as unsure.
        order, assign, unsure, base = [], [], [], 0
        for j, (seq, guess) in enumerate(walks):
            lj = held[j]
            spare = len(seq) - lj
            sure = R <= n and lo[j] == hi[j] and (lj == 1 or (lj == len(seq) and not guess))
            for pos, i in enumerate(seq):
                order.append(i)
                assign.append(min(n - 1, base + max(0, pos - spare)))
                if not sure:
                    unsure.append(len(order) - 1)
            base += lj
        return order, assign, unsure

    every = [i for g in glist for i in walk(g)[0]]
    cut = [g for g in glist if len(g) > 1]
    lone = [g[0] for g in glist if len(g) == 1]
    if cut and lone and sum(len(g) for g in cut) == n:
        order, assign, unsure = [], [], []
        for g in cut:
            seq, guess = walk(g)
            for i in seq:
                order.append(i)
                assign.append(len(assign))
                if guess:
                    unsure.append(len(order) - 1)
        attach(lone, order, assign, unsure)
        return order, assign, unsure, n
    small = set()
    while True:
        gl = [g for g in glist if not (len(g) == 1 and g[0] in small)]
        if sum(len(g) for g in gl) < n:
            return every, None, [], m - len(small)
        order, assign, unsure = by_solids(gl)
        new = {i for i, a in zip(order, assign)
               if len(groups[grp[i]]) == 1 and assign.count(a) == 1 and _tiny(area_of(i), chars, a)}
        if not new:
            break
        small |= new
    if small:
        attach(sorted(small, key=lambda i: -xr[i][1]), order, assign, unsure)
    # A letter whose only piece is far smaller than that letter ever is, detached or not: the
    # name is a guess (حتى p325 saved its ت tooth as ى, 0.09 of the ink, when three pieces met
    # at one point and only "further right" was left to name them).
    for p, (i, a) in enumerate(zip(order, assign)):
        if p not in unsure and assign.count(a) == 1 and _tiny(area_of(i), chars, a):
            unsure.append(p)
    return order, assign, unsure, m - len(small)


CUT_SECONDS = 25.0


def compute_limited(*args, **kw):
    """compute() in a forked child, killed after CUT_SECONDS. A long run cut with several lines
    can take minutes (لمستضعفين p90, 7 lines, over 100 s, 2026-10-13); every new line he drew
    started another request, they piled up, and the page sat on "جارٍ القص" for good. A refusal
    he can read beats a page that never answers."""
    import multiprocessing as mp
    ctx = mp.get_context("fork")
    rd, wr = ctx.Pipe(duplex=False)

    def child():
        try:
            wr.send(("ok", compute(*args, **kw)))
        except L.CutError as e:
            wr.send(("cut", (str(e), dict(e.info))))
        except Exception as e:                   # noqa: BLE001
            wr.send(("exc", "%s: %s" % (type(e).__name__, e)))

    pr = ctx.Process(target=child, daemon=True)
    pr.start()
    wr.close()
    got = rd.recv() if rd.poll(CUT_SECONDS) else None
    if pr.is_alive():
        pr.kill()
    pr.join(1)
    if got is None:
        raise L.CutError("too slow: the cut took longer than %d s" % CUT_SECONDS)
    kind, val = got
    if kind == "ok":
        return val
    if kind == "cut":
        raise L.CutError(val[0], **val[1])
    raise RuntimeError(val)


def compute(name, cuts_local, assign=None, final=False):
    """cuts_local: the lines he drew, any number, in the FILE's frame. Returns a dict with
    the run's pieces in that frame, a letter for each, and how far the cut has got.

    `final` is for a save or a graded attempt: then every letter must hold a piece."""
    path = find(name)
    at = read_head(path)
    page, wid, text = int(at["data-page"]), at["data-wid"], at["data-run"]
    x0, y1 = float(at["data-x0"]), float(at["data-y1"])
    got = run_of(page, wid, text)
    if not got:
        raise L.CutError("run not found in the build")
    d, chars = got
    n = len(chars)
    lines = [to_page(c, x0, y1) for c in cuts_local]
    _touch_ink(d, lines)
    # A cut is owed only where the solids are FEWER than the letters (his rule, CLAUDE.md),
    # so a run already in S solids owed n - S joints under the old one-line-per-joint rule.
    #
    # Counting the pieces that come OUT of that rule was not equivalent: a chord across a loop
    # can leave a letter in two fragments (لحق p352, p499), and counting fragments refused his
    # work (2026-09-21). `_cut_as_before` keeps such fragments with their letter, exactly as it
    # always did; `_cut_components` makes each its own piece, which he names by clicking.
    parts = split_solids(d)
    S = len(parts)
    cut = None
    if len(lines) == max(0, n - S):
        try:
            cut = _cut_as_before(d, lines, S, n)
        except L.CutError:
            cut = None
    if cut is None:
        cut = _cut_components(d, parts, lines)
    pieces, used, idle = cut
    order, proposal, unsure, whole = propose(pieces, parts, chars)
    pieces = [pieces[i] for i in order]
    m = len(pieces)
    areas = [L.area(L.flatten(q)) for q in pieces]

    def whole_under(asg):
        """Letters holding a piece that is not far too small for THAT letter (`TINY`)."""
        return sum(1 for a in range(n) if any(asg[i] == a and not _tiny(areas[i], chars, a) for i in range(m)))

    # Right-to-left naming of separate solids can name a small piece as a big letter: ٱلداع p28's ع head
    # reaches right of the alef, so the ع was called ا and the alef, as ع, was "too small" -> "1 pieces for
    # 2 letters", unsaveable even after he recoloured (2026-11-08). One piece per letter: try the other
    # orders before calling a piece a fragment.
    if proposal is None and m == n and n <= 4:
        import itertools
        fits = [list(p) for p in itertools.permutations(range(n)) if whole_under(list(p)) == n]
        if fits:
            proposal, whole = fits[0], n
            unsure = list(range(m)) if len(fits) > 1 else []
    if assign is None:
        assign = proposal
    else:
        assign = [int(a) for a in assign]
        if len(assign) != m or any(not 0 <= a < n for a in assign):
            raise L.CutError("these colours belong to a different cut — draw again")
        whole = max(whole, whole_under(assign))         # his colours, not the page's guess, decide
    if final:
        if whole < n:
            raise L.CutError("not finished: %d pieces for %d letters" % (whole, n))
        if set(assign) != set(range(n)):
            raise L.CutError("every letter needs at least one piece")
    loc = lambda c: None if c is None else [[c[0][0] - x0, y1 - c[0][1]],
                                             [c[-1][0] - x0, y1 - c[-1][1]]]
    return {"path": path, "at": at, "chars": chars,
            "pieces": [local_d(q, x0, y1) for q in pieces],
            "assign": assign, "unsure": unsure, "count": m, "whole": whole, "letters": n,
            "idle": idle, "used": [loc(c) for c in used]}


def write_svg(path, at, chars, piece_ds, assign):
    """One <path id="L{k}"> per letter; a letter of several pieces is one path of several
    subpaths (the pieces never overlap, so evenodd cannot cancel any of them)."""
    s = open(path, encoding="utf-8").read()
    if not re.search(r'<g id="artwork">.*?</g>', s, re.S):
        raise L.CutError("could not find <g id=\"artwork\"> to replace")
    mine = {}
    for pd, k in zip(piece_ds, assign):
        mine.setdefault(int(k), []).append(pd)
    art = "\n".join('<path id="L%d" d="%s" fill="%s" fill-rule="evenodd"/>'
                    % (k, " ".join(mine[k]), COLORS[k % len(COLORS)])
                    for k in sorted(mine))
    s2 = re.sub(r'(<g id="artwork">).*?(</g>)', lambda m: m.group(1) + "\n" + art + "\n" + m.group(2),
                s, count=1, flags=re.S)
    # Written whole, then renamed: the run file IS his cut, and a crash or a second save racing
    # this one (the server is threaded) must never leave it half-written. The same cut saved
    # again is not an error.
    tmp = "%s.tmp%d" % (path, threading.get_ident())
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(s2)
    os.replace(tmp, path)


# A run is a practice run by its DIRECTORY, never by its file name. Six practice copies share
# their name with a real run (p70 لجهلية among them); when the name decided, the real run
# could never be saved or renamed, because the practice copy was found first and refused.
# The page addresses a practice run as "practice/<name>" (the tutorial's as
# "practice/tutorial/<name>"); a bare name only ever opens a real run.
PKEY = "practice/"


def is_practice_dir(d):
    return os.path.basename(d) == "practice" or os.path.exists(os.path.join(d, "answers.json"))


def is_practice(key):
    return key.startswith(PKEY)


def pname(key):
    """The PRACTICE answer key of a practice run: its file name, or None for a real run."""
    return os.path.basename(key) if is_practice(key) else None


def find(name):
    if is_practice(name):
        rest = name[len(PKEY):]
        for d in DIRS:
            if is_practice_dir(d):
                p = os.path.normpath(os.path.join(d, rest))
                if p.startswith(d + os.sep) and p.endswith(".svg") and os.path.isfile(p):
                    return p
    elif "/" not in name:
        for d in DIRS:
            if not is_practice_dir(d):
                p = os.path.join(d, name)
                if os.path.isfile(p):
                    return p
    raise L.CutError("no such file: %s" % name)


# ---------------------------------------------------------------- names in doubt (?check=1)
DOUBT = {}               # {path: (mtime, why or None)}


def _pieces_key(ds):
    """The identity of a saved cut's pieces, whatever letters they carry: a recolour keeps it, a
    re-cut changes it."""
    return hashlib.sha1("\n".join(sorted(ds)).encode("utf-8")).hexdigest()[:16]


def verdicts():
    """{file: the last word a person gave on its letter names}, from <data>/names.jsonl."""
    f = os.path.join(DATA, "names.jsonl")
    out = {}
    if os.path.exists(f):
        for line in open(f, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                out[r["f"]] = r
    return out


def doubt(path):
    """Why the letter names a SAVED run holds are in doubt, or None. Three reasons, no others:

    stacked  a solid cut into exactly two pieces that overlap in x past `STACKED`: one is drawn
             above the other, so "further right" cannot name them (p480 لحيوة, p7 يحز)
    chain    the chain names the pieces otherwise than the file, where the chain is sure (the
             three سميع records, where it says the saved ع and ي are swapped)
    small    a letter whose only piece is far smaller than that letter ever is (`TINY`): the
             kaf's inner stroke saved as the whole ك while its neighbour holds the body, or a
             tooth saved as the ى whose bowl went to the ت (حتى p325)

    Cached by mtime: the list reads every saved run, and a run changes only when it is saved.
    """
    try:
        st = os.stat(path).st_mtime
    except OSError:
        return None
    got = DOUBT.get(path)
    if got and got[0] == st:
        return got[1]
    try:
        why = _doubt(path)
    except Exception as e:                                # noqa: BLE001
        print("cut_sheet: doubt(%s): %s" % (os.path.basename(path), e), file=sys.stderr)
        why = None
    DOUBT[path] = (st, why)
    return why


def _doubt(path):
    at = read_head(path)
    ds, ks = existing(path)
    if not ds:
        return None
    got = run_of(int(at["data-page"]), at["data-wid"], at["data-run"])
    if not got:
        return None
    d, chars = got
    x0, y1 = float(at["data-x0"]), float(at["data-y1"])
    page = [" ".join("M" + " L".join("%.6f %.6f" % (x0 + px, y1 - py) for px, py in q) + " Z"
                     for q in L.flatten(p)) for p in ds]
    parts = split_solids(d)
    polys, _masks, xr, grp = _layout(page, parts)
    why, letters = [], set()
    groups = {}
    for i, g in enumerate(grp):
        groups.setdefault(g, []).append(i)
    for g in groups.values():
        if len(g) == 2 and _xover(xr[g[0]], xr[g[1]]) >= STACKED:
            why.append("stacked")
            letters |= {ks[g[0]], ks[g[1]]}
    order, assign, unsure, _whole = propose(page, parts, chars)
    if assign is not None:
        bad = [p for p, i in enumerate(order) if p not in unsure and ks[i] != assign[p]]
        if bad:
            why.append("chain")
            letters |= {ks[order[p]] for p in bad} | {assign[p] for p in bad}
    for k in set(ks):
        mine = [i for i, kk in enumerate(ks) if kk == k]
        if len(mine) == 1 and k < len(chars) and _tiny(L.area(polys[mine[0]]), chars, k):
            why.append("small")
            letters.add(k)
    if not why:
        return None
    return {"why": sorted(set(why)), "letters": sorted(int(k) for k in letters), "key": _pieces_key(ds)}


WORKLIST = {}            # {batch number: {family…}} — which dirs belong to which volunteer
FAMRANK = {}             # {family: rank in the worklist, 0 = most valuable}
RUNFLAGS = {}            # {(page, wid): how many audits flag that instance}
WELCOME = None           # a page to serve at "/" instead of the cutting UI


def load_worklist(path):
    """Volunteer N opens one link and sees only their own families.

    Without this, everyone who follows the link lands in the same undivided list of every run
    in the project, which is the developer's view and not an assignment. The batches come from
    `tools/worklist.py`; a directory is named `cut-<family>`, so the batch's family names are
    exactly the directory names to keep.
    """
    if not path or not os.path.exists(path):
        print("cut_sheet: no worklist at %s -- no batches, no priority order, and ?flagged=1 "
              "lists nothing" % path, file=sys.stderr)
        return
    wl = json.load(open(path, encoding="utf-8"))
    for i, fams in enumerate(wl.get("batches", []), 1):
        WORKLIST[i] = set(fams)
    # Priority is the worklist's own ranking: families by `value` (reach x how often the
    # audits flag them), and inside a family the flagged instances before the clean ones.
    for r, f in enumerate(sorted(wl.get("families", []), key=lambda f: -f["value"])):
        FAMRANK[f["family"]] = r
        for s in f.get("sample", []):
            k = (s["page"], s["wid"])
            RUNFLAGS[k] = max(RUNFLAGS.get(k, 0), len(s.get("flagged", ())))


def cut_anywhere():
    """File names that hold a saved cut in ANY served folder -> the folder.

    The same run is exported into several folders (cut-v3, cut-v4, cut-kaf, a per-text folder), and a
    cut saved in one left the others showing the run as not done: 89 of the 263 "not done" runs of
    cut-v4 were already cut elsewhere (Abdullah, 2026-10-15, "why many done words like فَحَبِطَتْ are
    still shown"). A run is done when any copy of its file holds pieces.
    """
    done = {}
    for d in DIRS:
        if is_practice_dir(d):
            continue
        for n in os.listdir(d):
            if not n.endswith(".svg") or n in done:
                continue
            try:
                s = open(os.path.join(d, n), encoding="utf-8").read()
            except OSError:
                continue
            art = re.search(r'<g id="artwork">(.*?)</g>', s, re.S)
            if art and len(re.findall(r'<path id="L\d+"', art.group(1))) > 1:
                done[n] = os.path.basename(d)
    return done


def listing(batch=None, only=None, flagged=False, rep=False, cover=False, check=False):
    """`check`: only SAVED runs whose letter names are in doubt (`doubt`) and that nobody has
    settled since; every other filter is ignored, so combining them cannot empty it silently."""
    if check:
        batch, only, flagged, rep, cover = None, None, False, False, False
        vd = verdicts()
    elsewhere = {} if check else cut_anywhere()
    asked = set()
    out = []
    cn, nt = comments(), notes()
    for d in DIRS:
        base = os.path.basename(d)
        fam = base[4:] if base.startswith("cut-") else base
        if only and fam != only and base != only:
            continue
        # Practice runs are never saved, so in any list but the practice page's own they
        # come back as "not cut" every time and sit first: Abdullah cut لجنة, سلم and يعلمو
        # twice on 2026-10-05 and asked "why the word I cut reapeared".
        if base == "practice" and only != "practice":
            continue
        # An unknown batch number shows NOTHING, not everything. Falling through to the
        # unfiltered list would hand a volunteer who mistyped their number all 3,600 runs.
        if batch and fam not in WORKLIST.get(batch, ()):
            continue
        for n in sorted(os.listdir(d)):
            if not n.endswith(".svg"):
                continue
            _ = fam
            at = read_head(os.path.join(d, n))
            s = open(os.path.join(d, n), encoding="utf-8").read()
            art = re.search(r'<g id="artwork">(.*?)</g>', s, re.S)
            npaths = len(re.findall(r"<path", art.group(1) if art else ""))
            dz = None
            if check:
                # a practice run's name opens the practice copy, which is never saved
                if npaths < 2 or is_practice_dir(d):
                    continue
                dz = doubt(os.path.join(d, n))
                v = vd.get(n)
                if not dz or (v and v.get("key") == dz["key"]):
                    continue                     # nothing in doubt, or he has already answered
                # the same saved cut sits in several folders (cut-v4, cut-v4-left): ask once.
                # 2026-10-17: 14 runs were listed as 20.
                if (n, dz["key"]) in asked:
                    continue
                asked.add((n, dz["key"]))
            # ?flagged=1: only the runs the audits accuse, i.e. the ones a hand is owed.
            if flagged and base != "practice":
                try:
                    k = (int(at.get("data-page")), at.get("data-wid"))
                except (TypeError, ValueError):
                    k = None
                if not RUNFLAGS.get(k):
                    continue
            pk = PRACTICE.get(n) if is_practice_dir(d) else None
            out.append({"f": PKEY + n if is_practice_dir(d) else n, "dir": os.path.basename(d), "run": at.get("data-run", ""),
                        "letters": at.get("data-letters", ""), "page": at.get("data-page"),
                        "wid": at.get("data-wid"),
                        "done": npaths > 1 or (not is_practice_dir(d) and n in elsewhere),
                        "done_in": elsewhere.get(n) if npaths < 2 and not is_practice_dir(d) else None,
                        "cannot": (PKEY + n if is_practice_dir(d) else n) in nt,
                        "notes": len(cn.get(PKEY + n if is_practice_dir(d) else n, ())),
                        "practice": (pk or {}).get("kind"),
                        **({"doubt": dz} if dz else {})})

    def prio(r):
        fam = r["dir"][4:] if r["dir"].startswith("cut-") else r["dir"]
        try:
            key = (int(r["page"]), r["wid"])
        except (TypeError, ValueError):
            key = None
        return (r["dir"] != "practice", FAMRANK.get(fam, len(FAMRANK)),
                ORDER.get(r["dir"], {}).get(r["f"], len(ORDER.get(r["dir"], ()))),
                -RUNFLAGS.get(key, 0), r["f"])
    # A folder may carry its own worklist, `order.json` ({"f": [file, ...]} best first), as
    # cut-v3 does (`tools/cover_picks.py --weight v3`); read per listing so a rebuild shows.
    ORDER = {}
    for d in DIRS:
        try:
            ORDER[os.path.basename(d)] = {f: i for i, f in enumerate(
                json.load(open(os.path.join(d, "order.json"), encoding="utf-8"))["f"])}
        except (OSError, ValueError, KeyError):
            pass
    out.sort(key=prio)
    if cover:
        # ?cover=1: the runs whose cut would carry to the most others, best first
        # (`tools/cover_picks.py`). Rebuilt after each fold, so a family already covered
        # drops out on its own.
        try:
            picks = json.load(open(os.path.join(L.ROOT, "docs", "defects", "cover_picks.json"),
                                   encoding="utf-8"))["picks"]
        except (OSError, ValueError) as e:
            print("cut_sheet: cover_picks.json unreadable (%s) -- ?cover=1 lists nothing" % e,
                  file=sys.stderr)
            picks = []
        rank = {(p["dir"], p["f"]): (i, p["gain"]) for i, p in enumerate(picks) if p.get("f")}
        keep = []
        for r in out:
            got = rank.get((r["dir"], r["f"]))
            if got is not None:
                r["gain"] = got[1]
                keep.append((got[0], r))
        out = [r for r in out if r["dir"] == "practice"] + [r for _, r in sorted(keep, key=lambda x: x[0])]
    if rep:
        # ?rep=1: one run per family -- 83% of a family's instances share its answer
        # (4b9205d), so one cut covers the family. Its most-flagged instance stands for it;
        # a family already cut or marked cannot-part is answered and drops out.
        fam = lambda r: r["dir"][4:] if r["dir"].startswith("cut-") else r["dir"]
        answered = {fam(r) for r in out if r["done"] or r["cannot"]}
        seen, keep = set(), []
        for r in out:
            f = fam(r)
            if r["dir"] == "practice" or (f not in answered and f not in seen):
                seen.add(f)
                keep.append(r)
        out = keep
    return out


# ---------------------------------------------------------------- practice, graded not saved
PRACTICE = {}
PASS = 0.80          # median IoU per run. See grade() for where the number comes from.


def load_practice():
    """<dir>/answers.json, if a practice directory was passed. Never sent to the browser."""
    for d in DIRS:
        f = os.path.join(d, "answers.json")
        if os.path.exists(f):
            PRACTICE.update(json.load(open(f, encoding="utf-8")))
    return PRACTICE


def _from_local(ds, x0, y1):
    """A piece's `d` in the FILE frame back to page polygons — `local_d` run backwards."""
    return [[(x0 + px, y1 - py) for px, py in poly] for poly in L.flatten(ds)]


def grade(name, chars, piece_ds, assign, x0, y1):
    """Per-letter IoU against the hand record, and a verdict.

    Graded against `letters_hand_cuts.jsonl`, the project's ground truth. The bar is a MEDIAN
    of 0.80 across the run's letters, which is deliberately below the 0.96 median the build
    itself scores against those same records: a volunteer is being asked whether they have
    understood the task, not to beat the pipeline. A letter under 0.30 is called out by name
    however good the median is, because that is not a near miss — it is a letter holding
    somebody else's ink, which is the one mistake that makes a cut worse than no cut.
    """
    ans = PRACTICE.get(pname(name)) if is_practice(name) else None
    if not ans or ans.get("kind") != "cut":
        return None
    his = {int(k): [[tuple(p) for p in poly] for poly in v] for k, v in ans["owned"].items()}
    mine = {}
    for piece, letter in zip(piece_ds, assign):
        mine.setdefault(int(letter), []).extend(_from_local(piece, x0, y1))
    common = sorted(set(his) & set(mine))
    if not common:
        return None
    allp = [q for i in common for q in his[i]] + [q for i in common for q in mine[i]]
    xs = [p[0] for q in allp for p in q]
    ys = [p[1] for q in allp for p in q]
    fr = (min(xs) - 1, min(ys) - 1, max(xs) - min(xs) + 2, max(ys) - min(ys) + 2)
    rows, ious = [], []
    for i in common:
        hm = L.raster([list(p) for p in his[i]], *fr, 12)
        bm = L.raster([list(p) for p in mine[i]], *fr, 12)
        u = (hm | bm).sum()
        iou = float((hm & bm).sum()) / u if u else 0.0
        ious.append(iou)
        rows.append({"letter": chars[i] if i < len(chars) else "?", "iou": round(iou, 2)})
    ious.sort()
    med = ious[len(ious) // 2] if len(ious) % 2 else (ious[len(ious) // 2 - 1]
                                                     + ious[len(ious) // 2]) / 2
    worst = min(rows, key=lambda r: r["iou"])
    ok = bool(med >= PASS and worst["iou"] >= 0.30)
    if ok:
        hint = "That matches the recorded answer."
    elif worst["iou"] < 0.30:
        hint = ("The %s is holding ink that is not its own — your line is on the wrong side of "
                "that joint. Clear it and look for where the two letters actually touch."
                % worst["letter"])
    else:
        hint = ("Close, but the boundary is off. Aim the line at the narrowest point where the "
                "two letters meet, not at the gap between their bodies.")
    return {"letters": rows, "median": round(med, 2), "pass": ok, "hint": hint,
            "bar": PASS}


def notes():
    if not os.path.exists(NOTES):
        return {}
    return json.load(open(NOTES, encoding="utf-8"))


# The volunteer app: start and tutorial, practice, cutting. One page, three routes.
APP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cut_sheet.html")


def run_info(name):
    """Everything the page needs to draw one run, including what is already saved for it."""
    path = find(name)
    at = read_head(path)
    s = open(path, encoding="utf-8").read()
    page, wid, text = int(at["data-page"]), at["data-wid"], at["data-run"]
    x0, y1 = float(at["data-x0"]), float(at["data-y1"])
    d, chars = run_of(page, wid, text)
    words, _ = L.read_words(page)
    w = next((x for x in words if x["wid"] == wid), {})
    vb = [float(v) for v in at["viewBox"].split()]
    base = os.path.basename(name)
    ans = PRACTICE.get(pname(name)) if is_practice(name) else None
    # How many pieces the bare ink is already in, sent up front: the page counts pieces
    # against letters from the start instead of waiting for the first line.
    S = len(split_solids(d))
    pieces, assign = (None, None) if ans else existing(path)
    return {
        "practice": ans.get("kind") if ans else None,
        "f": name, "page": page, "wid": wid, "run": text, "letters": "".join(chars),
        "word": w.get("uthmani", ""), "d": local_d(d, x0, y1), "w": vb[2],
        "h": vb[3] - 2.6 if re.search(r'<g id="legend"', s) else vb[3],
        "solids": S,
        "pieces": pieces, "assign": assign,
        "cannot": notes().get(name), "comments": comments().get(name, [])}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json"):
        b = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        from urllib.parse import urlparse, parse_qs, unquote
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if u.path in ("/", "/index.html", "/practice", "/cut"):
            html = open(APP, encoding="utf-8").read().replace("%COLORS%", json.dumps(COLORS))
            return self.send(200, html, "text/html")
        if u.path.startswith("/fonts/"):
            # served locally: a volunteer's network may not reach Google, and Quranic text
            # falling back to a generic serif is not a cosmetic failure
            name = os.path.basename(unquote(u.path))
            f = os.path.join(os.path.dirname(APP), "fonts", name)
            if not os.path.isfile(f):
                return self.send(404, json.dumps({"error": "not found"}))
            b = open(f, "rb").read()
            self.send_response(200)
            self.send_header("Content-Type", "text/css; charset=utf-8" if name.endswith(".css")
                             else "font/woff2")
            self.send_header("Content-Length", str(len(b)))
            self.send_header("Cache-Control", "max-age=86400")
            self.end_headers()
            self.wfile.write(b)
            return
        if u.path == "/welcome" and WELCOME:
            return self.send(200, open(WELCOME, encoding="utf-8").read(), "text/html")
        if u.path == "/api/batches":
            # An empty list has two very different causes, and telling a volunteer to "check
            # the batch number" when their batch simply has not been exported yet sends them
            # looking for a mistake they did not make.
            have = {os.path.basename(d)[4:] if os.path.basename(d).startswith("cut-")
                    else os.path.basename(d) for d in DIRS}
            return self.send(200, json.dumps(
                {str(k): {"families": len(v), "ready": len(v & have)}
                 for k, v in WORKLIST.items()}))
        if u.path == "/api/list":
            batch = int(q["batch"][0]) if q.get("batch", [""])[0].isdigit() else None
            return self.send(200, json.dumps(listing(batch, unquote(q.get("only", [""])[0]) or None,
                                                     q.get("flagged", [""])[0] == "1",
                                                     q.get("rep", [""])[0] == "1",
                                                     q.get("cover", [""])[0] == "1",
                                                     q.get("check", [""])[0] == "1")))
        try:
            if u.path == "/api/run":
                return self.send(200, json.dumps(run_info(unquote(q.get("f", [""])[0]))))
            if u.path == "/api/tutorial":
                return self.send(200, json.dumps(tutorial()))
        except L.CutError as e:
            return self.send(404, json.dumps({"error": str(e)}))
        return self.send(404, json.dumps({"error": "not found"}))

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        req = json.loads(self.rfile.read(n) or "{}")
        who = (req.get("who") or "").strip()[:60]
        now = time.strftime("%Y-%m-%dT%H:%M:%S")
        try:
            if self.path == "/api/cut":
                r = compute_limited(req["f"], req["cuts"], req.get("assign"))
                return self.send(200, json.dumps({k: r[k] for k in (
                    "pieces", "assign", "unsure", "count", "whole", "letters", "idle", "used")}))
            if self.path == "/api/practice":
                r = compute_limited(req["f"], req["cuts"], req.get("assign"), final=True)
                x0, y1 = float(r["at"]["data-x0"]), float(r["at"]["data-y1"])
                g = grade(req["f"], r["chars"], r["pieces"], r["assign"], x0, y1)
                if g is None:
                    return self.send(200, json.dumps({"error": "no recorded answer for this run"}))
                return self.send(200, json.dumps(g))
            if self.path == "/api/answer":
                # Shown only after a failed practice attempt: a learner who cannot see where
                # they went wrong learns nothing from "not yet". Practice runs only.
                return self.send(200, json.dumps(answer(req["f"])))
            if self.path == "/api/save":
                if is_practice(req["f"]):
                    raise L.CutError("practice runs are never saved")
                if not who:
                    raise L.CutError("no name — go back to the start page and enter one")
                r = compute_limited(req["f"], req["cuts"], req.get("assign"), final=True)
                write_svg(r["path"], r["at"], r["chars"], r["pieces"], r["assign"])
                # Log what was ACCEPTED too, not just what was refused. Asked whether a saved
                # cut had been stretched, the only honest answer was "I cannot tell, I keep no
                # record of the cuts that worked" (Abdullah, 2026-09-21, لا p350). A tool that
                # rewrites a person's line owes a record of the line it was given.
                # `used` and `grew` are in the order he drew, one per line, and null for a
                # line that parts nothing; `assign` is the letter of each piece.
                drew = [[[c[0][0], c[0][1]], [c[-1][0], c[-1][1]]] for c in req["cuts"]]
                grew = []
                for a, b in zip(req["cuts"], r["used"]):
                    if b is None:
                        grew.append(None)
                        continue
                    la = math.hypot(a[-1][0] - a[0][0], a[-1][1] - a[0][1])
                    lb = math.hypot(b[-1][0] - b[0][0], b[-1][1] - b[0][1])
                    grew.append(round(lb - la, 3))
                _append("saves.jsonl", {"t": now, "who": who, "f": req["f"], "drew": drew,
                                        "used": r["used"], "grew": grew, "assign": r["assign"]})
                self._uncannot(req["f"])
                return self.send(200, json.dumps({"ok": True}))
            if self.path == "/api/recolour":
                # A run reopened from disk has no lines on the sheet, so a click cannot re-cut it:
                # it would cut from zero lines and refuse. Its colours are changed on the pieces
                # the file already holds, named by their exact path data — so the reading-order
                # fixes in docs/defects/cut_naming_review.json are one click each.
                if is_practice(req["f"]):
                    raise L.CutError("practice runs are never saved")
                if not who:
                    raise L.CutError("no name — go back to the start page and enter one")
                path, at, ds, ks, asg = self._recolour_args(req)
                # A person's answer on the check list is never overruled by anybody else's
                # rename; only he can change it, and a re-cut (new pieces) is a new question.
                v = verdicts().get(req["f"])
                settled = v and v.get("key") == _pieces_key(ds)
                if settled and v.get("who") != who:
                    raise L.CutError("these names were settled by %s on %s — only they can change them"
                                     % (v.get("who"), v.get("t", "")[:10]))
                write_svg(path, at, None, ds, asg)
                _append("saves.jsonl", {"t": now, "who": who, "f": req["f"], "recolour": asg})
                ds, ks = existing(path)
                if settled:                      # his own later word replaces his earlier one
                    _append("names.jsonl", {"t": now, "who": who, "f": req["f"],
                                            "key": _pieces_key(ds), "verdict": "recoloured",
                                            "named": [ks[ds.index(x)] for x in sorted(ds)]})
                return self.send(200, json.dumps({"ok": True, "pieces": ds, "assign": ks}))
            if self.path == "/api/names":
                # The check list's answer: the colours as they are now ("confirmed") or as he
                # clicked them ("recoloured"). Logged with his name either way, so a later
                # rename by anyone else is refused (see /api/recolour).
                path, at, ds, ks, asg = self._recolour_args(req)
                changed = asg != ks
                if changed:
                    write_svg(path, at, None, ds, asg)
                    _append("saves.jsonl", {"t": now, "who": who, "f": req["f"], "recolour": asg,
                                            "check": True})
                ds, ks = existing(path)
                _append("names.jsonl", {"t": now, "who": who, "f": req["f"], "key": _pieces_key(ds),
                                        "verdict": "recoloured" if changed else "confirmed",
                                        "named": [ks[ds.index(x)] for x in sorted(ds)]})
                return self.send(200, json.dumps({"ok": True, "pieces": ds, "assign": ks}))
            if self.path == "/api/revert":
                # Re-EXPORT rather than re-derive. Re-deriving reads data-x0 back from the
                # file, where it is stored to six decimals, and that 1e-7 shift flips the
                # odd fourth decimal — harmless in the ink, but it means a cleared run no
                # longer matches a fresh export, and "identical to the pristine file" is
                # the only cheap check that a clear really undid everything.
                if is_practice(req["f"]):
                    return self.send(200, json.dumps({"ok": True}))
                path = find(req["f"])
                at = read_head(path)
                export_run(int(at["data-page"]), at["data-wid"], at["data-run"],
                           os.path.dirname(path))
                _append("saves.jsonl", {"t": now, "who": who, "f": req["f"], "cleared": True})
                return self.send(200, json.dumps({"ok": True}))
            if self.path == "/api/cannot":
                if is_practice(req["f"]):
                    raise L.CutError("practice runs are never saved")
                if not who:
                    raise L.CutError("no name — go back to the start page and enter one")
                d = notes()
                d[req["f"]] = {"why": req.get("why") or "", "who": who, "t": now}
                json.dump(d, open(NOTES, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
                _append("saves.jsonl", {"t": now, "who": who, "f": req["f"], "cannot": True})
                return self.send(200, json.dumps({"ok": True}))
            if self.path == "/api/uncannot":
                self._uncannot(req["f"])
                return self.send(200, json.dumps({"ok": True}))
            if self.path == "/api/comment":
                text = (req.get("text") or "").strip()
                if not text:
                    raise L.CutError("empty comment")
                if not who:
                    raise L.CutError("no name — go back to the start page and enter one")
                row = {"t": now, "who": who, "f": req["f"], "text": text[:4000]}
                _append("comments.jsonl", row)
                return self.send(200, json.dumps({"ok": True, "comment": row}))
        except L.CutError as e:
            _log({"t": now, "who": who, "path": self.path, "req": req, "error": str(e)})
            out = {"error": str(e)}
            if isinstance(e.info.get("line"), int):
                out["line"] = e.info["line"]          # the page drops that line, keeps the rest
            return self.send(200, json.dumps(out))
        except Exception as e:                       # noqa: BLE001
            # Not one of our refusals: a crash. It reached him as a blank "could not cut" with no
            # record of his lines (فكيف p88, 2026-10-07), so log it like a refusal, with the trace.
            _log({"t": now, "who": who, "path": self.path, "req": req,
                  "error": "%s: %s" % (type(e).__name__, e), "trace": traceback.format_exc()[-1500:]})
            return self.send(200, json.dumps({"error": "%s: %s" % (type(e).__name__, e)}))
        return self.send(404, json.dumps({"error": "not found"}))

    def _recolour_args(self, req):
        """Shared by /api/recolour and /api/names: the stored pieces, matched by their path data,
        and the letter he gives each. Refused unless every letter keeps a piece."""
        who = (req.get("who") or "").strip()[:60]
        if is_practice(req["f"]):
            raise L.CutError("practice runs are never saved")
        if not who:
            raise L.CutError("no name — go back to the start page and enter one")
        path = find(req["f"])
        at = read_head(path)
        ds, ks = existing(path)
        sent = list(req.get("pieces") or [])
        if not ds or sorted(sent) != sorted(ds) or len(req.get("assign") or []) != len(sent):
            raise L.CutError("these colours belong to a different cut — draw again")
        letter = dict(zip(sent, (int(a) for a in req["assign"])))
        asg = [letter[d] for d in ds]
        if set(asg) != set(range(len(at.get("data-letters", "")))):
            raise L.CutError("every letter needs at least one piece")
        return path, at, ds, ks, asg

    @staticmethod
    def _uncannot(f):
        d = notes()
        if f in d:
            del d[f]
            json.dump(d, open(NOTES, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def answer(name):
    """The recorded answer for a PRACTICE run, as letter-coloured pieces in the file frame."""
    ans = PRACTICE.get(pname(name)) if is_practice(name) else None
    if not ans or ans.get("kind") != "cut":
        raise L.CutError("no recorded answer for this run")
    at = read_head(find(name))
    x0, y1 = float(at["data-x0"]), float(at["data-y1"])
    return {"pieces": [{"letter": int(k),
                        "d": " ".join("M" + " L".join("%.4f %.4f" % (x - x0, y1 - y)
                                                      for x, y in poly) + " Z" for poly in v)}
                       for k, v in ans["owned"].items()]}


def tutorial():
    """The run the tutorial demonstrates on, with the chords Abdullah drew for it, cut live.

    Not a drawing of a cut: the same compute() the volunteer's own lines go through, so the
    tutorial shows exactly what the tool will do.
    """
    for d in filter(is_practice_dir, DIRS):
        f = os.path.join(d, "tutorial", "tutorial.json")
        if os.path.exists(f):
            t = json.load(open(f, encoding="utf-8"))
            key = PKEY + os.path.relpath(os.path.join(d, "tutorial", t["f"]), d)
            info = run_info(key)
            r = compute(key, t["cuts"])
            info.update({"cuts": t["cuts"], "pieces": r["pieces"], "assign": r["assign"],
                         "used": [u for u in r["used"] if u]})
            return info
    raise L.CutError("no tutorial run — build it with tools/practice_set.py")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dirs", nargs="+")
    ap.add_argument("--port", type=int, default=8798)
    # Volunteers cut from their own machines, so the server has to be reachable. It still
    # defaults to loopback: opening a write endpoint on every interface is a choice, not a
    # default, and `--host 0.0.0.0` is how you say you meant it.
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--welcome", help="an older HTML welcome page, served at /welcome")
    ap.add_argument("--worklist", default=os.path.join(L.ROOT, "docs", "defects",
                                                       "worklist.json"),
                    help="so /cut?batch=N shows only that volunteer's families")
    # Answers used to land in the FIRST run folder, which is the practice folder when the
    # server is started the documented way — so "cannot part" verdicts sat beside the
    # practice answers. They get their own place.
    ap.add_argument("--data", default=os.path.join(L.ROOT, "docs", "defects", "volunteers"),
                    help="where saves, comments, cannot-part verdicts and refusals are logged")
    a = ap.parse_args()
    global WELCOME, NOTES, REFUSALS, DATA
    WELCOME = os.path.abspath(a.welcome) if a.welcome else None
    load_worklist(a.worklist)
    DIRS.extend(os.path.abspath(d) for d in a.dirs)
    DATA = os.path.abspath(a.data)
    os.makedirs(DATA, exist_ok=True)
    NOTES = os.path.join(DATA, "cannot_part.json")
    REFUSALS = os.path.join(DATA, "refused.jsonl")
    load_practice()
    # The check list reads every saved run once (about 12 s); do it now, not on his first click.
    import threading
    threading.Thread(target=lambda: listing(check=True), daemon=True).start()
    print("cut sheet on http://%s:%d/  (%d dirs, data in %s)" % (a.host, a.port, len(DIRS), DATA))
    ThreadingHTTPServer((a.host, a.port), H).serve_forever()


if __name__ == "__main__":
    main()
