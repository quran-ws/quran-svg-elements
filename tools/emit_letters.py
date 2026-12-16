#!/usr/bin/env python3
"""Apply the letter cuts and regroup every word as letters.

    python3 tools/emit_letters.py 1 604 --jobs 32     # → .cache/letters-svg/hafs-kfqc/NNN.svg
    python3 tools/emit_letters.py 50

Reads the word-level page (.cache/words-svg) and the cut record
(.cache/letters/cuts/NNN.json). Inside each <g class="word"> the ligature wrappers
are dropped and replaced by one <g class="letter"> per letter of the text, holding
the letter's body ink (a run's main contour cut by letters_lib.cut_run, every other
contour verbatim) and its own marks; word-level marks (waqf signs, hizb…) stay direct
children of the word. Everything outside word groups is copied byte for byte, and so
is every path that is not a cut piece — contour conservation still proves them.

A run whose record carries a blocking flag is emitted UNSPLIT: one letter group with
data-text of the whole run and data-unsplit="1" — an honest gap, never a guess.
"""
import argparse
import collections
import json
import os
import re
import sys
import time

import numpy as np
from concurrent.futures import ProcessPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import letters_lib as L
from tools import kashida_rule as _KR
from tools import meem_ring as _MR
from tools import meem_vec as _MV
from tools import stroke_fix as _SF
from tools import teeth_fix as _TF
from tools import copy_rulecheck as _CRC
from tools import island_fix as _IF
from tools import loop_fix as _LF
from tools import skin_fix as _SKF


def _CDJ():
    """QSVG_COPY_DTW_JOINT: the joint-level copies take the DTW branch too."""
    from tools import copy_dtw as _CD
    return _CD.JOINT_ON          # noqa: E402
from tools.build_letter_cuts import align_runs   # noqa: E402

SOFT_FLAGS = ("hand-cut-unmapped", "anchor-forced")     # side-disagreement blocks: a wrong split is worse than none
# how emitted mark labels map onto the letter expectation's families
_FAMILY = {"fathatan": "fatha", "dammatan": "damma", "kasratan": "kasra",
           "sifr-mustadir": "sifr-mustadir", "sifr-mustatil": "sifr-mustatil"}
_DOTS = ("dot", "two-dots", "three-dots")


def _family(label):
    return _FAMILY.get(label, label)


def _is_word_level(label):
    return label is None or any(label.startswith(p) for p in L.WORD_LEVEL) or label in ("sajdah",)


def _bbox_centre(d):
    x0, y0, x1, y1 = L.bbox(L.flatten(d))
    return ((x0 + x1) / 2, (y0 + y1) / 2)


DOT_SIDE = os.environ.get("QSVG_DOT_SIDE", "1") != "0"
_DOT_LABELS = ("dot", "two-dots", "three-dots")


def _wrong_side(letter, fam, centre, box):
    """Is this dot on the side of the letter its own spelling forbids?

    Which side a letter's dots go is what the letter IS -- a ب is drawn with one dot BELOW and
    a ت with two ABOVE -- and `letters_lib.DOTS` has carried that side ('a'/'b') since the
    table was written, with nothing ever reading it. Marks are matched to letters by DISTANCE,
    which cannot tell the two apart: where a ت and a ي are neighbours, the ت's dots above and
    the ي's below, whichever pair of dots is nearer wins and the two get swapped. 548 dots
    across the mushaf sit on the side their letter forbids (`audit_letter_geometry`, check
    `dot-side`), 445 of them with a letter in the same word that wants exactly that dot on
    exactly that side.

    Reported only when the dot's centre is CLEAR of the letter's body box on the forbidden
    side. Inside the box the question has no answer -- for a tall ف the box spans both sides --
    and answering there would reject correct pairs to catch nothing.

    y is UP in page-path space, so "above" is a larger y.
    """
    if box is None or fam not in _DOT_LABELS:
        return False
    side = (L.DOTS.get(letter.get("ch")) or (None, None))[1]
    if side is None:
        return False
    _x0, y0, _x1, y1 = box
    return (centre[1] < y0) if side == "a" else (centre[1] > y1)



MARK_X = os.environ.get("QSVG_MARKX", "1") != "0"


def _mark_dist(centre, poly, box):
    """How far a mark is from the letter it might belong to.

    ALONG THE LINE ONLY (Abdullah, 2026-09-19: "marks should match x axis not closest in x
    and y"). A haraka is drawn above its letter or below it, so the vertical gap says nothing
    about whose it is -- it is set by the mark's own stacking, not by ownership. Scoring the
    full 2D distance to the letter's outline lets a mark sitting high above its own letter
    measure nearer to a NEIGHBOUR whose body reaches further up, which is how p199
    يَتَوَلَّوۡاْ ended with four fathas each drawn over the letter beside its own.

    So the distance is horizontal: zero while the mark's centre is over the letter's own
    x-range, and the gap to the nearer edge outside it. `QSVG_MARKX=0` restores the 2D form.
    """
    if not MARK_X or box is None:
        return L.point_poly_dist(centre, poly)
    x = centre[0]
    gap = 0.0 if box[0] <= x <= box[2] else (box[0] - x if x < box[0] else x - box[2])
    # The gap alone SATURATES, and in this script that is not a rare case: letters overlap in
    # x all the time, so one mark sits over two or three of them at once and every candidate
    # scores 0. The sort then falls through to the letter INDEX and the mark goes to whichever
    # letter happens to come first. Measured over 604 pages, that traded 2,815 orphan flags
    # away and created 1,300 new ones that are FARTHER from their letter -- median 3.08u
    # against the 1.34u of the ones it removed.
    #
    # So the tie is broken on the x axis too: how far the mark sits from the MIDDLE of the
    # letter's own x-range. Inside the range that is the only term that varies, which is what
    # picks the letter the mark is actually over rather than the first one that contains it.
    return gap * 1000.0 + abs(x - (box[0] + box[2]) / 2.0)


def assign_marks(letters, letter_polys, marks):
    """Give every mark path to a letter. Returns (per-letter lists of mark records,
    word-level mark records, notes). Every (mark, letter) pair whose family fits an
    open slot of the letter's expectation is a candidate scored by the distance from
    the mark's centre to the letter's body outline; pairs are taken nearest first,
    each mark and each slot once. A mark no slot fits goes to the nearest letter
    (noted). A bare ء (no body) takes the hamza mark nearest to where it should be:
    between its neighbours' ink."""
    per = [[] for _ in letters]
    word_level, notes = [], []
    slots = []
    for l in letters:
        want = [_family(m) for m in l["marks"]]
        if l["dots"]:
            want.append(l["dots"])
        if DAGGER_SLOT and l.get("ch") == "ٰ" and not l.get("body", True):
            want.append(_family("small-alef"))      # the dagger letter's own ink (see DAGGER_SLOT)
        slots.append(want)
    # a mark-only letter is placed between its neighbours for distance purposes
    anchors = []
    for k, polys in enumerate(letter_polys):
        if polys:
            anchors.append(polys)
            continue
        near = [letter_polys[j] for j in (k - 1, k + 1) if 0 <= j < len(letters) and letter_polys[j]]
        anchors.append([q for pl in near for q in pl])
    centres = {}
    pending = []
    for i, m in enumerate(marks):
        label = m["mark"]
        if _is_word_level(label):
            word_level.append(m)
            continue
        centres[i] = _bbox_centre(m["d"])
        pending.append(i)
    boxes = [L.bbox(pl) if pl else None for pl in letter_polys]
    abox = [L.bbox(pl) if pl else None for pl in anchors]
    pairs = []
    for i in pending:
        fam = _family((marks[i]["mark"] or "").split("+")[0])
        for k in range(len(letters)):
            if not anchors[k]:
                continue
            if fam in slots[k]:                      # dots must match exactly: two-dots is not dot
                # The side is a PREFERENCE, not a veto. Dropping the pair outright was measured
                # and is worse: the dot then falls out of the slot system altogether, lands on
                # whichever letter is nearest, and breaks that letter's mark count -- 124 pages
                # got worse on the mark prior and not one got better. Ordering by (wrong-side,
                # distance) keeps every slot filled exactly as before and changes only WHICH of
                # two letters that both want this dot family gets which dot. That is a mutual
                # exchange: count-neutral by construction, which is the standing this project
                # gives an exchange it accepts on geometry alone.
                bad = 1 if (DOT_SIDE and _wrong_side(letters[k], fam, centres[i], boxes[k])) else 0
                pairs.append((bad, _mark_dist(centres[i], anchors[k], abox[k]), i, k))
    pairs.sort()
    taken = set()
    if MARK_OPT:
        _optimal_dots(pairs, marks, slots, per, taken, notes)
    for _bad, dd, i, k in pairs:
        if i in taken:
            continue
        fam = _family((marks[i]["mark"] or "").split("+")[0])
        if fam not in slots[k]:
            continue
        slots[k].remove(fam)
        per[k].append(marks[i])
        taken.add(i)
        if dd > 8.0:
            notes.append("mark-far:%s:%d:%.1f" % (marks[i]["mark"], k, dd))
    for i in pending:
        if i in taken:
            continue
        cands = [(L.point_poly_dist(centres[i], anchors[k]), k) for k in range(len(letters)) if anchors[k]]
        if not cands:
            word_level.append(marks[i])
            continue
        dd, k = min(cands)
        per[k].append(marks[i])
        notes.append("mark-unslotted:%s:%d:%.1f" % (marks[i]["mark"], k, dd))
    if MARK_ORDER:
        _reading_order_marks(per, centres, marks, notes)
    return per, word_level, notes


MARK_ORDER = os.environ.get("QSVG_MARKORDER", "1") != "0"

# QSVG_DAGGER_SLOT (default OFF; =1 on; 2026-11-06, flags22 markorphan). letters_of_qpc makes every dagger alef that is
# not over ى a letter of its own ("ٰ", body False: Abdullah 2026-09-14, "the small alef is a letter when not above ى"),
# but gives that letter NO slot for its own ink: its `marks` are only what was pending before it. So the small-alef
# mark finds no slot anywhere, falls to `mark-unslotted` (7,484 notes in adopt22 = exactly the 7,484 dagger letters)
# and is filed with whichever letter is nearest in 2D -- p1 ٱلرَّحۡمَٰنِ: data-at 9 inside the ح, the ٰ group (at 9)
# empty. With the switch on the ٰ letter wants one small-alef, so its own ink lands in its own group. Label-only.
DAGGER_SLOT = os.environ.get("QSVG_DAGGER_SLOT", "0") == "1"

# QSVG_MARK_OPT (default OFF; =1 on; 2026-11-06, flags22 markorphan). Dots are paired with letters GREEDILY, nearest
# pair first, and dots are (rightly) left out of `_reading_order_marks`. Greedy can cross two pairs: p592 يُحۡيِۦ's
# left pair of two-dots is 79 from the first ي's middle (inside its box) and is taken first, so the right pair is
# left to the second ي, 16u away; p38 كننتم swaps its two ن dots the same way. With the switch on, each dot family
# is paired by a minimum-cost assignment over the same costs (wrong side first, then `_mark_dist`), which fills the
# same slots and cannot cross two pairs when uncrossing them is cheaper. Label-only.
MARK_OPT = os.environ.get("QSVG_MARK_OPT", "0") == "1"


def _optimal_dots(pairs, marks, slots, per, taken, notes):
    from scipy.optimize import linear_sum_assignment
    byfam = {}
    for bad, dd, i, k in pairs:
        fam = _family((marks[i]["mark"] or "").split("+")[0])
        if fam in _DOT_LABELS:
            byfam.setdefault(fam, {})[(i, k)] = bad * 1e9 + dd
    for fam, cost in byfam.items():
        ms = sorted({i for i, _k in cost})
        cols = [k for k in sorted({k for _i, k in cost}) for _n in range(slots[k].count(fam))]
        if len(ms) < 2 or len(cols) < 2:
            continue
        big = 1e15
        C = np.array([[cost.get((i, k), big) for k in cols] for i in ms])
        greedy = {}
        for (i, k), _c in sorted(cost.items(), key=lambda t: (t[1], t[0])):
            if i in greedy or cols.count(k) <= sum(1 for v in greedy.values() if v == k):
                continue
            greedy[i] = k
        ri, ci = linear_sum_assignment(C)
        opt = {ms[r]: cols[c] for r, c in zip(ri, ci) if C[r, c] < big}
        if opt == {i: k for i, k in greedy.items() if i in opt} and len(opt) == len(greedy):
            continue                                   # greedy is already optimal: leave it to the loop
        for i, k in opt.items():
            slots[k].remove(fam)
            per[k].append(marks[i])
            taken.add(i)
        notes.append("mark-opt:%s:%d" % (fam, sum(1 for i, k in opt.items() if greedy.get(i) != k)))


