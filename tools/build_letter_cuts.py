#!/usr/bin/env python3
"""Decide where every multi-letter run is cut, and store the decision as data.

    python3 tools/build_letter_cuts.py 1 604 --jobs 32      # → .cache/letters/cuts/NNN.json
    python3 tools/build_letter_cuts.py 50                    # one page, prints a summary

Per run (a `<g class="ligature">` drawing 2+ letters), in falling order of proof:
  1. hand cuts lifted from the QUL tajweed page font (tajweed_lib) — every joint a
     coloured letter layer touches;
  2. DigitalKhatt template labels (dk_lib) say which ink is which letter; each joint
     the hand did not cut gets the neck cut nearest the label boundary.
The hand cuts are mapped to joints by the DK letter centroids, and the whole set is
dry-run through letters_lib.cut_run() so the record only ever holds cuts that
produce len(text) pieces conserving area; anything else is a flag, never a guess.

Record shape: see the spec (docs/superpowers/specs/2026-09-05-…-design.md).
"""
import argparse
import collections
import json
import math
import os
import sys
import time
import traceback
from concurrent.futures import ProcessPoolExecutor

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import letters_lib as L          # noqa: E402
from tools import tajweed_lib as T          # noqa: E402
from tools import dk_lib as D               # noqa: E402

MIN_AGREE = 0.35       # below this the labels and the cut disagree badly enough to review
MODEL = None           # set by --model: the learned labeller replaces the DK templates


def _mid(poly):
    return (sum(p[0] for p in poly) / len(poly), sum(p[1] for p in poly) / len(poly))


def _piece_masks(pieces, meta):
    z, x0, y0 = meta["z"], meta["x0"], meta["y0"]
    shape = meta["shape"]
    out = []
    for d in pieces:
        m = L.raster(L.flatten(d), x0, y0, shape[1] / z, shape[0] / z, z)
        m = m[:shape[0], :shape[1]]
        pad = np.zeros(shape, dtype=bool)
        pad[:m.shape[0], :m.shape[1]] = m
        out.append(pad)
    return out


def align_runs(word):
    """`_align_runs`, then QSVG_RUNSPLIT (below)."""
    letters, runs = _align_runs(word)
    if RUNSPLIT and runs and _crosses_break(letters, runs):
        got = _regroup_by_pieces(word)
        if got is not None and got[1] is not None:
            new = {(l["text"], tuple(i)) for l, i in got[1]}
            lost = [l["text"] for l, i in runs if (l["text"], tuple(i)) not in new
                    and (word.get("wid"), l["text"]) in _hand_texts()]
            if lost:
                # his record is keyed on the old run: regrouping would drop it in silence (p436 يكفرو, p418 كل,
                # p546 الا, p566 ن), so the word keeps its runs, said out loud
                print("runsplit-kept-for-his-record:%s:%s" % (word.get("wid"), ",".join(lost)), file=sys.stderr)
            else:
                letters, runs = got
    return letters, runs


_HAND_TEXTS = None


def _hand_texts():
    """(wid, run text) of every hand record (the file the build reads, QSVG_HANDCUTS)."""
    global _HAND_TEXTS
    if _HAND_TEXTS is None:
        from tools import build_letter_labels as BL
        s = set()
        try:
            for line in open(BL.HAND_CUTS_PATH, encoding="utf-8"):
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r.get("wid") and r.get("text"):
                    s.add((r["wid"], r["text"]))
        except OSError:
            pass
        _HAND_TEXTS = s
    return _HAND_TEXTS


# QSVG_RUNSPLIT (default OFF; =1 on, 2026-11-03). The texts paired and `_rebalance` moved letters, but the result
# holds a run whose group label is not its letters (the word build's own run would carry its text) and that crosses
# a break the joining rules make (ا|ء, و|ه, ر|ة ...) in a group of two or more separate
# body pieces: 13 السماء come out as ٱ | لسماء (the لسما stroke and the ء's piece in one run of 5), where the ink
# draws ٱ | لسما | ء. Such a run has no joint at the break for the copy step to match (no hand record has an
# ا|ء "joint"), so it never gets his لسما copy and the model cuts it. The word is then re-read off its pieces
# (`_regroup_by_pieces`: one connected body per rule run, an unambiguous reading order); a word the count proof
# does not settle (a stroke drawn across the break, كفروا) keeps its runs.
RUNSPLIT = os.environ.get("QSVG_RUNSPLIT", "0") == "1"


def _crosses_break(letters, runs):
    rule = {i: k for k, r in enumerate(_body_runs(letters)) for i in r}
    for lig, idx in runs:
        if lig["text"] != "".join(letters[i]["ch"] for i in idx) and len({rule.get(i) for i in idx}) > 1 and \
                sum(1 for p in lig["paths"] if p["kind"] == "body" and p["d"]) >= 2:
            return True
    return False


def _align_runs(word):
    """Pair the emitted ligature groups (with body ink) to the letter indices they
    draw. The groups are not in reading order in the file, so they are ordered by ink
    position (rightmost first) and their texts must then concatenate to the word's
    rasm — the emitter's runs are the truth of the INK, which joins letters the rules
    split (كفروا drawn as one stroke) and splits some the rules join. When ink order
    fails (stacked groups overlap in x) the groups are matched by text against the
    rule-based runs instead. A bare ء drawn as its own group becomes a body letter.
    Returns (letters, [(lig, [letter idx…])…] in reading order) or (letters, None)."""
    letters = L.letters_of(word["uthmani"])
    ligs = [l for l in word["ligatures"] if any(p["kind"] == "body" for p in l["paths"])]
    if HAMZAPIECE and _hamza_filed_away(word, letters):
        got = _regroup_by_pieces(word, hamza_away=True)
        if got is not None:
            return got
    if any(l["text"] == "ء" for l in ligs):
        for l in letters:
            if l["ch"] == "ء" and not l["body"]:
                l["body"] = True
                l["marks"] = [m for m in l["marks"] if m != "hamza"]
    body_idx = [i for i, l in enumerate(letters) if l["body"]]
    rasm = "".join(letters[i]["ch"] for i in body_idx)

    def xpos(l):
        return max(L.bbox(L.flatten(p["d"]))[2] for p in l["paths"] if p["kind"] == "body" and p["d"])

    ordered = sorted(ligs, key=xpos, reverse=True)
    if "".join(l["text"] for l in ordered) == rasm:
        out, pos = [], 0
        for l in ordered:
            out.append((l, body_idx[pos:pos + len(l["text"])]))
            pos += len(l["text"])
        res = _rebalance(out, letters) if os.environ.get("QSVG_LETTERS_REBAL", "1") != "0" else out
        if MISFILED and _misfiled(word, letters, res):
            got = _regroup_by_pieces(word)
            if got is not None and _pairing(got[1]) != _pairing(res):
                return got
        return letters, res
    runs = [r for r in L.runs_of(letters) if letters[r[0]]["body"]]
    expected = ["".join(letters[i]["ch"] for i in r) for r in runs]
    texts = [l["text"] for l in ligs]
    if sorted(expected) != sorted(texts):
        if L.COV:
            got = _regroup_by_pieces(word)
            if got is not None:
                return got
        return letters, None
    by_text = {}
    for l in ligs:
        by_text.setdefault(l["text"], []).append(l)
    for t in by_text:
        by_text[t].sort(key=xpos, reverse=True)
    res = [(by_text[t].pop(0), idx) for t, idx in zip(expected, runs)]
    if MISFILED and _misfiled(word, letters, res):
        got = _regroup_by_pieces(word)
        if got is not None and _pairing(got[1]) != _pairing(res):
            return got
    return letters, res


