#!/usr/bin/env python3
"""The defects a person can see in a letter at a glance, made countable.

    python3 tools/audit_letter_geometry.py 1 604 --jobs 32
    python3 tools/audit_letter_geometry.py --norms 1 604 --jobs 32   # rebuild the family table
    python3 tools/audit_letter_geometry.py 53 --list                 # one page, every flag
    python3 tools/audit_letter_geometry.py 1 604 --json docs/defects/letter_geometry.json

Abdullah listed six of them on 2026-09-16, each one something he can spot by eye:

  1. a letter that starts further right than the letter after it       -> `reversal`
  2. dots on the wrong side of the letter holding them                 -> `dot-side`
  3. dots far from the letter holding them                             -> `mark-orphan`
  3b. a mark nearer another letter IN ITS OWN COLUMN (the y axis)       -> `mark-band`
  3c. two letters of one run drawn one ABOVE the other (a CENSUS, not a fault) -> `stacked`
  4. diacritics far from the letter holding them                       -> `mark-orphan`
  5. a letter too small for what it is (width excluding its marks)     -> `size`
  6. a letter whose path has far more or fewer nodes than its family   -> `nodes`

They are not all the same KIND of statement, and the tool says which is which rather than
reporting one number. That distinction is the whole value: a proof can be acted on, a prior
can only be ranked.

  PROOF     `dot-side`. A ب is drawn with its dot BELOW and a ت with its dots above -- that is
            what the letters are, not a threshold anyone chose, and `letters_lib.DOTS` has
            carried the side ('a'/'b') all along without anything reading it. A dot whose
            centre is outside its own letter's body box on the wrong side is wrong. A dot
            INSIDE the box is not judged: for a tall letter like ف the box spans both sides,
            so the question has no answer there and silence is the honest reply.

            What it proves is that SOMETHING is wrong here, not WHICH thing. It can be the
            dot -- filed under the neighbour that also wants a dot, which is the case the
            emitter now settles -- or it can be the letter's BODY, cut down to a sliver that
            ends up sitting on the wrong side of its own dots. Of the 167 left after the
            emitter fix, 112 carry a `size` or `mark-orphan` flag on the same letter, which is
            the second kind. The check does not choose between them and should not.

  COMPARATIVE  `mark-orphan`. Not "farther than X units" -- a threshold on a distance that has
            no empty band (97.5% of marks have zero horizontal gap to their letter and the
            tail decays smoothly to 32u). The test is that ANOTHER letter of the same word is
            horizontally closer to the mark than the letter holding it. That is a comparison,
            so it needs no constant, and it names the letter the mark probably belongs to.

  PRIOR     `reversal`, `size`, `nodes`. Each is a ratio against what the same letter, or the
            same letter PAIR, measures everywhere else in the mushaf -- median and MAD, never
            mean and standard deviation, because a kashida stretches an instance arbitrarily
            and a standard deviation is dragged twice as hard as a mean. None of the three has
            an empty band, so none is a proof; they are ranked, and the rank is the output.

Why `reversal` has to be family-relative: in reading order each letter sits to the left of the
one before it, so its right edge should be further left. It is NOT always -- ل before ج or ح
sweeps back over the top, and لج measures a median of +4.56u the "wrong" way over 240 runs. A
global rule would call every one of them a defect. Against its own pair family, خَيۡرٖ on p54
scores z=5.6 and the 1,200 other ير runs do not.

Why `size` tests width, height and area separately: they catch different defects and Abdullah
named one of each. The س of كَسَبَتۡ (p53) is 0.36x the usual WIDTH while its height is
unremarkable; the second ل of ٱلۡمُلۡكَ (p53) is 0.19x the usual HEIGHT while its width is
0.70x. Marks are never included -- a letter's size is its body ink.
"""
import argparse
import collections
import json
import os
import re
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import letters_lib as L          # noqa: E402

NORMS = os.path.join(L.ROOT, ".cache", "letters",
                     "geometry_norms" + ("-" + L.BUILD_TAG if L.BUILD_TAG else "") + ".json")
