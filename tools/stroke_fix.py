#!/usr/bin/env python3
"""Two of his reports, fixed after the run's pieces are realised (any provenance but his own cuts):

QSVG_TALL_FIX (default off, 2026-11-02) -- p315 20:63:13 لمثلى: "the medial ل keeps only its bottom, its whole tall
  stroke is in the final ى". CAUSE: a model cut (ft17f, no copy source for the text): the boundary the model drew
  between ل and ى runs 7.2u ALONG the ل's ascender, from its top to its foot, so the realised chord hands the stroke
  to ى. RULE: every tall stroke of the run (`reported_checks.ascenders`: ink above 55% of the run's height reaching
  its top quarter, paired with the ascender letters in reading order; on his 645 decidable records the pairing holds
  645 of 645) belongs to its letter. A stroke drawn in a neighbour's colour goes back to its letter down to its
  FOOT: the first row, walking down the stroke, where the ink is 1.8x the stroke's pen width or where the letter's own
  ink begins -- cut straight across there (his لى/على records: the ل keeps its stroke to the foot, the ى begins
  where the bowl leaves it).

QSVG_HEAD_FIX (default off, 2026-11-02) -- p448 37:61:3 فليعمل: "the medial ع's head is split, the ي holds its right
  half". CAUSE: a model cut: the ي|ع boundary is a vertical chord at x 144.5 through the head (3.7u tall), not at the
  valley between the ي's tooth and the head. RULE: the head of an ع/غ (the ink connected to its highest point within
  0.8u below it; one colour on all 175 heads in his records) drawn partly in a neighbour's colour: the joint moves
  to the valley between the neighbour's nearest tooth/tip and the head's top, cut straight down (the teeth rule's
  convention). Guards as `teeth_fix`: exact booleans, areas conserved, the moved ink stays between the chord and
  the letter's own ink, the result passes the check that fired, the neighbour keeps its tips.
"""
import os

import numpy as np

from tools import teeth_fix as TF
from tools.teeth_fix import Decline

TALL_ON = os.environ.get("QSVG_TALL_FIX", "0") == "1"
HEAD_ON = os.environ.get("QSVG_HEAD_FIX", "0") == "1"
FOOT_K = 1.8
MARGIN = 0.12      # u: the stroke's column is widened by this on each side (the outline's own wobble)
Z = 12


def _px(R, r, c):
    return np.array([R["fr"][0] + (c + 0.5) / Z, R["fr"][1] + (r + 0.5) / Z])


def _foot(R, m, k, side):
    """Walking down the stroke `m` from its top: the row where it ends -- where its edge on the owner's side (`side`
    -1 = left, +1 = right) leaves the straight line it has followed by more than half a pen width (the next
    letter's bowl or stroke leaving it), or where the ink spreads to FOOT_K pens on that side. Returns (row, x0, x1)
    of that row's ink run, in raster units."""
    ink = R["ink"]
    rows = np.nonzero(m.any(1))[0]
    top = rows.max()
    c = float(np.nonzero(m[top])[0].mean())
    pts, widths, edges = [], [], []
    r = top
    while r > 0:
        line = ink[r]
        cc = int(round(c))
        if not line[cc]:
            near = np.nonzero(line)[0]
            if not near.size:
                break
            cc = int(near[np.argmin(np.abs(near - c))])
            if abs(cc - c) > 0.5 * Z:
                break
        x0 = cc
        while x0 > 0 and line[x0 - 1]:
            x0 -= 1
        x1 = cc
        while x1 < len(line) - 1 and line[x1 + 1]:
            x1 += 1
        e = x0 if side < 0 else x1
        if len(pts) >= Z:                               # a 1u stretch of the edge to extrapolate from
            P = np.array(pts[-3 * Z:], float)
            a, b = np.polyfit(P[:, 0], P[:, 1], 1)
            pen = float(np.median(widths))
            if abs(e - (a * r + b)) > 0.5 * pen:
                return r + 1, x0, x1, np.array(edges, float)
        if top - r > 0.3 * Z:
            pts.append((r, e))
            widths.append(x1 - x0 + 1)
            edges.append((r, x0, x1))
        c = (x0 + x1) / 2.0 if len(widths) < 2 or (x1 - x0 + 1) < FOOT_K * float(np.median(widths)) else c
        r -= 1
    raise Decline("no-foot")