def _reading_order_marks(per, centres, marks, notes):
    """Marks of one family meet their letters in the same right-to-left order as the letters.

    The pairing above is GREEDY -- every (mark, slot) pair scored by distance and taken
    nearest first -- and a greedy matching can close a cycle. p199 يَتَوَلَّوۡاْ is the case
    Abdullah found by eye: four fathas and four letters, and each fatha went to the next
    letter leftward with the last wrapping back, so every one of them was drawn over its
    neighbour. The audit already named it (`fatha sits 6.1u from ت but 0.0u from و`) and
    nothing acted on it.

    Arabic is written right to left and a haraka sits over the letter it belongs to, so
    within ONE family the k-th mark from the right belongs to the k-th letter from the
    right. Both lists are already in that order -- the letters by index, the marks by their
    own x -- so the repair is to pair them in order.

    This is a PERMUTATION of marks among the letters that already hold that family, so it is
    count-neutral by construction: no letter gains or loses a mark, and only WHICH of two
    marks of the same family a letter holds can change. That is the standing this project
    gives the dot-side exchange, and the reason it can be applied on geometry alone.

    Families are not mixed: `_family` keeps fatha and kasra apart, so an above-line mark is
    never reordered against a below-line one.
    """
    byfam = {}
    for k, ms in enumerate(per):
        for j, m in enumerate(ms):
            fam = _family((m.get("mark") or "").split("+")[0])
            byfam.setdefault(fam, []).append((k, j, m))
    for fam, holders in byfam.items():
        if len(holders) < 2:
            continue
        # HARAKAT ONLY. A letter's dots belong to it by IDENTITY -- a ت is the letter with two
        # dots above -- so they are not placed along the line and must not be re-paired by
        # position. Measured over 604 pages: reordering every family took mark-orphan down a
        # further 575 but drove the dot-side PROOF row 95 -> 137, which is the one row that is
        # decided rather than ranked. Excluding the dot families keeps the gain and the proof.
        if fam in _DOT_LABELS:
            continue
        slots = sorted((k, j) for k, j, _m in holders)       # letters, reading order
        ms = [m for _k, _j, m in holders]
        # Ordered by each mark's RIGHT EDGE, not its centre (Abdullah, 2026-09-19: "use the
        # right edge for ordering"). The pairing is k-th to k-th, so one inversion in this
        # sort is one swapped pair in the output. Two marks of different widths can have
        # their centres in the opposite order to their edges, and the edge is the end that
        # actually meets the letter.
        #
        # Measured over 84,675 families with two or more marks of a kind in one word: the two
        # keys give the SAME order every time, 0 disagreements. So this buys nothing today --
        # marks of one family are near-identical in width, so both keys shift together. It is
        # kept because it is right by construction rather than right by coincidence, and the
        # coincidence ends the first time a family carries a stretched or composite member.
        xs = [(L.bbox(L.flatten(m["d"]))[2], m) for m in ms]
        ordered = [m for _x, m in sorted(xs, key=lambda t: -t[0])]   # marks, reading order
        if all(per[k][j] is ordered[n] for n, (k, j) in enumerate(slots)):
            continue
        moved = sum(1 for n, (k, j) in enumerate(slots) if per[k][j] is not ordered[n])
        for n, (k, j) in enumerate(slots):
            per[k][j] = ordered[n]
        notes.append("mark-order:%s:%d" % (fam, moved))



# OFF until it is measured cleanly. The A/B over pages 1-60 reads WORSE (gate size 150 -> 284,
# geometry size 148 -> 229, nodes 336 -> 364) but that comparison is not admissible: the family
# norms it scores against, .cache/letters/geometry_norms.json and letter_sizes.json, were built
# from the ASSIGN=0 build and reused for both arms. Scoring one build against another's norms is
# the trap CLAUDE.md already records -- "the area prior reads one table: this build's". A clean
# A/B has to rebuild both tables per arm. Pixel identity holds either way (pages 1-12, 0 fails).
ASSIGN = os.environ.get("QSVG_ASSIGN", "0") != "0"
# Arabic is written right to left, so a run's letters must be met in DECREASING x. The
# template label map can pair a letter with the wrong region -- p4 يبصر puts ب's anchor at
# x=-9.4 and ص's at -1.5, the two the wrong way round -- and because the masks carry the
# per-pixel ownership, the cut then hands each letter its neighbour's ink. Measured over
# all 604 pages: 601 runs hold an inversion of 1u or more and 89.4% of their words already
# carry a geometry flag, against a 9.7% base rate (a 9.2x lift). The threshold is in run
# units; 0 disables. Anchors nearer than this are left alone -- interlocked letters really
# do overlap, and their centroids can cross by a fraction without anything being wrong.
ANCHORDER = float(os.environ.get("QSVG_ANCHORDER", "0") or 0)
ASSIGN_Z = 24


def _subpaths(d):
    """[(d_of_one_contour)…] or None if any moveto is relative.

    Split on ABSOLUTE movetos only. A relative `m` starts from wherever the previous contour
    ended, so lifting it out of the compound path would need the current point tracked through
    every command, and getting that subtly wrong moves ink. 22 of p50's 536 body paths use one;
    they are left to the cutter rather than guessed at.
    """
    if not d or "m" in d:
        return None
    parts = [t for t in re.split(r'(?=M)', d) if t.strip()]
    return parts or None


def _assign_by_piece(bodies, idx, letters):
    """Hand each already-separate piece of ink to a letter. Returns {letter_index: [d…]} or None.

    Abdullah adjudicated 96 runs on 2026-09-16 (brief §14) and the rule that came out is sharp:
    a cut is owed IF AND ONLY IF the run's connected pieces are FEWER than its letters. Where
    pieces >= letters, 34 of 34 runs owed no cut -- including every interlocked one, where the
    pieces overlap in x and reading order still assigned them correctly 33 times out of 33.

    Half the mushaf is in that state and the pipeline cuts n-1 chords anyway: 60,852 cuts land
    on runs that owe none, and 95.5% of them cross the ink the whole way, splitting a letter the
    artwork had already drawn whole. The fix is not a better chord. It is not cutting.

    Regrouping is also the only pixel-free way to do it. The contour text is carried across
    verbatim into a different <path>, and since every path in the mushaf is the same fill, the
    coverage composites order-independently. Contours that overlap stay together because they
    are in the same connected piece, so the even-odd counters of a letter are never separated
    from their outer contour -- which is the one thing `data-line` grouping must never break.
    """
    from scipy import ndimage as _nd
    subs = []                                   # (d, polys, attrs)
    for p in bodies:
        parts = _subpaths(p["d"])
        if parts is None:
            return None
        for t in parts:
            pl = L.flatten(t)
            if pl:
                subs.append((t, pl, p["attrs"]))
    if len(subs) < len(idx):
        return None
    allp = [q for _t, pls, _a in subs for q in pls]
    x0, y0, x1, y1 = L.bbox(allp)
    if x1 - x0 < 1 or y1 - y0 < 1:
        return None
    ox, oy = x0 - .5, y0 - .5
    ink = L.raster(allp, ox, oy, x1 - x0 + 1, y1 - y0 + 1, ASSIGN_Z)
    lab, n = _nd.label(ink)
    # EXACTLY one piece per letter, never more. The loose form (pieces >= letters, extras lumped
    # onto the last letter) was measured over pages 1-60 and is worse: gate size 150 -> 284,
    # geometry size 148 -> 229, nodes 336 -> 364. What Abdullah validated was the 1:1 case, and
    # extending past it on the strength of "at least enough pieces" was my inference, not his.
    if n != len(idx):
        return None
    H, W = lab.shape
    comp = []
    for _t, pls, _a in subs:
        votes = collections.Counter()
        for pl in pls:
            for px, py in pl:
                c = int(min(max((px - ox) * ASSIGN_Z, 0), W - 1))
                r = int(min(max((py - oy) * ASSIGN_Z, 0), H - 1))
                for dr in (-1, 0, 1):
                    for dc in (-1, 0, 1):
                        rr = min(max(r + dr, 0), H - 1)
                        cc = min(max(c + dc, 0), W - 1)
                        if lab[rr, cc]:
                            votes[int(lab[rr, cc])] += 1
        if not votes:
            return None
        comp.append(votes.most_common(1)[0][0])
    # one group per connected piece, ordered right to left as the script reads
    order = {}
    for k in sorted(set(comp), key=lambda k: -max(q[0] for j, (_t, pls, _a) in enumerate(subs)
                                                  if comp[j] == k for q in
                                                  [p for pl in pls for p in pl])):
        order[k] = len(order)
    if len(order) < len(idx):
        return None
    if len(order) != len(idx):
        return None
    out = collections.defaultdict(list)
    for j, (t, _pls, _a) in enumerate(subs):
        out[order[comp[j]]].append(t)
    if len(out) < len(idx):
        return None
    return out


def _piece_path(main, d, k, n):
    """A cut piece as a <path>: the main path's attributes, new d, eid suffixed."""
    at = dict(main["attrs"])
    at["d"] = d
    if "data-eid" in at:
        at["data-eid"] = "%s-%d" % (at["data-eid"], k)
    at.pop("data-sig", None)                 # the signature named the whole contour
    at["data-cut"] = "1"
    return "<path " + " ".join('%s="%s"' % (a, v) for a, v in at.items()) + "/>"


_MODEL = None
_MODEL_PATH = None
_PAGE = None


# QSVG_TONGUE (default off, 2026-10-23): the sliver family Abdullah keeps finding (نفس, ت, ص, هم, ه, م/و/ر joints):
# a letter's piece runs on as a thin strip ALONG its neighbour's stroke instead of stopping across it. Before the
# cut, a thin tongue of a letter's mask -- what a morphological opening of radius TONGUE_R removes, at least
# TONGUE_LEN long, touching another letter along >= 60% of its length -- goes to the neighbour it runs beside.
# Never on his own cut (drawn and not a copy). Measured by .cache/eye_audit/sliver_scan.py, same shape.
TONGUE = os.environ.get("QSVG_TONGUE", "0") == "1"
# QSVG_RINGWHOLE (default off, 2026-10-26). His لهم p273 / ه-م reports: a letter takes the wall of its neighbour's loop.
# Measured on his 1,600 records (.cache/letters/ring_census.py): of 1,422 holes, 1,396 (98.2%) have a ring (ink within
# 0.35u of the hole) owned 100% by ONE letter, and every other hole sits at 0.65-0.73 -- all 26 a ك with ا or ل (the
# crossing arm makes the hole). Empty band 0.73-1.00. So: each hole's ring goes whole to its majority owner, unless the
# ring's owners are ك with ا/ل.
RINGWHOLE = os.environ.get("QSVG_RINGWHOLE", "0") == "1"
# QSVG_COPY_NOFIX (default empty = off; a comma list of repairs: teeth,tall,head,skin,loop,island), 2026-11-08, his
# adopt21-vs-adopt22 sheet: a run copied whole from his record of the SAME text (level text) at a stretch sx >= 0.9 is
# his cut, carried; the listed cut-rule repairs re-cut it as if it were the model's (p41/p178 منه, p161/p278 قليلا
# teeth-fix; p35 لنسا, p602 لبيت skin-fix, every one at sx 1.04-1.19: adopt21 right 6, adopt22 right 0). A SQUEEZED text
# copy is not his cut as drawn (his adopt20-vs-adopt21 sheet: skin-fix won p345/p313 لى at sx 0.42/0.46, loop-fix p547
# نهم at 0.87), so below QSVG_COPY_NOFIX_SX the repairs still run. meem-vec and the rule check are not affected.
COPY_NOFIX = {x for x in os.environ.get("QSVG_COPY_NOFIX", "").split(",") if x}
COPY_NOFIX_SX = float(os.environ.get("QSVG_COPY_NOFIX_SX", "0.9") or 0.9)
RING_W =float(os.environ.get("QSVG_RING_W", "0.5"))   # 0.5u: his rings still 100% single-owner (census RW=0.5); 0.7u: 2 holes at 0.99
COPY_CHUNK = float(os.environ.get("QSVG_COPY_CHUNK", "0") or 0)   # u^2; 0 = off
RING_MIN = 0.05                # u^2 of another letter in the ring before it counts


def _ring_broken(pieces, frame, shape, chars):
    """True when a cut gives the ring of some hole to two letters (more than RING_MIN each), the ك-ا/ل crossing apart."""
    from scipy import ndimage
    x0, y0, z = frame
    H, W = shape
    lab = np.full((H, W), -1)
    for k, d in enumerate(pieces):
        r = L.raster(L.flatten(d), x0, y0, W / z, H / z, z)[:H, :W]
        lab[:r.shape[0], :r.shape[1]][r] = k
    ink = lab >= 0
    bg, n = ndimage.label(~ink)
    if n < 2:
        return False
    edge = set(np.unique(np.concatenate([bg[0], bg[-1], bg[:, 0], bg[:, -1]])).tolist())
    it = max(1, int(round(RING_W * z)))
    for h in range(1, n + 1):
        if h in edge:
            continue
        hole = bg == h
        if hole.sum() < 4:
            continue
        ring = ndimage.binary_dilation(hole, iterations=it) & ink
        if ring.sum() < 10:
            continue
        c = np.bincount(lab[ring], minlength=len(pieces))
        k = int(c.argmax())
        if c.sum() - c[k] < RING_MIN * z * z:
            continue
        own = {chars[j] if j < len(chars) else "" for j in range(len(pieces)) if c[j]}
        if "ك" in own and own & set("اأإآٱل"):
            continue
        return True
    return False


def _rings_whole(masks, ink, z, chars, notes=None, text=""):
    from scipy import ndimage
    H, W = ink.shape
    lab = np.full((H, W), -1)
    for k, m in enumerate(masks):
        lab[m & ink] = k
    bg, n = ndimage.label(~ink)
    if n < 2:
        return masks, set()
    edge = set(np.unique(np.concatenate([bg[0], bg[-1], bg[:, 0], bg[:, -1]])).tolist())
    it = max(1, int(round(RING_W * z)))
    out = [m.copy() for m in masks]
    touched = set()
    for h in range(1, n + 1):
        if h in edge:
            continue
        hole = bg == h
        if hole.sum() < 4:
            continue
        ring = ndimage.binary_dilation(hole, iterations=it) & ink & (lab >= 0)
        if ring.sum() < 10:
            continue
        c = np.bincount(lab[ring], minlength=len(masks))
        k = int(c.argmax())
        if c[k] == c.sum():
            continue
        own = {chars[j] if j < len(chars) else "" for j in range(len(masks)) if c[j]}
        if "ك" in own and own & set("اأإآٱل"):
            continue                                   # the crossing of كا / كل: his records share that hole
        if c.sum() - c[k] < RING_MIN * z * z:
            continue                                   # a seam pixel or two, not a stolen wall
        for j in range(len(out)):
            if j != k:
                if (out[j] & ring).any():
                    touched.add(j)
                out[j] &= ~ring
        out[k] |= ring
        touched.add(k)
        if notes is not None:
            notes.append("ring-whole:%s:%s:%d" % (text, chars[k] if k < len(chars) else "?", int(c.sum() - c[k])))
    if any(not m.any() for m in out):
        return masks, set()
    return out, touched