MIN_N = 20              # a family smaller than this says nothing about one of its members
Z = 6.0                 # deviations (MAD-scaled) before a prior is worth a person's time
# QSVG_REVFORM (default 0 = off, byte-identical). `reversal` keys its pair family by the two letters'
# FORMS as well as their characters (pair|form_a|form_b, falling back to pair|form_b, then any-letter|b|form_b, then the pair).
# The pair family mixes shapes: a FINAL ع/غ sweeps its bowl back under the letter before it, so its right
# edge sits right of a tooth's (adopt22, بع: medial median -2.9u over 680, final +2.1u over 93; يع -3.0/+1.5;
# مع -6.1/0.0), and every correct final ع read as a reversal against a medial-dominated family (flags22
# reversal cluster, 2026-11-06: 218 of 301 runs, 13 of his 18 cut runs). QSVG_REVFORM_Q (default 0 = off):
# also require the reach to pass this quantile of its own family where the family has >= REVFORM_QN
# members -- the stacked ligatures (م/ف over ح/ج/خ) are a second mode of ~10% inside one form family.
REVFORM = os.environ.get("QSVG_REVFORM", "0") == "1"
REVFORM_Q = float(os.environ.get("QSVG_REVFORM_Q", "0") or 0)
REVFORM_QN = int(os.environ.get("QSVG_REVFORM_QN", "30"))
# `size` deliberately does NOT use a z-score, and both directions of that decision were
# measured on 2026-09-16 over 323,407 letters:
#
#   A z alone is dominated by how TIGHT a family happens to be. `ر|only` is 6.96u wide with
#   almost no spread, so a 6.59u one -- 0.95x, a difference nobody can see -- scores -6.4 and
#   outranks everything real.
#
#   A z alone also MISSES the defect, which is the worse half. A seen stretches with the line,
#   so the س|middle family's MAD is set by kashidas; the 0.25x seen of كَسَبَتۡ that Abdullah
#   pointed at scores only -2.9, and the 0.19x lam of ٱلۡمُلۡكَ only -5.9. Any z threshold that
#   admits those admits thousands of five-percent nothings with it.
#
# The RATIO to the family's own median is already self-normalising -- "a third the usual size
# for this letter in this form" needs no spread estimate -- and its distribution has a knee:
# 2,554 letters at 0.30, 3,038 at 0.35, then 5,252 at 0.50 and 8,261 at 0.55. The floor sits
# in the slow stretch, which is 0.94% of letters and both of the cases he named.
SIZE_RATIO = 0.35
# The same test on the OTHER side. When letter A takes ink from letter B, B measures small and
# flags while A -- the letter actually holding the wrong ink -- does not, so the one-sided test
# reports the victim and hides the thief. Found 2026-09-18 on مُسۡتَهۡزِءُونَ p3, where the ت
# measures 16.5u against a family median of 7.0 and spans the whole seen: no row fired.
# This is the same repair the MARK size test already had ("both found by making the mark-size
# test two-sided"); it was never carried across to letters.
# Off unless QSVG_SIZE_BIG names a ratio, so every figure measured before today still stands.
SIZE_BIG = float(os.environ.get("QSVG_SIZE_BIG", "0") or 0)
# `swallowed` -- see the check itself for why it takes two signals and what each threshold is
# worth. ON since 2026-09-23: Abdullah picked مُسۡتَهۡزِءُونَ p3 out by eye and this is the only
# check that names it (ت spans 100% of the seen beside it and is 2.81x its own family's middle).
# QSVG_SWALLOW=0 reverts to the figures every earlier measurement in CLAUDE.md was taken under.
SWALLOW = os.environ.get("QSVG_SWALLOW", "1") not in ("0", "", "no")
# `mark-band` -- the y-axis proof. On by default; QSVG_BAND=0 reverts to the figures
# every earlier measurement in CLAUDE.md was taken under.
# Default OFF: measured over 604 pages it fires 12,212 times and its "nearer" column is
# led by ى, ك and ا -- tall stems and sweeping tails that pass close to any mark legitimately.
# It ranks (its top 400 is 5x enriched for the known transposed pairs) but it does not decide,
# and every figure in CLAUDE.md was measured without it. QSVG_BAND=1 turns it on.
BAND = os.environ.get("QSVG_BAND", "0") not in ("0", "", "no")
SWALLOW_COV = float(os.environ.get("QSVG_SWALLOW_COV", "0.9"))
SWALLOW_BIG = float(os.environ.get("QSVG_SWALLOW_BIG", "1.5"))
# `stacked` -- see the check. The thresholds are the two measured populations, not a
# preference: of 8,045 pairs at cov >= 0.9, yfrac runs 0.083 at Q1 and 0.236 at the median.
# REFUTED as a defect list 2026-09-23, kept as a census. On the 21 runs inside its own fix
# plan for which Abdullah's per-letter ownership exists, the UNFIXED build already matches his
# hand at median IoU 0.960 with not one letter taking the wrong ink. Stacking is the normal
# shape of a ح-body pair -- the tooth sits above the bowl -- so the check measures the family,
# not a fault in it. Off by default; QSVG_STACK=1 prints the census.
STACK = os.environ.get("QSVG_STACK", "0") not in ("0", "", "no")
STACK_COV = float(os.environ.get("QSVG_STACK_COV", "0.9"))
STACK_Y = float(os.environ.get("QSVG_STACK_Y", "0.15"))
# `chain` -- reading order as a WALK OF THE PIECE CHAIN (tools/letter_chain.py). Default OFF; off,
# this tool's output is byte-identical to what it was before the switch existed. Proposed
# 2026-10-05 as the at-cause form of `audit_rotation`'s ordering proof: rotation compares letter
# CENTRES, and in a stacked pair named along its chain (ل the stem, ح the bowl under it) the
# bowl's centre lies RIGHT of the stem's, so rotation fires on the correct naming. The chain asks
# which piece touches which instead, and only where that is decidable: a solid of two pieces is
# unsettled and never fires, nor does a solid whose contacts are not a path.
CHAIN = os.environ.get("QSVG_CHAIN", "0") not in ("0", "", "no")
CHAIN_Z = 12
NODE_LO, NODE_HI = 0.5, 2.0
RAGGED = float(os.environ.get("QSVG_RAGGED", 4.0))   # nodes per unit of body ink; see check 7
DOT_LABELS = {"dot", "two-dots", "three-dots"}
_LETTER = re.compile(r'<g class="letter"([^>]*)>(.*?)</g>', re.S)
_PATH = re.compile(r'<path ([^>]*?)/>', re.S)
_SIDE = {ch: v[1] for ch, v in L.DOTS.items()}          # 'a' above the letter, 'b' below it
_DOTLAB = {ch: v[0] for ch, v in L.DOTS.items()}