# QSVG_MISFILED (default ON, adopted 2026-10-08 on adopt4; =0 turns it off). The texts pair, but the word build filed one run's
# body under a SIBLING ligature: p417 ذَٰلِكَ (the لك body under ذ, the لك group left holding only
# the kaf's inner stroke), p137 وَٱلْأَرْضَ, p283 دُعَآءَهُۥ, p591 وَٱلسَّمَآءِ. The text pairing
# then hands a multi-letter run a scrap and the cutter divides the scrap. `_regroup_by_pieces`
# would read these words right off the ink, but it only ran when the texts could NOT be paired.
# p366 ذَٰلِكَ is the second shape: the kaf's stroke under ذ, the real ذ under لك, nothing starved.
# Signal (the gate, not the proof): a piece lying wholly inside another body of the word (the
# kaf's stroke) is filed under a different group from that body, OR a group holds more separate
# body pieces than its own letters draw once such parts are set aside. The proof is the regroup's
# own: after the detached parts are set aside the pieces number exactly the runs, each one
# connected, in an unambiguous reading order (right edge and centre agree, or the chain picks one).
# Taken only when it
# pairs the bodies differently from the texts.
MISFILED = os.environ.get("QSVG_MISFILED", "1") != "0"  # adopted 2026-10-08 on adopt4


def _pairing(res):
    return [(tuple(i for i in idx), sorted(p["eid"] for p in lig["paths"] if p["kind"] == "body" and p["d"]))
            for lig, idx in res]


def _misfiled(word, letters, res):
    bodies = [p for p in word["paths"] if p["kind"] == "body" and p["d"]]
    bb = {id(p): L.bbox(L.flatten(p["d"])) for p in bodies}
    ar = {id(p): L.area(p["d"]) for p in bodies}

    def inside(a, c):
        A, C = bb[id(a)], bb[id(c)]
        return (A[0] >= C[0] - 0.1 and A[1] >= C[1] - 0.1 and A[2] <= C[2] + 0.1
                and A[3] <= C[3] + 0.1 and ar[id(a)] < ar[id(c)])
    host = {}
    for p in bodies:
        hs = [c for c in bodies if c is not p and inside(p, c)]
        if hs:
            host[id(p)] = min(hs, key=lambda c: ar[id(c)])
    lig_of = {id(p): k for k, (lig, _i) in enumerate(res) for p in lig["paths"]}
    # a detached part filed under a different group from the body it lies inside (p366 ذَٰلِكَ:
    # the kaf's stroke under ذ, the real ذ under لك)
    # the host must draw a ك, as QSVG_KAFSTROKE requires: an alef standing inside a ح's box
    # (p168 ٱلْأَلْوَاحِ) is a letter, not a detached part
    def kaf(k):
        return k is not None and "ك" in "".join(letters[i]["ch"] for i in res[k][1])
    host = {a: h for a, h in host.items() if kaf(lig_of.get(id(h)))}
    if any(lig_of.get(a) != lig_of.get(id(h)) for a, h in host.items()):
        return True
    # a group holding more separate pieces than its own letters draw
    for lig, idx in res:
        own = [p for p in lig["paths"] if p["kind"] == "body" and p["d"] and id(p) not in host]
        chars = "".join(letters[i]["ch"] for i in idx if letters[i]["body"])
        if chars and len(own) > _expected(chars):
            return True
    return False
    for lig, idx in res:
        n = sum(1 for i in idx if letters[i]["body"])
        if n < 2:
            continue
        ink = sum(ar[id(p)] for p in lig["paths"] if p["kind"] == "body" and p["d"])
        if ink / n < max(spare):
            return True
    return False


NOJOIN = set("اأإآٱدذرزوؤءةى")          # letters that never join the letter after them


def _body_runs(letters):
    """The runs the joining rules give over the BODY letters alone: a join needs the left
    letter to join forward (`L.NONJOIN`, the pipeline's table) and the right one to accept it
    (a bare ء accepts nothing and gives nothing). A letter that does not stand on the line --
    the dagger alef, a hamza seat -- is invisible here, because the ink draws the join it sits
    over: هَٰذِهِ is drawn هذ + ه, where `runs_of` breaks it into three at the dagger."""
    runs, cur = [], []
    for i, l in enumerate(letters):
        if not l["body"]:
            continue
        if cur and l["ch"] == "ء":
            runs.append(cur)
            cur = []
        cur.append(i)
        if l["ch"] in L.NONJOIN or l["ch"] == "ء":
            runs.append(cur)
            cur = []
    if cur:
        runs.append(cur)
    return runs


# Default ON (=0 off): adopted 2026-10-07 on adopt3.
KAFSTROKE = os.environ.get("QSVG_KAFSTROKE", "1") != "0"

# QSVG_FUSEDHAMZA (default off). أَيْدِيهِمْ p324 21:28:4 and p341 22:76:4: the print draws the
# hamza CONNECTED to the alef, one 4.4 x 19.8 contour. Abdullah decided on 2026-08-29
# (reported.json item 41) that the word build names that contour `hamza`, and it is an override
# (`.cache/review/overrides.json`, applied by `_enforce_overrides`), so the word build is right by
# his ruling and is not changed. But the alef's ink is in that contour and nowhere else, so the
# letter build saw two body paths for three runs (ا | يد | يهم) and left the word whole. Rule: a
# path called `hamza` whose larger side exceeds 12.5u -- `classify`'s own band, "larger than every
# mark in this art" -- carries letter ink, and stands as a body for the letter build. The path is
# emitted unchanged (its data-kind/data-mark kept) inside the letter that owns it.
# Default ON (=0 off): adopted 2026-10-07 on adopt3.
FUSEDHAMZA = os.environ.get("QSVG_FUSEDHAMZA", "1") != "0"
FUSED_MIN = 12.5


def _fused_hamza_bodies(word):
    for p in word["paths"]:
        if p["kind"] != "mark" or not p["d"] or (p.get("attrs") or {}).get("data-mark") != "hamza":
            continue
        x0, y0, x1, y1 = L.bbox(L.flatten(p["d"]))
        if max(x1 - x0, y1 - y0) > FUSED_MIN:
            p["kind"] = "body"
            p["fused"] = True
            # In the letter build it is the alef's body; data-mark stays, so the hamza it also
            # draws is still named, and data-fused says one outline carries both.
            if "raw" in p:
                p["raw"] = p["raw"].replace('data-kind="mark"', 'data-kind="body" data-fused="hamza"', 1)


# QSVG_PIECECHAIN (default off). `_regroup_by_pieces` pairs pieces with runs in reading order and
# refuses when the right-edge order and the centre order disagree (a ك bar, a ر or ى tail reaching
# under the piece before it): p306 وَزَكَوٰةࣰ, p418 وَكَفَىٰ, p585 أَكْفَرَهُۥ. The second witness is
# the piece CHAIN (`letter_chain`'s rule taken up a level): separate pieces have no cut edge, so a
# piece's neighbours are the pieces nearest it (the minimum spanning tree of the gaps between
# outlines). It must be a path; the order walks it from the end that reaches further right, and
# it is accepted only when it equals one of the two positional orders, so it only ever CHOOSES
# between them. Two pieces have two ends and nothing but "further right" between them (letter_chain:
# unsettled-2); there the right edge is a witness only when it does not tie, so on a tie (< 0.1u,
# p418: 0.0001u) the centre order stands when the left edges agree with it.
# Default ON (=0 off): adopted 2026-10-07 on adopt3.
PIECECHAIN = os.environ.get("QSVG_PIECECHAIN", "1") != "0"
CHAIN_TIE = 0.1


def _chain_settles(bodies, box, by_right, by_mid):
    n = len(bodies)
    if n == 2:
        if abs(box[id(bodies[0])][2] - box[id(bodies[1])][2]) >= CHAIN_TIE:
            return None
        by_left = sorted(bodies, key=lambda p: -box[id(p)][0])
        return by_mid if [id(p) for p in by_left] == [id(p) for p in by_mid] else None
    from scipy.spatial import cKDTree
    pts = [np.array(L.resample(L.flatten(p["d"]), 0.1)) for p in bodies]
    trees = [cKDTree(q) for q in pts]
    D_ = np.full((n, n), np.inf)
    for i in range(n):
        for j in range(i + 1, n):
            D_[i, j] = D_[j, i] = float(trees[j].query(pts[i])[0].min())
    inT, edges = {0}, []
    while len(inT) < n:
        _d, a, b = min((D_[a, b], a, b) for a in inT for b in range(n) if b not in inT)
        edges.append((a, b))
        inT.add(b)
    deg = collections.Counter(v for e in edges for v in e)
    if any(deg[v] > 2 for v in range(n)):
        return None
    adj = collections.defaultdict(list)
    for a, b in edges:
        adj[a].append(b)
        adj[b].append(a)
    ends = [v for v in range(n) if deg[v] == 1]
    start = max(ends, key=lambda v: box[id(bodies[v])][2])
    order, prev = [start], None
    while len(order) < n:
        nxt = [v for v in adj[order[-1]] if v != prev]
        prev = order[-1]
        order.append(nxt[0])
    chain = [bodies[v] for v in order]
    ids = [id(p) for p in chain]
    if ids in ([id(p) for p in by_right], [id(p) for p in by_mid]):
        return chain
    return None