TONGUE_R = float(os.environ.get("QSVG_TONGUE_R", "0.25"))      # units
TONGUE_LEN = float(os.environ.get("QSVG_TONGUE_LEN", "1.0"))   # units


def _tongues_to_neighbour(masks, ink, z, notes=None, text=""):
    from scipy import ndimage
    r = max(1, int(round(TONGUE_R * z)))
    yy, xx = np.ogrid[-r:r + 1, -r:r + 1]
    se = xx * xx + yy * yy <= r * r
    out = [m.copy() for m in masks]
    moved = 0
    for k, m in enumerate(masks):
        if m.sum() < 20:
            continue
        rem = m & ~ndimage.binary_opening(m, structure=se)
        cl, n = ndimage.label(rem, structure=np.ones((3, 3), bool))
        for c in range(1, n + 1):
            comp = cl == c
            ys, xs = np.nonzero(comp)
            length = float(np.hypot(ys.ptp() + 1, xs.ptp() + 1)) / z
            if length < TONGUE_LEN:
                continue
            ring = ndimage.binary_dilation(comp, iterations=1) & ~comp
            best, bc = None, 0
            for j, o in enumerate(masks):
                if j == k:
                    continue
                c_ = int((ring & o).sum())
                if c_ > bc:
                    best, bc = j, c_
            if best is None or bc < 0.6 * length * z:
                continue
            out[k] &= ~comp
            out[best] |= comp
            moved += int(comp.sum())
    if moved and notes is not None:
        notes.append("tongue-moved:%s:%d" % (text, moved))
    return out if moved else masks


def _model_pieces(main, bodies, idx, cuts, on_main, letters=None, word=None, text=None,
                  notes=None, reordered=None, ri=None, copied=None, copy_applied=None):
    """Recompute the label map with the model (deterministic) and cut by ownership."""
    global _MODEL
    from tools import letter_model as LM
    if _MODEL is None:
        import torch
        torch.set_num_threads(1)
        _MODEL = LM.load_model(_MODEL_PATH)
    rp = [poly for p in bodies for poly in L.flatten(p["d"])]
    labels, meta = LM.label_run_with_model(_MODEL, rp, len(idx), letters=letters)
    if labels is None:
        raise L.CutError("model has no labels")
    # The same override the cut build makes: a run he has drawn or cut by hand is owned by
    # HIM, not by the model. The emitter re-derives the label map here rather than reading
    # the record's, so without this it quietly reinstates the model's answer -- p3 غشوة kept
    # a 5.6% ش where his two lines give 23.5%, and the letter still said `hand-owned`
    # because the CUT record knew about the drawing and the emitted ink did not.
    from tools import build_letter_cuts as _BC
    if word is not None and _BC.MODEL is None:
        _BC.MODEL, _BC.MODEL_PATH = _MODEL, _MODEL_PATH
    _BC._PAGE = _PAGE
    drawn = _BC._drawn_labels(word, text, rp, len(idx), letters or [], meta)
    # A run the cut build COPIED from his cuts of other runs (`family_copy`) is owned by that
    # copy, exactly as recorded: replayed from the record's transforms, never re-derived. Without
    # this the record said `copied` while the ink was the model's (2026-10-05: 97 of 131 copies
    # that disagreed with the model shipped the model's ownership). A source re-cut since the
    # build makes the copy STALE: not applied, and the run is not owned (the rotation fix applies).
    if drawn is None and copied:
        from tools import family_copy as _FC
        if _FC.TEXT_SXMAX:
            copied = _FC.text_fallback(copied, _PAGE, word["wid"], text, rp, len(idx), notes)
        if _FC.NEXTCTX:
            copied = _FC.nextctx(copied, _PAGE, word["wid"], text, rp, len(idx), notes)
        if _FC.REPICK and copied:
            copied = _FC.repick(copied, _PAGE, word["wid"], text, rp, len(idx), notes)
    if drawn is None and copied:
        drawn, _why = _FC.replay(copied, _PAGE, word["wid"], text, rp, len(idx), meta)
        if notes is not None:
            notes.append("%s:%s:%s" % (_why or "copy-applied", copied.get("level"), text))
            if _FC.DTW_ON and (copied.get("level") in ("text", "skeleton") or (_CDJ() and copied.get("level") in ("joint", "joint-partial"))):
                st = _FC._DTW_STATE.get((_PAGE, word["wid"], text)) or {"why": "no-state"}
                notes.append("copy-dtw-carried:%s" % text if st.get("why") is None
                             else "copy-dtw-declined:%s:%s" % (st["why"], text))
        if drawn is not None and copy_applied is not None:
            copy_applied.add(ri)
    if drawn is not None:
        labels = drawn
        meta["masks"] = [labels == k for k in range(len(idx))]
    z, x0, y0 = meta["z"], meta["x0"], meta["y0"]
    main_polys = L.flatten(main["d"])
    mm = L.raster(main_polys, x0, y0, meta["shape"][1] / z, meta["shape"][0] / z, z)
    main_mask = np.zeros(meta["shape"], dtype=bool)
    main_mask[:mm.shape[0], :mm.shape[1]] = mm[:meta["shape"][0], :meta["shape"][1]]
    masks = [meta["masks"][k] & main_mask for k in on_main]
    if RINGWHOLE:
        masks, touched = _rings_whole(masks, main_mask, meta["z"], [(letters or [])[k] if letters and k < len(letters)
                                                                    else "" for k in on_main], notes, text)
        if touched:
            # the record's chords cut through the ring: re-cut the joints beside a corrected letter from the masks
            cuts = [dict(c, polys=[]) if (j in touched or j + 1 in touched) else c for j, c in enumerate(cuts)]
    if TONGUE and not (drawn is not None and not (copy_applied is not None and ri in copy_applied)):
        masks = _tongues_to_neighbour(masks, main_mask, meta["z"], notes, text)
    from tools import island_pass as _IP
    hand = drawn is not None and not (copy_applied is not None and ri in copy_applied)
    if _IP.ON and not hand:
        # QSVG_ISLANDS (default off, p6): a letter in two pieces on this contour gives its smaller
        # pieces to the letter each touches most. Never on his own cut; on a whole-run copy, never
        # on a letter his SOURCE ownership itself leaves in pieces (that island is his, not ours).
        his = set()
        if copied and drawn is not None and copied.get("level") in ("text", "skeleton"):
            from tools import family_copy as _FC
            s = _FC.source(tuple(copied["from"][0]))
            if s is not None:
                his = _IP.his_island_letters(s["lab"], s["ink"])
        chars = [(letters or [])[k] if letters and k < len(letters) else "" for k in on_main]
        masks, mv = _IP.merge(masks, chars, keep=lambda i: on_main[i] in his)
        if notes is not None:
            for k, j, px, kaf in mv:
                notes.append("island-%s:%s:%d>%s:%d" % ("kaf" if kaf else "kept" if j is None else "merged",
                                                        text, on_main[k], "-" if j is None else on_main[j], px))
            for k in sorted(his):
                notes.append("island-his:%s:%d" % (text, k))
    # A copy is realised against ITS OWN ownership: the starve repair and the reading-order
    # re-pairing below are corrections for the model's masks, and applied to a copy they move the
    # target the realisation is checked against (p527 يتبعو, copy2: a 1.2% ت fed by the repair,
    # realised "as copied" at IoU 0.06 of the copy).
    copy_masks = [m.copy() for m in masks] if copy_applied is not None and ri in copy_applied else None
    # The same repair `build_letter_cuts._model_cuts` makes: a letter whose ink lies only
    # off the main contour has none to cut here, and the run would be dropped for "letter
    # without ink". The emitter recomputes the label map itself, so it needs the repair
    # itself -- without it 31 runs the cut build realises were emitted uncut, and the two
    # stages disagreed about what the cutter can do (measured 2026-09-13).
    if LM.FORCE_STARVE:
        LM.feed_starved_masks(masks, [(letters or [])[k] if letters and k < len(letters) else ""
                                      for k in on_main], meta["z"])
    from tools import dk_lib as D
    anch = D.anchors(labels, meta, n=len(idx))
    ma = [anch[k] for k in on_main]
    if ANCHORDER:
        masks, ma, did = _reading_order(masks, ma, notes, text)
        if did and reordered is not None and ri is not None:
            reordered.add(ri)
    mr_chars = [(letters or [])[k] if letters and k < len(letters) else "" for k in on_main]
    mr_on = _MR.ON and not hand and "م" in mr_chars
    if mr_on:
        # QSVG_MEEM_RING: the م's ring band goes to the م on the ownership map, before any realisation
        masks, mv = _MR.apply(masks, main_mask, mr_chars, z)
        if copy_masks is not None:
            copy_masks, mv2 = _MR.apply(copy_masks, main_mask, mr_chars, z)
            mv = mv or mv2
        if mv and notes is not None:
            notes.append("meem-ring:%s:%s" % (",".join("%d+%d" % t for t in mv), text))
        mr_on = bool(mv)

    def _mr_check(pieces, ms):
        """A result that splits a م ring again is replaced by the raster cut on the masks, which follows them."""
        if not mr_on or _MR.whole(pieces, (x0, y0, z), ms[0].shape, ms, mr_chars, z):
            return pieces
        why = "raster-split-%dpx" % _MR.why_split(pieces, (x0, y0, z), ms[0].shape, ms, mr_chars, z)
        # three raster cuts on the masks, coarse to fine: the Voronoi cut, the standard raster cut, and the
        # Voronoi cut on a finer grid (a 1-2 px strip at z = 8 is the raster's own envelope, not the cut)
        attempts = (("voronoi", dict(voronoi=True)), ("raster", None), ("fine", dict(voronoi=True, fine=True, fine_z=2 * z)))
        for name, kw in attempts:
            try:
                if kw is None:
                    again = L.cut_run_masks(main["d"], ms, [[] for _ in cuts], (x0, y0, z), anchors=ma)
                else:
                    again = L._cut_run_raster(main["d"], ms, [[] for _ in cuts], (x0, y0, z), anchors=ma, **kw)
            except L.CutError:
                why = "%s-cuterror" % name
                continue
            if _MR.whole(again, (x0, y0, z), ms[0].shape, ms, mr_chars, z):
                if notes is not None:
                    notes.append("meem-ring-recut:%s:%s" % (name, text))
                return again
            why = "%s-still-%dpx" % (name, _MR.why_split(again, (x0, y0, z), ms[0].shape, ms, mr_chars, z))
        if notes is not None:
            notes.append("meem-ring-kept-split:%s:%s" % (why, text))
        return pieces

    mv_on = _MV.ON and not hand and "م" in mr_chars[1:]
    rf_on = (_TF.ON or _SF.TALL_ON or _SF.HEAD_ON) and not hand

    def _mv_fix(pieces, ms):
        """QSVG_MEEM_VEC: every م entered from the letter before keeps its loop, cut on the loop's completed
        outer curve (exact, on the pieces); a run it cannot do keeps its pieces, noted. Then his reported
        cases' rules (QSVG_TEETH_FIX, QSVG_TALL_FIX, QSVG_HEAD_FIX), each its own switch, in that order."""
        if mv_on:
            pieces = _MV.apply(main["d"], pieces, ms, mr_chars, (x0, y0, z), notes=notes, text=text, index=on_main)
        skip = set()
        if (COPY_NOFIX and copied and copy_applied is not None and ri in copy_applied
                and copied.get("level") == "text" and (copied.get("T") or [[0]])[0][0] >= COPY_NOFIX_SX):
            skip = COPY_NOFIX
            if notes is not None:
                notes.append("copy-nofix:%s:%s" % ("+".join(sorted(skip)), text))
        if rf_on:
            forms = ["init" if k == 0 else "fina" if k == len(idx) - 1 else "medi" for k in on_main]
            if _TF.ON and "teeth" not in skip:
                pieces = _TF.apply(main["d"], pieces, mr_chars, forms, notes=notes, text=text, index=on_main)
            if _SF.TALL_ON and "tall" not in skip:
                pieces = _SF.tall(main["d"], pieces, mr_chars, notes=notes, text=text, index=on_main)
            if _SF.HEAD_ON and "head" not in skip:
                pieces = _SF.head(main["d"], pieces, mr_chars, forms, notes=notes, text=text, index=on_main)
        if _SKF.ON and not hand and "skin" not in skip:
            # QSVG_SKIN_FIX: a skin of a letter along its neighbour's stroke (the sliver rule) goes to the neighbour
            forms = ["init" if k == 0 else "fina" if k == len(idx) - 1 else "medi" for k in on_main]
            pieces = _SKF.apply(main["d"], pieces, mr_chars, forms, notes=notes, text=text, index=on_main,
                                page=_PAGE or 0, wid=(word or {}).get("wid", ""), ri=ri or 0)
        if _LF.ON and not hand and "loop" not in skip:
            # QSVG_LOOP_FIX: a looped letter the cut rules see with a broken loop takes back its ring zone
            forms = ["init" if k == 0 else "fina" if k == len(idx) - 1 else "medi" for k in on_main]
            pieces = _LF.apply(main["d"], pieces, mr_chars, forms, notes=notes, text=text, index=on_main,
                               page=_PAGE or 0, wid=(word or {}).get("wid", ""), ri=ri or 0)
        if _IF.ON and not hand and "island" not in skip:
            # QSVG_ISLAND_FIX: a letter left in two pieces on this contour, where his cuts never leave it so
            forms = ["init" if k == 0 else "fina" if k == len(idx) - 1 else "medi" for k in on_main]
            pieces = _IF.apply(main["d"], pieces, mr_chars, forms, notes=notes, text=text, index=on_main)
        return pieces

    if copy_applied is not None and ri in copy_applied:
        got = _mr_check(_realise_copy(main, bodies, idx, cuts, on_main, letters, word, text, notes,
                                      reordered, ri, copy_applied, copy_masks or masks,
                                      [anch[k] for k in on_main] if copy_masks else ma, (x0, y0, z), copied=copied),
                        copy_masks or masks)
        # an unrealised copy fell back to the model inside, which has made this step already
        if ri not in copy_applied:
            return got
        got = _mv_fix(got, copy_masks or masks)
        if _CRC.ON:
            # QSVG_COPY_RULECHECK: a copy the gated cut rules flag gives way to the model's cut when fewer rules flag that
            def _model_alt():
                return _model_pieces(main, bodies, idx, [dict(c, polys=[]) for c in cuts], on_main, letters, word,
                                     text, None, None, None, None, None)
            got = _CRC.choose(got, _model_alt, mr_chars, _PAGE, (word or {}).get("wid", ""), ri, text, notes)
        return got
    if _KR.ON and not hand:
        # QSVG_KASHIDA_PREV: a stretched joint stroke into a loop or alif belongs to the previous letter (his
        # records: 0.85-0.91 of it). Exact split on the moved chord; any refusal leaves the run as it was.
        chars_k = [(letters or [])[k] if letters and k < len(letters) else "" for k in on_main]
        km, kc, moved = _KR.apply(masks, chars_k, [c.get("polys", []) for c in cuts], (x0, y0, z), notes, text)
        if moved:
            try:
                pieces = L.cut_run_masks_exact(main["d"], km, kc, (x0, y0, z), anchors=ma, nearest=True)
                masks = km
                if notes is not None:
                    notes.append("kashida-prev-exact:%s" % text)
                return _mv_fix(_mr_check(pieces, masks), masks)
            except L.CutError:
                if notes is not None:
                    notes.append("kashida-prev-declined:%s" % text)
    pieces = L.cut_run_masks(main["d"], masks, [c.get("polys", []) for c in cuts], (x0, y0, z), anchors=ma)
    if HANDCHK and hand:
        pieces = _hand_checked(main, masks, cuts, (x0, y0, z), ma, pieces, notes, text)
    if RINGWHOLE:
        chars = [(letters or [])[k] if letters and k < len(letters) else "" for k in on_main]
        if _ring_broken(pieces, (x0, y0, z), masks[0].shape, chars):
            try:
                again = L.cut_run_masks(main["d"], masks, [[] for _ in cuts], (x0, y0, z), anchors=ma)
                if not _ring_broken(again, (x0, y0, z), masks[0].shape, chars):
                    if notes is not None:
                        notes.append("ring-recut:%s" % text)
                    pieces = again
            except L.CutError:
                pass
    return _mv_fix(_mr_check(pieces, masks), masks)