# ---------------------------------------------------------------- the page as geometry
def letters_of_page(page, keep_polys=False):
    """[{page,wid,ch,idx,run,form,bb,area,nodes,marks}…] — every emitted letter with body ink."""
    try:
        words, _ = L.read_words(page, svg_dir=L.LETTERS_SVG)
    except FileNotFoundError:
        return []
    out = []
    for w in words:
        for m in _LETTER.finditer(w["inner"]):
            at = L.parse_attrs(m.group(1))
            if at.get("data-unsplit") == "1":
                continue                        # a run the cutter could not divide: no letters
            body, marks = [], []
            for p in _PATH.findall(m.group(2)):
                pa = L.parse_attrs(p)
                if pa.get("d"):
                    (body if pa.get("data-kind") == "body" else marks).append(pa)
            polys = [q for pa in body for q in L.flatten(pa["d"])]
            if not polys:
                continue
            extra = {"polys": polys} if keep_polys else {}
            out.append({
                "page": page, "wid": w["wid"], "ch": at.get("data-text", ""),
                "idx": int(at.get("data-index", -1)), "run": at.get("data-run", ""),
                "bb": L.bbox(polys),
                "area": sum(L.area(pa["d"]) for pa in body),
                "nodes": sum(len(sub) for pa in body for sub in L.parse_d(pa["d"])),
                "marks": [{"lab": pa.get("data-mark"), "at": pa.get("data-at"),
                           "bb": L.bbox(L.flatten(pa["d"]))} for pa in marks],
                **extra,
            })
    _stamp_forms(out)
    return out


def _stamp_forms(rows):
    """Each letter's place in its run — a ل first in a run is a different shape from a ل last."""
    by = collections.defaultdict(list)
    for r in rows:
        by[(r["wid"], r["run"])].append(r)
    for rs in by.values():
        rs.sort(key=lambda r: r["idx"])
        for i, r in enumerate(rs):
            r["form"] = ("only" if len(rs) == 1 else "first" if i == 0
                         else "last" if i == len(rs) - 1 else "middle")


def _gap(a0, a1, b0, b1):
    """The clear distance between two intervals, 0 when they overlap."""
    return b0 - a1 if a1 < b0 else (a0 - b1 if b1 < a0 else 0.0)


def _spans(polys, cx):
    """The y intervals where the vertical line x=cx is INSIDE this letter's ink.

    A scanline, not a bounding box. The box is what makes `mark-orphan` blind to a horizontal
    mis-cut: two letters parted by a horizontal chord have boxes that overlap in x almost
    entirely, so every x-only test reads them as one column of ink. Crossings of the actual
    contour say where the ink is in y at that exact column, which is the question a mark asks.
    """
    ys = []
    for poly in polys:
        n = len(poly)
        for i in range(n):
            x0, y0 = poly[i]
            x1, y1 = poly[(i + 1) % n]
            if (x0 <= cx < x1) or (x1 <= cx < x0):
                ys.append(y0 + (y1 - y0) * (cx - x0) / (x1 - x0))
    ys.sort()
    return [(ys[i], ys[i + 1]) for i in range(0, len(ys) - 1, 2)]


def _ygap(spans, cy):
    """Clear vertical distance from cy to this letter's ink in one column; 0 when inside."""
    if not spans:
        return None
    return min(0.0 if a <= cy <= b else (a - cy if cy < a else cy - b) for a, b in spans)