# QSVG_HAMZA_PIECE (default OFF; =1 on, 2026-11-03). A bare ء drawn on the line is a separate piece (it joins
# nothing), but on 9 words the word build files its ink in ANOTHER group and leaves the ء's own group with no body
# (p567 69:16:2 / p591 86:1:1 ٱلسَّمَآءُ: the ء piece under لسما, so the cutter gives it to the ا; p200/p202/p416/
# p503/p535 جَزَآءَۢ and p169 ٱلْأَعْدَآءَ: every name after the ز/د shifted by one -- the ز holds the ا, the ا holds
# the ء; p586 ٱلْمَوْءُۥدَةُ: the ء piece under لمو). The ء then never has ink of its own and his cut page names one
# letter fewer than the pieces. With the switch, such a word is re-read off its pieces (`_regroup_by_pieces`, the
# same count proof: one connected body per run, in an unambiguous reading order) with the ء a body letter; when the
# proof fails the word keeps the old pairing.
HAMZAPIECE = os.environ.get("QSVG_HAMZA_PIECE", "0") == "1"


def _hamza_filed_away(word, letters):
    """The word's letters have a bare (seatless) ء that no group holding body ink names: its group is empty of
    body ink (p567, the جَزَآءَۢ five, p586) or the word build made none (p169 ٱلْأَعْدَآءَ). Whether its ink is a
    piece of its own is then the count proof's to say (`_regroup_by_pieces`)."""
    bare = sum(1 for l in letters if l["ch"] == "ء" and not l["body"] and not l.get("seat"))
    named = sum(l["text"].count("ء") for l in word["ligatures"]
                if any(p["kind"] == "body" and p["d"] for p in l["paths"]))
    return bare > 0 and named < bare


def _regroup_by_pieces(word, hamza_away=False):
    """QSVG_COV: re-read the run grouping off the INK when the ligature texts cannot be paired.

    The word build sometimes files a whole run's ink in a neighbouring ligature of the same
    word, so no ligature carries that run's text: وَلَا is one group texted لا holding both the
    و and the لا, ٱلرَّحِيمِ a group texted لر holding the wasla alef too. The ink is all
    there; only the labels on the groups are wrong, and `align_runs` has nothing to pair.
    183 words were left whole for this on 2026-10-05.

    The proof is the count, the same witness `_rebalance` uses. The joining rules say how
    many separate pieces the word's letters draw (`_body_runs`); when the word holds exactly
    that many body paths, and each is ONE connected piece, every piece is one run. They are
    then paired in reading order -- rightmost first, as `align_runs` already orders groups --
    and only where that order is unambiguous: sorting the pieces by their right edge and by
    their centre must give the same sequence, or a stroke overhangs its neighbour enough that
    position cannot say which comes first, and the word stays whole. Measured on the 184
    words: a ك bar reaching over the ا before it (أَكْفَرَهُۥ) or a و tied with it at the right
    edge (وَكَفَىٰ) reverses the right-edge order and the centre catches all three. The LEFT
    edge is no witness -- a final ه or ة sits inside the tail of the ر before it, so it
    reverses on 40 words whose order is not in doubt.

    A bare ء the ligature texts include is drawn on the line (يَشَآءُ: one group texted يشاء),
    so it stands as a body letter here -- exactly as many as the texts name, else nothing.
    Returns (letters, [(lig, [letter idx…])…]) like `align_runs`, or None.
    """
    letters = L.letters_of(word["uthmani"])
    ligs = [l for l in word["ligatures"] if any(p["kind"] == "body" for p in l["paths"])]
    named = sum(l["text"].count("ء") for l in ligs)
    bare = [l for l in letters if l["ch"] == "ء" and not l["body"] and not l.get("seat")]
    if hamza_away:
        # QSVG_HAMZA_PIECE: every bare ء is a body letter here (its ink is filed in another group, or nowhere named)
        named = len(bare)
    if named:
        if named != len(bare):
            return None
        for l in bare:
            l["body"] = True
            l["marks"] = [m for m in l["marks"] if m != "hamza"]
    runs = _body_runs(letters)
    if FUSEDHAMZA:
        _fused_hamza_bodies(word)
    bodies = [p for p in word["paths"] if p["kind"] == "body" and p["d"]]
    extra = {}
    if KAFSTROKE and runs and len(bodies) > len(runs):
        # QSVG_KAFSTROKE: a final ك's inner stroke filed as a body path of its own
        # makes one piece more than the runs. Size cannot name it -- the stroke (6.1) is the
        # area of an alef (5.8-6.7) on p49/p509 -- but position can: it lies wholly inside the
        # ك's bounding box, and the run it joins must draw a ك. Then it is a detached part of
        # that ك (the cut page's rule for an uncut small solid), not a run.
        bb = {id(p): L.bbox(L.flatten(p["d"])) for p in bodies}
        def inside(a, c):
            A, C = bb[id(a)], bb[id(c)]
            return (A[0] >= C[0] - 0.1 and A[1] >= C[1] - 0.1 and A[2] <= C[2] + 0.1
                    and A[3] <= C[3] + 0.1 and L.area(a["d"]) < L.area(c["d"]))
        small = [p for p in bodies if any(inside(p, c) for c in bodies if c is not p)]
        big = [p for p in bodies if not any(p is q for q in small)]
        for p in small:
            host = next(c for c in big if inside(p, c)) if any(inside(p, c) for c in big) else None
            if host is None:
                return None
            extra.setdefault(id(host), []).append(p)
        bodies = big
    if not runs or len(bodies) != len(runs):
        return None
    if any(_contours({"paths": [p]})[0] != 1 for p in bodies):
        return None
    box = {id(p): L.bbox(L.flatten(p["d"])) for p in bodies}
    by_right = sorted(bodies, key=lambda p: -box[id(p)][2])
    by_mid = sorted(bodies, key=lambda p: -(box[id(p)][0] + box[id(p)][2]))
    if [id(p) for p in by_right] != [id(p) for p in by_mid]:
        settled = _chain_settles(bodies, box, by_right, by_mid) if PIECECHAIN else None
        if settled is None:
            return None
        by_right = settled
    out = []
    for p, r in zip(by_right, runs):
        if extra.get(id(p)) and "ك" not in "".join(letters[i]["ch"] for i in r):
            return None
        out.append(({"text": "".join(letters[i]["ch"] for i in r), "paths": [p] + extra.get(id(p), []),
                     "regrouped": True}, r))
    return letters, out


def _contours(lig, side="right"):
    """The separate pieces of ink in the group (8-connected, 4 px per unit): their
    count; whether the piece on the given side stands clear of the others in x (nothing
    else reaches past half its width — a misfiled و carries the ا it was filed with
    under its tail, so half the width, not the whole of it, is the test); and that
    piece's box in page units with its pixel count."""
    from scipy import ndimage
    polys = [poly for p in lig["paths"] if p["kind"] == "body" and p["d"] for poly in L.flatten(p["d"])]
    x0, y0, x1, y1 = L.bbox(polys)
    m = L.raster(polys, x0 - 1, y0 - 1, x1 - x0 + 2, y1 - y0 + 2, 4)
    lab, n = ndimage.label(m, structure=np.ones((3, 3), dtype=bool))
    if n < 2:
        return n, False, None, 0
    boxes = []
    for k in range(1, n + 1):
        ys, xs = np.nonzero(lab == k)
        boxes.append((int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max()), int(len(xs))))
    boxes.sort(key=(lambda bx: -bx[1]) if side == "right" else (lambda bx: bx[0]))
    bx = boxes[0]
    clear = (max(o[1] for o in boxes[1:]) <= bx[1] - 0.5 * (bx[1] - bx[0])) if side == "right" \
        else (min(o[0] for o in boxes[1:]) >= bx[0] + 0.5 * (bx[1] - bx[0]))
    box = (x0 - 1 + bx[0] / 4, x0 - 1 + bx[1] / 4, y0 - 1 + bx[2] / 4, y0 - 1 + bx[3] / 4)
    return n, clear, box, bx[4]