COPY_DRAWN = 0.9      # = copy_check.DRAWN: a letter is drawn as copied at IoU >= 0.9 with its mask

# QSVG_HANDCHK (default OFF; =1 on; 2026-11-06, flags22 v3). A run he cut by hand is realised by ONE split on the record's
# chords and never checked against his ownership, where a copy is (`_realise_copy`). p441 36:27:5 جعلنى (his record
# 1679): the ن|ى chord is fitted to a long boundary (the ى leaves from under the ن's hump) and runs 4u ALONG the stroke,
# so the ن is drawn as the hump's outer skin (IoU 0.47 with his ن, the only <0.5 hand regression of adopt22). With
# the switch on, a hand run whose split leaves any letter under COPY_DRAWN with his mask tries the copy's attempts
# (exact, raster on the chords, raster on the masks alone) and keeps the first that draws every letter at COPY_DRAWN;
# none does: the split is kept and the run is noted `hand-unrealised:<min iou>:<text>`. A run already drawn as he
# cut it is not touched.
HANDCHK = os.environ.get("QSVG_HANDCHK", "0") == "1"
# ... and only below this min IoU (QSVG_HANDCHK_BELOW, default 0.78 = the written wrong-ink threshold): on the probe's 92
# pages, 13 hand runs sat at 0.81-0.90 and the raster re-split moved his IoU by -0.03..+0.04 (a staircase for a
# rounding); p441 sat at 0.49. Below the bar is a fault, above it is the raster's own noise.
HANDCHK_BELOW = float(os.environ.get("QSVG_HANDCHK_BELOW", "0.78"))


def _hand_checked(main, masks, cuts, frame, ma, pieces, notes, text):
    x0, y0, z = frame
    H, W = masks[0].shape

    def miniou(ps):
        out = []
        for m, d in zip(masks, ps):
            r = L.raster(L.flatten(d), x0, y0, W / z, H / z, z)[:H, :W]
            rr = np.zeros((H, W), dtype=bool)
            rr[:r.shape[0], :r.shape[1]] = r
            out.append((rr & m).sum() / max(1, (rr | m).sum()))
        return min(out or [0.0])

    m0 = miniou(pieces)
    if m0 >= min(COPY_DRAWN, HANDCHK_BELOW):
        return pieces
    chords = [c.get("polys", []) for c in cuts]
    for how in ("exact", "raster", "raster-nochords"):
        try:
            if how == "exact":
                ps = L.cut_run_masks_exact(main["d"], masks, chords, frame, anchors=ma)
            else:
                ps = L._cut_run_raster(main["d"], masks, chords if how == "raster" else [[] for _ in chords],
                                       frame, anchors=ma, voronoi=True)
        except L.CutError:
            continue
        mi = miniou(ps)
        if mi >= COPY_DRAWN:
            if notes is not None:
                notes.append("hand-realised:%s:%.3f>%.3f:%s" % (how, m0, mi, text))
            return ps
    if notes is not None:
        notes.append("hand-unrealised:%.3f:%s" % (m0, text))
    return pieces

# QSVG_COPYBEST (default OFF; =1 on). Below COPY_DRAWN on all three attempts the copy used to fall to the
# model in silence, and the word's notes still said `copy-applied` (688 runs in adopt11; the best attempt
# beats the model's draw of the copy on 583 of them, `.cache/reports/copy_realise_probe.md`). With the
# switch on, the attempt with the highest min per-letter IoU against the copy mask is SHIPPED when that min
# is >= QSVG_COPYBEST_BAR (default 0.85), noted `copy-realised:best-<how>:<run>:<min iou>:<text>`; below the
# bar the model draws the run, noted `copy-unrealised->model:<run>:<best min iou>:<text>`, and the word's
# `copy-applied` note for that run is withdrawn. Off: byte-identical to the build before it.
DTW_DRAWN = float(os.environ.get("QSVG_COPY_DTW_DRAWN", "0.9") or 0.9)
# guards (2026-10-27, his p147 ينهم on the adopt17 sheet: the ه lost its lower loop to the ن): the DTW labels may not
# move more than half of any letter against the one-stretch carry, and the pieces may not split a loop's ring
DTW_MINAGREE = float(os.environ.get("QSVG_COPY_DTW_MINAGREE", "0.5") or 0)
DTW_RING = os.environ.get("QSVG_COPY_DTW_RING", "1") == "1"   # QSVG_COPY_DTW: the exact pieces' bar
COPYBEST = os.environ.get("QSVG_COPYBEST", "0") == "1"
COPYBEST_BAR = float(os.environ.get("QSVG_COPYBEST_BAR", "0.85") or 0.85)


def _teeth_kept(pieces, masks, ink, frame, notes=None, text="", skip_near=None):
    """Every tooth (and every other top tip) of the run stays with the letter that owns it in the copy. His p425 عند,
    2026-10-24: his line, carried by the copy's one stretch, landed past the ن's tooth and gave it to the ع. A tip is a
    peak of the ink's top profile (prominence letter_model.TOOTH_PROM); its owner is read on its top 0.3u."""
    from scipy.signal import find_peaks
    from tools import letter_model as LM
    x0, y0, z = frame
    H, W = ink.shape
    top = np.where(ink.any(0), ink.argmax(0), H)
    h = (H - top).astype(float)
    h[~ink.any(0)] = 0
    peaks, _ = find_peaks(h, prominence=LM.TOOTH_PROM * z)
    got = np.full((H, W), -1)
    for k, d in enumerate(pieces):
        r = L.raster(L.flatten(d), x0, y0, W / z, H / z, z)[:H, :W]
        got[:r.shape[0], :r.shape[1]][r] = k
    lab = np.full((H, W), -1)
    for k, m in enumerate(masks):
        lab[m] = k
    # sharp points of the outline, wherever they sit (his p579 فيها: the ي's tooth on the ف's rising stroke is no peak
    # of the top profile): an outline point whose neighbours 0.4u either way meet at under 80 degrees, inside the ink
    for tip in _outline_tips(pieces, ink, frame):
        if skip_near and _near_segs(tip, skip_near, 0.25):
            continue                   # QSVG_COPY_LANDCHORD: a corner the chord itself cuts is not a tip of the ink
        c, r = int((tip[0] - x0) * z), int((tip[1] - y0) * z)
        if 0 <= r < H and 0 <= c < W and lab[r, c] >= 0 and got[r, c] >= 0 and lab[r, c] != got[r, c]:
            if notes is not None:
                notes.append("hischord-tip:%s:%d" % (text, c))
            return False
    depth = max(1, int(round(0.3 * z)))
    for p in peaks:
        for c in range(max(0, p - 1), min(W, p + 2)):
            r0 = int(top[c])
            if r0 >= H:
                continue
            a = np.bincount(lab[r0:r0 + depth, c][lab[r0:r0 + depth, c] >= 0], minlength=len(masks))
            b = np.bincount(got[r0:r0 + depth, c][got[r0:r0 + depth, c] >= 0], minlength=len(masks))
            if a.sum() and b.sum() and a.argmax() != b.argmax():
                if notes is not None:
                    notes.append("hischord-tooth:%s:%d" % (text, int(p)))
                return False
    return True


def _near_segs(P, segs, r):
    for (A, B) in segs:
        dx, dy = B[0] - A[0], B[1] - A[1]
        t = max(0.0, min(1.0, ((P[0] - A[0]) * dx + (P[1] - A[1]) * dy) / (dx * dx + dy * dy + 1e-12)))
        if np.hypot(A[0] + t * dx - P[0], A[1] + t * dy - P[1]) <= r:
            return True
    return False


def _outline_tips(pieces, ink, frame, reach=0.4, angle=80.0, inset=0.12):
    """Points just inside the sharp convex corners of the run's outline (the union of the pieces' outlines minus the
    cut edges is not needed: a cut edge's corners are right angles, above the 80-degree bar)."""
    import math
    x0, y0, z = frame
    H, W = ink.shape
    out = []
    for d in pieces:
        for poly in L.flatten(d):
            P = np.array(poly, dtype=float)
            if len(P) < 8:
                continue
            seg = np.hypot(*(np.roll(P, -1, 0) - P).T)
            s = np.concatenate([[0], np.cumsum(seg)])[:-1]
            tot = s[-1] + seg[-1]
            for i in range(len(P)):
                a = np.interp((s[i] - reach) % tot, s, np.arange(len(P)))
                b = np.interp((s[i] + reach) % tot, s, np.arange(len(P)))
                A, B = P[int(a) % len(P)], P[int(b) % len(P)]
                u, v = A - P[i], B - P[i]
                nu, nv = np.hypot(*u), np.hypot(*v)
                if nu < 1e-6 or nv < 1e-6:
                    continue
                ang = math.degrees(math.acos(max(-1, min(1, float(u @ v) / (nu * nv)))))
                if ang >= angle:
                    continue
                q = P[i] + inset * (u / nu + v / nv) / max(1e-6, np.hypot(*(u / nu + v / nv)))
                c, r = int((q[0] - x0) * z), int((q[1] - y0) * z)
                if 0 <= r < H and 0 <= c < W and ink[r, c]:
                    out.append((float(q[0]), float(q[1])))
    return out


def _land_chords(main, masks, on_main, letters, frame, ma, copied, notes, text):
    """QSVG_COPY_LANDCHORD (family_copy.LANDCHORD): a joint copy split by HIS straight chords, at his angle, landed where
    his cut sits relative to the outline (local registration, then slid off a hole), judged against his source near
    each chord. The pieces, or None (noted) and the caller takes today's path."""
    from tools import family_copy as _FC
    x0, y0, z = frame
    H, W = masks[0].shape
    rings = L.flatten(main["d"])
    lmaps = {}
    hc = _FC.his_chords(copied, np.asarray(L.resample(rings, _FC.STEP), dtype=float) if _FC.HISCHORD_LOCAL else None,
                        maps=lmaps)
    ink = np.zeros((H, W), dtype=bool)
    for m in masks:
        ink |= m
    hch, chords, slid, why, rad = [], {}, [], None, {}
    for i in range(len(on_main) - 1):
        a, b = on_main[i], on_main[i + 1]
        es = hc.get(a) if b == a + 1 else None
        if letters and b < len(letters) and letters[a] == "ل" and letters[b] in "اأإآٱ":
            es = None
        if not es:
            why = "no-chord:%d" % a
            break
        segs = []
        for e in es:
            g, d = _FC.land_segment(ink, frame, rings, e[0], e[1])
            if g is None:
                why = "no-landing:%d" % a
                break
            segs.append(g)
            if abs(d) > 1e-9:
                slid.append("%d@%+.2f" % (a, d))
                # the slide corrects the source map too: his source is read through it, over a wider reach
                l_ = max(1e-9, float(np.hypot(e[1][0] - e[0][0], e[1][1] - e[0][1])))
                nx, ny = -(e[1][1] - e[0][1]) / l_, (e[1][0] - e[0][0]) / l_
                if a in lmaps:
                    k_, sj_, T_, t_ = lmaps[a]
                    lmaps[a] = (k_, sj_, T_, (t_[0] + d * nx, t_[1] + d * ny))
                rad[a] = _FC.LAND_R + 2 * abs(d)
        if why:
            break
        hch.append(segs)
        chords[a] = segs
    pieces = None
    if why is None:
        ref = _FC.land_reference(masks, {k: i for i, k in enumerate(on_main)}, lmaps, chords, frame, rad)
        try:
            pieces = L.cut_run_masks_exact(main["d"], ref, hch, frame, anchors=ma, nearest=True)
        except L.CutError as e_:
            why = "cut:" + str(e_).replace(":", " ")[:30]
        if pieces is not None:
            low = 1.0
            for m, d in zip(ref, pieces):
                r = L.raster(L.flatten(d), x0, y0, W / z, H / z, z)[:H, :W]
                rr = np.zeros((H, W), dtype=bool)
                rr[:r.shape[0], :r.shape[1]] = r
                low = min(low, float((rr & m).sum()) / max(1, int((rr | m).sum())))
            tn = []
            if low < _FC.HISCHORD_DRAWN:
                why = "drawn:%.2f" % low
            elif _FC.HISCHORD_TEETH and not _teeth_kept(pieces, ref, ink, frame, tn, text,
                                                        skip_near=[g for sg in hch for g in sg]):
                why = (tn[0].split(":")[0] if tn else "teeth").replace("hischord-", "")
    if why is not None:
        if notes is not None:
            notes.append("copy-landchord-refused:%s:%s" % (why, text))
        return None
    if notes is not None:
        notes.append("copy-landchord:%s:%s" % (",".join(slid) or "0", text))
    return pieces