# ---------------------------------------------------------------- what each family measures
def build_norms(pages, jobs):
    """Median and MAD per letter family and per adjacent-pair family, over the whole mushaf.

    Median and MAD throughout. A mean would be dragged by every stretched instance and a
    standard deviation twice as hard, which makes a z-score the wrong instrument for exactly
    the question it looks built for.
    """
    size = collections.defaultdict(lambda: ([], [], [], []))     # w, h, area, nodes
    pair = collections.defaultdict(list)
    pairf = collections.defaultdict(list)       # QSVG_REVFORM only
    with ProcessPoolExecutor(min(jobs, len(pages))) as ex:
        for rows in ex.map(letters_of_page, pages):
            for r in rows:
                x0, y0, x1, y1 = r["bb"]
                w, h, a, n = size[r["ch"] + "|" + r["form"]]
                w.append(x1 - x0)
                h.append(y1 - y0)
                a.append(r["area"])
                n.append(float(r["nodes"]))
            by = collections.defaultdict(list)
            for r in rows:
                by[(r["wid"], r["run"])].append(r)
            for rs in by.values():
                rs.sort(key=lambda r: r["idx"])
                for i in range(len(rs) - 1):
                    pair[rs[i]["ch"] + rs[i + 1]["ch"]].append(rs[i + 1]["bb"][2] - rs[i]["bb"][2])
                    if REVFORM:
                        pk, dv = rs[i]["ch"] + rs[i + 1]["ch"], rs[i + 1]["bb"][2] - rs[i]["bb"][2]
                        pairf[pk + "|" + rs[i]["form"] + "|" + rs[i + 1]["form"]].append(dv)
                        pairf[pk + "||" + rs[i + 1]["form"]].append(dv)
                        pairf["*" + rs[i + 1]["ch"] + "||" + rs[i + 1]["form"]].append(dv)

    def stat(v):
        arr = np.asarray(v, dtype=float)
        med = float(np.median(arr))
        return {"median": med, "mad": float(np.median(np.abs(arr - med))), "n": len(arr)}

    out = {"size": {}, "pair": {}}
    for k, (w, h, a, n) in size.items():
        if len(w) < MIN_N:
            continue
        out["size"][k] = {"w": stat(w), "h": stat(h), "area": stat(a), "nodes": stat(n)}
    for k, v in pair.items():
        if len(v) >= MIN_N:
            out["pair"][k] = stat(v)
    if REVFORM:
        out["pairf"] = {}
        for k, v in pairf.items():
            if len(v) >= MIN_N:
                out["pairf"][k] = dict(stat(v), q={str(q): float(np.quantile(np.asarray(v, dtype=float), q))
                                                   for q in (0.9, 0.95, 0.97, 0.98, 0.99)})
    os.makedirs(os.path.dirname(NORMS), exist_ok=True)
    json.dump(out, open(NORMS, "w", encoding="utf-8"), ensure_ascii=False)
    return out


_NORMS = None


def norms():
    global _NORMS
    if _NORMS is None:
        _NORMS = (json.load(open(NORMS, encoding="utf-8"))
                  if os.path.exists(NORMS) else {"size": {}, "pair": {}})
        if REVFORM and _NORMS.get("size") and "pairf" not in _NORMS:
            sys.stderr.write("audit_letter_geometry: QSVG_REVFORM=1 but %s has no form-keyed pair table; "
                             "reversal falls back to the pair family (rebuild with --norms)\n" % NORMS)
    return _NORMS


def _z(value, ent):
    """Deviations from the family median, MAD-scaled. None where the family cannot say."""
    if not ent or ent["n"] < MIN_N:
        return None
    mad = ent["mad"] * 1.4826
    if mad < 1e-9:
        return None
    return (value - ent["median"]) / mad


