#!/usr/bin/env python3
"""QSVG_ISLAND_FIX (default off, 2026-11-02): no letter drawn in two pieces on one contour where his cuts never draw
it so. Acts on the realised VECTOR pieces (after the copy or the model is realised and the reported-case fixes ran),
which is where the islands are made: QSVG_ISLANDS (2026-10-08) worked on the masks and could not reach them
(.cache/reports/p6_elastic_islands.md: 0 of 206 model islands were in the masks).

Two shapes of the same fault, told apart by the island's size:
  * a SMALL detached piece of letter k (< GIVE_FRAC of k's main piece) lying against neighbour j -- a corner of j's
    ink the cut left in k's colour (p107 5:5:17 لمحصنت: a wedge of the م in the ح's colour; p161 لمجر: the ج's foot
    in the ر's) -> the piece goes to the neighbour it touches most;
  * a LARGE piece (the letter cut in two) -- a thin strip of neighbour j's ink runs between the two parts of k (p103
    4:157:14 لكن: a skin of ل separates the ك's base stroke from its top) -> the ink of j within BRIDGE pen of both
    parts goes to k, if that makes k one piece and leaves j one piece.
Allowed islands are his: a (letter, form) whose his correct cuts hold a detached piece in >= 5% of instances (the
cut-rules island table, ctx-adopt20.pkl -- the final ك's separate top stroke) is never touched. Exact path booleans;
areas conserved; any refusal keeps the pieces, noted. Never on his cuts.
"""
import os

import numpy as np

ON = os.environ.get("QSVG_ISLAND_FIX", "0") == "1"
MIN_A = 0.3            # pen^2: the island rule's own floor (cut_rules ISLAND_A); smaller is a raster crumb
GIVE_FRAC = 0.35       # an island under this share of its letter's main piece is a corner of the neighbour
BRIDGE = 0.6           # pen: a bridge is neighbour ink within this of both parts
BRIDGE_MAX = 0.25      # ... and holds under this share of the neighbour
RATE = 0.05
# QSVG_ISLAND_FIX_GIVE=1: also hand a small island with no bridge to the neighbour it lies against. Off: on the leave-
# one-out pairs it fired 4 times, 0 fixed / 1 broken, and moved a final ر's head into the letter before twice more
# (يبصر, فينظر: the ر's lost share 0.08 -> 0.14, 0.12 -> 0.27) -- an island with no bridge is as often the letter's own.
GIVE = os.environ.get("QSVG_ISLAND_FIX_GIVE", "0") == "1"


class Decline(Exception):
    pass


def _pen(main_d):
    from tools import letters_lib as L
    import pathops
    p = L.to_path(main_d)
    per = 0.0
    for c in L.flatten(main_d):
        a = np.asarray(list(c) + [c[0]], float)
        per += float(np.hypot(*np.diff(a, axis=0).T).sum())
    return 1.05 * 2 * abs(p.area) / per if per > 0 else 0.5


def _allowed(ch, form):
    try:
        from tools import copy_rulecheck as RC
        c = RC.ctx()
    except Exception:                      # noqa: BLE001 -- no table: nothing is allowed but nothing is learned either
        return False
    t, h = c.his_tot.get((ch, form), 0), c.his_isl.get((ch, form), 0)
    return t > 0 and h / t >= RATE


def _ncomp(p):
    from tools import meem_vec as MV
    return len(MV.components(p))


def _dilate(p, r):
    import pathops
    s = pathops.Path()
    s.addPath(p)
    s.stroke(2 * r, pathops.LineCap.ROUND_CAP, pathops.LineJoin.ROUND_JOIN, 4.0)     # in place
    s.convertConicsToQuads()
    return pathops.op(p, s, pathops.PathOp.UNION)


def _his_pair(chars, k, j):
    try:
        from tools import copy_rulecheck as RC
        from tools import audit_cut_rules as A
        a, b = sorted((k, j))
        return RC.ctx().his_split.get(A._alif(chars[a]) + A._alif(chars[b]), 0) > 0
    except Exception:                      # noqa: BLE001
        return False