def _realise_copy(main, bodies, idx, cuts, on_main, letters, word, text, notes, reordered, ri,
                  copy_applied, masks, ma, frame, copied=None):
    """A copy IS an ownership raster, so it is realised from that and CHECKED against it. The
    record's chords were fitted to the boundary, and where one chord set crosses a small letter
    (قبل's tooth: 0.07 u^2 of a 0.25 share, 2026-10-06) the exact split hands its ink to a
    neighbour. Tried in turn: the exact split on the chords, the raster split on the chords, the
    raster split on the masks alone; the first whose every letter matches its mask is kept. None
    does: the copy is unrealised, the run falls back to the model, and it is not owned."""
    x0, y0, z = frame
    H, W = masks[0].shape

    chars = [(letters or [])[k] if letters and k < len(letters) else "" for k in on_main]

    def drawn(pieces):
        for m, d in zip(masks, pieces):
            r = L.raster(L.flatten(d), x0, y0, W / z, H / z, z)[:H, :W]
            rr = np.zeros((H, W), dtype=bool)
            rr[:r.shape[0], :r.shape[1]] = r
            if (rr & m).sum() < COPY_DRAWN * max(1, (rr | m).sum()):
                return False
        if RINGWHOLE and _ring_broken(pieces, frame, (H, W), chars):
            return False                       # QSVG_RINGWHOLE: a cut through a loop is not the copy
        if COPY_CHUNK:
            # a solid chunk of a letter drawn in another colour (his p273 لهم: the ه took the م's loop wall, 0.9 IoU
            # passed it); a thin seam along the cut is opened away first
            from scipy import ndimage
            r_ = max(1, int(round(0.08 * z)))
            for m, d in zip(masks, pieces):
                r = L.raster(L.flatten(d), x0, y0, W / z, H / z, z)[:H, :W]
                rr = np.zeros((H, W), dtype=bool)
                rr[:r.shape[0], :r.shape[1]] = r
                gone = ndimage.binary_opening(m & ~rr, iterations=r_)
                if gone.any():
                    cl, nc = ndimage.label(gone)
                    if np.bincount(cl.ravel())[1:].max() > COPY_CHUNK * z * z:
                        return False
        return True

    def ious(pieces):
        out = []
        for m, d in zip(masks, pieces):
            r = L.raster(L.flatten(d), x0, y0, W / z, H / z, z)[:H, :W]
            rr = np.zeros((H, W), dtype=bool)
            rr[:r.shape[0], :r.shape[1]] = r
            out.append(float((rr & m).sum()) / max(1, int((rr | m).sum())))
        return out

    best = None                                  # (min iou, how, pieces), QSVG_COPYBEST only
    chords = [c.get("polys", []) for c in cuts]
    from tools import family_copy as _FC
    if _KR.ON:
        # QSVG_KASHIDA_PREV on a copy: the stretch into a loop/alif goes to the previous letter; exact split on
        # the moved chord, else the attempts below run on the original masks and chords
        km, kc, moved = _KR.apply(masks, chars, chords, frame, notes, text)
        if moved:
            try:
                pieces_k = L.cut_run_masks_exact(main["d"], km, kc, frame, anchors=ma, nearest=True)
                if notes is not None:
                    notes.append("kashida-prev-exact:%s" % text)
                return pieces_k
            except L.CutError:
                if notes is not None:
                    notes.append("kashida-prev-declined:%s" % text)
    if _FC.DTW_ON and copied and (copied.get("level") in ("text", "skeleton") or (_CDJ() and copied.get("level") in ("joint", "joint-partial"))):
        # QSVG_COPY_DTW: the carried chords split the outline exactly at their outline points (vector, no
        # staircase); a split that declines, or whose pieces are not drawn as carried, falls through to the
        # attempts below with the carried masks, and says so.
        st = _FC._DTW_STATE.get((_PAGE, word["wid"], text))
        if st and st.get("why") is None:
            why = None
            fbT = st.get("carry_T")
            agree = 1.0
            if fbT is not None:
                for k, m in zip(on_main, masks):
                    t_ = (fbT == k) & (m | ((fbT == k)))
                    u_ = int((m | t_).sum())
                    agree = min(agree, float((m & t_).sum()) / max(1, u_))
            if on_main != list(range(len(idx))):
                why = "letters-off-main"
            elif agree < DTW_MINAGREE:
                why = "far-from-carry:%.2f" % agree       # his p147 ينهم: DTW put an end on the other loop of ه
            else:
                from tools import copy_dtw as _CD
                labc = np.full((H, W), -1, dtype=np.int64)
                for k, m in enumerate(masks):
                    labc[m] = k
                try:
                    pieces, how = _CD.realise(main["d"], labc, frame, st)
                    chars_ = [(letters or [])[k] if letters and k < len(letters) else "" for k in on_main]
                    ring_guard = DTW_RING          # the V2 crossing waiver is withdrawn (his A/B on adopt19: crossings 22-1)
                    if ring_guard and _ring_broken(pieces, frame, (H, W), chars_):
                        raise _CD.SplitFail("ring")       # a loop split between two letters (his loops: 98.2% one owner)
                    # drawn as carried: every piece at IoU >= QSVG_COPY_DTW_DRAWN (default = COPY_DRAWN, 0.9) with
                    # the carried labels; the vector split can move a chord to the crossings nearest its middle,
                    # so this is the bar that decides between the exact pieces and today's path
                    if min(ious(pieces) or [0.0]) >= DTW_DRAWN and drawn(pieces) if DTW_DRAWN >= COPY_DRAWN else min(ious(pieces) or [0.0]) >= DTW_DRAWN:
                        if notes is not None:
                            notes.append("copy-dtw:%s:%s" % (",".join(how), text))
                        return pieces
                    why = "not-drawn"
                except _CD.SplitFail as e_:
                    why = "split:" + str(e_).replace(":", " ")[:40]
                except Exception as e_:                  # noqa: BLE001 -- never lose a run to the switch
                    why = "error:" + type(e_).__name__
            if notes is not None:
                notes.append("copy-dtw-declined:%s:%s" % (why, text))
            # declined: the run takes today's path with today's carry, so the switch never leaves a run worse
            # than the build without it (p457 لو: the fall-through on the DTW masks drew a 12-step staircase
            # where the switch-off page had an exact split)
            fb = st.get("carry_T")
            if fb is not None:
                ink_ = np.zeros((H, W), dtype=bool)
                for m in masks:
                    ink_ |= m
                masks = [(fb == k) & ink_ for k in on_main]
                if not all(m.any() for m in masks):
                    masks = [(fb == k) & ink_ if (fb == k).any() else m for k, m in zip(on_main, masks)]
    if _FC.HISCHORD and copied:
        # QSVG_HISCHORD: his own straight cut edges, mapped onto this run, split the outline exactly
        hc = _FC.his_chords(copied, np.asarray(L.resample(L.flatten(main["d"]), _FC.STEP), dtype=float)
                            if _FC.HISCHORD_LOCAL else None)
        ink = np.zeros((H, W), dtype=bool)
        for m in masks:
            ink |= m
        hch = []
        for i in range(len(on_main) - 1):
            a, b = on_main[i], on_main[i + 1]
            es = hc.get(a) if b == a + 1 else None
            if letters and b < len(letters) and letters[a] == "ل" and letters[b] in "اأإآٱ":
                es = None              # لا is a crossing, not a joint: his edge there is the crossing's sliver
            segs = [(L._square_across if _FC.HISCHORD_SQUARE else L._straight_extend)(ink, frame, e[0], e[1]) for e in es] if es else []
            if not segs or any(g is None for g in segs):
                hch = None
                break
            hch.append(segs)
        if hch:
            try:
                pieces = L.cut_run_masks_exact(main["d"], masks, hch, frame, anchors=ma, nearest=True)
                if min(ious(pieces) or [0.0]) >= _FC.HISCHORD_DRAWN and (not _FC.HISCHORD_TEETH or _teeth_kept(pieces, masks, ink, frame, notes, text)):
                    if notes is not None:
                        notes.append("copy-hischord:%s" % text)
                    return pieces
            except L.CutError:
                pass
    if _FC.HISCHORD and _FC.LANDCHORD and _FC.land_eligible(copied):
        # QSVG_COPY_LANDCHORD: his chords landed at his landmark, judged by his source near the joint; only where today's
        # hischord above was refused (a run it realises stays byte for byte); refused here -> the attempts below
        landed = _land_chords(main, masks, on_main, letters, frame, ma, copied, notes, text)
        if landed is not None:
            return landed
    # QSVG_STRAIGHT / QSVG_SETPICK may not change WHETHER a copy is realised (2026-10-23, his eye on adopt13v: p420
    # نصير, p149 نما were unrealised copies -- model ink -- through adopt13, and the straightened exact split let the
    # poor copy pass `drawn`; 45 copies became realised and 54 unrealised). The attempts run as before with both
    # switches held off; a realised raster attempt is then straightened and kept only if it still passes `drawn`.
    keep = (L.STRAIGHT, L.SETPICK)
    for how in ("exact", "raster", "raster-nochords"):
        rastered = how != "exact"
        try:
            L.STRAIGHT = L.SETPICK = False
            if how == "exact":
                # = L.cut_run_masks with both switches off, keeping track of whether the exact split took it or its
                # raster fallback did: a fallback's staircase is straightened below like the raster attempts'
                try:
                    if not L.EXACT_CUT:
                        raise L.CutError("exact split off")
                    pieces = L.cut_run_masks_exact(main["d"], masks, chords, frame, anchors=ma)
                except L.CutError:
                    pieces = L._raster_masks_fallback(main["d"], masks, chords, frame, 0.005, ma)
                    rastered = True
            else:
                pieces = L._cut_run_raster(main["d"], masks, chords if how == "raster" else [[] for _ in chords],
                                           frame, anchors=ma, voronoi=True)
        except L.CutError:
            continue
        finally:
            L.STRAIGHT, L.SETPICK = keep
        if drawn(pieces) and getattr(L, "TRANSVERSE", False):
            # QSVG_TRANSVERSE: the copy's joints cut across the stroke at its core, if still drawn as copied
            ts = L.transverse_split(main["d"], masks, chords, frame, ma, ok=drawn)
            if ts is not None:
                pieces, rastered = ts, False
        if drawn(pieces) and getattr(L, "CORNER", False):
            # QSVG_CORNER: the copy's joints onto the artwork's own corners, if the copy is still drawn as copied
            cs = L.corner_snapped(main["d"], masks, chords, frame, ma, ok=drawn)
            if cs is not None:
                pieces, rastered = cs, False
        if drawn(pieces) and rastered and L.STRAIGHT:
            rm = []
            for d_ in pieces:
                r_ = L.raster(L.flatten(d_), x0, y0, W / z, H / z, z)[:H, :W]
                m_ = np.zeros((H, W), dtype=bool)
                m_[:r_.shape[0], :r_.shape[1]] = r_
                rm.append(m_)
            st = L._exact_straightened(main["d"], rm, chords, frame, ma)
            if st is not None and drawn(st):
                pieces = st
        if drawn(pieces):
            if how != "exact" and notes is not None:
                notes.append("copy-realised:%s:%s" % (how, text))
            return pieces
        if COPYBEST:
            mi = min(ious(pieces) or [0.0])
            if best is None or mi > best[0]:
                best = (mi, how, pieces)
    if COPYBEST:
        if best is not None and best[0] >= COPYBEST_BAR:
            if notes is not None:
                notes.append("copy-realised:best-%s:%s:%.3f:%s" % (best[1], ri, best[0], text))
            return best[2]
        copy_applied.discard(ri)
        if notes is not None:
            # the note `_model_pieces` wrote before the realisation was tried: it is not true of this run
            for j in range(len(notes) - 1, -1, -1):
                if notes[j].startswith("copy-applied:") and notes[j].endswith(":" + text):
                    del notes[j]
                    break
            notes.append("copy-unrealised->model:%s:%s:%s"
                         % (ri, "none" if best is None else "%.3f" % best[0], text))
        return _model_pieces(main, bodies, idx, cuts, on_main, letters=letters, word=word, text=text,
                             notes=notes, reordered=reordered, ri=ri)
    copy_applied.discard(ri)
    if notes is not None:
        notes.append("copy-unrealised:%s" % text)
    return _model_pieces(main, bodies, idx, cuts, on_main, letters=letters, word=word, text=text,
                         notes=notes, reordered=reordered, ri=ri)