def _expected(chars):
    """Contours the text says this letter sequence must draw: one, plus one for every
    letter that never joins the letter after it."""
    return sum(1 for ch in chars[:-1] if ch in NOJOIN) + 1


ALEFS = set("اأإآٱ")


def _rebalance(out, letters):
    """The word build sometimes files a letter's ink in the NEXT group (ٱلْحَرَامِ: the
    group texted لحرا holds one contour, لحر, and the ا sits in the م group;
    تُكَذِّبَانِ: the group texted تكذبا holds تكذ and با sits in the ن group). Two
    independent proofs, either one enough, and both verified by eye over the words
    they move (41 and 33 words on 61 sample pages, 2026-09-06):

    * the counts square. The source draws FEWER contours than its text needs (one per
      letter that never joins the letter after it, plus one), the group after it draws
      MORE than its own text needs, and moving the letters after the source's last
      break makes both counts exactly right. Letters that merely touch (ر against و)
      can only lower a count, never raise one, so the source being short is not proof
      on its own — the target's surplus is the second witness.
    * the moved letter is an ا or a و of the measured size. Over 3,718 lone groups at
      4 px per unit an ا is 123-169 px with height 5.4x its width, a و 262-299 px at
      1.09, a bare ء — which also sits clear at the right of a group — 154-179 px at
      1.15; the bands do not touch. This catches the ones where the moved ink touches
      its new neighbour, so the target's count cannot square.

    Both require the target's rightmost contour to stand clear of the rest of its ink:
    a final ه ring, a hamza seat or a kaf arm add a contour to a group, but never a
    clear one at its right edge."""
    out = [(l, list(idx)) for l, idx in out]
    for k in range(len(out) - 1):
        lig, idx = out[k]
        chars = [letters[i]["ch"] for i in idx]
        breaks = [j for j in range(len(chars) - 1) if chars[j] in NOJOIN]
        if not breaks:
            continue
        have = _contours(lig)[0]
        if have >= _expected(chars):
            continue                                   # the source is not short
        nlig, nidx = out[k + 1]
        nchars = [letters[i]["ch"] for i in nidx]
        nhave, clear, box, npx = _contours(nlig)
        if not clear or nhave <= _expected(nchars):
            continue                                   # the target holds no clear surplus
        j = breaks[-1]
        moved = chars[j + 1:]
        squares = (have == _expected(chars[:j + 1]) and nhave == _expected(moved + nchars))
        shaped = len(moved) == 1 and _shaped(moved[0], box, npx)
        if not (squares or shaped):
            continue
        nidx[0:0] = idx[j + 1:]
        del idx[j + 1:]
        out[k] = (lig, idx)
    return _rebalance_back(out, letters)


def _shaped(ch, box, px):
    """Does a lone contour have the measured size and shape of this letter? Over 3,718
    lone groups at 4 px per unit an ا is 123-169 px with height 5.4x its width, a و
    262-299 px at 1.09 and a bare ء 154-179 px at 1.15; the bands do not touch."""
    if box is None:
        return False
    ratio = (box[3] - box[2]) / max(box[1] - box[0], 0.25)
    if ch in ALEFS:
        return 100 <= px <= 200 and ratio >= 3.5
    if ch == "و":
        return 220 <= px <= 330 and 0.8 <= ratio <= 1.5
    return False


def _rebalance_back(out, letters):
    """The mirror of _rebalance: a group's FIRST letter whose ink was filed in the
    group BEFORE it (وَٱلْمَوْقُوذَةُ: the group texted المو draws one contour, لمو, and the
    ا stands in the و group). The witnesses are the same counts read the other way —
    this group short, the one before it over its own text, and the moved letter's ink
    the right size and shape at that group's left edge. The `clear` test is not used
    here: an ا filed with a و is drawn hard against it and overlaps it in x, which is
    exactly why the word build put them together."""
    out = [(l, list(idx)) for l, idx in out]
    for k in range(1, len(out)):
        lig, idx = out[k]
        if len(idx) < 2:
            continue
        chars = [letters[i]["ch"] for i in idx]
        lead = chars[0]
        if lead not in ALEFS and lead != "و":
            continue
        have = _contours(lig)[0]
        if have >= _expected(chars):
            continue
        plig, pidx = out[k - 1]
        pchars = [letters[i]["ch"] for i in pidx]
        phave, _, box, px = _contours(plig, side="left")
        if phave <= _expected(pchars) or not _shaped(lead, box, px):
            continue
        if have != _expected(chars[1:]) or phave != _expected(pchars + [lead]):
            continue
        pidx.append(idx.pop(0))
        out[k] = (lig, idx)
    return [(l, idx) for l, idx in out if idx]


