#!/usr/bin/env python3
"""The reviewed benchmark: Abdullah picks a partition, and that is what the scorer is measured on.

    python3 tools/partition_sheet.py --build            # choose the runs, generate the options
    python3 tools/partition_sheet.py --serve            # http://127.0.0.1:8778/?user=abdullah

Every number in docs/LETTER-CUTTING-BRIEF.md §10-11 is measured against the BUILD'S OWN cut
lines. That establishes the candidate generator retains the current solution and says nothing
about whether the current solution is right -- the oracle's 95% ceiling would be reached by
reproducing our decomposition including wherever it is wrong. This sheet is the only instrument
that can tell recovery from correctness, and it is the thing everything else is blocked on.

It asks ONE question per run, and it asks it by picking: several whole partitions over the real
ink, unlabelled and shuffled, with "none of these" always available. Never by drawing -- a
mouse-drawn line carries a tremor that is not an opinion about where the letter ends, measured
and recorded in the memory note behind `docs/defects/cut-by-hand/`. What is wanted here is the
judgement, and the geometry comes from the ink.

"none of these" is asked in two parts, because they are different failures and the distinction
is the whole diagnostic value of the exercise (the reviewer's point, 2026-09-16):

    no acceptable cut, even among the necks  ->  CANDIDATE GENERATION failed
    an acceptable one is there, unoffered    ->  RANKING failed

so the second panel shows every candidate the generator produced, as red chords. Answering "the line
is among the necks" says the DP has something to find; answering "it is not" says no scorer can
help and the generator is what needs work. Getting 65% on the first is the result that stops
Phase 2 from being built on sand.

WHAT IS DRAWN IS THE REAL CUT. The first version of this sheet drew every candidate as a
full-height vertical line, because the valley candidates are x positions. Abdullah asked the
obvious question -- "what if the cut is not vertical?" -- and it is fatal in two ways. The
cutter does not draw a vertical line: it draws a short CHORD across the stroke, typically under
a unit long and often slanted, and the build's own boundary was being rendered as a vertical
line through the MEAN X of that chord, so the sheet was showing something we do not draw. Worse,
had only the build been corrected, it would have appeared as a neat chord beside crude
full-height lines and the benchmark would have been biased toward it by its rendering.

So the candidate set is now `build_letter_variants_page.all_necks` -- real chords, shortest
crossing first, one per place -- and every option, the build's included, is drawn as the chord
it actually is. A valley contributes by naming WHERE, and the neck nearest it supplies the
geometry. That is the same division the whole project runs on: his judgement says which ink is
which letter, the ink supplies the geometry.
"""
import argparse
import math
import collections
import json
import os
import random
import re
import sys
import urllib.parse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import letters_lib as L          # noqa: E402
from tools import valleys as V              # noqa: E402

SHEET = os.environ.get("QSVG_SHEET",
                       os.path.join(L.ROOT, ".cache", "partition", "sheet.json"))
VERDICTS = os.environ.get("QSVG_VERDICTS",
                          os.path.join(L.ROOT, "docs", "defects", "partition_verdicts.jsonl"))
# QSVG_SHEET_LETTERS restricts the sheet to runs containing one of these letters, so a family
# suspected of a SYSTEMATIC error can be asked about on its own. A family-relative prior cannot
# see such an error -- the median moves with it -- so the only way to test one is to ask outside
# the build. Keep the answers in their own QSVG_VERDICTS file: they are a different question
# from the benchmark sheet and must not be pooled with it.
LETTERS = set(os.environ.get("QSVG_SHEET_LETTERS", ""))
GEO = os.path.join(L.ROOT, "docs", "defects", "letter_geometry.json")

Z = 12             # raster resolution for the neck finder
NECKS = 14         # chords offered per run, raised for runs with more joints to find
# The sweep for a cut's angle, degrees off vertical: from, to, step. Widened from +/-40 on
# 2026-09-19 because the bound was CENSORING the answers: of the 306 cuts Abdullah has chosen,
# **29 sit at exactly 40.0** -- 9.5% of them pinned to the boundary, their true angle unknown
# and only known to be at least 40. Coverage of the (censored) distribution: +/-40 87.6%,
# +/-50 94.1%, +/-60 94.8%, +/-80 96.7% -- almost the whole gain is in the first step out.
#
# Not widened further, on the measurement `best_angle` already records: a cut is the narrowest
# crossing ACROSS the writing, and sweeping ANY direction is the wrong target -- the necks' own
# angles sit at 33 degrees where his sit at 19, and the near-vertical sweep halves the error.
# +/-60 keeps that bias while removing the clamp for the bulk of his answers. The p95 of 55.8
# and p99 of 85.8 are genuine -- a cut across an upright parts it horizontally -- but those are
# the runs to re-ask, not a reason to open the sweep to everything.
ANGLES = (-60, 60, 4)
# A cut crosses a stroke, so it is about a pen-width long. The build's own 232 cuts on this
# sheet run p1 0.69, p50 1.37, p95 3.36, and 0.9% are under 0.5u -- so this band holds real
# cuts and excludes the 0.25u floor where the shortest-first search would otherwise live.
MIN_LEN, MAX_LEN = 0.6, 4.5
# Degrees off vertical; letters part across the baseline, not along it. This bounds the
# CANDIDATES where ANGLES bounds what he can place, and the two are held equal on purpose --
# at 50 the generator could not offer about 5% of the joints he actually chooses (his cuts are
# p95 55.8 degrees, p99 85.8), so the sheet asked him to pick from a set that excluded his own
# answer. Raised to 60 with ANGLES on 2026-09-19.
MAX_OFF_VERT = 60
SPREAD = float(os.environ.get("QSVG_NECK_SPREAD", "1.2"))   # how close two candidates may sit
TOPK = 12          # candidates entering the enumeration
MAXOPT = 5         # partitions offered, including the build's own
DIVERSE = 1.5      # two options must differ by this much on some joint, in page units