# QSVG_BODYREAL (default off). A run record has ONE main contour: the cut build parts it and gives
# every other body path whole to one letter (`extra`). Where a stated ownership (his cut, or a copy
# of one) puts two letters on a body that is NOT the main, the record cannot hold it: the cut build
# counts letters missing from the main against the other paths, finds too few, and FORCES a letter
# onto the main (`anchor-forced`), where it takes a neighbour's ink. p600 100:6:3 لربه: his cut is
# ل ر on e21 and ب ه on e25; the record puts ب on e21 (ر 0.48, ب 0.00 against his cut) and e25
# whole to ه. Fix: realise the ownership body by body, each multi-letter body parted by its own
# labels, then require every letter to BE its labels (`L.owned_iou` >= 0.9). Fires only on an
# `anchor-forced` run whose ownership is stated.
# Default ON (=0 off): adopted 2026-10-07 on adopt3.
BODYREAL = os.environ.get("QSVG_BODYREAL", "1") != "0"
BODYREAL_IOU = 0.9
# QSVG_BODYREAL2 (default OFF; =1 on). The body realisation above fires only on an `anchor-forced` record, but a
# stated ownership can put two letters on a detached body without forcing anything: where the letters missing
# from the main contour are exactly as many as the other bodies, `build_letter_cuts._assign_extras` pairs them
# by x position, one body per letter, and the two-letter body goes whole to one letter while the other takes a
# body that is not its own. p219 10:92:2 ننجيك: both ن on e389, the ك stroke e400; the record gives e389 to the
# first ن and e400 to the second (his ownership: IoU .37/.00/1/.97/.74). p413 31:23:4 يحزنك: ن and ك share e483.
# With the switch on, every run whose ownership is stated (his cut or a copy) and that has more than one body is
# offered to `_realise_by_body`, which itself declines unless the ownership puts 2+ letters on a non-main body
# and every multi-letter body realises at `owned_iou` >= BODYREAL_IOU. A copy realised this way counts as
# applied (the rotation plan stands down, as for any owned run). Also notes `extra-missing:<text>:<eid>` where
# a body is filed under letter 0 for want of an `extra` entry.
BODYREAL2 = os.environ.get("QSVG_BODYREAL2", "0") == "1"


def _realise_by_body(word, lig, idx, letters, bodies, rec, notes, info=None):
    """{letter k: [(path text, d)…]} realising the stated ownership per body, or None.
    `info` (QSVG_BODYREAL2): a dict told whether the ownership came from a copy (`copy`) and whether
    the run was admitted only by the switch (`new`)."""
    global _MODEL
    from tools import letter_model as LM
    from tools import build_letter_cuts as _BC
    m = rec.get("model") or {}
    if not (m.get("drawn") or m.get("copied")):
        return None
    if not any(f.startswith("anchor-forced") for f in rec.get("flags", [])):
        if not (BODYREAL2 and len(bodies) > 1):
            return None
        if info is not None:
            info["new"] = True
    if _MODEL is None:
        import torch
        torch.set_num_threads(1)
        _MODEL = LM.load_model(_MODEL_PATH)
    n = len(idx)
    chars = [letters[i]["ch"] for i in idx]
    rp = [poly for p in bodies for poly in L.flatten(p["d"])]
    labels, meta = LM.label_run_with_model(_MODEL, rp, n, letters=chars)
    if labels is None:
        return None
    if _BC.MODEL is None:
        _BC.MODEL, _BC.MODEL_PATH = _MODEL, _MODEL_PATH
    _BC._PAGE = _PAGE
    own = _BC._drawn_labels(word, lig["text"], rp, n, chars, meta)
    if own is None and m.get("copied"):
        from tools import family_copy as _FC
        cp_ = _FC.text_fallback(m["copied"], _PAGE, word["wid"], lig["text"], rp, n) if _FC.TEXT_SXMAX else m["copied"]
        cp_ = _FC.nextctx(cp_, _PAGE, word["wid"], lig["text"], rp, n) if _FC.NEXTCTX else cp_
        cp_ = _FC.repick(cp_, _PAGE, word["wid"], lig["text"], rp, n) if _FC.REPICK else cp_
        own, _why = _FC.replay(cp_, _PAGE, word["wid"], lig["text"], rp, n, meta)
        if info is not None and own is not None:
            info["copy"] = True
    if own is None:
        return None
    z, x0, y0 = meta["z"], meta["x0"], meta["y0"]
    H, W = meta["shape"]
    frame = (x0, y0, z)
    bm = []
    for p in bodies:
        r = L.raster(L.flatten(p["d"]), x0, y0, W / z, H / z, z)
        mm = np.zeros((H, W), dtype=bool)
        mm[:min(H, r.shape[0]), :min(W, r.shape[1])] = r[:H, :W]
        bm.append(mm)
    # each letter lives on the body holding most of its labelled ink
    home = {}
    for k in range(n):
        px = [int(((own == k) & b).sum()) for b in bm]
        if max(px) == 0:
            return None
        home[k] = int(np.argmax(px))
    on = collections.defaultdict(list)
    for k in range(n):
        on[home[k]].append(k)
    multi = [b for b, ks in on.items() if len(ks) > 1]
    main_i = next((i for i, p in enumerate(bodies) if p["eid"] == rec.get("main")), None)
    if not any(b != main_i for b in multi):
        return None                      # the record's one-main structure holds it already
    out = collections.defaultdict(list)
    for b, p in enumerate(bodies):
        ks = on.get(b)
        if not ks:
            # ink no letter's labels claim most of: to the label holding most of it
            sub = own[bm[b]]
            sub = sub[sub >= 0]
            if not len(sub):
                return None
            out[int(np.bincount(sub).argmax())].append((p["raw"], p["d"]))
            continue
        if len(ks) == 1:
            out[ks[0]].append((p["raw"], p["d"]))
            continue
        masks = [(own == k) & bm[b] for k in ks]
        try:
            pieces = L.cut_run_masks(p["d"], masks, [[] for _ in ks[1:]], frame)
        except L.CutError:
            notes.append("body-unrealised:%s:%s" % (lig["text"], p["eid"]))
            return None
        iou = L.owned_iou(p["d"], pieces, masks, frame)
        if min(iou) < BODYREAL_IOU:
            notes.append("body-unrealised:%s:%s:%.2f" % (lig["text"], p["eid"], min(iou)))
            return None
        for j, (k, d) in enumerate(zip(ks, pieces)):
            out[k].append((_piece_path(p, d, j, len(ks)), d))
    if len(out) != n:
        return None
    notes.append("body-realised:%s:%s" % (lig["text"], "".join(str(home[k]) for k in range(n))))
    return out


def _reading_order(masks, anchors, notes, text):
    """Re-pair the templates with the letters when they are out of reading order.

    The SET of regions the label map found is kept; only which letter owns which is
    changed, by sorting them right to left. That is the narrow claim the evidence
    supports -- the map located the ink and mis-assigned it -- and it is why the masks
    are permuted with the anchors rather than recomputed: permuting cannot invent or
    destroy ink, so the run still covers exactly the pixels it did.

    A letter whose anchor list is empty has no region to sort and holds its place; the
    permutation is applied only to the ones that do, so a run is never left with a
    letter whose mask belongs to a letter that was not in the ordering.

    Says so out loud. A correction that can be skipped in silence is how the rotation fix
    spent three days applying to nothing (CLAUDE.md, 2026-09-18)."""
    have = [k for k, a in enumerate(anchors) if a]
    if len(have) < 2:
        return masks, anchors, False
    xs = [anchors[k][0][0] for k in have]
    if max((xs[i + 1] - xs[i] for i in range(len(xs) - 1)), default=0) < ANCHORDER:
        return masks, anchors, False
    order = sorted(have, key=lambda k: -anchors[k][0][0])
    if order == have:
        return masks, anchors, False
    m, a = list(masks), list(anchors)
    for slot, src in zip(have, order):
        m[slot], a[slot] = masks[src], anchors[src]
    if notes is not None:
        notes.append("anchor-order:%s:%s" % (text or "", "".join(str(have.index(s)) for s in order)))
    return m, a, True


_MARKNAME = re.compile(r'data-mark="([^"]*)"')


def _marks_at(raws, letter):
    """Stamp each mark path with the offset of the KFGQPC character it draws.

    Matched by NAME, not by position. The first version paired the k-th ink mark with the k-th
    text mark, which is only right when the two lists are the same length -- and they rarely
    are, because the ink carries marks the text does not write as characters of their own: a
    letter's dots, the hamza inside a precomposed أ, the wasla inside ٱ. Requiring equal counts
    made the rule safe and left two thirds of the marks on a page unstamped.

    Those marks are not unlinkable, they belong to the LETTER's character. A beh's dots are
    part of the shape of the beh, and أ's hamza is part of the shape of أ -- there is no other
    character they could point at. So they take the letter's own offset, which is what the
    link is for: "every glyph or text element is linked to its exact visual shape".

    A written haraka takes its own offset, matched by label and only where the ink and the text
    carry the SAME NUMBER of that label. Where they disagree nothing is stamped: a wrong offset
    claims a link to the wrong shape, and an unstamped object is an honest gap.
    """
    if not letter:
        return raws
    want = list(zip(letter.get("marks") or (), letter.get("mark_at") or ()))
    if len(want) != len(letter.get("marks") or ()):
        return raws
    got = [(_MARKNAME.search(r).group(1) if _MARKNAME.search(r) else None) for r in raws]
    ink_n = collections.Counter(g for g in got if g)
    txt_n = collections.Counter(lab for lab, _a in want)
    pool = {}
    for lab, at in want:
        pool.setdefault(lab, []).append(at)
    out = []
    for raw, lab in zip(raws, got):
        at = None
        if lab and lab == letter.get("dots"):
            at = letter["at"]                    # a letter's dots are part of ITS character
        elif lab and ink_n[lab] == txt_n.get(lab) and pool.get(lab):
            at = pool[lab].pop(0)
        if at is None or 'data-at="' in raw:
            out.append(raw)
        else:
            out.append(raw.replace("<path ", '<path data-at="%d" ' % at, 1))
    return out


def _word_mark_pool(qpc):
    """[(label, offset)…] — every mark the KFGQPC text writes in this word, named as the ink
    names it, including the three kinds no letter group carries:

      a letter's DOTS, which have no character of their own and take their letter's offset --
      the largest family by far, because inside a run the cutter could not split, the mark pass
      files dots on whichever letter it can and the per-letter rule then declines;
      the hamza or wasla of a precomposed carrier, likewise part of its letter's character;
      the dagger alef and the small waw and ya, letters whose ink is a mark path;
      the waqf sign at the end, which belongs to the word.
    """
    pool = []
    for l in L.letters_of_qpc(qpc):
        for lab, at in zip(l.get("marks") or (), l.get("mark_at") or ()):
            pool.append((lab, at))
        if l.get("dots"):
            pool.append((l["dots"], l["at"]))
        # Characters whose ink the uthmani-keyed cut emits as a MARK path, so the mark pool is
        # where they have to be offered. Two kinds, both of them the font and the old table
        # disagreeing: the dagger alef, which the font gives no advance and the ink draws as
        # its own stroke; and the small waw ۥ and small ya ۦ of a pronominal suffix, which the
        # font calls glyphs -- the pipeline's own suffix pass reached the same answer the hard
        # way -- and the uthmani HARAKA table calls marks. 2,213 characters between them.
        src = l.get("src") or ""
        if not l.get("body") or src in L.HARAKA:
            lab = L.qpc_mark_labels().get(src)
            if not lab:
                fall = L.HARAKA.get(src, (None,))[0]
                lab = L._EMIT_NAME.get(fall, fall)
            if lab:
                pool.append((lab, l["at"]))
    body = L.body_code_points()
    for i, ch in enumerate(qpc):
        if ch == " " or ch in body:
            continue
        lab = L.qpc_mark_labels().get(ch)
        if lab and any(lab.startswith(pfx) for pfx in L.WORD_LEVEL):
            pool.append((lab, i))
    return pool


def _stamp_word(parts, qpc):
    """Link the marks no letter could claim, where the word leaves only one way to read them.

    The per-letter pass is strict on purpose: it stamps a mark only when the letter it was
    filed under carries exactly as many of that name as the text writes on it. That leaves the
    marks whose letter assignment is itself uncertain -- a small alef promoted to a letter of
    its own, whose ink is still filed under the letter it sits over; a waqf sign the mark pass
    gave to the last letter instead of the word; a dot on a letter the alignment could not
    pair.

    At WORD scale the counts settle it: if the ink has as many unstamped marks of a name as the
    text has unclaimed characters of it, the k-th is the k-th, because both lists are in
    reading order -- the marks are emitted inside their letters and the letters run right to
    left, the characters come from the text. Where the counts differ nothing is stamped: the
    ink and the text disagree about the word, and a wrong offset claims a link to the wrong
    shape.
    """
    if not qpc:
        return parts
    idx = [k for k, t in enumerate(parts)
           if t.startswith("<path ") and 'data-kind="mark"' in t]
    if not idx:
        return parts
    # two separate ledgers on purpose: a letter and a mark can hold the SAME offset, because
    # أ's hamza is part of أ. Counting them together made the letter's claim hide the hamza's.
    pool = _word_mark_pool(qpc)
    taken = set()
    for k in idx:
        m = re.search(r'data-at="(\d+)"', parts[k])
        if m:
            taken.add(int(m.group(1)))
    claimed = set()
    for t in parts:
        if t.startswith('<g class="letter"'):
            m = re.search(r'data-at="([\d ]+)"', t)
            if m:
                claimed.update(int(x) for x in m.group(1).split())
    free = collections.defaultdict(list)
    for lab, at in pool:
        if at not in taken:
            free[lab].append(at)
    left = collections.defaultdict(list)
    for k in idx:
        if 'data-at="' in parts[k]:
            continue
        mm = _MARKNAME.search(parts[k])
        if mm:
            left[mm.group(1)].append(k)
    for lab, ks in left.items():
        ats = free.get(lab) or []
        # Equal counts, and both lists are in reading order: the marks because they are
        # emitted inside their letters and the letters are in reading order, the characters
        # because they come from the text. So the k-th is the k-th, and this is the same
        # argument `_marks_at` makes at letter scale, made at word scale for the marks whose
        # letter assignment is what was uncertain. Unequal counts stamp nothing.
        if ks and len(ks) == len(ats):
            for k, at in zip(ks, ats):
                parts[k] = parts[k].replace("<path ", '<path data-at="%d" ' % at, 1)
    return _stamp_word_letters(parts, qpc, claimed)


