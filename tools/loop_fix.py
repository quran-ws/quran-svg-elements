#!/usr/bin/env python3
"""QSVG_LOOP_FIX (default off, 2026-11-02): a looped letter keeps its loops. Acts on the realised VECTOR pieces, any
provenance but his own cuts, only where the cut rules say a loop is broken (loop-count: the letter closes fewer
loops than its (letter, form) does in >= 98% of the build; loop-split: a loop of the run's ink drawn by two letters).

The family (cut_rules_families_2026-11-01.md): the model's medial ه with one loop (36: p13 تشهد -- the ش holds the
right wall of the ه's top loop; p242 بجها -- the ج holds the ه's whole lower loop), the medial ف/ق with none in joint
copies and model runs (22 + 14 + 15 + 14), the copies' نهم/لهم. His records: a loop's ring is its letter's (م 385 of
385; his medial ه cuts sit across the joining stroke outside the loops, REPORT section 9).

The rule: for a flagged letter k, every counter of the run's outline whose ring (ink within RING u of it) is held
partly by k and partly by a neighbour j: the ring zone -- the counter offset outward by its own wall thickness (the
median ray from the counter to the outline, meem_vec.wall_profile) x WALL_K -- goes to k: k gets its pieces' union
with j's ink inside the zone, j keeps the rest. Exact booleans on the curves. Kept only when the rules then see the
loop whole and no gated rule fires that did not before; j keeps a whole piece and >= KEEP of itself.
"""
import os

import numpy as np

ON = os.environ.get("QSVG_LOOP_FIX", "0") == "1"
LOOPED = set("مهوفقصضطظةعغ")
RING = 0.5            # u: the ring band read for shares (meem_ring's census band)
WALL_K = float(os.environ.get("QSVG_LOOP_FIX_WALL", "1.15") or 1.15)
KEEP = 0.6            # j keeps this share of itself
MIN_SH = 0.03
CRUMB = 0.15


class Decline(Exception):
    pass


def _dilate(p, r):
    import pathops
    s = pathops.Path()
    s.addPath(p)
    s.stroke(2 * r, pathops.LineCap.ROUND_CAP, pathops.LineJoin.ROUND_JOIN, 4.0)     # in place
    s.convertConicsToQuads()
    return pathops.op(p, s, pathops.PathOp.UNION)


def _poly_path(P):
    import pathops
    q = pathops.Path()
    for i, (x, y) in enumerate(P):
        (q.moveTo if i == 0 else q.lineTo)(float(x), float(y))
    q.close()
    q.simplify()          # a sampled counter can touch itself at a sharp tip; booleans refuse a self-crossing path
    return q


def _flagged(h, chars):
    """Letters the loop rules accuse: loop-count names k; loop-split names a pair by its letters."""
    out = set()
    for k, _w in (h or {}).get("loop-count", []):
        if k is not None:
            out.add(k)
    for _k, w in (h or {}).get("loop-split", []):
        pair = w.split()[-1]
        for k, c in enumerate(chars):
            if c in pair and c in LOOPED:
                out.add(k)
    return out