def _edge_fit(r, x, pen=None):
    """A straight line x(r) through an edge sampled top-down, fitted on the stretch before the edge leaves it."""
    n = len(r)
    use = n
    for i in range(Z, n):
        a, b = np.polyfit(r[:i], x[:i], 1)
        if abs(x[i] - (a * r[i] + b)) > 0.25 * Z:
            use = i
            break
    return np.polyfit(r[:use], x[:use], 1)


def _component_with(path, pt):
    from tools import meem_vec as MV
    for _a, q in MV.components(path):
        if q.contains((float(pt[0]), float(pt[1]))):
            return q
    return None


def tall(main_d, pieces, chars, notes=None, text="", index=None):
    from tools import reported_checks as RC
    from tools import letters_lib as L
    import pathops
    R = TF._R(main_d, pieces, chars)
    t = RC.tall_check(R)
    if not t:
        return pieces
    st = RC.ascenders(R)
    out = list(pieces)
    for (k, o, _s), m in zip(t, st):
        if o == k or o < 0:
            continue
        try:
            if abs(o - k) != 1 or (index is not None and abs(index[o] - index[k]) != 1):
                raise Decline("owner-not-a-neighbour")
            fr, fx0, fx1, ed = _foot(R, m, k, -1 if o > k else 1)
            rows = np.nonzero(m.any(1))[0]
            top = int(rows.max())
            T = _px(R, top - 2, float(np.nonzero(m[top - 2])[0].mean()) if m[top - 2].any() else
                    float(np.nonzero(m[top])[0].mean()))
            # the stroke's column: its two edges as straight lines fitted down the stroke, widened by MARGIN, from
            # the foot row up to its top; plus the stroke's top (whatever lies above the fitted part)
            # each edge fitted on the rows before IT leaves the line (the letter's own joining stroke merging from
            # its side ends that edge's straight stretch earlier than the foot)
            el = _edge_fit(ed[:, 0], ed[:, 1])
            er = _edge_fit(ed[:, 0], ed[:, 2])
            ytop = int(ed[:, 0].max())
            # the side away from the letter's own joins follows the ink itself (an edge that bulges near the foot is
            # still the stroke), the side of its joins follows the fitted line
            own = 1 if o > k else 2                     # the edge column (1 = x0, 2 = x1) on the owner's side
            rws = ed[::3, 0]
            if ed[-1, 0] != rws[-1]:
                rws = np.r_[rws, ed[-1, 0]]
            act = np.interp(rws, ed[::-1, 0], ed[::-1, own])
            if own == 1:
                L_ = np.minimum(np.polyval(el, rws), act) - MARGIN * Z
                R_ = np.polyval(er, rws) + 1 + MARGIN * Z
            else:
                L_ = np.polyval(el, rws) - MARGIN * Z
                R_ = np.maximum(np.polyval(er, rws), act) + 1 + MARGIN * Z
            quad = [(x, r) for x, r in zip(L_, rws)] + [(x, r) for x, r in zip(R_[::-1], rws[::-1])]
            col = pathops.Path()
            for qi, (qx, qy) in enumerate(quad):
                P = (R["fr"][0] + qx / Z, R["fr"][1] + qy / Z)
                (col.moveTo if qi == 0 else col.lineTo)(*P)
            col.close()
            A = np.array([0.0, R["fr"][1] + (ytop - 1) / Z])
            Bm = np.array([1.0, R["fr"][1] + (ytop - 1) / Z])
            half, _d, _n = TF.halfplane(A, Bm, T)
            U = pathops.op(L.to_path(out[k]), L.to_path(out[o]), pathops.PathOp.UNION)
            comp = _component_with(pathops.op(U, half, pathops.PathOp.INTERSECTION), T)
            if comp is None:
                raise Decline("stroke-not-found")
            region = pathops.op(pathops.op(comp, col, pathops.PathOp.UNION), L.to_path(out[k]), pathops.PathOp.UNION)
            fx0 = int(min(np.polyval(el, fr), np.polyval(el, ytop)))
            fx1 = int(max(np.polyval(er, fr), np.polyval(er, ytop)))
            got, _d, _n = TF.split(main_d, out, k, o, A, Bm, T, region=region)
            R2 = TF._R(main_d, got, chars)
            moved = TF.moved_mask(R, R2, k, o)
            cols = np.nonzero(m.any(0))[0]
            mc = np.nonzero(moved.any(0))[0]
            if mc.size and (mc.min() < min(cols.min(), fx0) - Z or mc.max() > max(cols.max(), fx1) + Z):
                raise Decline("move-far")
            t2 = RC.tall_check(R2)
            if not t2 or any(kk == k and (oo != k or ss < RC.TALL_MIN) for kk, oo, ss in t2):
                raise Decline("still-not-its-stroke")
            out, R = got, R2
            if notes is not None:
                notes.append("tall-fix:%d<%d:%dpx:%s" % (k, o, int(moved.sum()), text))
        except Decline as e:
            if notes is not None:
                notes.append("tall-fix-declined:%d<%d:%s:%s" % (k, o, e, text))
        except Exception as e:                  # noqa: BLE001
            if notes is not None:
                notes.append("tall-fix-error:%d<%d:%s:%s" % (k, o, type(e).__name__, text))
    return out