def _stamp_word_letters(parts, qpc, taken):
    """The same one-possible-answer rule for LETTER groups the alignment could not pair.

    `align_to_qpc` refuses a pairing whenever the two spellings drift, and the commonest drift
    is a letter uthmani writes on a seat that KFGQPC writes as one character. The group is
    still there, holding the right ink, with a `data-text` naming the letter it draws. If the
    word has exactly one group of that letter left unstamped and exactly one character of that
    letter left unclaimed, there is nothing to choose.
    """
    body = L.body_code_points()
    free = collections.defaultdict(list)
    for i, ch in enumerate(qpc):
        if ch in body and ch != " " and i not in taken:
            base = L.HAMZA_MAP.get(ch, (ch,))[0]
            free[base].append(i)
    left = collections.defaultdict(list)
    for k, t in enumerate(parts):
        if not t.startswith('<g class="letter"') or 'data-at="' in t:
            continue
        m = re.search(r'data-text="([^"]*)"', t)
        if m and len(m.group(1)) == 1:
            left[L.HAMZA_MAP.get(m.group(1), (m.group(1),))[0]].append(k)
    for ch, ks in left.items():
        ats = free.get(ch) or []
        if not ats:
            # the same letter written as a different character: uthmani puts a hamza on a
            # tatweel seat where KFGQPC writes the seat itself, and writes ى for ي. `_SAME`
            # is the families, measured on the 6,727 words where the two spellings disagree.
            alt = [c for c in L._SAMEIX.get(ch, ()) if c != ch and free.get(c)]
            if len(alt) == 1:
                ch, ats = alt[0], free[alt[0]]
        if len(ks) == 1 and len(ats) == 1:
            parts[ks[0]] = parts[ks[0]].replace("<g ", '<g data-at="%d" ' % ats[0], 1)
    return parts



def _load_plan(f, what, need=("wid", "run", "perm")):
    """The runs of a correction plan, saying out loud what is skipped. A missing or unreadable
    plan used to be a silent `except Exception` -- the failure that left the rotation fix a
    no-op for three days (2026-09-18). Audit 2026-10-07: now it prints on stderr."""
    try:
        runs = json.load(open(f, encoding="utf-8"))["runs"]
    except Exception as e:
        print("emit_letters: %s plan %s unusable (%s: %s): EVERY run it plans is skipped"
              % (what, f, type(e).__name__, e), file=sys.stderr)
        return []
    good = [r for r in runs if isinstance(r, dict) and all(k in r for k in need)]
    if len(good) < len(runs):
        print("emit_letters: %s plan %s: %d of %d runs malformed (need %s), skipped"
              % (what, f, len(runs) - len(good), len(runs), ",".join(need)), file=sys.stderr)
    return good


ROTFIX = os.environ.get("QSVG_ROTFIX", "1") != "0"
_ROTFIX = None


def _rotfix_runs(wid):
    """{run_id: permutation} for this word, from the measured rotation plan.

    A rotation is not a prior: Arabic reads right to left, so a later letter whose ink sits to
    the RIGHT of an earlier letter's holds ink that is not its own. Measured over 604 pages,
    426 runs break the order by 2u or more, and the commonest sequences are the families the
    geometry audit already clusters -- خلق 19, قليلا 17, لحق 15, ينصر 9.

    Validated before it was wired in: against the 149 runs Abdullah adjudicated by hand the
    centroid test flags ZERO, so it contradicts nothing he settled. (Right-edge flags three of
    them, which is why the centroid is the statistic used; interlocking lets a later letter
    reach right, and that is how the script is written.)

    This relabels: which `<g class="letter">` owns which path. No curve moves, so it is
    pixel-identical by construction -- and the raster gate still runs, because "by construction"
    has been wrong in this repository before.

    MEASURED over 604 pages, both arms with their OWN norms (the cross-arm table would have
    hidden this): dot-side, the only PROOF row, 154 -> 139; reversal 1,017 -> 710; mark-orphan
    6,702 -> 6,426; runs out of order 1,631 -> 1,209. Against that, size 1,616 -> 1,669 and
    nodes 3,730 -> 3,868. Total flags 13,219 -> 12,812. audit_pixels 0 failures, export all
    zero, bench 137 with no failures, glyph-link identical on all seven rows.

    The two rows that WORSEN are the interesting ones and they are not noise. Relabelling fixes
    which letter owns which piece; it cannot fix a piece that was CUT in the wrong place. Where
    the cut was sound and only the labels were swapped, size improves; where the cut itself is
    wrong the letter now holds a correctly-ordered but still wrongly-shaped piece, and that
    lands on size and nodes. So +53 and +138 measure how much of this family is a CUTTING defect
    rather than a labelling one -- which is the next thing to work on, not a reason to keep the
    letters in the wrong order.
    """
    global _ROTFIX
    if _ROTFIX is None:
        # QSVG_ROTFIX_PLAN: a per-arm plan (built from THAT arm's cuts); unset = the shipped one.
        f = os.environ.get("QSVG_ROTFIX_PLAN") or os.path.join(L.ROOT, ".cache", "letters", "rotation_fix.json")
        _ROTFIX = {}
        for r in _load_plan(f, "rotation (QSVG_ROTFIX)"):
            _ROTFIX.setdefault(r["wid"], {})[str(r["run"])] = (r["perm"], r.get("li"))
    return _ROTFIX.get(wid)


STACKFIX = os.environ.get("QSVG_STACKFIX", "0") != "0"
_STACKFIX = None


def _stackfix_runs(wid):
    """{run_id: [(li, perm)…]} — the STACKED-pair swaps, from `tools/fix_stacked.py`.

    Same mechanism and same guarantee as the rotation plan above: it permutes emitted GROUPS
    by the `data-index` it names, so no curve moves and a stale plan is a visible mismatch
    rather than an invisible no-op. It is a separate file and a separate switch because the
    two answer different evidence -- rotation is reading order along the line, this is two
    letters drawn one ON TOP of the other -- and each must be measurable on its own.

    Several pairs of one run can be listed, so the value is a LIST of plans, applied in turn.
    """
    global _STACKFIX
    if _STACKFIX is None:
        f = os.path.join(L.ROOT, ".cache", "letters", "stacked_fix.json")
        _STACKFIX = {}
        for r in _load_plan(f, "stacked (QSVG_STACKFIX)", ("wid", "run", "li", "perm")):
            (_STACKFIX.setdefault(r["wid"], {})
             .setdefault(str(r["run"]), []).append((r["li"], r["perm"])))
    return _STACKFIX.get(wid)


def stamp_unsplit_marks(raw, qpc):
    """Link the marks of a word the letter pipeline could not split.

    A word whose body the cutter never divided is pasted through untouched, so none of its
    ink is linked to the text at all -- not even its marks, whose link never depended on the
    cut. Measured 2026-09-19 over all 604 pages: 816 of the 2,864 unlinked mark objects are
    in such words, and EVERY forced pairing in the mushaf is in one of them (none at all is
    in a word that was split, so this is the whole of that class).

    Only the forced case is taken: exactly one unstamped ink object of a label and exactly
    one unclaimed character of it, so there is nothing to choose. The split path also stamps
    n:n in reading order, and that argument is NOT available here -- it holds because marks
    are emitted inside their letters and the letters run right to left, and this word has no
    letter groups. Raw path order is the artwork's, so n:n is left alone.
    """
    if not qpc:
        return None
    taken = set()
    for m in re.finditer(r'<path ([^>]*?)/?>', raw):
        at = re.search(r'data-at="([\d ]+)"', m.group(1))
        if at:
            taken.update(int(x) for x in at.group(1).split())
    free = collections.defaultdict(list)
    for lab, at in _word_mark_pool(qpc):
        if at not in taken:
            free[lab].append(at)
    left = collections.defaultdict(list)
    for m in re.finditer(r'<path ([^>]*?)/?>', raw):
        a = m.group(1)
        if 'data-kind="mark"' not in a or 'data-at="' in a:
            continue
        nm = _MARKNAME.search(a)
        if nm:
            left[nm.group(1)].append(m.group(0))
    forced = {}
    for lab, tags in left.items():
        ats = free.get(lab) or []
        if len(tags) == 1 and len(ats) == 1:
            forced[tags[0]] = ats[0]
    if not forced:
        return None
    for tag, at in forced.items():
        raw = raw.replace(tag, tag.replace("<path ", '<path data-at="%d" ' % at, 1), 1)
    return raw


def _word_blocked(wrec):
    """Does a word flag in the cut record keep the whole word unsplit?

    Any flag does, except -- under QSVG_COV -- `no-registration`. That flag says the QUL
    tajweed page font could not be paired with this word, and the only reader of the pairing is
    the tajweed hand-cut branch of `cut_run_record`, which model mode returns before reaching.
    A word whose every multi-letter run was cut in model mode never read it: on 2026-10-05 all
    221 such runs (178 words) carried complete model records with no run flag, and were left
    whole by this test alone. A run cut any other way still blocks on it, as before.
    """
    flags = list((wrec or {}).get("flags") or [])
    if L.COV and "no-registration" in flags and all(
            r.get("mode") == "model" for r in wrec.get("runs", []) if len(r.get("letters", [])) > 1):
        flags.remove("no-registration")
    return bool(flags)