# ------------------------------------------------------------------ options
def necks_of(polys, want=1):
    """[[A, B]…] — every place this run could be parted, as a chord the cutter could draw.

    Three tests, and each one was added because without it the offered alternatives were
    distinguishable from the build's own cut by their SHAPE, which decides a reviewer's pick
    without him ever judging the position (measured 2026-09-16, the numbers are in the brief):

      far apart along the contour   `all_necks`, else a chord across a contour wiggle qualifies
      at least half the stroke thick  a real cut crosses a stroke; without it every candidate
                                      sat at the length floor, 0.25u against the build's 1.37
      within 50 degrees of vertical   letters part across the baseline; without it the
                                      candidates crossed uprights, 80 degrees off against 18

    And the survivors are ranked BY POSITION, never by length: `all_necks` returns shortest
    first, so any length floor becomes the mode and re-creates the tell one notch higher.

    With all three the distributions match the build's own cuts -- length p50 1.18 against 1.33,
    off-vertical 23 against 18, with comparable spread -- so a panel can only be told apart by
    where the cut falls, which is the thing being asked.
    """
    import numpy as np
    from scipy import ndimage
    from tools.build_letter_variants_page import all_necks
    x0, y0, x1, y1 = L.bbox(polys)
    ox, oy = x0 - .5, y0 - .5
    ink = L.raster(polys, ox, oy, x1 - x0 + 1, y1 - y0 + 1, Z)
    lab = np.where(ink, 0, -1).astype(np.int16)
    ns = all_necks(polys, lab, {"z": Z, "x0": ox, "y0": oy}, max_n=400, min_gap=0.25)
    dt = ndimage.distance_transform_edt(ink)
    keep = []
    for ch in ns:
        mx = sum(q[0] for q in ch) / len(ch)
        my = sum(q[1] for q in ch) / len(ch)
        c = int(np.clip((mx - ox) * Z, 0, ink.shape[1] - 1))
        r = int(np.clip((my - oy) * Z, 0, ink.shape[0] - 1))
        thick = 2 * float(dt[r, c]) / Z
        ln = _len(ch)
        a = abs(math.degrees(math.atan2(ch[-1][0] - ch[0][0], ch[-1][1] - ch[0][1]))) % 180
        if (ln >= max(0.5 * thick, MIN_LEN) and ln <= MAX_LEN
                and min(a, 180 - a) <= MAX_OFF_VERT and solid(polys, ch)):
            keep.append((mx, ln, ch))
    keep.sort(key=lambda t: -t[0])                       # reading order, right to left
    cap = min(24, max(NECKS, 6 * want))
    # ^ 14 was a flat cap and it bound: every one of the nine runs where he could not find all
    #   the joints had exactly 14 candidates, and all were 3- and 4-joint runs.
    out = []
    for mx, ln, ch in keep:
        if any(abs(mx - m) < SPREAD for m, _c in out):     # how finely places are sampled
            continue
        # the neck says WHERE; the angle is re-derived as the narrowest near-vertical crossing
        c = [sum(q[0] for q in ch) / len(ch), sum(q[1] for q in ch) / len(ch)]
        b = best_angle(polys, c)
        out.append((mx, b[2] if b else ch))
        if len(out) >= cap:
            break
    return [c for _m, c in out]


def build_chords(page, wid, ls):
    """The build's OWN cut, as the polylines it actually draws — not a vertical line at their
    mean x, which is what the first version of this sheet showed."""
    f = os.path.join(L.CUTS_DIR, "%03d.json" % page)
    if not os.path.exists(f):
        return None
    rec = json.load(open(f, encoding="utf-8"))
    w = (rec.get("words") or {}).get(wid)
    if not w:
        return None
    idx = [i for i, _c, _p in ls]
    for r in w.get("runs", []):
        if list(r.get("letters") or []) != idx:
            continue
        cuts = r.get("cuts") or []
        if len(cuts) != len(ls) - 1:
            return None
        out = []
        for c in cuts:
            pls = c.get("polys") or ([c["poly"]] if c.get("poly") else [])
            if not pls:
                return None
            out.append([[list(map(float, pt)) for pt in pl] for pl in pls])
        return out
    return None


def _inside(polys, pts):
    """Even-odd point-in-polygon against the exact contours, for each of `pts`.

    Not the raster, and not a dilated raster. `all_necks` tests a chord's interior against the
    ink dilated by one pixel at z=12, so a gap of up to ~0.08 units reads as solid; and it
    resamples EVERY contour of the run into one list, so its "far apart along the contour" test
    is satisfied for nothing at all by two points that merely sit on different contours. Between
    them, a chord that bridges the empty space between two separate contours is admitted as a
    candidate. It is not a cut -- it severs nothing -- and one was found in the first run of the
    sheet, 2026-09-16, when rotating it produced a zero-length chord because its own midpoint
    was off the ink.
    """
    import numpy as np
    pts = np.asarray(pts, dtype=float)
    inside = np.zeros(len(pts), dtype=bool)
    for pl in polys:
        a = np.asarray(pl, dtype=float)
        if len(a) < 3:
            continue
        x, y = a[:, 0], a[:, 1]
        xj, yj = np.roll(x, 1), np.roll(y, 1)
        px, py = pts[:, 0][:, None], pts[:, 1][:, None]
        straddles = (y[None, :] > py) != (yj[None, :] > py)
        with np.errstate(divide="ignore", invalid="ignore"):
            xint = (xj - x)[None, :] * (py - y[None, :]) / (yj - y)[None, :] + x[None, :]
        inside ^= (straddles & (px < xint)).sum(1) % 2 == 1
    return inside


def solid(polys, ch, n=9):
    """Does this chord actually pass through ink the whole way? A cut must sever something."""
    import numpy as np
    a, b = np.asarray(ch[0], dtype=float), np.asarray(ch[-1], dtype=float)
    t = np.linspace(0.08, 0.92, n)[:, None]
    return bool(_inside(polys, a * (1 - t) + b * t).all())


def chord_at(polys, c, deg, step=0.03, lim=14.0):
    """Walk out from `c` at `deg` until the ink ends. The same rule the browser uses when he
    turns a cut, so what he sees and what is generated cannot drift apart."""
    th = math.radians(deg)
    dx, dy = math.sin(th), -math.cos(th)
    ends = []
    for sgn in (1, -1):
        t, last = 0.0, (c[0], c[1])
        while t < lim:
            t += step
            px, py = c[0] + sgn * dx * t, c[1] + sgn * dy * t
            if not _inside(polys, [[px, py]])[0]:
                break
            last = (px, py)
        ends.append([round(last[0], 3), round(last[1], 3)])
    return ends


def best_angle(polys, c):
    """The narrowest crossing through `c`, among near-vertical angles.

    `all_necks` returns the shortest chord in ANY direction, and measured against 48 cuts
    Abdullah made by hand on 2026-09-16 that is the wrong target: his cuts sit a median 19
    degrees off vertical and the necks' own angles sat at 33, so he turned 92% of them, by a
    median of 40 degrees. A cut is the place the stroke is thinnest ACROSS the writing, not the
    shortest chord available at that spot -- sweeping only near-vertical angles halves the
    error against his, p50 19 degrees to 10, and reproduces his lengths (1.20 against 1.25).
    """
    lo, hi, st = ANGLES
    best = None
    for d in range(lo, hi + 1, st):
        ch = chord_at(polys, c, d)
        ln = _len(ch)
        if ln < 0.2 or not solid(polys, ch):
            continue
        if best is None or ln < best[0]:
            best = (ln, d, ch)
    return best


def midx(chord_group):
    """The x a chord group sits at — for ordering and separation only, never for drawing."""
    pts = [pt for pl in chord_group for pt in pl]
    return sum(p[0] for p in pts) / len(pts)


def _len(ch):
    import math
    return sum(math.hypot(a[0] - b[0], a[1] - b[1]) for a, b in zip(ch, ch[1:]))


