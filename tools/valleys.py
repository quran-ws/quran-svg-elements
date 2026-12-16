#!/usr/bin/env python3
"""Where a run's letters meet, found in the ink and COUNTED by the text.

    python3 tools/valleys.py --check 1 604 --jobs 32     # against the build's own boundaries
    python3 tools/valleys.py --show 54 3:35:17           # one word, in detail

Abdullah, 2026-09-16: "I meant the tooth, how can we use teeth better". Three ways of detecting
the teeth themselves were measured and all failed (docs/defects/letterform_joint_probe.json):
in a joined run a tooth is continuous with its neighbours in every direction, so neither a
horizontal cut nor a vertical projection separates it, and the peak is simply the wrong target.

What the failures point at is the space BETWEEN the teeth. A valley in the run's ink is a joint,
and a valley is a minimum, which does not care what stands over it -- the shadowing that defeats
every peak detector leaves a minimum exactly where it was.

Valleys alone over-generate about three to one; that was measured this morning for every
formulation of "the line goes sharply up". Abdullah's contribution is the half that fixes it:
THE TEXT SAYS HOW MANY THERE ARE. A run of n letters has n-1 joints, so the problem stops being
"here are some candidates, pick the right ones" and becomes "here are n-1 slots and a list of
candidates, assign them" -- a different and far more constrained object. That is what `counted`
does, and it is the whole idea.

The mass profile is the instrument: the ink's pixel count per column. A letter's body is a
maximum of it and a joint is a minimum.

MEASURED 2026-09-16, over 158,362 joints (`--recall 1 604`). Quote the LIFT, never the bare
recall: the candidate set over-generates 6.7x and its valleys sit about 1.3u apart, so "there
is a valley within 1u" is something a randomly chosen x satisfies 72% of the time. The honest
form pairs every true joint with a sham one -- same run, same candidates, same density, wrong
place:

  window        true    sham    lift
  within 0.25u   75%     31%    44 pts     <- quote this one
  within 0.50u   87%     50%    37 pts
  within 1.00u   97%     72%    25 pts     <- 97% alone is nearly chance, and means nothing
  median distance to the nearest candidate: true 0.08u, sham 0.49u

  the joint is the NEAREST candidate        32%
  joints with no valley within 2u          592       0.37%

So the instrument carries real signal and it is strongest at tight tolerance: three quarters of
joints have a valley within a quarter unit against 31% by chance. But the answer is in the set
only in the sense that a 6.7x over-generated set contains most things, and the joint is the
nearest candidate just 32% of the time. Detection is NOT solved and ranking by depth or
proximity is not the assignment rule -- which is why `counted` agrees with the build only 51%
of the time. The work is assignment, and the argument is for scoring the LETTERS a partition
produces rather than the valleys it cuts at.

The third line is a correction. This file used to claim a minimum "cannot be shadowed, because
ink above only ever adds" -- an outside reader objected that adding a non-negative u(x) to b(x)
can fill a valley in and erase its minimum, and he is right. It happens 592 times, and those
joints carry a median 78% of the run's tallest column: they are not shadowed, they are FILLED.
Rare, but real, so the valley set is high-recall and not complete, and anything built on it
needs a fallback for the 0.37%.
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

Z = 16
MIN_SEP = 1.2          # two joints cannot be closer than this, in page units
SMOOTH = 0.16          # smooth the mass profile over this much width


def mass_profile(polys):
    """(mass per column, x of the first column, columns per page unit).

    The ink's pixel count per column, lightly smoothed. A letter's body is a maximum of it, a
    joint a minimum. Ink drawn above a tooth adds to the tooth's column rather than hiding it,
    so the profile survives the shadowing that defeats every top-edge detector -- but it is not
    immune: enough added mass FILLS a valley and erases the minimum, 592 joints of 158,362.
    """
    x0, y0, x1, y1 = L.bbox(polys)
    g = L.raster(polys, x0 - .5, y0 - .5, x1 - x0 + 1, y1 - y0 + 1, Z)
    if not g.any():
        return None, None, Z
    m = g.sum(0).astype(float) / Z          # in page units of height
    k = max(1, int(SMOOTH * Z))
    ker = np.ones(2 * k + 1) / (2 * k + 1)
    m = np.convolve(np.pad(m, k, mode="edge"), ker, mode="valid")
    return m, x0 - .5, Z


def candidates(polys):
    """[(x, depth)…] — every local minimum of the mass profile, deepest first.

    `depth` is the prominence: how much mass stands over the valley on its shallower side. A
    real joint is a deep valley between two letter bodies; a dip inside one letter is shallow.
    """
    m, ox, z = mass_profile(polys)
    if m is None or len(m) < 5:
        return []
    out = []
    for i in range(1, len(m) - 1):
        if not (m[i] <= m[i - 1] and m[i] < m[i + 1]):
            continue
        l = i
        while l > 0 and m[l - 1] >= m[l]:
            l -= 1
        r = i
        while r < len(m) - 1 and m[r + 1] >= m[r]:
            r += 1
        depth = min(m[l], m[r]) - m[i]
        if depth <= 0:
            continue
        out.append((ox + i / z, float(depth), float(m[i])))
    out.sort(key=lambda t: -t[1])
    return out


def counted(polys, n):
    """The n-1 joints of a run of n letters: the deepest valleys, kept in reading order.

    The count is the point. Taking "every valley deeper than T" is a threshold on a quantity
    with no empty band and it over-generates; taking exactly as many as the text says there are
    needs no threshold at all. Two joints may not sit within MIN_SEP of each other, which is the
    only geometric constraint and comes from the letterforms, not from tuning.
    """
    if n < 2:
        return []
    want = n - 1
    picked = []
    for x, depth, mass in candidates(polys):
        if any(abs(x - p[0]) < MIN_SEP for p in picked):
            continue
        picked.append((x, depth, mass))
        if len(picked) == want:
            break
    picked.sort(key=lambda t: -t[0])          # reading order: right to left
    return picked



# ------------------------------------------------------------------ recall
def recall_page(page, flagged):
    """For each joint the build cuts: is there a valley ANYWHERE near it?

    This is the question the counted-valley idea stands or falls on, and it is not the same as
    the agreement measured by --check. --check asks whether the n-1 DEEPEST valleys land on the
    joints, which is a question about how candidates are RANKED and assigned. This asks whether
    the joint is in the candidate set at all. If it is not, no assignment scheme can recover it
    and the instrument itself is wrong.

    The researcher's objection, 2026-09-16, is exactly this: a minimum of the body's own mass
    need not survive in the total. Ink drawn over a joint -- a kashida, a dagger alef, the tail
    of the letter before -- ADDS to the joint's column, and enough of it fills the valley in.
    The docstring at the top of this file says that cannot happen. This measures whether it does.
    """
    rng = np.random.default_rng(page * 7919)
    rows = []
    for wid, run, ls in _run_letters(page):
        polys = [q for _i, _c, pl in ls for q in pl]
        have = _boundaries(page, wid, ls)
        if have is None:
            continue
        cand = candidates(polys)
        if not cand:
            continue
        m, ox, z = mass_profile(polys)
        xs = np.array([c[0] for c in cand])
        bx0, _by0, bx1, _by1 = L.bbox(polys)
        bad = any((wid, i) in flagged for i, _c, _p in ls)
        peak = float(np.max(m)) if m is not None and len(m) else 0.0
        for b in have:
            near = min(cand, key=lambda c: abs(c[0] - b))
            # `cand` is sorted by DEPTH, so this index is the prominence rank of whichever
            # candidate sits nearest the reference: 0 means the nearest one is also the
            # deepest valley in the run. It is a measure of the RANKING, not of coverage.
            rank = sorted(range(len(cand)), key=lambda k: abs(cand[k][0] - b))[0]
            j = int(round((b - ox) * z)) if m is not None else -1
            at = float(m[j]) if m is not None and 0 <= j < len(m) else float("nan")
            # a SHAM joint: same run, same candidates, same density, wrong place
            sham = float("nan")
            for _ in range(20):
                sx = rng.uniform(bx0, bx1)
                if all(abs(sx - t) >= 2.0 for t in have):
                    sham = float(np.abs(xs - sx).min())
                    break
            rows.append((abs(near[0] - b), rank, at, peak, bad, sham, len(cand), len(ls) - 1))
    return rows


def _recall_one(page):
    return recall_page(page, _geo_index().get(page, set()))



# ------------------------------------------------------------------ oracle
def assign(cand_xs, refs, tol=None):
    """Best COMPATIBLE assignment: one candidate per joint, in reading order, MIN_SEP apart.

    Per-joint coverage does not make a partition. Every joint of a run can have a candidate
    within a unit while no choice satisfies all of them at once -- two joints wanting the same
    valley, or two valleys closer together than a letter can be. Asked for 2026-09-16 by the
    reader reviewing the brief, and he is right that it is the measurement that separates a
    candidate-set limit from a ranking limit, and that it needs no scorer to run.

    This is the ORACLE: it is allowed to see the reference boundaries and pick the compatible
    sequence closest to them. Its error is the best any selector could do on this candidate set,
    so the baseline sits above it and the gap between them is what ranking can still win.

    `cand_xs` descending (reading order, right to left). Returns [x…] or None if infeasible.
    """
    m, n = len(cand_xs), len(refs)
    if n == 0:
        return []
    if m < n:
        return None
    INF = float("inf")

    def cost(j, k):
        d = abs(cand_xs[j] - refs[k])
        return INF if (tol is not None and d > tol) else d

    dp = [[INF] * m for _ in range(n)]
    par = [[-1] * m for _ in range(n)]
    for j in range(m):
        dp[0][j] = cost(j, 0)
    for k in range(1, n):
        ptr, best, barg = 0, INF, -1
        for j in range(m):
            # candidates are descending, so the set of valid predecessors only grows
            while ptr < m and cand_xs[ptr] >= cand_xs[j] + MIN_SEP:
                if dp[k - 1][ptr] < best:
                    best, barg = dp[k - 1][ptr], ptr
                ptr += 1
            c = cost(j, k)
            if best < INF and c < INF:
                dp[k][j] = best + c
                par[k][j] = barg
    j = min(range(m), key=lambda t: dp[n - 1][t])
    if dp[n - 1][j] == INF:
        return None
    out = []
    for k in range(n - 1, -1, -1):
        out.append(cand_xs[j])
        j = par[k][j]
    return out[::-1]


def oracle_page(page):
    rows = []
    for wid, run, ls in _run_letters(page):
        polys = [q for _i, _c, pl in ls for q in pl]
        refs = _boundaries(page, wid, ls)
        if not refs:
            continue
        cand = candidates(polys)
        if not cand:
            continue
        refs = sorted(refs, reverse=True)                   # reading order
        xs = sorted((c[0] for c in cand), reverse=True)
        per = [min(abs(x - b) for x in xs) for b in refs]    # per-joint coverage
        base = [t[0] for t in counted(polys, len(ls))]       # today's prominence pick
        best = assign(xs, refs)
        rows.append({
            "n": len(refs),
            "cover1": all(d <= 1.0 for d in per),
            "cover05": all(d <= 0.5 for d in per),
            "feas1": assign(xs, refs, 1.0) is not None,
            "feas05": assign(xs, refs, 0.5) is not None,
            "base": [abs(a - b) for a, b in zip(base, refs)] if len(base) == len(refs) else None,
            "orac": [abs(a - b) for a, b in zip(best, refs)] if best else None,
        })
    return rows


def _oracle_one(page):
    return oracle_page(page)


# ---------------------------------------------------------------- validation
def _run_letters(page):
    """[(wid, run, [(idx, ch, polys)…])…] from the emitted build."""
    try:
        words, _ = L.read_words(page, svg_dir=L.LETTERS_SVG)
    except FileNotFoundError:
        return []
    out = []
    for w in words:
        by = collections.defaultdict(list)
        for m in re.finditer(r'<g class="letter"([^>]*)>(.*?)</g>', w["inner"], re.S):
            at = L.parse_attrs(m.group(1))
            if at.get("data-unsplit") == "1":
                continue
            polys = [q for p in re.findall(r'<path ([^>]*?)/>', m.group(2))
                     for pa in [L.parse_attrs(p)]
                     if pa.get("data-kind") == "body" and pa.get("d")
                     for q in L.flatten(pa["d"])]
            if polys:
                by[at.get("data-run")].append((int(at.get("data-index", -1)),
                                               at.get("data-text"), polys))
        for run, ls in by.items():
            if len(ls) > 1:
                ls.sort()
                out.append((w["wid"], run, ls))
    return out


def _boundaries(page, wid, ls):
    """The build's own joint positions — the CUT LINES, from the cut record.

    Not the midpoint between two letter boxes. Letters interlock, so for an overlapping pair the
    midpoint of their boxes is nowhere near where the cut actually fell, and comparing valleys
    against it measures the proxy rather than the build.
    """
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
            pts = [pt for pl in (c.get("polys") or [c.get("poly") or []]) for pt in pl]
            if not pts:
                return None
            out.append(float(np.mean([pt[0] for pt in pts])))
        return out
    return None


def check_page(page, flagged):
    rows = []
    for wid, run, ls in _run_letters(page):
        polys = [q for _i, _c, pl in ls for q in pl]
        got = counted(polys, len(ls))
        if len(got) != len(ls) - 1:
            rows.append((page, wid, "".join(c for _i, c, _p in ls), None, None))
            continue
        have = _boundaries(page, wid, ls)
        if have is None:
            continue
        bad = any((wid, i) in flagged for i, _c, _p in ls)
        for b, (v, _d, _m) in zip(have, got):
            rows.append((page, wid, "".join(c for _i, c, _p in ls), abs(b - v), bad))
    return rows


def _check_one(page):
    geo = _geo_index()
    return check_page(page, geo.get(page, set()))


_GEOIDX = None


def _geo_index():
    global _GEOIDX
    if _GEOIDX is None:
        _GEOIDX = collections.defaultdict(set)
        f = os.path.join(L.ROOT, "docs", "defects", "letter_geometry.json")
        if os.path.exists(f):
            for x in json.load(open(f, encoding="utf-8")):
                _GEOIDX[x["page"]].add((x["wid"], x["idx"]))
    return _GEOIDX


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", nargs=2, type=int, metavar=("FIRST", "LAST"))
    ap.add_argument("--recall", nargs=2, type=int, metavar=("FIRST", "LAST"))
    ap.add_argument("--oracle", nargs=2, type=int, metavar=("FIRST", "LAST"))
    ap.add_argument("--show", nargs=2, metavar=("PAGE", "WID"))
    ap.add_argument("--jobs", type=int, default=32)
    a = ap.parse_args()

    if a.show:
        page, wid = int(a.show[0]), a.show[1]
        for w, run, ls in _run_letters(page):
            if w != wid:
                continue
            polys = [q for _i, _c, pl in ls for q in pl]
            chars = "".join(c for _i, c, _p in ls)
            print("run %s — %d letters, so %d joints" % (chars, len(ls), len(ls) - 1))
            bs = _boundaries(page, wid, ls)
            print("  the build cuts them at:  %s"
                  % (["%.2f" % b for b in bs] if bs else "no cut record"))
            print("  the deepest valleys are: %s"
                  % ["%.2f (depth %.2f)" % (x, d) for x, d, _m in counted(polys, len(ls))])
            print("  all candidates:          %s"
                  % ["%.2f/%.2f" % (x, d) for x, d, _m in candidates(polys)[:10]])
        return


    if a.recall:
        pages = list(range(a.recall[0], a.recall[1] + 1))
        rows = []
        with ProcessPoolExecutor(min(a.jobs, len(pages))) as ex:
            for v in ex.map(_recall_one, pages):
                rows += v
        d = np.array([r[0] for r in rows])
        rk = np.array([r[1] for r in rows])
        at = np.array([r[2] for r in rows])
        pk = np.array([r[3] for r in rows])
        bad = np.array([bool(r[4]) for r in rows])
        sham = np.array([r[5] for r in rows])
        ncand = np.array([r[6] for r in rows], dtype=float)
        njoint = np.array([r[7] for r in rows], dtype=float)
        print("joints examined %s" % "{:,}".format(len(rows)))
        print("\nthe candidate set over-generates %.1fx (p50): %.0f valleys per run, %.0f joints wanted"
              % (np.median(ncand / np.maximum(njoint, 1)), np.median(ncand), np.median(njoint)))
        print("\nis the joint IN the candidate set, ABOVE CHANCE?  A sham joint is a random x in")
        print("the same run, 2u clear of every true joint: same candidates, same density, wrong place.")
        print("  %-12s %11s %11s %9s" % ("window", "true", "sham", "lift"))
        okm = np.isfinite(sham)
        for w in (0.25, 0.5, 1.0, 2.0):
            tr, sh = 100 * (d[okm] <= w).mean(), 100 * (sham[okm] <= w).mean()
            print("  within %-5.2fu %10.0f%% %10.0f%% %8.0f pts" % (w, tr, sh, tr - sh))
        print("  median distance to nearest candidate: true %.2fu   sham %.2fu"
              % (np.median(d[okm]), np.median(sham[okm])))
        print("\nis the REFERENCE joint covered? (nearest valley of any depth; the reference is")
        print("the build's own cut, so this is coverage of the current solution, not of truth)")
        for name, sel in (("letters the audit calls clean", ~bad),
                          ("letters the audit flagged", bad)):
            v, r = d[sel], rk[sel]
            if not len(v):
                continue
            print("  %-30s n=%-7s within 0.5u %.0f%%  1u %.0f%%  2u %.0f%%  |  the nearest"
                  " candidate is also the deepest %.0f%% of the time"
                  % (name, "{:,}".format(len(v)), 100 * (v <= .5).mean(), 100 * (v <= 1).mean(),
                     100 * (v <= 2).mean(), 100 * (r == 0).mean()))
        ok = np.isfinite(at) & (pk > 0)
        print("\nmass standing ON the joint, as a fraction of the run's tallest column:")
        print("  joints WITH a valley within 1u   n=%-7s p50 %.2f  p90 %.2f"
              % ("{:,}".format(int((ok & (d <= 1)).sum())),
                 *np.percentile((at / pk)[ok & (d <= 1)], [50, 90])))
        f = ok & (d > 2)
        if f.any():
            print("  joints with NO valley within 2u  n=%-7s p50 %.2f  p90 %.2f   <- filled in"
                  % ("{:,}".format(int(f.sum())), *np.percentile((at / pk)[f], [50, 90])))
        return


    if a.oracle:
        pages = list(range(a.oracle[0], a.oracle[1] + 1))
        rows = []
        with ProcessPoolExecutor(min(a.jobs, len(pages))) as ex:
            for v in ex.map(_oracle_one, pages):
                rows += v
        nr = len(rows)
        print("runs %s   joints %s\n"
              % ("{:,}".format(nr), "{:,}".format(sum(r["n"] for r in rows))))
        print("does a WHOLE partition exist, not just per-joint coverage?")
        for lbl, ck, fk in (("every joint covered within 1.0u", "cover1", "feas1"),
                            ("every joint covered within 0.5u", "cover05", "feas05")):
            cov = 100 * np.mean([r[ck] for r in rows])
            fea = 100 * np.mean([r[fk] for r in rows])
            print("  %-34s %5.1f%% of runs  |  jointly assignable %5.1f%%  (lost %.1f pts)"
                  % (lbl, cov, fea, cov - fea))
        print("\nper-joint error against the reference boundary, page units:")
        print("  %-38s %8s %7s %7s %8s" % ("", "n", "p50", "p90", "<=1u"))
        for lbl, key in (("today: deepest valleys, in order", "base"),
                         ("ORACLE: best compatible assignment", "orac")):
            v = np.array([d for r in rows if r[key] for d in r[key]])
            print("  %-38s %8s %7.2f %7.2f %7.0f%%"
                  % (lbl, "{:,}".format(len(v)), *np.percentile(v, [50, 90]), 100 * (v <= 1).mean()))
        both = [r for r in rows if r["base"] and r["orac"]]
        b = np.array([max(r["base"]) for r in both])
        o = np.array([max(r["orac"]) for r in both])
        print("\nwhole runs where EVERY joint lands within 1u of the reference:")
        print("  today %.0f%%   oracle %.0f%%   (n=%s) -- the gap is what ranking can still win"
              % (100 * (b <= 1).mean(), 100 * (o <= 1).mean(), "{:,}".format(len(both))))
        return

    if not a.check:
        ap.error("give --check FIRST LAST, --recall FIRST LAST or --show PAGE WID")
    pages = list(range(a.check[0], a.check[1] + 1))
    rows = []
    with ProcessPoolExecutor(min(a.jobs, len(pages))) as ex:
        for v in ex.map(_check_one, pages):
            rows += v
    miss = [r for r in rows if r[3] is None]
    ok = [r for r in rows if r[3] is not None]
    d = np.array([r[3] for r in ok])
    bad = np.array([bool(r[4]) for r in ok])
    print("joints compared %s   (runs where the count could not be met: %d)"
          % ("{:,}".format(len(ok)), len(miss)))
    print("\ndistance from the build's joint to the counted valley, page units:")
    for name, sel in (("letters the audit calls clean", ~bad),
                      ("letters the audit flagged", bad)):
        v = d[sel]
        if not len(v):
            continue
        print("  %-30s n=%-7s p50 %.2f  p75 %.2f  p90 %.2f  |  within 1u %.0f%%"
              % (name, "{:,}".format(len(v)), *np.percentile(v, [50, 75, 90]),
                 100 * (v <= 1.0).mean()))


if __name__ == "__main__":
    main()