def cut_run_record(word, lig, idx, letters, lg, font, pair, scale, word_tree):
    """The cuts for one multi-letter run. Returns the run record."""
    bodies = [p for p in lig["paths"] if p["kind"] == "body" and p["d"]]
    main = max(bodies, key=lambda p: L.area(p["d"]))
    rp = [poly for p in bodies for poly in L.flatten(p["d"])]
    main_polys = L.flatten(main["d"])
    text = lig["text"]
    rec = {"text": text, "letters": idx, "eid": [p["eid"] for p in bodies], "main": main["eid"],
           "cuts": [], "flags": [], "extra": {}}
    n = len(idx)
    # --- labels: which ink is which letter — the learned model when given, else DK
    entries = [lg[i] for i in idx]
    labels = meta = None
    if MODEL is not None:
        from tools import letter_model as LM
        labels, meta = LM.label_run_with_model(MODEL, rp, n, letters=[letters[i]["ch"] for i in idx])
        if labels is not None:
            rec["model"] = {"share": [round(s, 3) for s in meta["share"]],
                            "regions": LM.region_count(labels, n, meta["ink"])}
            drawn = _drawn_labels(word, text, rp, n, [letters[i]["ch"] for i in idx], meta)
            copied = None
            if drawn is None and not _NOCOPY:
                # no hand cut of its own: one of its family's, where the drawings match
                from tools import family_copy as FC
                got = FC.copied_labels(_PAGE, word["wid"], text, rp, n, meta)
                if got is not None:
                    drawn, copied = got
            if drawn is not None:
                labels = drawn
                meta["masks"] = [labels == k for k in range(n)]
                # The share has to be recomputed, not inherited. It is the record's only
                # statement of WHERE the boundaries fell, `audit_letter_splits` reads it to
                # compare a run against its family, and leaving the model's figure on a run
                # the drawing re-owned reports the defect that was just corrected.
                ink_px = max(int(sum(int(m.sum()) for m in meta["masks"])), 1)
                meta["share"] = [float(int(m.sum()) / ink_px) for m in meta["masks"]]
                rec["model"]["share"] = [round(v, 3) for v in meta["share"]]
                # A copy is NOT his drawing of this run: it never claims `drawn`, so the
                # label builder cannot mistake it for hand evidence.
                if copied is not None:
                    rec["model"]["copied"] = copied
                else:
                    rec["model"]["drawn"] = True
            # QSVG_TOOTH: a letter still under the floor is reported, not hidden (letter_model.tooth_rescue)
            if LM.TOOTH or LM.STARVEFIX:
                if drawn is None and meta.get("starved"):
                    rec["model"]["starved"] = meta["starved"]
                if drawn is None and meta.get("starve_veto"):
                    rec["model"]["starve_veto"] = meta["starve_veto"]
                elif drawn is not None and min(meta["share"]) < LM.MIN_SHARE:
                    rec["model"]["starved"] = [[k, "copy"] for k, v in enumerate(meta["share"])
                                               if v < LM.MIN_SHARE]
    elif all(e is not None for e in entries):
        labels, meta = D.label_run(rp, entries)
        if labels is not None:
            meta["shape"] = labels.shape
            rec["dk"] = {"iou": round(meta["iou"], 3), "share": [round(s, 3) for s in meta["share"]]}
    if labels is None:
        rec["flags"].append("dk-unshaped")
        rec["cuts"] = []
        return rec
    # reference points on the MAIN contour only (a kaf's separate stroke is cut nowhere)
    z_, mx0, my0 = meta["z"], meta["x0"], meta["y0"]
    mm = L.raster(main_polys, mx0, my0, meta["shape"][1] / z_, meta["shape"][0] / z_, z_)[:meta["shape"][0], :meta["shape"][1]]
    main_mask = np.zeros(meta["shape"], dtype=bool)
    main_mask[:mm.shape[0], :mm.shape[1]] = mm
    main_labels = np.where(main_mask, labels, -1)
    anchors_ = D.anchors(main_labels, meta, n=n)
    refs = [a[0] if a else None for a in anchors_]
    rec["anchors"] = [[[round(x, 3), round(y, 3)] for x, y in a] for a in anchors_]
    rec["refs"] = [[round(r[0], 3), round(r[1], 3)] if r else None for r in refs]
    # letters drawn on the main contour (a group can hold a separate contour for a
    # letter — ة after و — which needs no cut, only its contour assigned)
    on_main = [k for k in range(n) if anchors_[k]]
    # a letter with no labelled pixel on the main contour and no separate contour to
    # be is still on the main contour (the text says it exists, the ink is one piece):
    # anchor it on the main-contour pixel nearest its template's centre
    others_n = len([p for p in bodies if p is not main])
    missing = [k for k in range(n) if k not in on_main]
    if len(missing) > others_n:
        mys, mxs = np.nonzero(main_mask)
        for k in missing[:len(missing) - others_n]:
            tm = meta["masks"][k]
            if tm.any():
                tys, txs = np.nonzero(tm)
                cy, cx = tys.mean(), txs.mean()
            else:
                cy, cx = mys.mean(), mxs.mean()
            j = int(np.argmin((mxs - cx) ** 2 + (mys - cy) ** 2))
            anchors_[k] = [(meta["x0"] + (mxs[j] + 0.5) / meta["z"], meta["y0"] + (mys[j] + 0.5) / meta["z"])]
            rec["flags"].append("anchor-forced:%d" % k)
        on_main = [k for k in range(n) if anchors_[k]]
        rec["anchors"] = [[[round(x, 3), round(y, 3)] for x, y in a] for a in anchors_]
    rec["main_letters"] = on_main
    joints = [(on_main[j], on_main[j + 1]) for j in range(len(on_main) - 1)]
    if not on_main:
        rec["flags"].append("no-main-letters")
        return rec
    if MODEL is not None:
        return _model_cuts(rec, main, main_polys, rp, labels, meta, anchors_, on_main, joints,
                           bodies, n, [letters[i]["ch"] for i in idx])
    # --- hand cuts, each mapped to the joint its midpoint sits on
    cuts = {}
    if pair is not None and font is not None:
        for name, cid in font.layers(pair["code"]):
            if not font.is_letter_layer(cid):
                continue
            lp = font.outline_page(name, scale, pair["tx"], pair["ty"])
            for c in T.lift_cuts(lp, word_tree, main_polys):
                j = D.joint_of_cut(labels, meta, c, anchors_=anchors_)
                if j is None or j >= n - 1:
                    rec["flags"].append("hand-cut-unmapped")
                    continue
                if j in cuts:                       # the neighbouring layer cut the same joint
                    continue
                cuts[j] = {"poly": [(round(x, 3), round(y, 3)) for x, y in c], "src": "tajweed",
                           "after": j, "conf": 1.0, "layer": name,
                           "layer_area": round(T.layer_area(font, name, scale), 3)}
    # --- DK joints for the rest (a joint between letters i and i2 that share the main
    # contour; the record's `after` is i)
    for i, i2 in joints:
        if i in cuts:
            continue
        why = None
        if MODEL is not None:
            nc, why = D.boundary_cuts(rp, labels, meta, i, anchors_=anchors_)
        else:
            nc = D.joint_cut(rp, labels, meta, i, anchors_=anchors_)
        if nc is None:
            rec["flags"].append("neck-missing:%d%s" % (i, ":" + why if why else ""))
            continue
        conf = 1.0
        if nc["thick"] > 0:
            conf *= min(1.0, nc["thick"] / max(nc["neck"], 1e-6))      # a long chord for its stroke
        conf *= max(0.0, 1.0 - nc["boundary_dist"] / 1.5)
        cuts[i] = {"poly": [(round(x, 3), round(y, 3)) for x, y in nc["poly"]],
                   "polys": [[(round(x, 3), round(y, 3)) for x, y in pl] for pl in nc.get("polys", [nc["poly"]])],
                   "src": "dk", "how": nc.get("how", "neck"),
                   "after": i, "conf": round(conf, 3), "neck": round(nc["neck"], 3),
                   "boundary_dist": round(nc["boundary_dist"], 3), "thick": round(nc["thick"], 3)}
    ordered = [cuts[i] for i, _ in joints if i in cuts]
    if len(ordered) != len(joints):
        rec["flags"].append("incomplete")
    # --- dry run of the full set, and side agreement with the labels
    if ordered and "incomplete" not in rec["flags"]:
        try:
            pieces = L.cut_run(main["d"], [c.get("polys", [c["poly"]]) for c in ordered],
                               refs=[anchors_[k] for k in on_main])
        except L.CutError as e:
            rec["flags"].append("cut-failed:%s" % e.why)
            pieces = None
        if pieces is not None:
            masks = _piece_masks(pieces, meta)
            agree = []
            for k, m in zip(on_main, masks):
                li = labels == k
                agree.append(float((li & m).sum() / max(1, li.sum())))
            rec["agree"] = [round(a, 3) for a in agree]
            if min(agree) < MIN_AGREE:
                rec["flags"].append("side-disagreement")
            for k, c in enumerate(ordered):
                if c["src"] == "dk":
                    c["conf"] = round(min(c["conf"], (agree[k] + agree[k + 1]) / 2), 3)
    # --- other contours of the run. Letters with no ink on the main contour must be
    # these (the text says they exist): pair them right→left when the counts match;
    # otherwise each contour goes to its majority label (a kaf's separate stroke).
    z, x0, y0 = meta["z"], meta["x0"], meta["y0"]
    others = [p for p in bodies if p is not main]
    missing = [k for k in range(n) if k not in on_main]
    # Which letter a detached body belongs to is a question the labels already answer,
    # so ask them first and pair by position only when they cannot. Pairing right-to-left
    # whenever the counts happen to match is a guess dressed as a rule: it ignores the
    # evidence, and where the two disagree it is the guess that is wrong.
    by_label = {}
    for p in others:
        m = L.raster(L.flatten(p["d"]), x0, y0, meta["shape"][1] / z, meta["shape"][0] / z, z)
        m = m[:meta["shape"][0], :meta["shape"][1]]
        sub = labels[:m.shape[0], :m.shape[1]][m]
        sub = sub[sub >= 0]
        by_label[p["eid"]] = int(np.bincount(sub).argmax()) if len(sub) else None
    if others and all(v is not None for v in by_label.values()):
        rec["extra"].update(by_label)
    elif others and len(others) == len(missing):
        others_sorted = sorted(others, key=lambda p: -L.bbox(L.flatten(p["d"]))[2])
        for p, k in zip(others_sorted, missing):
            rec["extra"][p["eid"]] = k
    else:
        for p in others:
            rec["extra"][p["eid"]] = by_label.get(p["eid"]) or 0
        # a missing letter must still get a contour: the free one nearest its template
        held = {}
        for eid, k in rec["extra"].items():
            held.setdefault(k, []).append(eid)
        by_eid = {p["eid"]: p for p in others}
        for k in missing:
            if held.get(k):
                continue
            tm = meta["masks"][k]
            if tm.any():
                tys, txs = np.nonzero(tm)
                cx = meta["x0"] + (txs.mean() + 0.5) / z
            else:
                cx = None
            cands = [eid for eid, kk in rec["extra"].items() if kk in on_main or len(held.get(kk, [])) > 1]
            if not cands:
                continue
            if cx is not None:
                eid = min(cands, key=lambda e: abs(sum(L.bbox(L.flatten(by_eid[e]["d"]))[0::2]) / 2 - cx))
            else:
                eid = cands[0]
            held.setdefault(rec["extra"][eid], []).remove(eid)
            rec["extra"][eid] = k
            held.setdefault(k, []).append(eid)
    rec["cuts"] = ordered
    return rec


