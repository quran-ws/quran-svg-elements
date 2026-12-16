#!/usr/bin/env python3
"""Does a candidate generator OFFER the cut Abdullah accepted? Budget-matched.

    python3 tools/cand_bench.py                       # baseline vs the wide search
    python3 tools/cand_bench.py --budgets 12,24,48

`partition_sheet.py --report`'s 65.7% is frozen: it asks whether the set he was SHOWN on
2026-09-16 contained an acceptable cut, so it cannot score a generator written afterwards.
This asks the same question of any generator, against the same answers: for each of the 174
cuts he accepted, is there a candidate near it -- in POSITION and in ANGLE, because a chord
through the right point across the wrong direction is not his cut.

The reviewer's condition is kept: coverage is reported at a FIXED CANDIDATE BUDGET. A
generator that returns everything covers everything and has decided nothing, so the budget is
the axis the comparison lives on.

His picked_cuts are in the sheet's DISPLAY frame (x - x0, y1 - y). Candidates are generated in
page space and mapped through the same transform, or the two are measured in different rooms.
"""
import argparse
import json
import math
import os
import sys
from concurrent.futures import ProcessPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import letters_lib as L                  # noqa: E402
from tools import valleys as V                      # noqa: E402
from tools import partition_sheet as PS             # noqa: E402

VERDICTS = PS.VERDICTS

# the tolerances the ranking is normalised against; the reports apply them again as a test
POS_TOL = float(os.environ.get("QSVG_CAND_POS", "1.0"))
ANG_TOL = float(os.environ.get("QSVG_CAND_ANG", "15.0"))


def _mid(ch):
    pts = [p for p in ch]
    return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))


def _ang(ch):
    a = math.degrees(math.atan2(ch[-1][0] - ch[0][0], ch[-1][1] - ch[0][1])) % 180
    return min(a, 180 - a) if a <= 90 else a - 180 if False else a


def _angdiff(a, b):
    d = abs(a - b) % 180
    return min(d, 180 - d)