def emit_word(word, wrec):
    """The new inner text of a word group, and notes."""
    notes = []
    reordered = set()          # runs whose masks were re-paired; ROTFIX must not swap them again
    copy_applied = set()       # runs whose ink IS a family copy (replayed); only these are owned by it
    letters, runs = _aligned(word) if not _word_blocked(wrec) else (None, None)
    if letters is None or runs is None:
        return None, ["word-unsplit"]
    n = len(letters)
    groups = [[] for _ in range(n)]          # path texts per letter
    polys = [[] for _ in range(n)]           # body outlines per letter (for marks)
    src = ["none"] * n
    conf = [1.0] * n
    unsplit = {}                             # run index → letter indices it covers
    used = set()
    run_recs = {tuple(r["letters"]): r for r in (wrec or {}).get("runs", [])}
    for ri, (lig, idx) in enumerate(runs):
        rec = run_recs.get(tuple(idx))
        bodies = [p for p in lig["paths"] if p["kind"] == "body"]
        if len(idx) == 1:
            for p in bodies:
                groups[idx[0]].append(p["raw"])
                polys[idx[0]] += L.flatten(p["d"])
                used.add(id(p))
            continue
        # Before anything about cuts: is a cut owed at all? Where the ink already falls into as
        # many pieces as there are letters, it is not, and regrouping beats cutting because it
        # cannot move a pixel. Measured against 96 runs Abdullah adjudicated, brief §14.
        if ASSIGN:
            try:
                asg = _assign_by_piece(bodies, idx, letters)
            except Exception:
                asg = None
            if asg is not None:
                for k, ds in asg.items():
                    li = idx[k]
                    at = dict(bodies[0]["attrs"])
                    at["d"] = " ".join(ds)
                    at.pop("data-sig", None)
                    at["data-assigned"] = "1"
                    if "data-eid" in at:
                        at["data-eid"] = "%s-a%d" % (at["data-eid"], k)
                    groups[li].append("<path " + " ".join('%s="%s"' % (a, v)
                                                          for a, v in at.items()) + "/>")
                    for t in ds:
                        polys[li] += L.flatten(t)
                for p in bodies:
                    used.add(id(p))
                notes.append("run-assigned:%s:%d" % (lig["text"], len(asg)))
                continue
        blocking = [f for f in (rec or {}).get("flags", ["no-record"]) if not f.startswith(SOFT_FLAGS)]
        cuts = (rec or {}).get("cuts", [])
        on_main = (rec or {}).get("main_letters", list(range(len(idx))))
        if rec is None or blocking or len(cuts) != len(on_main) - 1:
            unsplit[ri] = idx
            for p in bodies:
                groups[idx[0]].append(p["raw"])
                polys[idx[0]] += L.flatten(p["d"])
                used.add(id(p))
            notes.append("run-unsplit:%s:%s" % (lig["text"], ",".join(blocking) or "incomplete"))
            continue
        if BODYREAL and rec.get("mode") == "model":
            binfo = {} if BODYREAL2 else None
            byb = _realise_by_body(word, lig, idx, letters, bodies, rec, notes, info=binfo)
            if byb is not None:
                if binfo and binfo.get("new") and binfo.get("copy"):
                    copy_applied.add(ri)
                for k, got in byb.items():
                    li = idx[k]
                    for raw, d in got:
                        groups[li].append(raw)
                        polys[li] += L.flatten(d)
                for p in bodies:
                    used.add(id(p))
                for k, li in enumerate(idx):
                    src[li] = "body-owned"
                continue
        main = next(p for p in bodies if p["eid"] == rec["main"])
        anchors = rec.get("anchors") or [[tuple(r)] if r else [] for r in rec.get("refs", [])]
        refs = [anchors[k] for k in on_main]
        try:
            if rec.get("mode") == "model":
                pieces = _model_pieces(main, bodies, idx, cuts, on_main,
                                       letters=[letters[i]["ch"] for i in idx],
                                       word=word, text=lig["text"], notes=notes,
                                       reordered=reordered, ri=ri,
                                       copied=(rec.get("model") or {}).get("copied"),
                                       copy_applied=copy_applied)
            else:
                pieces = L.cut_run(main["d"], [c.get("polys", [c["poly"]]) for c in cuts], refs=refs)
        except L.CutError as e:
            unsplit[ri] = idx
            for p in bodies:
                groups[idx[0]].append(p["raw"])
                polys[idx[0]] += L.flatten(p["d"])
                used.add(id(p))
            notes.append("run-unsplit:%s:cut-failed:%s" % (lig["text"], e.why))
            continue
        for k, (mi, d) in enumerate(zip(on_main, pieces)):
            li = idx[mi]
            groups[li].append(_piece_path(main, d, k, len(idx)))
            polys[li] += L.flatten(d)
        used.add(id(main))
        for p in bodies:
            if p is main:
                continue
            if BODYREAL2 and p["eid"] not in rec.get("extra", {}):
                notes.append("extra-missing:%s:%s" % (lig["text"], p["eid"]))
            li = idx[min(len(idx) - 1, int(rec.get("extra", {}).get(p["eid"], 0)))]
            groups[li].append(p["raw"])
            polys[li] += L.flatten(p["d"])
            used.add(id(p))
        for k, li in enumerate(idx):
            around = [c for c in cuts if c["after"] in (k - 1, k)]
            src[li] = "+".join(sorted({c["src"] for c in around})) if around else "none"
            conf[li] = min([c.get("conf", 1.0) for c in around] or [1.0])
    # --- give each letter back its own ink where the reading order proves they were swapped
    if ROTFIX:
        rn = _rotfix_runs(word["wid"])
        if rn:
            ri_tmp = {}
            for ri, (_lig, idx) in enumerate(runs):
                ri_tmp[str(ri)] = list(idx)
            for run_id, (perm, li) in rn.items():
                # Both corrections answer the same defect from opposite ends: this one
                # permutes the emitted GROUPS, `_reading_order` permutes the MASKS that cut
                # them. On p4 يبصر both plans are 0213, so running them together would swap
                # ب and ص back. Fixing the cut is the stronger of the two -- it gives each
                # letter ink of the right SHAPE, not just the right name -- so where it has
                # fired, the label-level patch stands down.
                if str(run_id) in {str(x) for x in reordered}:
                    notes.append("rotation-skipped:%s:anchor-order" % run_id)
                    continue
                idx = ri_tmp.get(str(run_id))
                # The plan was measured on ONE build and names letters by index, so it fires on
                # any build. Where the ownership was stated -- his hand cut, or a copy of one --
                # permuting it overrules him with a correction meant for the model's mistake.
                m = (run_recs.get(tuple(idx or ())) or {}).get("model") or {}
                # A copy owns the run only where it was applied to the ink (`copy_applied`);
                # a stale or unapplied copy leaves the model's ink, which the plan may correct.
                if m.get("drawn") or (m.get("copied") and str(run_id) in {str(x) for x in copy_applied}):
                    notes.append("rotation-skipped:%s:owned" % run_id)
                    continue
                # `li` names the letter groups the plan moves. Prefer it: a positional plan can
                # only be applied by checking the run still holds the same NUMBER of inked
                # letters, and that silently stopped being true for all 426 of them once the
                # dagger alef began emitting as its own group (0 rotations applied over 604
                # pages, measured 2026-09-18). Naming the groups makes a stale plan a visible
                # mismatch instead of an invisible no-op. The count check stays as the fallback
                # for plans written before `li` existed.
                if li:
                    have = [i for i in li if 0 <= i < len(groups) and groups[i]]
                    if len(have) != len(li) or len(have) != len(perm):
                        continue
                else:
                    have = [i for i in (idx or []) if groups[i]]
                    if not idx or len(have) != len(perm):
                        continue
                g2 = [groups[have[k]] for k in perm]
                p2 = [polys[have[k]] for k in perm]
                for k, i in enumerate(have):
                    groups[i], polys[i] = g2[k], p2[k]
                notes.append("rotation-fixed:%s:%s" % (run_id, "".join(str(x) for x in perm)))
    if STACKFIX:
        sn = _stackfix_runs(word["wid"])
        if sn:
            for run_id, plans in sn.items():
                # The cut is the stronger correction, exactly as above: where `_reading_order`
                # re-paired this run's masks, the letters already hold ink of the right shape
                # and a label swap on top of it would undo that.
                if str(run_id) in {str(x) for x in reordered}:
                    notes.append("stacked-skipped:%s:anchor-order" % run_id)
                    continue
                for li, perm in plans:
                    have = [i for i in li if 0 <= i < len(groups) and groups[i]]
                    if len(have) != len(li) or len(have) != len(perm):
                        notes.append("stacked-stale:%s:%s"
                                     % (run_id, ",".join(str(x) for x in li)))
                        continue
                    g2 = [groups[have[k]] for k in perm]
                    p2 = [polys[have[k]] for k in perm]
                    for k, i in enumerate(have):
                        groups[i], polys[i] = g2[k], p2[k]
                    notes.append("stacked-fixed:%s:%s"
                                 % (run_id, ",".join(str(x) for x in li)))
    marks = [p for p in word["paths"] if p["kind"] == "mark"]
    per, word_level, mnotes = assign_marks(letters, polys, marks)
    notes += mnotes
    for p in marks:
        used.add(id(p))
    leftovers = [p for p in word["paths"] if id(p) not in used]
    out = []
    ri_of = {}
    for ri, (lig, idx) in enumerate(runs):
        for li in idx:
            ri_of[li] = ri
    # Where each letter sits in the KFGQPC text. The goal is to link every glyph of that text
    # to its shape, and nothing in the output said WHICH glyph a piece of ink was: a letter
    # group carries its index among letters, a mark path carries none at all. So each object
    # gets `data-at`, the code-point offset it draws.
    #
    # The letters here come from the UTHMANI spelling and the offsets from KFGQPC, and the two
    # do not always agree -- ٱلۡأٓخِرِ is 9 code points where ٱلْـَٔاخِرِ is 11, and one word in
    # six decomposes differently. `align_to_qpc` pairs the two sequences; a letter it cannot
    # pair is stamped with nothing rather than a guess, because a wrong offset claims a link to
    # the wrong shape, which is the one thing this mapping exists to be right about.
    qpc = word["attrs"].get("data-qpc") if isinstance(word, dict) else None
    at_of = dict(enumerate(L.align_to_qpc(letters, qpc))) if qpc else {}
    skip = set()
    for li, l in enumerate(letters):
        if li in skip:
            continue
        ri = ri_of.get(li)
        if ri in unsplit:
            span = unsplit[ri]
            text = "".join(letters[j].get("src", letters[j]["ch"]) for j in span)
            # A run the cutter could not separate is emitted as ONE group covering several
            # characters, so it carries all of their offsets. Stamping only the first would
            # read as "these characters have no ink", when what is true is that their ink is
            # here and not yet divided -- a different thing, and the audit counts it apart.
            ats = [at_of[j]["at"] for j in span if at_of.get(j)]
            out.append('<g class="letter" data-text="%s" data-index="%d" data-run="%d" '
                       'data-unsplit="1"%s>'
                       % (text, span[0], ri,
                          ' data-at="%s"' % " ".join(str(x) for x in ats) if ats else ""))
            for j in span:
                out += groups[j]
                out += _marks_at([m["raw"] for m in per[j]], at_of.get(j))
                skip.add(j)
            out.append("</g>")
            continue
        g = at_of.get(li)
        out.append('<g class="letter" data-text="%s" data-index="%d" data-run="%s" data-src="%s" '
                   'data-conf="%.2f"%s>'
                   % (l.get("src", l["ch"]), li, "" if ri is None else ri, src[li], conf[li],
                      ' data-at="%d"' % g["at"] if g else ""))
        out += groups[li]
        out += _marks_at([m["raw"] for m in per[li]], g)
        out.append("</g>")
    out += [m["raw"] for m in word_level]
    out += [p["raw"] for p in leftovers]
    if leftovers:
        notes.append("leftover-paths:%d" % len(leftovers))
    return "".join(_stamp_word(out, qpc)), notes



_ALIGN = {}


def _aligned(word):
    """`align_runs`, once per word per page.

    The batching prepass needs the same run decomposition `emit_word` is about to build, and
    walking it twice would double the cost it is meant to save. Keyed by wid; cleared per page
    so nothing survives into the next one.
    """
    k = word["wid"]
    if k not in _ALIGN:
        _ALIGN[k] = align_runs(word)
    return _ALIGN[k]


def _model_runs(words, rec):
    """Exactly the runs `emit_word` will hand to the model: (polys, n, letters) for each.

    Derived by walking the same `_aligned` decomposition and applying the same record test --
    mode "model", a usable record -- rather than a second list that could rot apart from it.
    A run this misses is not a defect, only a run answered singly, so the test can afford to
    be conservative where the emitter's conditions are subtle.
    """
    out = []
    for w in words:
        wrec = rec["words"].get(w["wid"])
        if _word_blocked(wrec):
            continue
        letters, runs = _aligned(w)
        if letters is None or runs is None:
            continue
        run_recs = {tuple(r["letters"]): r for r in (wrec or {}).get("runs", [])}
        for lig, idx in runs:
            r = run_recs.get(tuple(idx))
            if len(idx) < 2 or not r or r.get("mode") != "model":
                continue
            bodies = [p for p in lig["paths"] if p["kind"] == "body"]
            rp = [poly for p in bodies for poly in L.flatten(p["d"])]
            if rp:
                out.append((rp, len(idx), [letters[i]["ch"] for i in idx]))
    return out


def emit_page(page, out_dir=L.LETTERS_SVG):
    words, s = L.read_words(page)
    cuts_path = os.path.join(L.CUTS_DIR, "%03d.json" % page)
    rec = json.load(open(cuts_path, encoding="utf-8")) if os.path.exists(cuts_path) else {"words": {}}
    global _MODEL, _MODEL_PATH, _PAGE
    _MODEL_PATH, _PAGE = rec.get("model"), page
    _ALIGN.clear()
    from tools import letter_model as LM
    if LM._BATCH_MAX:
        if _MODEL is None:
            import torch
            torch.set_num_threads(1)
            _MODEL = LM.load_model(_MODEL_PATH)
        LM._BATCH.clear()                      # one page's answers, never carried onward
        LM.prefill(_MODEL, _model_runs(words, rec))
    pieces = []
    pos = 0
    notes = {}
    for w in sorted(words, key=lambda w: w["span"][0]):
        a, b = w["span"]
        pieces.append(s[pos:a])
        inner, wn = emit_word(w, rec["words"].get(w["wid"]))
        if inner is None:
            # Untouched -- except that its MARKS can still be linked: their offset never
            # depended on the cut, and every forced pairing in the mushaf is in one of these.
            raw = s[a:b]
            got = stamp_unsplit_marks(raw, w["attrs"].get("data-qpc") or "")
            pieces.append(got if got is not None else raw)
        else:
            pieces.append(w["open"] + inner + "</g>")
        if wn:
            notes[w["wid"]] = wn
        pos = b
    pieces.append(s[pos:])
    text = "".join(pieces).replace('data-decomposition="word"', 'data-decomposition="letter"', 1)
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "%03d.svg" % page), "w", encoding="utf-8") as f:
        f.write(text)
    with open(os.path.join(out_dir, "%03d.notes.json" % page), "w", encoding="utf-8") as f:
        json.dump(notes, f, ensure_ascii=False)
    return notes


def _one(page):
    t = time.time()
    notes = emit_page(page)
    unsplit = sum(1 for v in notes.values() for x in v if x.startswith(("run-unsplit", "word-unsplit")))
    marks = sum(1 for v in notes.values() for x in v if x.startswith("mark-"))
    bad = collections.Counter(x.split(":")[0] for v in notes.values() for x in v
                              if x.startswith(COPY_BAD))
    return page, unsplit, marks, round(time.time() - t, 1), bad


# A copy the cut build recorded but the emit could not draw as recorded. Each was only a line in
# notes.json; the totals are now printed at the end of every emit (audit 2026-10-07).
COPY_BAD = ("copy-stale", "copy-unapplied", "copy-unrealised")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("first", type=int)
    ap.add_argument("last", type=int, nargs="?")
    ap.add_argument("--jobs", type=int, default=32)
    a = ap.parse_args()
    pages = range(a.first, (a.last or a.first) + 1)
    tu = tm = 0
    bad = collections.Counter()
    bad_pages = collections.defaultdict(set)
    with ProcessPoolExecutor(min(a.jobs, len(pages))) as ex:
        for page, unsplit, marks, secs, b in ex.map(_one, pages):
            print("p%03d unsplit-runs %3d mark-notes %3d  %ss" % (page, unsplit, marks, secs), flush=True)
            tu += unsplit
            tm += marks
            bad.update(b)
            for k in b:
                bad_pages[k].add(page)
    print("TOTAL unsplit-runs %d mark-notes %d" % (tu, tm))
    print("COPIES not drawn as recorded: " + ", ".join(
        "%s %d (%d pages)" % (k, bad[k], len(bad_pages[k])) for k in COPY_BAD))
    if bad["copy-stale"] or bad["copy-unapplied"]:
        print("WARNING: %d copies stale or unapplied -- the model's ink shipped where the record "
              "says copied (a source re-cut since the cut build?)"
              % (bad["copy-stale"] + bad["copy-unapplied"]), file=sys.stderr)


if __name__ == "__main__":
    main()