def _bridge(out, k, j_cands, pm, q, ncs, pen):
    """(j, new k, new j, bridge area): the ink of neighbour j within BRIDGE pen of both k's main piece and the
    island, when handing it to k joins them and leaves j whole; or None."""
    import pathops
    from tools import letters_lib as L
    for j in j_cands:
        pj = L.to_path(out[j])
        br = pathops.op(pathops.op(pj, _dilate(pm, BRIDGE * pen), pathops.PathOp.INTERSECTION),
                        _dilate(q, BRIDGE * pen), pathops.PathOp.INTERSECTION)
        if abs(br.area) < 1e-4 or abs(br.area) > BRIDGE_MAX * abs(pj.area) or abs(br.area) > abs(q.area):
            continue
        nk = pathops.op(L.to_path(out[k]), br, pathops.PathOp.UNION)
        nj = pathops.op(pj, br, pathops.PathOp.DIFFERENCE)
        nk.simplify()
        nj.simplify()
        if _ncomp(nk) < ncs and _ncomp(nj) <= _ncomp(pj):
            return j, nk, nj, abs(br.area)
    return None


def apply(main_d, pieces, chars, forms, notes=None, text="", index=None):
    import pathops
    from tools import letters_lib as L
    from tools import meem_vec as MV
    out = list(pieces)
    pen = None
    for k in range(len(out)):
        if not out[k]:
            continue
        try:
            pk = L.to_path(out[k])
            cs = sorted(MV.components(pk), key=lambda t: -t[0])
            if len(cs) < 2:
                continue
            if pen is None:
                pen = _pen(main_d)
            isl = [(a, q) for a, q in cs[1:] if a >= MIN_A * pen * pen]
            if not isl or _allowed(chars[k], forms[k]):
                continue
            main_a = cs[0][0]
            for a, q in isl:
                nb = [j for j in range(len(out)) if j != k and out[j]
                      and (index is None or abs(index[j] - index[k]) == 1)]
                # a pair whose shared ink his own cuts leave interlocked (كا كل كأ: the ك's top stroke over the next
                # ascender) is his convention, not a skin
                nbb = [j for j in nb if not _his_pair(chars, k, j)]
                bridged = _bridge(out, k, j_cands=nbb, pm=cs[0][1], q=q, ncs=len(cs), pen=pen)
                if bridged is not None:
                    j, nk, nj, ba = bridged
                    out[k], out[j] = L.path_d(nk), L.path_d(nj)
                    if notes is not None:
                        notes.append("island-fix:bridge:%d<%d:%.2f:%s" % (k, j, ba / (pen * pen), text))
                elif GIVE and a < GIVE_FRAC * main_a:
                    # the neighbour this piece is drawn against: their union is one piece fewer
                    best = None
                    for j in nb:
                        pj = L.to_path(out[j])
                        u = pathops.op(pj, q, pathops.PathOp.UNION)
                        if _ncomp(u) <= _ncomp(pj):
                            sh = abs(pathops.op(_dilate(q, 0.1 * pen), pj, pathops.PathOp.INTERSECTION).area)
                            if best is None or sh > best[0]:
                                best = (sh, j, u)
                    if best is None:
                        raise Decline("touches-no-neighbour")
                    _sh, j, u = best
                    nk = pathops.op(L.to_path(out[k]), q, pathops.PathOp.DIFFERENCE)
                    nk.simplify()
                    u.simplify()
                    if abs(abs(nk.area) + abs(u.area) - abs(L.to_path(out[k]).area) - abs(L.to_path(out[j]).area)) > 1e-3 + 1e-4 * abs(u.area):
                        raise Decline("area-not-conserved")
                    out[k], out[j] = L.path_d(nk), L.path_d(u)
                    if notes is not None:
                        notes.append("island-fix:give:%d>%d:%.2f:%s" % (k, j, a / (pen * pen), text))
                else:
                    raise Decline("no-bridge")
                break                       # one island per letter per pass; the components changed
        except Decline as e:
            if notes is not None:
                notes.append("island-fix-declined:%d:%s:%s" % (k, e, text))
        except Exception as e:              # noqa: BLE001
            if notes is not None:
                notes.append("island-fix-error:%d:%s:%s" % (k, type(e).__name__, text))
    return out