# ---------------------------------------------------------------- the five checks
def check_page(page):
    """(page, {check: count}, [flag…]) — every flag on one page, ranked within the page."""
    rows = letters_of_page(page, keep_polys=BAND or CHAIN)
    N = norms()
    flags = []

    def add(check, r, why, score, **extra):
        flags.append(dict(page=page, wid=r["wid"], idx=r["idx"], ch=r["ch"],
                          check=check, why=why, score=round(float(score), 2), **extra))

    byword = collections.defaultdict(list)
    for r in rows:
        byword[r["wid"]].append(r)

    for wid, rs in byword.items():
        for r in rs:
            x0, y0, x1, y1 = r["bb"]

            # --- 2. dots on the wrong side of their own letter (PROOF)
            want = _SIDE.get(r["ch"])
            for m in r["marks"]:
                if not want or m["lab"] not in DOT_LABELS:
                    continue
                cy = (m["bb"][1] + m["bb"][3]) / 2
                # y is UP in page-path space: above the letter is a LARGER y
                if want == "a" and cy < y0:
                    side, far = "below", y0 - cy
                elif want == "b" and cy > y1:
                    side, far = "above", cy - y1
                else:
                    continue                    # right side, or inside the box and unjudgeable
                owner = [o["ch"] for o in rs if o is not r
                         and _DOTLAB.get(o["ch"]) == m["lab"]
                         and ((_SIDE[o["ch"]] == "a" and cy > o["bb"][3])
                              or (_SIDE[o["ch"]] == "b" and cy < o["bb"][1]))]
                add("dot-side", r, "%s drawn %s it, %.1fu clear%s"
                    % (m["lab"], side, far, " — fits %s" % "".join(owner) if owner else ""),
                    far, mark=m["lab"], candidates="".join(owner))

            # --- 3+4. a mark whose own letter is not the nearest (COMPARATIVE)
            for m in r["marks"]:
                mx0, _, mx1, _ = m["bb"]
                own = _gap(mx0, mx1, x0, x1)
                if own == 0:
                    continue                    # over its own letter: nothing to compare
                best, bg = None, own
                for o in rs:
                    if o is r:
                        continue
                    g = _gap(mx0, mx1, o["bb"][0], o["bb"][2])
                    if g < bg:
                        bg, best = g, o
                if best is not None:
                    add("mark-orphan", r, "%s sits %.1fu from %s but %.1fu from %s"
                        % (m["lab"], own, r["ch"], bg, best["ch"]), own - bg,
                        mark=m["lab"], nearer=best["ch"], nearer_idx=best["idx"],
                        kind="dots" if m["lab"] in DOT_LABELS else "haraka")

            # --- 8. a mark whose own letter is not the nearest IN ITS OWN COLUMN
            #
            # `mark-orphan` above measures the gap in x and nothing else, which is right for
            # ASSIGNMENT -- a haraka is drawn above or below its letter, so the vertical gap is
            # set by the mark's own stacking and says nothing about whose it is (measured
            # 2026-09-19: matching on x alone was worth -1,558 flags). But as a DETECTOR it
            # leaves the y axis unwatched, and a pair of letters parted by a HORIZONTAL chord
            # is invisible to every x-only test: their boxes overlap in x almost entirely, so
            # the midpoints read in the right order and every mark measures a 0.0u gap to both.
            #
            # p4 2:20:3 يَخۡطَفُ is the case Abdullah found by eye. Zero flags of 12,033. Its ي
            # and خ are stacked, not sequential -- the ي holds y 232.7-237.0 and the خ holds
            # 228.5-233.0 across the same columns -- and the only thing that says so is where
            # the marks sit: the خ's dot is 3.29u above its own letter's ink at its own column
            # and 2.90u above the ي's.
            #
            # Comparative, like `mark-orphan`, and for the same reason: no constant. It asks
            # whether another letter of the same word draws ink VERTICALLY nearer to the mark
            # in the mark's own column -- a scanline of the real contour, never a bounding box,
            # because the box is what made the defect invisible in the first place.
            #
            # NOT a proof. Measured over pages 1-20: 328 of 12,698 marks (2.6%), and the
            # difference decays smoothly (median 1.15u, p90 5.48u, p99 11.7u) with no empty
            # band anywhere. It is a ranked queue. Its top is visibly enriched for the ح-body
            # transposition -- 2:32:12 on p6 is in `docs/defects/lh_transposed.json` -- which
            # is what a y-axis check should find and an x-axis one cannot.
            if BAND:
                for m in r["marks"]:
                    mx0, my0, mx1, my1 = m["bb"]
                    cx, cy = (mx0 + mx1) / 2, (my0 + my1) / 2
                    own = _ygap(_spans(r.get("polys", []), cx), cy)
                    if own is None:
                        continue        # its own letter draws nothing here: mark-orphan's case
                    best, bo = None, None
                    for o in rs:
                        if o is r:
                            continue
                        g = _ygap(_spans(o.get("polys", []), cx), cy)
                        if g is not None and (best is None or g < best):
                            best, bo = g, o
                    if bo is not None and best < own:
                        add("mark-band", r,
                            "%s stands %.1fu above %s's ink in its own column but %.1fu above "
                            "%s's" % (m["lab"], own, r["ch"], best, bo["ch"]), own - best,
                            mark=m["lab"], nearer=bo["ch"], nearer_idx=bo["idx"],
                            own_gap=round(own, 2), near_gap=round(best, 2),
                            kind="dots" if m["lab"] in DOT_LABELS else "haraka")

            # --- 5. a letter the wrong size for what it is (PRIOR)
            ent = N["size"].get(r["ch"] + "|" + r["form"])
            if ent:
                worst = None
                for key, value, name in (("w", x1 - x0, "width"), ("h", y1 - y0, "height"),
                                         ("area", r["area"], "area")):
                    med = ent[key]["median"]
                    if med <= 1e-6 or ent[key]["n"] < MIN_N:
                        continue
                    ratio = value / med
                    if ratio > SIZE_RATIO:
                        continue
                    if worst is None or ratio < worst[0]:
                        worst = (ratio, name, value, med)
                if SIZE_BIG:
                    over = None
                    for key, value, name in (("w", x1 - x0, "width"),
                                             ("h", y1 - y0, "height"),
                                             ("area", r["area"], "area")):
                        med = ent[key]["median"]
                        if med <= 1e-6 or ent[key]["n"] < MIN_N:
                            continue
                        ratio = value / med
                        if ratio < SIZE_BIG:
                            continue
                        if over is None or ratio > over[0]:
                            over = (ratio, name, value, med)
                    if over:
                        ratio, name, value, med = over
                        add("size-big", r, "%s %.2f is %.2fx the usual %.2f (%s)"
                            % (name, value, ratio, med, r["form"]), ratio,
                            metric=name, ratio=round(ratio, 3))

                if worst:
                    ratio, name, value, med = worst
                    # ranked by how small it actually is, not by how tight its family happens
                    # to be -- the ratio is what a person sees
                    add("size", r, "%s %.2f is %.2fx the usual %.2f (%s)"
                        % (name, value, ratio, med, r["form"]), 1.0 / max(ratio, 1e-3),
                        metric=name, ratio=round(ratio, 3))

                # --- 6. a path with a node count unlike its family (PRIOR)
                med = ent["nodes"]["median"]
                z = _z(float(r["nodes"]), ent["nodes"])
                ratio = r["nodes"] / med if med > 0 else 1.0
                if z is not None and abs(z) >= Z and not (NODE_LO < ratio < NODE_HI):
                    add("nodes", r, "%d nodes against the usual %.0f (%s)"
                        % (r["nodes"], med, r["form"]),
                        max(ratio, 1.0 / max(ratio, 1e-3)), nodes=r["nodes"],
                        ratio=round(ratio, 2))

                # --- 7. a boundary made of many short segments around almost no ink (PRIOR)
                #
                # Nodes per unit of body ink.  A letter the artwork drew whole is a smooth bowl:
                # few nodes, much ink.  A fragment left behind when the cutter's chord ran
                # through the middle of a letter is the opposite -- a ragged outline around
                # nearly nothing.  Family-INdependent on purpose: it asks how the boundary was
                # made, not how big the letter is, so it fires where `size` cannot (113:4:3's
                # thaa is 37 nodes on 3.87 units and no size check touches it).
                #
                # Measured over 323,385 letters with body ink, all 604 pages:
                #   median 1.43 | p90 2.17 | p99 3.51 | p99.5 5.02 | p99.9 12.77 | max 482.7
                # Smooth at every cut -- NO empty band, so this is a ranked queue and not a
                # proof.  RAGGED=4 sits inside the tail (2,400 letters, 2,138 words).
                if r["area"] > 0:
                    ragged = r["nodes"] / r["area"]
                    if ragged >= RAGGED:
                        add("ragged", r, "%d nodes around %.2f units of ink (%.1f per unit; "
                            "a %s draws %.1f)" % (r["nodes"], r["area"], ragged, r["ch"],
                                                  ent["nodes"]["median"] / max(ent["area"]["median"], 1e-3)),
                            ragged, nodes=r["nodes"], ratio=round(ragged, 2))

        # --- 1. reading order broken for a pair (PRIOR, family-relative)
        by_run = collections.defaultdict(list)
        for r in rs:
            by_run[r["run"]].append(r)
        for run in by_run.values():
            run.sort(key=lambda r: r["idx"])
            for i in range(len(run) - 1):
                a, b = run[i], run[i + 1]
                d = b["bb"][2] - a["bb"][2]
                ent = N["pair"].get(a["ch"] + b["ch"])
                if REVFORM:
                    pf = N.get("pairf") or {}
                    for fk in (a["ch"] + b["ch"] + "|" + a.get("form", "") + "|" + b.get("form", ""),
                               a["ch"] + b["ch"] + "||" + b.get("form", ""),
                               "*" + b["ch"] + "||" + b.get("form", "")):
                        if pf.get(fk) and pf[fk]["n"] >= MIN_N:
                            ent = pf[fk]
                            break
                z = _z(d, ent)
                if (REVFORM and REVFORM_Q and z is not None and ent.get("q") and ent["n"] >= REVFORM_QN
                        and d <= ent["q"].get(str(REVFORM_Q), float("-inf"))):
                    z = None                # a reach this family draws in more than 1-Q of its runs
                # only a reach to the RIGHT is a reversal; the mirror outlier is a wide gap,
                # which is a different defect and not what was asked for
                if z is not None and z >= Z and d > 0:
                    add("reversal", b, "%s reaches %.1fu right of %s, where %s%s usually sits "
                        "%.1fu left" % (b["ch"], d, a["ch"], a["ch"], b["ch"],
                                        -ent["median"]),
                        z, after=a["ch"], after_idx=a["idx"])

                # --- 9. two letters of one run drawn STACKED, not sequential (PROOF-class)
                #
                # This is the check p4 2:20:3 يَخۡطَفُ needed. Its ي and خ are parted by a
                # chord 89.6 degrees off vertical: the ي holds y 232.7-237.0 and the خ holds
                # 228.5-233.0 across the SAME columns. Letters of one run are drawn ALONG the
                # line -- they interlock in x constantly, which is how the script is written,
                # but one is never drawn on top of the other.
                #
                # Two numbers from the boxes, no family norm and no model:
                #   cov    how much of the narrower letter's x span the other covers
                #   yfrac  how much of the shorter letter's height the two share
                # Stacked means cov high and yfrac near zero. يخ here is cov 1.00, yfrac 0.066.
                #
                # Measured over 165,681 adjacent pairs, all 604 pages. 8,045 pairs reach
                # cov >= 0.9, and among those yfrac is 0.083 at the first quartile and 0.236
                # at the median -- so the stacked ones are a distinct population and not a
                # tail. At yfrac <= 0.15: 2,925 words.
                #
                # VALIDATED against evidence outside it. 397 of the 517 pairs Abdullah's own
                # hand cuts proved transposed (`lh_transposed.json` + `lj_transposed.json`)
                # are in this list -- 76.8% recall, from geometry that knows nothing about
                # letter pairs. Its own census names the same families the bimodality test
                # found: لح 291, يح 213, يخ 166, تخ 153, تح 152, تج 127, يج 125, لج 116,
                # نج 99, نح 96, لخ 80 -- every one a ح-body -- plus لى 756 and فى 105, which
                # are a DIFFERENT shape (a final ى sweeping back under the letter before it)
                # and have not been adjudicated. Report the pair, do not pool them.
                ax0, ay0, ax1, ay1 = a["bb"]
                bx0, by0, bx1, by1 = b["bb"]
                narrow = min(ax1 - ax0, bx1 - bx0)
                short = min(ay1 - ay0, by1 - by0)
                if STACK and narrow > 1e-6 and short > 1e-6:
                    cov = (min(ax1, bx1) - max(ax0, bx0)) / narrow
                    yfrac = (min(ay1, by1) - max(ay0, by0)) / short
                    if cov >= STACK_COV and yfrac <= STACK_Y:
                        hi, lo = (a, b) if ay0 > by0 else (b, a)
                        add("stacked", b, "%s and %s are drawn one above the other, not along "
                            "the line — %s covers %.0f%% of %s in x and they share %.0f%% of "
                            "its height (%s on top)"
                            % (a["ch"], b["ch"], a["ch"] if ax1 - ax0 > bx1 - bx0 else b["ch"],
                               100 * min(cov, 1.0), b["ch"] if ax1 - ax0 > bx1 - bx0 else a["ch"],
                               100 * max(yfrac, 0.0), hi["ch"]),
                            cov - yfrac, pair=a["ch"] + b["ch"], cov=round(cov, 3),
                            yfrac=round(yfrac, 3), above=hi["ch"], after=a["ch"],
                            after_idx=a["idx"], run=str(b["run"]))

                # --- 7. one letter's span SWALLOWING its neighbour's (two signals)
                #
                # Overlap is normal -- interlocking is how the script is written, 25.9% of runs
                # -- so overlap alone says nothing. CONTAINMENT is different: it says one letter
                # spans everything its neighbour has, so the neighbour holds nothing of its own.
                #
                # Containment alone is not enough either. Measured over the mushaf it fires
                # 7,653 times and the commonest pairs are ى|ل, ح|ل, خ|ي -- letters whose form
                # legitimately sweeps back under the one before it. That is the script, not a
                # defect, and the same trap that killed two earlier attempts at this check.
                #
                # So it takes TWO signals, the way a neighbour transfer does: the swallower must
                # also be wider than its OWN family runs. ت spanning a seen is a tooth holding a
                # three-tooth letter; ى spanning a lam is a tail doing what tails do. At 1.5x
                # the sweepers drop out (ى|ل 1,326 -> 43) and 2,639 pairs remain.
                #
                # Found from مُسۡتَهۡزِءُونَ p3, which no row could see: its ت is only 2.35x its
                # median -- under any size threshold that excludes noise -- but it contains 100%
                # of the seen it sits beside.
                if SWALLOW:
                    for one, two in ((a, b), (b, a)):
                        span = two["bb"][2] - two["bb"][0]
                        mine = one["bb"][2] - one["bb"][0]
                        if span <= 1e-6 or mine <= span:
                            continue
                        cov = (min(one["bb"][2], two["bb"][2])
                               - max(one["bb"][0], two["bb"][0])) / span
                        ent = N["size"].get(one["ch"] + "|" + one["form"])
                        if not ent or ent["w"]["n"] < MIN_N or ent["w"]["median"] <= 1e-6:
                            continue
                        swell = mine / ent["w"]["median"]
                        if cov >= SWALLOW_COV and swell >= SWALLOW_BIG:
                            add("swallowed", one,
                                "%s spans %.0f%% of %s beside it, and is %.2fx the usual %s"
                                % (one["ch"], 100 * cov, two["ch"], swell, one["form"]),
                                swell * cov, swallowed=two["ch"], cov=round(cov, 3),
                                ratio=round(swell, 2))

    if CHAIN:
        _chain_flags(rows, add)

    flags.sort(key=lambda f: -f["score"])
    return page, collections.Counter(f["check"] for f in flags), flags


