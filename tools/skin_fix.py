#!/usr/bin/env python3
"""QSVG_SKIN_FIX (default off, 2026-11-02): no letter keeps a skin of ink along its neighbour's stroke.

The `sliver` rule's defect (his eye 17 of 19): a strip of letter k thinner than 2 x SKIN pen lying where the run's
ink is a full stroke -- the cut ran lengthwise along the stroke (model: p145 6:132:1 لكل, the ل holds a skin along
the ك's base; p107 5:3:15 لنطيحة, the ن along the ط's; copies: بى, لى). On the realised VECTOR pieces: k's thin part
is k minus its opening by SKIN pen (erosion and dilation done with path strokes, exact booleans), kept where the
union of k and its neighbour j is thick there (the union's own opening covers it: a thin stroke of k's own -- a
hairline tail, a tooth's tip -- is thin in the union too and stays). Each such strip of >= MIN_A pen^2 that touches j
goes to j. Kept only when the cut rules then see no sliver on k and nothing new. Never on his cuts.
"""
import os

import numpy as np

ON = os.environ.get("QSVG_SKIN_FIX", "0") == "1"
SKIN = 0.3            # pen: the sliver rule's opening radius
MIN_A = 0.5           # pen^2
GIVE_MAX = float(os.environ.get('QSVG_SKIN_FIX_MAX', '0.15') or 0.15)   # of k: the 0.15 wrong-ink share
CRUMB = 0.15          # of k: an end of stroke cut off by the strip
EPS = 0.03            # pen: the union's opening is widened by this before the cover test (rounding)


class Decline(Exception):
    pass


def _stroked(p, r):
    import pathops
    s = pathops.Path()
    s.addPath(p)
    s.stroke(2 * r, pathops.LineCap.ROUND_CAP, pathops.LineJoin.ROUND_JOIN, 4.0)
    s.convertConicsToQuads()
    return s


def opening(p, r):
    import pathops
    er = pathops.op(p, _stroked(p, r), pathops.PathOp.DIFFERENCE)
    if abs(er.area) < 1e-9:
        return er
    return pathops.op(er, _stroked(er, r), pathops.PathOp.UNION)


def apply(main_d, pieces, chars, forms, notes=None, text="", index=None, page=0, wid="", ri=0):
    import pathops
    from tools import copy_rulecheck as RC
    from tools import letters_lib as L
    from tools import meem_vec as MV
    from tools import island_fix as IF
    _his_pair = IF._his_pair
    try:
        h0 = RC.judge_k(pieces, chars, page, wid, ri, rules=RC.GUARD)
    except Exception as e:                       # noqa: BLE001
        if notes is not None:
            notes.append("skin-fix-error:judge:%s:%s" % (type(e).__name__, text))
        return pieces
    ks = sorted({k for k, _w in (h0 or {}).get("sliver", []) if k is not None})
    if not ks:
        return pieces
    out = list(pieces)
    try:
        pen = IF._pen(main_d)
        moved = []
        for k in ks:
            pk = L.to_path(out[k])
            thin = pathops.op(pk, opening(pk, SKIN * pen), pathops.PathOp.DIFFERENCE)
            for j in (k - 1, k + 1):
                if not 0 <= j < len(out) or not out[j] or (index is not None and abs(index[j] - index[k]) != 1):
                    continue
                pj = L.to_path(out[j])
                U = pathops.op(pk, pj, pathops.PathOp.UNION)
                cover = _stroked(opening(U, SKIN * pen), EPS * pen)
                cover = pathops.op(opening(U, SKIN * pen), cover, pathops.PathOp.UNION)
                cand = pathops.op(thin, cover, pathops.PathOp.INTERSECTION)
                give = None
                for a, q in MV.components(cand):
                    if a < MIN_A * pen * pen:
                        continue
                    if len(MV.components(pathops.op(pj, q, pathops.PathOp.UNION))) > len(MV.components(pj)):
                        continue                 # does not touch j
                    give = q if give is None else pathops.op(give, q, pathops.PathOp.UNION)
                if give is None:
                    continue
                nk = pathops.op(L.to_path(out[k]), give, pathops.PathOp.DIFFERENCE)
                nj = pathops.op(pj, give, pathops.PathOp.UNION)
                nk.simplify()
                nj.simplify()
                n0 = len(MV.components(L.to_path(out[k])))
                ck = sorted(MV.components(nk), key=lambda t: -t[0])
                if len(ck) > n0:
                    # the strip held an end of k's stroke beyond it: a part under CRUMB of k that touches j goes with
                    # the strip (it is the same stroke of j's, past the skin); a larger one means the strip was k's
                    tail = ck[n0:]
                    if any(a_ > CRUMB * abs(L.to_path(out[k]).area) for a_, _q in tail):
                        continue
                    nk = MV._union([q for _a, q in ck[:n0]])
                    for _a, q in tail:
                        nj = pathops.op(nj, q, pathops.PathOp.UNION)
                        give = pathops.op(give, q, pathops.PathOp.UNION)
                    nk.simplify()
                    nj.simplify()
                if abs(give.area) > GIVE_MAX * abs(L.to_path(out[k]).area):
                    continue                     # a strip that large is a part of k, not a skin on j
                if _his_pair(chars, k, j):
                    continue
                out[k], out[j] = L.path_d(nk), L.path_d(nj)
                moved.append("%d>%d:%.2f" % (k, j, abs(give.area) / (pen * pen)))
        if not moved:
            raise Decline("no-strip")
        h1 = RC.judge_k(out, chars, page, wid, ri, rules=RC.GUARD)
        if h1 is None:
            raise Decline("unjudged")
        if any(k in ks for k, _w in h1.get("sliver", [])):
            raise Decline("still-sliver")
        new = set(h1) - set(h0 or {})
        if new:
            raise Decline("new-" + "+".join(sorted(new)))
        if notes is not None:
            notes.append("skin-fix:%s:%s" % (",".join(moved), text))
        return out
    except Decline as e:
        if notes is not None:
            notes.append("skin-fix-declined:%s:%s" % (e, text))
    except Exception as e:                       # noqa: BLE001
        if notes is not None:
            notes.append("skin-fix-error:%s:%s" % (type(e).__name__, text))
    return pieces