_DRAWN = None
_PAGE = None
_NOCOPY = False      # set while a refused copy is re-cut from the model


def _latest_per_text(recs):
    """ONE entry per run text of a word's hand records: the record the build applies
    (family_copy.winner: the last in file order, exact ownership over drawn lines). A word no run
    of which is recorded twice comes back as the same list object. `drawing_for` matches by text
    and returns the FIRST hit, so until 2026-10-21 a re-cut appended after an older record of the
    same run was never applied here or in the emit (which calls `_drawn_labels` too)."""
    groups = {}
    for i, e in enumerate(recs):
        groups.setdefault(e[0], []).append(i)
    if all(len(ix) == 1 for ix in groups.values()):
        return recs
    from tools.family_copy import winner
    keep = {ix[winner([{"owned": recs[i][4]} for i in ix])] for ix in groups.values()}
    return [e for i, e in enumerate(recs) if i in keep]


def _drawn_labels(word, text, rp, n, chars, meta):
    """The ownership Abdullah DREW for this run, in the cutter's own frame, or None.

    A drawing is ground truth: it says which pixel is which letter, and it outranks the
    model that is only guessing. Until now it did not reach here at all -- MODEL mode went
    straight to the model's label map and the hand cuts were read only by the label build,
    so a run he had drawn stayed broken in the shipped output until the next fine-tune, and
    then only if the model happened to learn it. The eight runs the cutter could not realise
    on 2026-09-13 were all drawn within the hour and none of them changed.

    `drawn_cut_labels` works on whatever canvas its `ink` is on, so it is asked for the
    labels at z=8 in the cut frame rather than on the 96x256 label canvas.
    """
    global _DRAWN
    from tools import build_letter_labels as BL
    if _DRAWN is None:
        _DRAWN = {k: _latest_per_text(v) for k, v in BL.load_hand_cuts().items()}
    recs = _DRAWN.get((_PAGE, word["wid"]))
    if not recs:
        return None
    frame = (meta["x0"], meta["y0"], meta["z"])
    ink = meta["ink"].astype(bool)
    got = BL.drawing_for(recs, text, rp, {}, named=())
    if not got:
        return None
    cuts, assign, regions = got[0], got[1], got[2]
    owned = got[3] if len(got) > 3 else None
    if owned:
        # cut in Inkscape: the ownership is stated, so there is nothing to derive
        lab = np.full(ink.shape, -1, dtype=np.int64)
        for k in range(n):
            polys = owned.get(k)
            if not polys:
                return None
            m = L.raster([list(p) for p in polys], meta["x0"], meta["y0"],
                         ink.shape[1] / meta["z"], ink.shape[0] / meta["z"], meta["z"])
            mm = np.zeros(ink.shape, dtype=bool)
            h, w_ = min(ink.shape[0], m.shape[0]), min(ink.shape[1], m.shape[1])
            mm[:h, :w_] = m[:h, :w_]
            lab[mm & ink] = k
        if (lab >= 0).any():
            rest = ink & (lab < 0)
            if rest.any():
                from scipy import ndimage as _nd
                _, (ir, ic) = _nd.distance_transform_edt(lab < 0, return_indices=True)
                lab[rest] = lab[ir[rest], ic[rest]]
            return lab
    mask = BL.drawn_cut_labels(rp, cuts, n, frame, ink, chars, assign,
                               model_masks=[meta["masks"][k] for k in range(n)],
                               regions=regions)
    if mask is None:
        return None
    meta["drawn_cuts"] = cuts
    single = (mask > 0) & ((mask & (mask - 1)) == 0)
    if not single.any():
        return None
    lab = np.full(ink.shape, -1, dtype=np.int64)
    bits = np.zeros(ink.shape, dtype=np.int64)
    for k in range(n):
        sel = single & ((mask >> k) & 1).astype(bool)
        lab[sel] = k
        bits |= sel.astype(np.int64)
    if not (lab >= 0).any():
        return None
    return lab


def _joint_of_line(pl, labels, meta, n):
    """Which joint a drawn line parts: the two letters whose ink it runs between.

    Sampled along the line rather than at its midpoint, because the midpoint of a line
    drawn past the ink can sit off the stroke entirely. The two commonest labels within a
    unit of the line are the pair; a line between letters that are not neighbours is not a
    joint and is left alone.
    """
    z, x0, y0 = meta["z"], meta["x0"], meta["y0"]
    H_, W_ = labels.shape
    from collections import Counter
    seen = Counter()
    (ax, ay), (bx, by) = pl[0], pl[-1]
    for t in np.linspace(0, 1, 40):
        px, py = ax + (bx - ax) * t, ay + (by - ay) * t
        r, c = int((py - y0) * z), int((px - x0) * z)
        for dr in range(-z, z + 1):
            for dc in range(-z, z + 1):
                rr, cc = r + dr, c + dc
                if 0 <= rr < H_ and 0 <= cc < W_ and labels[rr, cc] >= 0:
                    seen[int(labels[rr, cc])] += 1
    if len(seen) < 2:
        return None
    (a, _), (b, _) = seen.most_common(2)
    return min(a, b) if abs(a - b) == 1 else None


def _feed_empty_masks(masks, on_main, chars, z):
    """A letter on the main contour with no pixel of it: take some from its neighbour.

    `repair_starved` does this over the whole run; this repeats it on the main contour
    alone, because that is what the cut is made on and a letter can own ink only elsewhere.
    The rule itself lives in `letter_model.feed_starved_masks`.
    """
    from tools import letter_model as LM
    LM.feed_starved_masks(masks, [chars[k] if k < len(chars) else "" for k in on_main], z)



# QSVG_SNAP: put the model's cut on the nearest real NECK instead of on the boundary its own
# label map happens to draw.
#
# Measured 2026-09-19 against Abdullah's 174 adjudicated cuts, by snapping the build's recorded
# cut to the nearest candidate and re-scoring -- no model involved, so it is a property of the
# two geometries and not of any training:
#
#                                   <=0.5u    <=1u   median
#     build as it is                 37.5%   75.0%    0.61u
#     snapped to the nearest neck    69.9%   71.0%    0.02u
#     the best candidate (oracle)    98.3%  100.0%    0.00u
#
# Tight accuracy nearly doubles and the median collapses to nothing, at a cost of 4 points at
# 1u where the nearest neck is the wrong one. The oracle row is the headroom a real scorer
# would close; this is the free part of it. Off by default until it is measured on the gate.
SNAP = float(os.environ.get("QSVG_SNAP", "0") or 0)


def _necks_for(main_polys, labels, meta):
    try:
        from tools.build_letter_variants_page import all_necks
        return all_necks(main_polys, labels, meta, max_n=400, min_gap=0.25)
    except Exception:
        return None


def _snap_to_neck(polys, necks, how):
    """Replace the boundary chord with the nearest neck, if one is within SNAP units.

    Distance is between chord MIDPOINTS: it is the joint's position along the run that is in
    question, and the neck brings its own endpoints, walked out to the contour, which is the
    whole reason to prefer it to a boundary the labels drew.
    """
    if not polys or not polys[0]:
        return polys, how
    def mid(pl):
        return (sum(q[0] for q in pl) / len(pl), sum(q[1] for q in pl) / len(pl))
    m = mid(polys[0])
    best, bd = None, None
    for pl in necks:                       # all_necks yields plain 2-point chords
        if not pl:
            continue
        q = mid(pl)
        d = ((m[0] - q[0]) ** 2 + (m[1] - q[1]) ** 2) ** 0.5
        if bd is None or d < bd:
            best, bd = pl, d
    if best is None or bd > SNAP:
        return polys, how
    return [best], "neck-snap"