HEADED = "عغ"


def head(main_d, pieces, chars, forms, notes=None, text="", index=None):
    from tools import reported_checks as RC
    out = list(pieces)
    R = TF._R(main_d, out, chars)
    for k, ch in enumerate(chars):
        if ch not in HEADED or forms[k] not in ("init", "medi"):
            continue
        s = RC.head_share(R, k)
        if s is None or s >= RC.HEAD_MIN:
            continue
        hm = RC.head_region(R, k)
        v = R["lab"][hm]
        v = v[(v >= 0) & (v != k)]
        j = int(np.bincount(v).argmax()) if v.size else -1
        try:
            if j < 0 or abs(j - k) != 1 or (index is not None and abs(index[j] - index[k]) != 1):
                raise Decline("owner-not-a-neighbour")
            rr, cc = np.nonzero(hm)
            i = int(np.argmax(rr))
            T = _px(R, rr[i], cc[i])
            tj = RC.owned_teeth(R, prom=0.15, width=3.0)[j]     # any tip of the neighbour, a low wide tooth too
            if not tj:
                raise Decline("neighbour-has-no-tip")
            # the neighbour's tip nearest the head, on the neighbour's side
            side = np.sign(np.mean([q[0] for q in tj]) - T[0])
            cand = [q for q in tj if np.sign(q[0] - T[0]) == side] or tj
            b = min(cand, key=lambda q: abs(q[0] - T[0]))
            V = TF._valley(R, T, np.array(b[:2]), tol=0.25)
            A, Bm = TF._chord(R, V)
            # the head whole: below the valley k's side of the chord, above it the part holding the head's top
            # whichever side of the chord's line it reaches (p448 فليعمل: the head's right edge leans past it)
            half, _d, _n = TF.halfplane(A, Bm, T)
            region = TF.band_region(main_d, out, k, j, half, V[1], T[1] + TF.CAP, [T])
            got, d, nrm = TF.split(main_d, out, k, j, A, Bm, T, region=region)
            R2 = TF._R(main_d, got, chars)
            moved = TF.moved_mask(R, R2, k, j)
            if moved.any():
                mr, mc = np.nonzero(moved)
                P = np.stack([R["fr"][0] + (mc + 0.5) / Z, R["fr"][1] + (mr + 0.5) / Z], 1)
                sd = (P - A) @ nrm
                kr, kc = np.nonzero((R["lab"] == k) & R["ink"])
                ks = (np.stack([R["fr"][0] + (kc + 0.5) / Z, R["fr"][1] + (kr + 0.5) / Z], 1) - A) @ nrm
                ks = ks[ks > 0]
                if sd.max() > (float(ks.max()) if ks.size else 0) + TF.MOVE_MAX or P[:, 1].max() > T[1] + TF.CAP + 0.1:
                    raise Decline("move-far")
            s2 = RC.head_share(R2, k)
            if s2 is None or s2 < RC.HEAD_MIN:
                raise Decline("still-split-%.2f" % (s2 or 0))
            if len(RC.owned_teeth(R2, prom=0.15, width=3.0)[j]) < len(tj):
                raise Decline("neighbour-loses-tip")
            out, R = got, R2
            if notes is not None:
                notes.append("head-fix:%d<%d:%dpx:%s" % (k, j, int(moved.sum()), text))
        except Decline as e:
            if notes is not None:
                notes.append("head-fix-declined:%d<%d:%s:%s" % (k, j, e, text))
        except Exception as e:                  # noqa: BLE001
            if notes is not None:
                notes.append("head-fix-error:%d<%d:%s:%s" % (k, j, type(e).__name__, text))
    return out