def apply(main_d, pieces, chars, forms, notes=None, text="", index=None, page=0, wid="", ri=0):
    import pathops
    from tools import copy_rulecheck as RC
    from tools import letters_lib as L
    from tools import meem_vec as MV
    from tools import path_split as PS
    from tools import teeth_fix as TF
    from tools import reported_checks as RCK
    if not any(c in LOOPED for c in chars):
        return pieces
    try:
        h0 = RC.judge_k(pieces, chars, page, wid, ri, rules=RC.GUARD)
    except Exception as e:                       # noqa: BLE001
        if notes is not None:
            notes.append("loop-fix-error:judge:%s:%s" % (type(e).__name__, text))
        return pieces
    ks = sorted(k for k in _flagged(h0, chars) if chars[k] in LOOPED)
    if not ks:
        return pieces
    out = list(pieces)
    try:
        subs = L.parse_d(main_d)
        polys = L.flatten(main_d)
        hs = MV._holes(subs, polys)
        holes = [np.asarray(PS.sample_contour(subs[i], per=16), float) for i in hs]
        if not holes:
            raise Decline("no-counter")
        R = TF._R(main_d, out, chars)
        Z = 12
        x0, y0 = R["fr"][0], R["fr"][1]
        moved_any = False
        for k in ks:
            for hp in holes:
                hpath = _poly_path(hp)
                try:
                    band = pathops.op(_dilate(hpath, RING), hpath, pathops.PathOp.DIFFERENCE)
                except pathops.PathOpsError:
                    continue
                # ring shares on the raster
                bm = RCK._fit(RCK.ras(L.flatten(L.path_d(band)), R["fr"]), R["ink"].shape) & R["ink"]
                v = R["lab"][bm]
                v = v[v >= 0]
                if not v.size:
                    continue
                sh = np.bincount(v, minlength=len(out)) / v.size
                if sh[k] < MIN_SH:
                    continue
                others = [j for j in range(len(out)) if j != k and sh[j] >= MIN_SH]
                if not others:
                    continue
                looped_o = [j for j in others if chars[j] in LOOPED]
                if looped_o and sh[k] < max(sh[j] for j in looped_o):
                    continue                     # another looped letter holds more of this ring: its loop
                _H, _N, r = MV.wall_profile(polys, hp)
                fin = np.isfinite(r)
                if fin.sum() < 0.3 * len(r):
                    continue
                w = float(np.median(r[fin])) * WALL_K
                zone = _dilate(hpath, w)
                for j in others:
                    if index is not None and abs(index[j] - index[k]) != 1:
                        continue
                    pk, pj = L.to_path(out[k]), L.to_path(out[j])
                    take = pathops.op(pj, zone, pathops.PathOp.INTERSECTION)
                    if abs(take.area) < 1e-4:
                        continue
                    nk = pathops.op(pk, take, pathops.PathOp.UNION)
                    nj = pathops.op(pj, zone, pathops.PathOp.DIFFERENCE)
                    nk.simplify()
                    nj.simplify()
                    if abs(nj.area) < KEEP * abs(pj.area):
                        raise Decline("emptied-%d" % j)
                    cj = sorted(MV.components(nj), key=lambda t: -t[0])
                    n0 = len(MV.components(pj))
                    if len(cj) > n0:
                        # the zone cut a corner of j off: a part under CRUMB of j that touches k is k's (the wall's end)
                        keep = [q for _a, q in cj[:n0]]
                        for a_, q in cj[n0:]:
                            if a_ > CRUMB * abs(pj.area) or len(MV.components(pathops.op(nk, q, pathops.PathOp.UNION))) > len(MV.components(nk)):
                                raise Decline("splits-%d" % j)
                            nk = pathops.op(nk, q, pathops.PathOp.UNION)
                        nj = MV._union(keep)
                        nk.simplify()
                        nj.simplify()
                    if abs(abs(nk.area) + abs(nj.area) - abs(pk.area) - abs(pj.area)) > 1e-3 + 1e-3 * abs(pk.area):
                        raise Decline("area-not-conserved")
                    out[k], out[j] = L.path_d(nk), L.path_d(nj)
                    moved_any = True
        if not moved_any:
            raise Decline("nothing-to-move")
        h1 = RC.judge_k(out, chars, page, wid, ri, rules=RC.GUARD)
        if h1 is None:
            raise Decline("unjudged")
        still = _flagged(h1, chars) & set(ks)
        if still:
            raise Decline("still-broken")
        new = set(h1) - set(h0 or {})
        if new:
            raise Decline("new-" + "+".join(sorted(new)))
        if notes is not None:
            notes.append("loop-fix:%s:%s" % (",".join(map(str, ks)), text))
        return out
    except Decline as e:
        if notes is not None:
            notes.append("loop-fix-declined:%s:%s" % (e, text))
    except Exception as e:                       # noqa: BLE001
        if notes is not None:
            notes.append("loop-fix-error:%s:%s" % (type(e).__name__, text))
    return pieces