def rows():
    """One record per reviewed run that carries accepted cuts."""
    out, seen = [], set()
    for line in open(VERDICTS, encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        if r.get("verdict") != "pick" or not r.get("picked_cuts"):
            continue
        k = (r["page"], r["wid"])
        if k in seen:
            continue
        seen.add(k)
        out.append(r)
    return out


def geometry(page, wid):
    for w, _run, ls in V._run_letters(page):
        if w != wid:
            continue
        ls = sorted(ls)
        polys = [q for _i, _c, pl in ls for q in pl]
        return polys, len(ls) - 1
    return None, 0


# ------------------------------------------------------------------ generators
def gen_baseline(polys, want, budget):
    """Today's generator: one chord per place, SPREAD apart, angle = the narrowest crossing."""
    old = PS.NECKS
    try:
        PS.NECKS = budget
        return PS.necks_of(polys, want)[:budget]
    finally:
        PS.NECKS = old


def gen_wide(polys, want, budget, spread=0.6, per_place=3, sep=14):
    """Finer positions, and SEVERAL angles kept per place instead of only the shortest.

    The reviewer's first item. `best_angle` collapses each place to its narrowest near-vertical
    crossing, which discards every alternative before the selector can weigh one; and `SPREAD`
    1.2 samples places about as coarsely as a letter is wide. So: halve the spacing, and at each
    place keep up to `per_place` angles that differ by at least `sep` degrees, shortest first --
    a slightly longer chord in a different direction is exactly the thing the fixed angle threw
    away. Interleaved place-major so that truncating at the budget keeps the coverage of PLACES
    and spends what is left on alternatives.
    """
    places = _places(polys, want, spread)
    per = []
    for c in places:
        opts = []
        for d in range(PS.ANGLES[0], PS.ANGLES[1] + 1, 2):
            ch = PS.chord_at(polys, c, d)
            ln = PS._len(ch)
            if ln < 0.2 or ln > PS.MAX_LEN or not PS.solid(polys, ch):
                continue
            opts.append((ln, d, ch))
        opts.sort()
        kept = []
        for ln, d, ch in opts:
            if any(_angdiff(d, dd) < sep for _l, dd, _c in kept):
                continue
            kept.append((ln, d, ch))
            if len(kept) >= per_place:
                break
        per.append([ch for _l, _d, ch in kept])
    out = []
    for rank in range(per_place):
        for lst in per:
            if rank < len(lst):
                out.append(lst[rank])
    return out[:budget]


def _places(polys, want, spread):
    """Where a cut could go, as points — the neck finder's places, sampled at `spread`."""
    import numpy as np
    from scipy import ndimage
    from tools.build_letter_variants_page import all_necks
    x0, y0, x1, y1 = L.bbox(polys)
    ox, oy = x0 - .5, y0 - .5
    ink = L.raster(polys, ox, oy, x1 - x0 + 1, y1 - y0 + 1, PS.Z)
    lab = np.where(ink, 0, -1).astype(np.int16)
    ns = all_necks(polys, lab, {"z": PS.Z, "x0": ox, "y0": oy}, max_n=400, min_gap=0.25)
    dt = ndimage.distance_transform_edt(ink)
    keep = []
    for ch in ns:
        mx, my = _mid(ch)
        c = int(np.clip((mx - ox) * PS.Z, 0, ink.shape[1] - 1))
        r = int(np.clip((my - oy) * PS.Z, 0, ink.shape[0] - 1))
        thick = 2 * float(dt[r, c]) / PS.Z
        ln = PS._len(ch)
        a = _ang(ch)
        if (ln >= max(0.5 * thick, PS.MIN_LEN) and ln <= PS.MAX_LEN
                and min(a, 180 - a) <= PS.MAX_OFF_VERT and PS.solid(polys, ch)):
            keep.append((mx, [mx, my]))
    keep.sort(key=lambda t: -t[0])
    out = []
    for mx, c in keep:
        if any(abs(mx - m) < spread for m, _ in out):
            continue
        out.append((mx, c))
    return [c for _m, c in out]


GENS = {"baseline": gen_baseline, "wide": gen_wide}


def gen_gpu(polys, want, budget, spread=0.6, per_place=5, sep=14, lo=-60, hi=60, step=2):
    """The wide search, shortlisted on the GPU and then VALIDATED on the exact contours.

    Same shape as `gen_wide` and a different price. `gen_wide` walks every angle at every place
    against the exact polygons -- 61 angles x 40 places of Python ray marching. This rasters the
    run once, walks all of them as one gather, keeps `per_place` angles that differ by `sep`,
    and only then re-walks the survivors exactly. The raster proposes, the geometry decides:
    the chords that leave here have been produced by `chord_at`, the same call the browser makes
    when Abdullah turns a cut, so nothing downstream can tell this generator from the old one
    except by which cuts it offers.

    The angle band is wider than `partition_sheet.ANGLES` (-40..40) on purpose. His cuts sit a
    median 19 degrees off vertical, but that is a distribution, not a constant, and the band has
    to be able to contain the tail rather than be centred on the median.
    """
    from tools import gpu_chords as GC
    places = _places(polys, want, spread)
    if not places:
        return []
    angles = list(range(lo, hi + 1, step))
    short = GC.search(polys, places, angles, min_len=PS.MIN_LEN, max_len=PS.MAX_LEN,
                      per_place=per_place, sep=sep)
    out = []
    for _pi, ang, _ln, _ch in short:
        c = places[_pi]
        exact = PS.chord_at(polys, c, ang)                  # exact geometry, never the raster
        ln = PS._len(exact)
        if ln < PS.MIN_LEN or ln > PS.MAX_LEN or not PS.solid(polys, exact):
            continue
        out.append(exact)
        if len(out) >= budget:
            break
    return out


GENS["gpu"] = gen_gpu


def gen_super(polys, want, budget, per_place=4, sep=14, lo=-60, hi=60, step=2, device="cpu"):
    """The baseline's own candidates FIRST, then alternatives -- a superset by construction.

    Measured 2026-09-17, and this is why it exists. `gen_wide` and `gen_gpu` both resample the
    places and re-choose the angles, so they are different sets, not bigger ones: against the
    120 cuts Abdullah accepted as drawn they LOSE 23 and 45 respectively, while gaining nothing
    there. A generator that drops cuts a human already accepted is not a wider search, it is a
    different search, and the regression set is what caught it.

    So the baseline's list is rank 0, unchanged and in its own order, and the extra angles fill
    the budget after it. Coverage cannot fall below the baseline at equal budget; the only
    question left is what the remaining slots buy.
    """
    base = gen_baseline(polys, want, budget)
    out = list(base[:budget])
    if len(out) >= budget:
        return out
    from tools import gpu_chords as GC
    places = _places(polys, want, 0.6)
    if not places:
        return out
    taken = [(_mid(c), _ang(c)) for c in out]
    short = GC.search(polys, places, list(range(lo, hi + 1, step)),
                      min_len=PS.MIN_LEN, max_len=PS.MAX_LEN, per_place=per_place,
                      sep=sep, device=device)
    for pi, ang, _ln, _ch in short:
        exact = PS.chord_at(polys, places[pi], ang)
        ln = PS._len(exact)
        if ln < PS.MIN_LEN or ln > PS.MAX_LEN or not PS.solid(polys, exact):
            continue
        m, a = _mid(exact), _ang(exact)
        if any(math.hypot(m[0] - tm[0], m[1] - tm[1]) < 0.3 and _angdiff(a, ta) < 6
               for tm, ta in taken):
            continue                                   # already offered, in substance
        out.append(exact)
        taken.append((m, a))
        if len(out) >= budget:
            break
    return out


GENS["super"] = gen_super




# ------------------------------------------------------------------ scoring
def score_run(args):
    r, budgets, gens = args
    polys, want = geometry(r["page"], r["wid"])
    if not polys:
        return None
    x0, y0, x1, y1 = L.bbox(polys)

    def to_disp(ch):
        return [[px - x0, y1 - py] for px, py in ch]

    his = [c for c in r["picked_cuts"]]
    out = {"page": r["page"], "wid": r["wid"], "flagged": r.get("flagged"),
           "joints": r.get("joints"), "n_his": len(his), "res": {}}
    for gname in gens:
        for b in budgets:
            try:
                cands = [to_disp(c) for c in GENS[gname](polys, want, b)]
            except Exception as e:
                out["res"]["%s@%d" % (gname, b)] = {"error": str(e)[:60]}
                continue
            per = []
            for hc in his:
                hm, ha = _mid(hc), _ang(hc)
                best, keep = None, (99.0, 99.0)
                for c in cands:
                    cm, ca = _mid(c), _ang(c)
                    dpos = math.hypot(cm[0] - hm[0], cm[1] - hm[1])
                    dang = _angdiff(ca, ha)
                    # Rank by how far the WORST of the two axes is from its threshold, not by
                    # position with angle as a tiebreak. Lexicographic (dpos, dang) picks the
                    # nearest candidate and then reports ITS angle, so adding a candidate that
                    # is nearer but worse-angled can turn a covered joint into an uncovered one
                    # -- a superset scored WORSE than the set it contains, which is arithmetic
                    # nonsense and is exactly what it did on 2026-09-17 before this was fixed.
                    # Coverage is an EXISTS, and this is the min over candidates of the same.
                    sc = max(dpos / POS_TOL, dang / ANG_TOL)
                    if best is None or sc < best:
                        best, keep = sc, (dpos, dang)
                per.append(keep)
            out["res"]["%s@%d" % (gname, b)] = {"n_cands": len(cands), "per": per}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--budgets", default="12,24")
    ap.add_argument("--gens", default="baseline,wide")
    ap.add_argument("--jobs", type=int, default=24)
    ap.add_argument("--json", default=os.path.join(L.ROOT, "docs", "defects", "cand_bench.json"))
    ap.add_argument("--pos", type=float, default=1.0, help="position tolerance, units")
    ap.add_argument("--ang", type=float, default=15.0, help="angle tolerance, degrees")
    a = ap.parse_args()
    budgets = [int(x) for x in a.budgets.split(",")]
    gens = a.gens.split(",")
    rs = rows()
    print("%d reviewed runs carrying %d accepted cuts\n" % (rs and len(rs), sum(len(r["picked_cuts"]) for r in rs)))
    with ProcessPoolExecutor(a.jobs) as ex:
        got = [x for x in ex.map(score_run, [(r, budgets, gens) for r in rs]) if x]
    json.dump(got, open(a.json, "w"), ensure_ascii=False)
    print("%-14s %7s %7s %7s %7s %7s" % ("generator@budget", "cuts", "cut-ok", "run-ok", "p50pos", "p50ang"))
    for gname in gens:
        for b in budgets:
            k = "%s@%d" % (gname, b)
            allper, runok, tot, cands = [], 0, 0, []
            for x in got:
                d = x["res"].get(k) or {}
                if "per" not in d:
                    continue
                tot += 1
                cands.append(d["n_cands"])
                ok = all(p <= a.pos and q <= a.ang for p, q in d["per"])
                runok += ok
                allper += d["per"]
            if not tot:
                continue
            cutok = sum(1 for p, q in allper if p <= a.pos and q <= a.ang)
            sp = sorted(p for p, _ in allper)
            sa = sorted(q for _, q in allper)
            print("%-14s %7d %6.1f%% %6.1f%% %7.2f %7.1f   (mean %.1f candidates)"
                  % (k, len(allper), 100 * cutok / len(allper), 100 * runok / tot,
                     sp[len(sp) // 2], sa[len(sa) // 2], sum(cands) / len(cands)))
    print("\ntolerance: position <= %.2fu and angle <= %.0f deg" % (a.pos, a.ang))


if __name__ == "__main__":
    main()