def _model_cuts(rec, main, main_polys, rp, labels, meta, anchors_, on_main, joints, bodies, n,
                chars=()):
    """MODEL mode: the label map is the ownership; chords only straighten boundaries."""
    ordered = []
    necks = _necks_for(main_polys, labels, meta) if SNAP else None
    for i, i2 in joints:
        polys = D.boundary_chords(main_polys, labels, meta, i)
        how = "boundary"
        if necks:
            polys, how = _snap_to_neck(polys, necks, how)
        ordered.append({"poly": polys[0] if polys else [], "polys": polys, "src": "model", "how": how,
                        "after": i, "conf": 1.0, "chords": len(polys)})
    # A drawn line says WHICH ink is which letter. It does NOT say where the boundary runs
    # to the last hundredth of a unit -- "my lines was not accurate" (Abdullah, 2026-09-13),
    # and a hand line carries the jitter of a mouse. So the ownership is his and the
    # geometry is the ink's: the chord is still fitted to the boundary his line implies,
    # which is what `_band_chord` does -- principal axis through the band, walked out to the
    # contour, ends snapped to the outline. Using his polyline verbatim was measured and
    # dropped: it shipped the hand jitter into the artwork.
    for pl in (meta.get("drawn_cuts") or []):
        j = _joint_of_line(pl, labels, meta, n)
        if j is None:
            continue
        for c in ordered:
            if c["after"] == j:
                c["src"] = "hand-owned"          # his ownership, the ink's geometry
    if any(r > 1 for r in rec.get("model", {}).get("regions", [])):
        rec["flags"].append("letter-in-pieces:%s" % ",".join(str(r) for r in rec["model"]["regions"]))
    masks = [meta["masks"][k] for k in on_main]
    # ownership restricted to the main contour
    z, x0, y0 = meta["z"], meta["x0"], meta["y0"]
    mm = L.raster(main_polys, x0, y0, meta["shape"][1] / z, meta["shape"][0] / z, z)
    main_mask = np.zeros(meta["shape"], dtype=bool)
    main_mask[:mm.shape[0], :mm.shape[1]] = mm[:meta["shape"][0], :meta["shape"][1]]
    masks = [m & main_mask for m in masks]
    from tools import letter_model as _LM
    if _LM.FORCE_STARVE:
        _feed_empty_masks(masks, on_main, chars, meta["z"])
    try:
        pieces = L.cut_run_masks(main["d"], masks, [c["polys"] for c in ordered], (x0, y0, z))
    except L.CutError as e:
        rec["flags"].append("cut-failed:%s" % e.why)
        pieces = None
    if pieces is not None:
        rec["agree"] = [1.0] * len(on_main)
    others = [p for p in bodies if p is not main]
    missing = [k for k in range(n) if k not in on_main]
    if len(missing) > len(others):
        rec["flags"].append("cut-failed:letter without ink")     # the model gave it no pixel anywhere
    _assign_extras(rec, others, missing, on_main, labels, meta, n)
    rec["cuts"] = ordered
    rec["mode"] = "model"
    return rec


def _assign_extras(rec, others, missing, on_main, labels, meta, n):
    """Separate contours of a run go to letters: paired right→left with the letters
    that have no ink on the main contour when the counts match; else each by majority
    label, and then every still-empty missing letter takes, from letters holding more
    than one body, the contour nearest to where it should sit."""
    z, x0, y0 = meta["z"], meta["x0"], meta["y0"]
    if not others:
        return
    xc = {p["eid"]: (lambda b: (b[0] + b[2]) / 2)(L.bbox(L.flatten(p["d"]))) for p in others}
    if len(others) == len(missing):
        for p, k in zip(sorted(others, key=lambda p: -xc[p["eid"]]), missing):
            rec["extra"][p["eid"]] = k
        return
    for p in others:
        m = L.raster(L.flatten(p["d"]), x0, y0, meta["shape"][1] / z, meta["shape"][0] / z, z)
        m = m[:meta["shape"][0], :meta["shape"][1]]
        sub = labels[:m.shape[0], :m.shape[1]][m]
        sub = sub[sub >= 0]
        rec["extra"][p["eid"]] = int(np.bincount(sub).argmax()) if len(sub) else 0
    # letter x positions on the main contour, for "where it should sit"
    pos = {}
    for k in on_main:
        ys, xs = np.nonzero(meta["masks"][k])
        if len(xs):
            pos[k] = x0 + xs.mean() / z
    for k in missing:
        if k in rec["extra"].values():
            continue
        bodies_of = {}
        for eid, o in rec["extra"].items():
            bodies_of.setdefault(o, []).append(eid)
        cands = [eid for o, eids in bodies_of.items() if (o in on_main and eids) or len(eids) > 1 for eid in eids]
        if not cands:
            continue
        nb = [pos[j] for j in (k - 1, k + 1) if j in pos]
        if nb:
            want = sum(nb) / len(nb)
        else:
            want = max(xc.values()) if k == 0 else min(xc.values())
        best = min(cands, key=lambda eid: abs(xc[eid] - want))
        rec["extra"][best] = k


def build_page(page, use_tajweed=True):
    words, _ = L.read_words(page)
    font = pairs = None
    scale = T.DEFAULT_SCALE
    if use_tajweed and os.path.exists(os.path.join(T.FONTS, "p%d.ttf" % page)):
        font = T.PageFont(page)
        scale = T.page_scale(words, font)
        pairs = T.pair_glyphs(words, font, scale)
    global _PAGE
    _PAGE = page
    out = {"page": page, "scale": scale, "words": {}, "model": MODEL_PATH if MODEL is not None else None}
    for w in words:
        wrec = {"runs": [], "flags": []}
        if pairs is not None:
            p = pairs.get(w["wid"])
            wrec["reg"] = ({"code": "%04X" % p["code"], "tx": round(p["tx"], 3), "ty": round(p["ty"], 3),
                            "cov": round(p["cov"], 3)} if p else None)
            if p is None:
                wrec["flags"].append("no-registration")
        try:
            letters, runs = align_runs(w)
        except ValueError as e:
            wrec["flags"].append("text:%s" % e)
            out["words"][w["wid"]] = wrec
            continue
        if runs is None:
            wrec["flags"].append("run-text-mismatch")
            out["words"][w["wid"]] = wrec
            continue
        lg = D.letter_glyphs(w["uthmani"], letters)
        word_tree = None
        if pairs is not None and pairs.get(w["wid"]):
            allp = [poly for q in w["paths"] if q["d"] for poly in L.flatten(q["d"])]
            word_tree, _ = L.outline_tree(allp, 0.05)
        for lig, idx in runs:
            if len(idx) < 2:
                bodies = [p["eid"] for p in lig["paths"] if p["kind"] == "body"]
                wrec["runs"].append({"text": lig["text"], "letters": idx, "eid": bodies, "cuts": [], "flags": []})
                continue
            try:
                rec = cut_run_record(w, lig, idx, letters, lg, font,
                                     pairs.get(w["wid"]) if pairs else None, scale, word_tree)
                # A copy is optional where his own cut is not: if the cutter cannot realise it
                # cleanly (72 runs on 2026-10-01, all `anchor-forced` or `cut-failed`, the
                # لحق family most), the run goes back to the model rather than ship a flag.
                if rec.get("flags") and (rec.get("model") or {}).get("copied"):
                    global _NOCOPY
                    _NOCOPY = True
                    try:
                        rec = cut_run_record(w, lig, idx, letters, lg, font,
                                             pairs.get(w["wid"]) if pairs else None, scale,
                                             word_tree)
                        rec.setdefault("notes", []).append("copy-refused")
                    finally:
                        _NOCOPY = False
            except Exception:                    # never lose a page to one run
                rec = {"text": lig["text"], "letters": idx, "cuts": [], "flags": ["error"],
                       "trace": traceback.format_exc()[-800:]}
            wrec["runs"].append(rec)
        out["words"][w["wid"]] = wrec
    return out