# ------------------------------------------------------------------ build
def _flagged():
    idx = collections.defaultdict(set)
    if os.path.exists(GEO):
        for x in json.load(open(GEO, encoding="utf-8")):
            idx[x["page"]].add((x["wid"], x["idx"]))
    return idx


def _scan(arg):
    """Cheap pass over a page: which runs are eligible at all. No necks -- those cost about a
    second each, and only the hundred finally chosen ever need them."""
    page, flagged = arg
    out = []
    for wid, run, ls in V._run_letters(page):
        if LETTERS and not (LETTERS & {c for _i, c, _pl in ls}):
            continue
        refs = V._boundaries(page, wid, ls)
        if not refs or len(refs) > 5:
            continue
        polys = [q for _i, _c, pl in ls for q in pl]
        x0, y0, x1, y1 = L.bbox(polys)
        if x1 - x0 < 4 or y1 - y0 < 4:
            continue
        out.append({"page": page, "wid": wid, "n": len(ls),
                    "flagged": any((wid, i) in flagged.get(page, set()) for i, _c, _p in ls)})
    return out


def _detail(arg):
    """One run: its ink, and every cut the generator proposes, for him to CLICK.

    The earlier form offered five assembled partitions and asked which was best. Abdullah asked
    for this one instead -- "can I click the correct one/s from the candidates" -- and it is a
    better instrument in three ways. It records which chord is right for EACH joint rather than
    one verdict for the whole run; it cannot be answered by elimination; and it removes the last
    of the shape tell, because the build's own chord no longer has to appear in the panel. What
    we ship is compared afterwards, by position, against what he picked.

    So `build` travels with the record but is never drawn: it is the answer key, not an option.
    """
    page, wid = arg
    try:
        words, _ = L.read_words(page, svg_dir=L.LETTERS_SVG)
    except FileNotFoundError:
        return None
    text = {w["wid"]: (w["attrs"].get("data-qpc") or w.get("uthmani") or "") for w in words}
    for w, run, ls in V._run_letters(page):
        if w != wid:
            continue
        ls = sorted(ls)
        polys = [q for _i, _c, pl in ls for q in pl]
        bc = build_chords(page, wid, ls)
        if not bc:
            return None
        try:
            cands = necks_of(polys, len(ls) - 1)
        except Exception:
            return None
        if len(cands) < len(ls):                 # nothing to choose among
            return None
        x0, y0, x1, y1 = L.bbox(polys)

        def dsp(pl):                             # page space has y UP; flipped once, here
            return [[round(px - x0, 2), round(y1 - py, 2)] for px, py in pl]

        return {
            "page": page, "wid": wid, "word": text.get(wid, ""),
            "run": "".join(c for _i, c, _p in ls),
            "letters": [c for _i, c, _p in ls],
            "joints": len(ls) - 1,
            "box": [round(v, 2) for v in (x0, y0, x1, y1)],
            "polys": [dsp(pl) for pl in polys],
            "cands": [dsp(ch) for ch in cands],
            "build": [[dsp(pl) for pl in g] for g in bc],     # answer key, never drawn
        }
    return None


def build_only(spec):
    """Re-ask a named set of runs: --only "385:28:4:9,144:6:128:15" (page:wid).

    A re-ask is not a fresh sample and must not be pooled with one: it is asked because the
    first answer could not express what he meant, so it carries the same runs and a changed
    instrument. Keep it in its own QSVG_SHEET/QSVG_VERDICTS pair.
    """
    from concurrent.futures import ProcessPoolExecutor
    keys = []
    for part in spec.split(","):
        page, wid = part.strip().split(":", 1)
        keys.append((int(page), wid))
    with ProcessPoolExecutor(min(32, len(keys))) as ex:
        got = [r for r in ex.map(_detail, keys) if r]
    flagged = _flagged()
    for i, r in enumerate(got):
        r["i"] = i
        # The cut we ALREADY make, offered per joint, the same as the sampled sheet does. A
        # named re-ask without it can only be answered "one of these candidates", which is the
        # question that produced a circular result once already: our own cut has to be on the
        # ballot or a comparison against it means nothing.
        bs = [pl for g in (r.get("build") or []) for pl in g]
        r["ours"] = list(range(len(r["cands"]), len(r["cands"]) + len(bs)))
        r["cands"] = list(r["cands"]) + bs
        r["flagged"] = any(w == r["wid"] for w, _i in flagged.get(r["page"], ()))
    os.makedirs(os.path.dirname(SHEET) or ".", exist_ok=True)
    json.dump(got, open(SHEET, "w", encoding="utf-8"), ensure_ascii=False)
    print("%d of %d runs -> %s" % (len(got), len(keys), SHEET))
    for r in got:
        print("   p%-4d %-11s %-14s %d joints, %d candidates"
              % (r["page"], r["wid"], r["word"], r["joints"], len(r["cands"])))