def _chain_flags(rows, add):
    """--- 10. reading order that is not a walk of the run's piece chain (QSVG_CHAIN)."""
    from tools import letter_chain as LC
    by_run = collections.defaultdict(list)
    for r in rows:
        by_run[(r["wid"], r["run"])].append(r)
    for rs in by_run.values():
        if len(rs) < 3:
            continue
        rs.sort(key=lambda r: r["idx"])
        lab, ink, _fr = LC.run_labels([r["polys"] for r in rs], CHAIN_Z)
        ch = LC.chain(lab, ink)
        for s in ch["solids"]:
            if s["status"] != "relabelled":
                continue
            order, want = s["order"], sorted(s["order"])
            k = next(i for i, (x, y) in enumerate(zip(order, want)) if x != y)
            moved = sum(1 for x, y in zip(order, want) if x != y)
            add("chain", rs[want[k]], "reading order is not a walk of the piece chain: from its right "
                "end the chain runs %s" % " ".join(rs[i]["ch"] for i in order), moved,
                order=[rs[i]["idx"] for i in order])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("first", type=int, nargs="?", default=1)
    ap.add_argument("last", type=int, nargs="?")
    ap.add_argument("--jobs", type=int, default=32)
    ap.add_argument("--norms", action="store_true", help="rebuild the family table and stop")
    ap.add_argument("--list", action="store_true", help="print every flag, worst first")
    ap.add_argument("--top", type=int, default=20)
    ap.add_argument("--agree", type=int, metavar="N", default=0,
                    help="list the words where N or more different checks fire")
    ap.add_argument("--json")
    a = ap.parse_args()
    pages = list(range(a.first, (a.last or a.first) + 1))

    if a.norms:
        out = build_norms(pages, a.jobs)
        print("%s: %d letter families, %d pair families (n>=%d)"
              % (NORMS, len(out["size"]), len(out["pair"]), MIN_N))
        return
    if not norms()["size"]:
        print("no family table yet — building it over pages %d-%d" % (pages[0], pages[-1]),
              flush=True)
        global _NORMS
        _NORMS = build_norms(pages, a.jobs)

    tot = collections.Counter()
    allf = []
    with ProcessPoolExecutor(min(a.jobs, len(pages))) as ex:
        for _page, counts, flags in ex.map(check_page, pages):
            tot.update(counts)
            allf += flags
    allf.sort(key=lambda f: -f["score"])

    print("pages %d-%d" % (pages[0], pages[-1]))
    print("  %-14s %8s   %s" % ("check", "flags", "what it is"))
    for k, what in ((("dot-side", "PROOF — the letter says which side its dots go"),
                    ("mark-orphan", "COMPARATIVE — another letter of the word is nearer"),
                    ("mark-band", "COMPARATIVE — another letter is nearer in the mark's column"),
                    ("stacked", "census (QSVG_STACK=1) — stacked pairs; REFUTED as a defect list"),
                    ("swallowed", "two signals — one letter spans its neighbour AND is oversized"),
                    ("reversal", "prior — against this letter pair's own family"),
                    ("size", "prior — width/height/area against this letter's family"),
                    ("nodes", "prior — path node count against this letter's family"),
                    ("ragged", "prior — nodes per unit of ink: a chord-shredded boundary"))
                   + ((("chain", "QSVG_CHAIN — reading order is not a walk of the piece chain"),)
                      if CHAIN else ())):
        print("  %-14s %8s   %s" % (k, "{:,}".format(tot.get(k, 0)), what))

    if a.list or a.top:
        print("\nworst %d:" % min(a.top, len(allf)))
        for f in allf[:a.top]:
            print("  p%-3d %-10s %-2s  %-12s %s" % (f["page"], f["wid"], f["ch"],
                                                    f["check"], f["why"]))
    # Where several checks fire on the same word they are not repeating each other: each looks
    # at a different quantity, and this project's own rule is that a repair needs two signals
    # agreeing. The commonest agreement is `size` with `mark-orphan` (1,933 words), which is one
    # defect wearing two faces -- a letter loses its ink to a neighbour, so it measures small
    # AND its marks now sit over the neighbour. That is the queue to work, not the raw count.
    byword = collections.defaultdict(set)
    for f in allf:
        byword[(f["page"], f["wid"])].add(f["check"])
    agree = collections.Counter(len(v) for v in byword.values())
    print("\n%s words carry a flag; by how many DIFFERENT checks agree:"
          % "{:,}".format(len(byword)))
    for k in sorted(agree):
        print("   %d check%s %8s words" % (k, "s" if k > 1 else " ",
                                           "{:,}".format(agree[k])))
    if a.agree:
        picked = sorted(((len(v), p, w, v) for (p, w), v in byword.items() if len(v) >= a.agree),
                        reverse=True)
        print("\n%s words with %d+ checks:" % ("{:,}".format(len(picked)), a.agree))
        for n, page, wid, v in picked[:a.top]:
            print("   p%-3d %-11s %d: %s" % (page, wid, n, ", ".join(sorted(v))))

    if a.json:
        os.makedirs(os.path.dirname(os.path.abspath(a.json)), exist_ok=True)
        json.dump(allf, open(a.json, "w", encoding="utf-8"), ensure_ascii=False)
        print("\nwrote %s (%s flags)" % (a.json, "{:,}".format(len(allf))))


if __name__ == "__main__":
    main()