def summary(rec):
    runs = [r for w in rec["words"].values() for r in w["runs"] if len(r["letters"]) > 1]
    cuts = [c for r in runs for c in r["cuts"]]
    flagged = [r for r in runs if r["flags"]]
    return {"page": rec["page"], "multi_runs": len(runs), "cuts": len(cuts),
            "hand": sum(1 for c in cuts if c["src"] == "tajweed"),
            "dk": sum(1 for c in cuts if c["src"] == "dk"),
            "flagged_runs": len(flagged),
            "word_flags": sum(1 for w in rec["words"].values() if w["flags"])}


MODEL_PATH = None


def _init_model(path):
    """Worker initialiser: load the labeller once per process."""
    global MODEL
    if path:
        import torch
        torch.set_num_threads(1)
        from tools import letter_model as LM
        MODEL = LM.load_model(path)


def _one(page):
    t = time.time()
    if MODEL is None and MODEL_PATH:
        _init_model(MODEL_PATH)
    rec = build_page(page)
    os.makedirs(L.CUTS_DIR, exist_ok=True)
    with open(os.path.join(L.CUTS_DIR, "%03d.json" % page), "w", encoding="utf-8") as f:
        json.dump(rec, f, ensure_ascii=False)
    s = summary(rec)
    s["secs"] = round(time.time() - t, 1)
    return s


# ---------------------------------------------------------------------------- skips, said out loud
# A hand record that never reaches its run is dropped without a word: `_drawn_labels` returns None
# and the run takes a copy or the model. p131 كذبت (saved as one run; the word build now draws كذ |
# بت) sat at `no-run` for two builds unseen (CLAUDE.md, adopt11). `hand_skips` reads the cut
# records a build WROTE and names every hand record whose run does not carry `model.drawn`. It is
# read-only: the records and the cutting are untouched.

def hand_skips(pages, cuts_dir=None):
    """[{stage, page, wid, text, reason, detail}] for every hand record on `pages` the cut step
    did not apply. Reasons: no-cut-record, no-word, word-unaligned, no-run:word-split, no-run,
    single-letter-run, cut-error, no-model, drawn-unapplied (with what drew the run instead),
    shadowed (another record of the same run outranks it -- family_copy.winner: the latest, exact
    ownership first; the row names the one applied)."""
    from tools import build_letter_labels as BL
    from tools.family_copy import by_run, describe, winner
    cuts_dir = cuts_dir or L.CUTS_DIR
    pages = set(pages)
    recs, out = [], []

    def row(r, reason, detail, severity="skip"):
        out.append({"stage": "cut", "page": r["page"], "wid": r["wid"], "text": r["text"],
                    "reason": reason, "detail": detail, "severity": severity})
    for key, g in by_run(BL.HAND_CUTS_PATH).items():
        if key[0] not in pages:
            continue
        w = winner([r for _, r in g])
        for i, (ln, r) in enumerate(g):
            if i != w:
                row(r, "shadowed", "line %d (%s) is shadowed by line %d (%s), the latest record, which is "
                    "the one applied" % (ln, describe(r), g[w][0], describe(g[w][1])))
        recs.append(g[w][1])
    cache = {}
    for r in recs:
        p = r["page"]
        if p not in cache:
            f = os.path.join(cuts_dir, "%03d.json" % p)
            cache[p] = json.load(open(f, encoding="utf-8")) if os.path.exists(f) else None
        rec = cache[p]
        if rec is None:
            row(r, "no-cut-record", "the build wrote no cut record for p%d" % p)
            continue
        w = rec["words"].get(r["wid"])
        if w is None:
            row(r, "no-word", "the cut record has no word %s" % r["wid"])
            continue
        bad = [f for f in w.get("flags", []) if f.startswith("text:") or f == "run-text-mismatch"]
        if bad:
            row(r, "word-unaligned", "the word was not cut: %s" % ", ".join(bad))
            continue
        texts = [x["text"] for x in w["runs"]]
        hits = [i for i, t in enumerate(texts) if t == r["text"]]
        if not hits:
            split = None
            for i in range(len(texts)):
                for j in range(i + 2, len(texts) + 1):
                    if split is None and "".join(texts[i:j]) == r["text"]:
                        split = texts[i:j]
            drawn_by_geometry = [texts[i] for i, x in enumerate(w["runs"])
                                 if (x.get("model") or {}).get("drawn")]
            by_pos = bool(drawn_by_geometry and (r.get("cuts") or r.get("regions")))
            tail = ("; runs drawn from a hand drawing by position: %s" % " | ".join(drawn_by_geometry)
                    if by_pos else "")
            if by_pos:
                # `drawing_for` falls back to where a drawn line lies, so a renamed or split run
                # still gets the drawing's lines. Said, but not counted as a skip.
                row(r, "renamed:drawn-by-position", "no run is %s now (%s)%s"
                    % (r["text"], " | ".join(split) if split else " | ".join(texts), tail), "info")
            elif split:
                row(r, "no-run:word-split", "the word build split the run since the record: %s%s"
                    % (" | ".join(split), tail))
            else:
                row(r, "no-run", "no run of the word is %s (runs now: %s)%s" % (r["text"], " | ".join(texts), tail))
            continue
        i = r.get("run") if r.get("run") in hits else hits[0]
        x = w["runs"][i]
        m = x.get("model") or {}
        if len(x["letters"]) < 2:
            row(r, "single-letter-run", "the run is one letter now; nothing to cut")
        elif m.get("drawn"):
            continue
        elif "error" in (x.get("flags") or []):
            row(r, "cut-error", (x.get("trace") or "").strip().splitlines()[-1:] or "error")
        elif not m and x.get("dk") is not None:
            row(r, "no-model", "a DK-template build: hand records apply only with --model")
        else:
            n = len(x["letters"])
            owned = r.get("owned") or {}
            why = ("the record names %d letters, the run has %d" % (len(owned), n)
                   if owned and sorted(owned) != [str(k) for k in range(n)] else
                   "the drawing did not realise on the run's ink")
            got = ("a %s copy" % (m["copied"].get("level") if isinstance(m["copied"], dict) else "")
                   if m.get("copied") else "the model")
            row(r, "drawn-unapplied", "%s; %s drew the run instead" % (why, got))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("first", type=int)
    ap.add_argument("last", type=int, nargs="?")
    ap.add_argument("--jobs", type=int, default=32)
    ap.add_argument("--model", help="path of a trained letter labeller (.pt); replaces the DK templates")
    ap.add_argument("--skips", help="cut nothing: write every hand record on these pages that the cut "
                    "records in CUTS_DIR do not apply, with the reason, to this JSON file")
    ap.add_argument("--skip-pages", help="with --skips: only these pages, comma-separated")
    a = ap.parse_args()
    pages = range(a.first, (a.last or a.first) + 1)
    if a.skips:
        rows = hand_skips([int(x) for x in a.skip_pages.split(",")] if a.skip_pages else pages)
        json.dump(rows, open(a.skips, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("cut skips: %d %s -> %s" % (len(rows), dict(collections.Counter(r["reason"] for r in rows)),
                                          a.skips))
        for r in rows:       # a record another record of its run outranks: said out loud, one line each
            if r["reason"] == "shadowed":
                print("  shadowed p%03d %-10s %-14s %s" % (r["page"], r["wid"], r["text"], r["detail"]))
        return
    tot = {"multi_runs": 0, "cuts": 0, "hand": 0, "dk": 0, "flagged_runs": 0, "word_flags": 0}
    global MODEL_PATH
    MODEL_PATH = a.model
    with ProcessPoolExecutor(min(a.jobs, len(pages)), initializer=_init_model, initargs=(a.model,)) as ex:
        for s in ex.map(_one, pages):
            print("p%03d runs %4d cuts %4d hand %4d dk %4d flagged %3d word-flags %2d  %ss"
                  % (s["page"], s["multi_runs"], s["cuts"], s["hand"], s["dk"], s["flagged_runs"],
                     s["word_flags"], s["secs"]), flush=True)
            for k in tot:
                tot[k] += s[k]
    print("TOTAL", json.dumps(tot))


if __name__ == "__main__":
    main()