def build(n_flagged, n_clean, seed, pages):
    from concurrent.futures import ProcessPoolExecutor
    flagged = _flagged()
    elig = []
    with ProcessPoolExecutor(32) as ex:
        for v in ex.map(_scan, [(p, flagged) for p in pages]):
            elig += v
    bad = [r for r in elig if r["flagged"]]
    good = [r for r in elig if not r["flagged"]]
    rng = random.Random(seed)
    rng.shuffle(bad)
    rng.shuffle(good)
    # over-draw: a run is dropped when its necks cannot supply enough distinct partitions
    pick_f = [(r["page"], r["wid"]) for r in bad[:n_flagged * 3]]
    pick_c = [(r["page"], r["wid"]) for r in good[:n_clean * 3]]
    got = {}
    with ProcessPoolExecutor(32) as ex:
        for key, r in zip(pick_f + pick_c, ex.map(_detail, pick_f + pick_c)):
            if r:
                got[key] = r
    fl = [got[k] for k in pick_f if k in got][:n_flagged]
    cl = [got[k] for k in pick_c if k in got][:n_clean]
    for r in fl:
        r["flagged"] = True
    for r in cl:
        r["flagged"] = False
    sheet = fl + cl
    rng.shuffle(sheet)
    for i, r in enumerate(sheet):
        r["i"] = i
    os.makedirs(os.path.dirname(SHEET), exist_ok=True)
    json.dump(sheet, open(SHEET, "w", encoding="utf-8"), ensure_ascii=False)
    print("%d runs  (%d flagged of %d eligible, %d clean of %d)  -> %s"
          % (len(sheet), len(fl), len(bad), len(cl), len(good), SHEET))
    print("candidates per run: p50 %d, min %d, max %d   |   joints wanted: %s"
          % (sorted(len(r["cands"]) for r in sheet)[len(sheet) // 2],
             min(len(r["cands"]) for r in sheet), max(len(r["cands"]) for r in sheet),
             dict(sorted(collections.Counter(r["joints"] for r in sheet).items()))))



def migrate(old_path):
    """Carry answers from an earlier sheet onto the current one, by (page, wid).

    The 2026-09-16 rebuild changed the candidates from x positions to real chords and resampled
    the hundred runs, so six answers Abdullah had already given pointed at runs the new sheet
    did not contain. He asked for them rather than a fresh start, and they migrate cleanly
    because what a verdict records is WHICH PARTITION he chose, by source, not a geometry: all
    four of his picks chose the build, and the build option exists in both sheets at the same
    place. Only the drawing of the cut changed, not where it falls.

    The runs are put back into the sheet and an equal number of unanswered ones of the same kind
    are dropped, so the hundred and the 50/50 split both hold. Migrated rows carry
    `migrated_from` so `--report` can tell them from answers given against the current drawing.
    """
    from concurrent.futures import ProcessPoolExecutor
    old = [json.loads(l) for l in open(old_path, encoding="utf-8") if l.strip()]
    sheet = json.load(open(SHEET, encoding="utf-8"))
    have = {(r["page"], r["wid"]) for r in sheet}
    want = [v for v in old if (v["page"], v["wid"]) not in have]
    added = []
    with ProcessPoolExecutor(min(32, max(1, len(want)))) as ex:
        for v, r in zip(want, ex.map(_detail, [(v["page"], v["wid"]) for v in want])):
            if r is None:
                print("  ! p%s %s could not be regenerated — its answer is left in the archive"
                      % (v["page"], v["wid"]))
                continue
            r["flagged"] = v["flagged"]
            added.append(r)
    # drop unanswered runs of the same kind, so the hundred and the balance both hold
    answered = {(v["page"], v["wid"]) for v in old}
    for kind in (True, False):
        need = sum(1 for r in added if r["flagged"] == kind)
        drop = [r for r in sheet if r["flagged"] == kind and (r["page"], r["wid"]) not in answered]
        for r in drop[-need:] if need else []:
            sheet.remove(r)
    sheet = added + sheet
    for i, r in enumerate(sheet):
        r["i"] = i
    json.dump(sheet, open(SHEET, "w", encoding="utf-8"), ensure_ascii=False)

    kept = {(r["page"], r["wid"]): r for r in sheet}
    n = 0
    with open(VERDICTS, "a", encoding="utf-8") as f:
        for v in old:
            r = kept.get((v["page"], v["wid"]))
            if r is None:
                continue
            w = dict(v)
            w["migrated_from"] = os.path.basename(old_path)
            w["opts"] = r["opts"]
            if v["verdict"] == "pick" and v.get("chosen"):
                src = v["chosen"]["src"]
                k = next((j for j, o in enumerate(r["opts"]) if o["src"] == src), None)
                if k is None:
                    continue
                w["chosen"], w["chosen_k"] = r["opts"][k], k
                w["chosen_src_carried"] = src
            w["i"] = r["i"]
            f.write(json.dumps(w, ensure_ascii=False) + "\n")
            n += 1
    print("migrated %d answers onto %d runs (%d flagged, %d clean)"
          % (n, len(sheet), sum(r["flagged"] for r in sheet), sum(not r["flagged"] for r in sheet)))
    print("sources carried: %s"
          % dict(collections.Counter((v.get("chosen") or {}).get("src", v["verdict"]) for v in old)))


# ------------------------------------------------------------------ serve
PAGE = r"""<!doctype html><meta charset="utf-8"><title>partition sheet</title>
<style>
 :root{--bg:#14161a;--fg:#e8e6e3;--dim:#8b9099;--line:#2a2f37;--pick:#63b3ed;--warn:#f6ad55}
 *{box-sizing:border-box}
 body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.5 system-ui,sans-serif}
 header{position:sticky;top:0;background:var(--bg);border-bottom:1px solid var(--line);
   padding:10px 16px;display:flex;gap:14px;align-items:center;z-index:9;flex-wrap:wrap}
 .bar{flex:1;min-width:90px;height:6px;background:var(--line);border-radius:3px;overflow:hidden}
 .bar i{display:block;height:100%;background:var(--pick)}
 .ar{font-size:26px;font-family:"Scheherazade New","Amiri",serif;direction:rtl}
 .badge{font-size:11px;padding:2px 7px;border-radius:9px;background:var(--line);color:var(--dim)}
 .badge.f{background:#4a2d1a;color:var(--warn)}
 .badge.n{background:#1d3b53;color:var(--pick)}
 main{padding:14px 16px 30px;max-width:1400px;margin:0 auto}
 svg{display:block;width:100%;height:min(68vh,560px);background:#fbfaf8;border-radius:6px}
 .hit{cursor:pointer}
 .acts{display:flex;gap:10px;margin-top:14px;flex-wrap:wrap}
 button{font:inherit;padding:10px 15px;border-radius:7px;border:1px solid var(--line);
   background:#191c22;color:var(--fg);cursor:pointer}
 button:hover{border-color:var(--pick)}
 button.go{background:#1d3b53;border-color:var(--pick)}
 button.w{border-color:#5a3a22}
 button[disabled]{opacity:.4;cursor:not-allowed}
 .hint{color:var(--dim);font-size:12px;margin-top:10px}
 .rot{display:inline-flex;gap:7px;align-items:center;margin:10px 10px 0 0;padding:5px 9px;
   border:1px solid var(--line);border-radius:7px;background:#191c22;font-size:13px}
 .rot button{padding:3px 9px;font-size:14px}
 .rot span{color:var(--dim);min-width:42px;text-align:center;font-variant-numeric:tabular-nums}
 .done{padding:60px;text-align:center;color:var(--dim)}
</style>
<header>
  <b id="pos"></b><span class="bar"><i id="pr"></i></span>
  <span id="meta" class="badge"></span><span id="fl"></span><span id="w" class="ar"></span>
  <span id="cnt" class="badge n"></span>
  <button onclick="go(-1)">&larr;</button>
</header>
<main id="m"></main>
<script>
const U = new URLSearchParams(location.search).get('user') || 'abdullah';
const HUE = ['#2b6cb0','#c05621','#276749','#6b46c1','#b83280','#975a16'];
let S = [], done = {}, i = 0, sel = new Set(), rot = {}, last = null;
const STEP = 4;          // degrees per press — fine enough to matter, coarse enough to be a pick

const col = k => `hsl(${Math.round(360*k/Math.max(1,(S[i]||{cands:[]}).cands.length))} 78% 42%)`;

// Is this point on ink? Even-odd across every contour, which is how the artwork fills, so a
// loop's hole counts as outside exactly as it is drawn.
function onInk(r, x, y){
  let inside = false;
  for (const p of r.polys)
    for (let a=0, b=p.length-1; a<p.length; b=a++){
      const [xa,ya]=p[a], [xb,yb]=p[b];
      if (((ya>y)!==(yb>y)) && (x < (xb-xa)*(y-ya)/(yb-ya)+xa)) inside = !inside;
    }
  return inside;
}

const ang = ch => Math.atan2(ch[ch.length-1][0]-ch[0][0], -(ch[ch.length-1][1]-ch[0][1]))*180/Math.PI;
const mid = ch => [ch.reduce((t,q)=>t+q[0],0)/ch.length, ch.reduce((t,q)=>t+q[1],0)/ch.length];

// The chord at a given angle through a given centre, WALKED OUT TO THE CONTOUR. He supplies the
// angle; the ink supplies the endpoints. That is the same division as everywhere else here —
// his input is intent, never geometry, because a hand-placed end carries a tremor that is not
// an opinion about where the letter stops.
function chordAt(r, c, deg){
  const th = deg*Math.PI/180, dx = Math.sin(th), dy = -Math.cos(th), ends = [];
  for (const sgn of [1,-1]){
    let t = 0, lastIn = [c[0], c[1]];
    while (t < 14){
      t += 0.04;
      const px = c[0]+sgn*dx*t, py = c[1]+sgn*dy*t;
      if (!onInk(r, px, py)) break;
      lastIn = [+px.toFixed(3), +py.toFixed(3)];
    }
    ends.push(lastIn);
  }
  return ends;
}

// what a chosen cut actually is: the candidate, or the candidate turned
function cutFor(k){
  const r = S[i], ch = r.cands[k];
  if (!rot[k]) return ch;
  return chordAt(r, mid(ch), ang(ch) + rot[k]);
}

// the divider a chosen cut implies: the chord carried straight up and down to the edge, so the
// tinted regions are parted BY the cut and not by a vertical line near it
function divider(ch, H, P){
  const pts = ch.slice().sort((a,b)=>a[1]-b[1]);
  return [[pts[0][0], -P], ...pts, [pts[pts.length-1][0], H+P]];
}

function draw(){
  const r = S[i];
  const [x0,y0,x1,y1] = r.box, W = x1-x0, H = y1-y0, P = 2;
  const chosen = [...sel].map(k=>cutFor(k));
  const D = chosen.map(ch=>divider(ch,H,P)).sort((a,b)=>{
    const m=p=>p.reduce((t,q)=>t+q[0],0)/p.length; return m(a)-m(b); });
  let s = `<svg id="sv" viewBox="${-P} ${-P} ${W+2*P} ${H+2*P}" onclick="addPt(event)">`;
  const walls = [[[-P,-P],[-P,H+P]], ...D, [[W+P,-P],[W+P,H+P]]];
  for (let k=0;k<walls.length-1;k++){
    const pts = walls[k].concat(walls[k+1].slice().reverse());
    s += `<polygon points="${pts.map(q=>q.join(',')).join(' ')}"
           fill="${HUE[k%HUE.length]}" opacity=".15"/>`;
  }
  for (const d of D)
    s += `<polyline points="${d.map(q=>q.join(',')).join(' ')}" fill="none" stroke="#111"
           stroke-width=".14" stroke-dasharray=".5 .5" opacity=".6"/>`;
  for (const p of r.polys)
    s += `<polygon points="${p.map(q=>q.join(',')).join(' ')}" fill="#231f20"/>`;
  const OURS = new Set(r.ours||[]), MINE = new Set(r.mine||[]);
  r.cands.forEach((ch0,k)=>{
    const mine = OURS.has(k), his = MINE.has(k);
    const on = sel.has(k), c = on ? '#111' : (his ? '#e11' : (mine ? '#fff' : col(k)));
    const ch = on ? cutFor(k) : ch0;
    const m = ch[Math.floor(ch.length/2)];
    s += `<polyline points="${ch.map(q=>q.join(',')).join(' ')}" fill="none" stroke="${c}"
           stroke-width="${on?.9:(mine?.8:.45)}" stroke-linecap="round" opacity="${on?1:.9}"
           ${mine&&!on?'stroke-dasharray=".5 .4"':''}/>`;
    s += `<text x="${m[0]}" y="${m[1]-.9}" fill="${c}" font-size="${on?1.5:1.1}"
           text-anchor="middle" style="font-weight:700">${his?'yours':(mine?'now':(k+1))}</text>`;
    // a fat invisible line so a 1.3-unit chord is still an easy click target
    s += `<polyline class="hit" onclick="tog(${k})" points="${ch0.map(q=>q.join(',')).join(' ')}"
           fill="none" stroke="transparent" stroke-width="2.2" stroke-linecap="round"/>`;
  });
  return s + '</svg>';
}

function render(){
  const r = S[i];
  if (!r) { document.getElementById('m').innerHTML =
    '<div class="done">all '+S.length+' done — thank you.<br>'+
    'verdicts are in docs/defects/partition_verdicts.jsonl</div>';
    document.getElementById('cnt').textContent=''; return; }
  document.getElementById('pos').textContent = (i+1)+' / '+S.length;
  document.getElementById('pr').style.width = (100*Object.keys(done).length/S.length)+'%';
  document.getElementById('meta').textContent = 'p'+r.page+' · '+r.wid+' · '+r.run;
  document.getElementById('fl').innerHTML = r.flagged
    ? '<span class="badge f">audit flagged</span>' : '<span class="badge">audit clean</span>';
  document.getElementById('w').textContent = r.word;
  document.getElementById('cnt').textContent =
    r.letters.length+' letters → '+r.joints+' joint'+(r.joints>1?'s':'')+
    ' · picked '+sel.size;
  document.getElementById('m').innerHTML = draw() +
    '<div class="acts">'+
    (sel.size < r.joints
      ? `<button class="go" id="ok" onclick="submit(true)" ${sel.size?'':'disabled'}>`+
        `These are ALL the cuts — the rest are already apart &nbsp;<b>↵</b></button>`+
        `<button onclick="submit(false)" ${sel.size?'':'disabled'}>`+
        `Only these are right — unsure about the rest</button>`
      : `<button class="go" id="ok" onclick="submit(true)" ${sel.size?'':'disabled'}>`+
        `Done — ${sel.size===1?'this is the cut':'these '+sel.size+' are the cuts'} &nbsp;<b>↵</b></button>`)+
    '<button class="w" onclick="keep()">Keep ALL of ours &nbsp;<b>k</b></button>'+
    '<button class="w" onclick="none_()">None of these, and ours is wrong too &nbsp;<b>n</b></button>'+
    '<button onclick="skip()">Can\'t tell &nbsp;<b>s</b></button>'+
    '<button onclick="sel.clear();rot={};last=null;render()">Clear</button>'+
    '<span id="why" style="margin-left:10px;color:#b00;font-size:12px"></span>'+
    '<span style="margin-left:10px;opacity:.6;font-size:12px">click the ink to add a cut of '+
    'your own — you set the place, the ink sets the chord</span></div>'+
    ([...sel].sort((a,b)=>a-b).map(k=>
      `<div class="rot"><b style="color:#111;background:hsl(${Math.round(360*k/r.cands.length)} 78% 42%);`+
      `padding:1px 7px;border-radius:9px">${k+1}</b>`+
      `<button onclick="turn(${k},-STEP)">&#8630;</button>`+
      `<span>${(rot[k]||0)>0?'+':''}${rot[k]||0}&deg;</span>`+
      `<button onclick="turn(${k},STEP)">&#8631;</button>`+
      `<button onclick="rot[${k}]=0;render()">reset</button></div>`).join(''))+
    '<div class="hint">Click a numbered chord to choose it; click again to drop it. '+
    'If one sits in the right place at the wrong angle, turn it — the ends are re-walked out '+
    'to the ink, so only the angle is yours. Pick every place the letters really part. '+
    'There are '+r.joints+' joints here; if fewer cuts are owed because the letters are already '+
    'apart, pick those and say so — that is an answer, not a gap. '+
    'Keys: 1-9 toggle · ↵ done · n · s · ← back</div>';
}

async function save(v){
  const r = S[i];
  done[r.page+'|'+r.wid] = 1;
  await fetch('/api/verdict', {method:'POST', headers:{'Content-Type':'application/json'},
    body: JSON.stringify(Object.assign({page:r.page, wid:r.wid, run:r.run, word:r.word,
      flagged:r.flagged, i:r.i, user:U, joints:r.joints,
      n_cands:r.cands.length, cands:r.cands, build:r.build, ours:r.ours||[],
      mine:r.mine||[]}, v))});
  i++; sel = new Set(); rot = {}; last = null; render();
}
// Add a cut where neither ours nor any candidate is right. He marks WHERE with one click;
// the ink decides the geometry -- `best_angle` finds the narrowest crossing ACROSS the writing
// at that point and both ends walk out to the contour. Never a drawn line: "a mouse-drawn line
// carries a tremor that is not an opinion about where a letter ends". What comes back is the
// same kind of object as a candidate, so it selects, turns and records identically.
async function addPt(ev){
  if (ev.target && ev.target.classList && ev.target.classList.contains('hit')) return; // a pick
  const sv = document.getElementById('sv'); if (!sv) return;
  const pt = sv.createSVGPoint(); pt.x = ev.clientX; pt.y = ev.clientY;
  const u = pt.matrixTransform(sv.getScreenCTM().inverse());
  const r = S[i];
  const res = await fetch('/api/chord', {method:'POST',
    headers:{'Content-Type':'application/json'},
    body: JSON.stringify({page:r.page, wid:r.wid, at:[u.x, u.y]})}).then(x=>x.json());
  if (!res.chord){ document.getElementById('why').textContent = res.why || 'no cut there'; return; }
  document.getElementById('why').textContent = '';
  r.mine = r.mine || [];
  r.mine.push(r.cands.length);
  r.cands.push(res.chord);
  sel.add(r.cands.length - 1); last = r.cands.length - 1;
  render();
}
const tog = k => { if (sel.has(k)) { sel.delete(k); delete rot[k]; if (last===k) last=null; }
                   else { sel.add(k); last = k; } render(); };
const turn = (k,d) => { rot[k] = Math.max(-80, Math.min(80, (rot[k]||0) + d)); last = k; render(); };
// `complete` separates two answers the earlier sheet could not tell apart: picking fewer
// chords than there are joints meant either "no cut is owed at the others" or "I am unsure
// about the others", and they are opposite facts about the run. 49.5% of runs are parted by
// assignment alone, so "fewer cuts are owed" is the commoner of the two and was unrecordable.
const submit = (complete) => sel.size && save({verdict:'pick', complete:!!complete,
    picked:[...sel].sort((a,b)=>a-b),
    picked_cuts:[...sel].sort((a,b)=>a-b).map(k=>cutFor(k)),
    rotated:Object.fromEntries(Object.entries(rot).filter(([,v])=>v))});
// Two different answers that "none of these" used to collapse into one: the candidate set
// failed AND the build is wrong, or the candidate set failed BECAUSE the build is already
// right. Only the second says the cut needs no change, and it is the verdict that decides
// whether snapping to a candidate is worth anything at all.
const keep   = () => { const r=S[i]; sel = new Set(r.ours||[]); rot={}; last=null;
                       if (!sel.size) return save({verdict:'build-is-right', picked:[]});
                       render(); };
const none_  = () => save({verdict:'none-at-all', picked:[]});
const skip   = () => save({verdict:'unsure', picked:[]});
const go = d => { i = Math.max(0, Math.min(S.length, i+d)); sel = new Set(); rot = {}; last = null; render(); };

addEventListener('keydown', e=>{
  const r = S[i]; if(!r) return;
  if (e.key >= '1' && e.key <= '9' && +e.key <= r.cands.length) tog(+e.key-1);
  else if (e.key === '[') { if (last !== null) turn(last, -STEP); }
  else if (e.key === ']') { if (last !== null) turn(last, STEP); }
  else if (e.key === 'Enter') submit(true);
  else if (e.key === 'k') keep();
  else if (e.key === 'n') none_();
  else if (e.key === 's') skip();
  else if (e.key === 'ArrowLeft') go(-1);
});

fetch('/api/sheet').then(r=>r.json()).then(d=>{
  S = d.sheet; done = d.done;
  i = S.findIndex(r => !((r.page+'|'+r.wid) in done)); if (i < 0) i = S.length;
  render();
});
</script>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype):
        b = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path == "/":
            return self._send(200, PAGE, "text/html; charset=utf-8")
        if path == "/api/sheet":
            sheet = json.load(open(SHEET, encoding="utf-8"))
            # keyed on page|wid, NEVER on the sheet index: --build reshuffles indices, so an
            # index key silently attributes old answers to different runs. It did exactly that
            # on 2026-09-16 and the six answers had to be thrown away.
            done = {}
            if os.path.exists(VERDICTS):
                for line in open(VERDICTS, encoding="utf-8"):
                    if line.strip():
                        v = json.loads(line)
                        done["%s|%s" % (v["page"], v["wid"])] = 1
            return self._send(200, json.dumps({"sheet": sheet, "done": done},
                                              ensure_ascii=False), "application/json")
        self._send(404, "no", "text/plain")

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        if path == "/api/chord":
            # He marks WHERE, the ink decides the geometry. One click, never a drawn line:
            # "a mouse-drawn line carries a tremor that is not an opinion about where a letter
            # ends" -- so the click only chooses a place, `best_angle` finds the narrowest
            # crossing ACROSS the writing there, and `chord_at` walks both ends out to the
            # contour. Identical to what a candidate is, so a chord he places and a chord the
            # generator offered are the same kind of object and can be compared.
            q = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            sheet = json.load(open(SHEET, encoding="utf-8"))
            r = next((x for x in sheet if x["page"] == q["page"] and x["wid"] == q["wid"]), None)
            if not r:
                return self._send(404, "{}", "application/json")
            polys = r["polys"]
            c = [float(q["at"][0]), float(q["at"][1])]
            if not _inside(polys, [c])[0]:
                return self._send(200, json.dumps({"chord": None, "why": "not on the ink"}),
                                  "application/json")
            best = best_angle(polys, c)          # (length, degrees, chord) or None
            if best is None:
                return self._send(200, json.dumps({"chord": None, "why": "no crossing here"}),
                                  "application/json")
            ln, deg, ch = best
            return self._send(200, json.dumps({"chord": ch, "deg": deg, "len": round(ln, 3)}),
                              "application/json")
        if path != "/api/verdict":
            return self._send(404, "no", "text/plain")
        v = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        v["ts"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        os.makedirs(os.path.dirname(VERDICTS), exist_ok=True)
        # appended, never rewritten -- the same rule as docs/defects/reported.json
        with open(VERDICTS, "a", encoding="utf-8") as f:
            f.write(json.dumps(v, ensure_ascii=False) + "\n")
        self._send(200, "{}", "application/json")



def _recall(picks):
    """Geometric candidate recall, against a SHAM joint -- the only form worth quoting.

    A candidate set that over-generates offers a median 11 chords per joint, so a bare
    recall figure is mostly density; this project has had two numbers collapse that way.
    The sham is a position in the same run, drawn from the candidates' own span, held 2u
    clear of every joint he actually marked.

    Measured over his 176 adjudicated cuts: 82.4% within 0.1u against a 2.8% sham (29x),
    and 100% within 1u. For every joint he judged, the answer was in the set.
    """
    import math, random
    random.seed(7)

    def md(ch):
        pts = [q for q in ch]
        return (sum(q[0] for q in pts) / len(pts), sum(q[1] for q in pts) / len(pts))

    real, sham = [], []
    for r in picks:
        cs = r.get("cands") or []
        if not cs:
            continue
        cm = [md(c) for c in cs]
        hm = [md(h) for h in r["picked_cuts"]]
        for m in hm:
            real.append(min(math.dist(m, q) for q in cm))
        xs = [q[0] for q in cm]
        # 20 shams per real cut: at 0.1u the sham hit rate is a couple of percent, and a
        # one-for-one draw puts the lift at the mercy of two or three coin flips (it read
        # 29x and 144x on two seeds of the same data).
        for _ in range(20 * len(hm)):
            for _try in range(200):
                p = (random.uniform(min(xs), max(xs)), random.choice([q[1] for q in cm]))
                if all(abs(p[0] - q[0]) >= 2.0 for q in hm):
                    sham.append(min(math.dist(p, q) for q in cm))
                    break
    if not real or not sham:
        return
    print("\n  recall of the joints he DID mark, against a sham joint 2u clear of any real one:")
    print("    %-7s %9s %8s %8s" % ("tol", "his cuts", "sham", "lift"))
    for t in (0.1, 0.25, 0.5, 1.0):
        a = 100 * sum(1 for x in real if x <= t) / len(real)
        b = 100 * sum(1 for x in sham if x <= t) / len(sham)
        print("    %-7s %8.1f%% %7.1f%% %8s"
              % (t, a, b, "%.1fx" % (a / b) if b else "inf"))
    print("    n=%d cuts, %d shams; a median %d candidates are offered per joint"
          % (len(real), len(sham),
             sorted(len(r.get("cands") or []) for r in picks)[len(picks) // 2]))


def report():
    if not os.path.exists(VERDICTS):
        return print("no verdicts yet")
    rows, seen = [], set()
    old = 0
    for line in open(VERDICTS, encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        if "picked" not in r:                    # an answer from the five-partition sheet
            old += 1
            continue
        k = (r["page"], r["wid"])
        if k not in seen:                        # first answer per run wins
            seen.add(k)
            rows.append(r)
    if old:
        print("(%d answers in the older five-partition format, ignored)\n" % old)
    if not rows:
        return print("no answers in the current format yet")

    def mx(ch):
        return sum(q[0] for q in ch) / len(ch)

    def bx(group):
        pts = [q for pl in group for q in pl]
        return sum(q[0] for q in pts) / len(pts)

    n = len(rows)
    c = collections.Counter(r["verdict"] for r in rows)
    print("%d runs reviewed  (%d flagged, %d clean)\n"
          % (n, sum(r["flagged"] for r in rows), sum(not r["flagged"] for r in rows)))
    judged = [r for r in rows if r["verdict"] != "unsure"]
    if not judged:
        return
    picks = [r for r in judged if r["verdict"] == "pick"]

    print("IS AN ACCEPTABLE CUT IN THE CANDIDATE SET?  -- the gate on building the scorer")

    # The count below is NOT a recall figure and was read as one for three days. It asks
    # whether he picked as many cuts as the build says the run has joints, so a run where he
    # judged FEWER cuts to be owed than the build wanted is indistinguishable from one where
    # the candidate set failed him. Measured 2026-09-19: all 26 of the "some but not all"
    # runs are his pick count coming in UNDER the build's joint count (-1 on 22 of them), on
    # runs offering 14 candidates each. That is a disagreement about how many cuts are owed,
    # which is the assign sheet's question, not evidence about generation.
    full = [r for r in picks if len(r["picked"]) == r["joints"]]
    print("  he picked one per joint  %5.1f%%   (%d of %d judged)  -- NOT recall, see below"
          % (100 * len(full) / len(judged), len(full), len(judged)))
    print("  he picked fewer          %5.1f%%   (%d)   AMBIGUOUS: fewer owed, unsure, or ours is right"
          % (100 * (len(picks) - len(full)) / len(judged), len(picks) - len(full)))
    print("  nothing acceptable       %5.1f%%   (%d)   <- GENERATION failed; no scorer helps"
          % (100 * c["none-at-all"] / len(judged), c["none-at-all"]))
    # Recorded separately from `none-at-all` on purpose (Abdullah, 2026-09-19: "WHAT IF
    # CURRENT SPLIT IS CORRECT AND ALL NUMBERS ARE WRONG"). A run where no candidate is
    # acceptable BECAUSE the build is already right is not a generation failure and must not
    # be counted as one -- and it is the verdict that decides whether snapping to a candidate
    # is worth anything, since snapping can only move a cut that is already correct.
    # Per JOINT, not per run: a run has several and they are answered separately, so
    # "ours is right here and wrong there" is a normal answer and not a contradiction.
    kept = shown = 0
    for r in picks:
        o = set(r.get("ours") or [])
        if not o:
            continue
        shown += len(o)
        kept += len(o & set(r.get("picked") or []))
    if shown:
        print("  of the %d joints where OUR cut was offered beside the candidates, he kept "
              "ours on %d (%.1f%%)" % (shown, kept, 100 * kept / shown))
    if c["build-is-right"]:
        print("  OUR cut is the right one %5.1f%%   (%d)   <- snapping here can only make it worse"
              % (100 * c["build-is-right"] / len(judged), c["build-is-right"]))

    _recall(picks)

    if picks:
        print("\nWHERE HE CUT vs WHERE WE CUT  -- is the build the right target?")
        near, far, per = 0, 0, []
        for r in picks:
            bs = [bx(g) for g in r["build"]]
            for ch in r["picked_cuts"]:
                d = min(abs(mx(ch) - b) for b in bs) if bs else 99
                per.append(d)
                near += d <= 1.0
                far += d > 1.0
        import numpy as np
        a = np.array(per)
        print("  cuts he chose that sit within 1u of ours   %5.1f%%  (%d of %d)"
              % (100 * near / max(1, len(per)), near, len(per)))
        print("  median distance from his cut to ours       %.2fu   p90 %.2fu"
              % (np.median(a), np.percentile(a, 90)))
        for lbl, sel in (("audit flagged", True), ("audit clean", False)):
            g = [r for r in picks if r["flagged"] == sel]
            if not g:
                continue
            d = [min(abs(mx(ch) - bx(bg)) for bg in r["build"])
                 for r in g for ch in r["picked_cuts"] if r["build"]]
            if d:
                print("     %-14s within 1u %5.1f%%   (%d cuts)"
                      % (lbl, 100 * np.mean(np.array(d) <= 1.0), len(d)))
        print("\n  a low figure on CLEAN runs is the important one: it would mean the build is")
        print("  wrong where nothing flags it, and the oracle ceiling is aimed at the wrong target.")



def build_disagree(n, seed, pages, min_move=1.0):
    """A sheet of the runs whose answer actually decides something.

    The first sheet sampled flagged and clean runs at random, and that was the right question
    then -- is the build's cut the right target at all. It is answered: within 1u of his on
    77.6% of 174 cuts. What is NOT answered is WHICH candidate, and most of those 174 cannot
    speak to it. Measured 2026-09-19:

        build as it is                 37.5% within 0.5u of his   median 0.61u
        snapped to the nearest neck    69.9%                      median 0.02u
        the best candidate (oracle)    98.3%                      median 0.00u

    Snapping is free and takes tight accuracy from 37.5% to 69.9%. The 69.9 -> 98.3 gap is a
    RANKING problem, and a run where the build already sits on the nearest neck teaches a
    ranker nothing -- it has no decision in it. So this draws only runs where the nearest
    neck is at least `min_move` from where the build cut: there, snapping changes the answer
    and his pick says whether the change was right.

    Runs already adjudicated are excluded -- first answer per run wins, so re-asking them
    spends his time for nothing.
    """
    from concurrent.futures import ProcessPoolExecutor
    done = set()
    if os.path.exists(VERDICTS):
        for line in open(VERDICTS, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                done.add((r.get("page"), r.get("wid")))
    flagged = _flagged()
    elig = []
    with ProcessPoolExecutor(32) as ex:
        for v in ex.map(_scan, [(p, flagged) for p in pages]):
            elig += v
    elig = [r for r in elig if (r["page"], r["wid"]) not in done]
    was_flagged = {(r["page"], r["wid"]): bool(r["flagged"]) for r in elig}
    rng = random.Random(seed)
    rng.shuffle(elig)
    pool = [(r["page"], r["wid"]) for r in elig[:n * 12]]
    print("scanning %d candidate runs for a cut the snap would move >= %.1fu"
          % (len(pool), min_move))

    def mid(ch):
        return (sum(q[0] for q in ch) / len(ch), sum(q[1] for q in ch) / len(ch))

    got = []
    with ProcessPoolExecutor(32) as ex:
        for key, r in zip(pool, ex.map(_detail, pool)):
            if not r or not r.get("cands"):
                continue
            cm = [mid(c) for c in r["cands"]]
            bs = [mid(c) for g in (r.get("build") or []) for c in g]
            if not bs:
                continue
            move = max(min(math.dist(b, q) for q in cm) for b in bs)
            if move < min_move:
                continue
            r["snap_move"] = round(move, 3)
            # The cut we ALREADY make becomes one of the choices, per joint. A run has several
            # joints and the verdict is one per run, so "ours is right here and wrong there"
            # was unsayable (Abdullah, 2026-09-19: "WHAT IF SOME OF HOURS ARE CORRECT AND SOME
            # ARE NOT"). Appending them to `cands` makes every joint answerable on its own with
            # the machinery that already exists -- selection, rotation and the verdict record
            # all key on the candidate index.
            r["ours"] = list(range(len(r["cands"]), len(r["cands"]) + len(bs)))
            for g in (r.get("build") or []):
                for ch in g:
                    r["cands"].append(ch)
            got.append(r)
            if len(got) >= n:
                break
    got.sort(key=lambda r: -r["snap_move"])
    for i, r in enumerate(got):
        r["i"] = i
        # carry the audit's own verdict through: `--report` splits its accuracy by whether the
        # audits flag the run, and a sheet that called every run clean would quietly answer
        # that the build is right where nothing flags it -- the one figure that split exists
        # to test.
        r["flagged"] = was_flagged.get((r["page"], r["wid"]), False)
    os.makedirs(os.path.dirname(SHEET), exist_ok=True)
    with open(SHEET, "w", encoding="utf-8") as f:
        json.dump(got, f, ensure_ascii=False)
    print("wrote %d runs to %s" % (len(got), SHEET))
    if got:
        print("  snap moves the cut by: median %.2fu  max %.2fu"
              % (sorted(r["snap_move"] for r in got)[len(got) // 2],
                 max(r["snap_move"] for r in got)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", action="store_true")
    ap.add_argument("--only", metavar="PAGE:WID,...",
                    help="re-ask exactly these runs")
    ap.add_argument("--serve", action="store_true")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--migrate", metavar="OLD_JSONL")
    ap.add_argument("--flagged", type=int, default=50)
    ap.add_argument("--clean", type=int, default=50)
    ap.add_argument("--seed", type=int, default=20260916)
    ap.add_argument("--pages", nargs=2, type=int, default=[1, 604])
    ap.add_argument("--port", type=int, default=8779)
    ap.add_argument("--disagree", type=int, metavar="N",
                    help="build a sheet of N runs where snapping would MOVE the cut")
    ap.add_argument("--min-move", type=float, default=1.0)
    a = ap.parse_args()
    if a.only:
        return build_only(a.only)
    if a.disagree:
        return build_disagree(a.disagree, a.seed, range(a.pages[0], a.pages[1] + 1), a.min_move)
    if a.build:
        return build(a.flagged, a.clean, a.seed, range(a.pages[0], a.pages[1] + 1))
    if a.migrate:
        return migrate(a.migrate)
    if a.report:
        return report()
    if a.serve:
        if not os.path.exists(SHEET):
            return print("build the sheet first: python3 tools/partition_sheet.py --build")
        print("http://127.0.0.1:%d/?user=abdullah" % a.port)
        return ThreadingHTTPServer(("127.0.0.1", a.port), Handler).serve_forever()
    ap.error("give --build, --serve or --report")


if __name__ == "__main__":
    main()
