#!/usr/bin/env python3
"""QSVG_TEETH_FIX (default off, 2026-11-02): a tooth goes back to its letter, cut at the valley before it.

His reports: p303 18:90:5 لشمس (the final س holds 1 of its 3 teeth, the medial م took 2) and p475 40:72:2 لحميم (the
medial م holds the following ي's tooth, the ي left flat). Both are runs where the cut between a letter and a teeth
letter landed past the teeth letter's first tooth.

Teeth are found on the VECTOR outline (`reported_checks.contour_peaks`: a point where the outline reaches a local
top and falls >= 0.3u on both sides, ink under it, no wider than 1.6u at 0.3u below; owned by the colour of the
0.3u of ink under the tip). On his 1,191 records it counts a س ش 3 teeth and an initial/medial ب ت ث ن ي 1 on 1,468
of 1,482 letters (99.06%; the 14 others are teeth the print draws flat).

The rule, after the run's pieces are realised (any provenance but his own cuts): a teeth letter k owns fewer tips
than its letter has while a neighbour j owns more than its family's mode (his records, `reported_teeth_table.json`)
-> the tips of j nearest k go back to k. The cut moves to the valley between the last tip handed back and j's
next tip: the lowest point of the outline between them (his convention: the cut before a teeth letter goes at the
valley before its first tooth), straight down through the stroke to the outline below. The two letters' pieces
are re-divided by that chord with path booleans on the exact curves. Guards: every pixel that changes owner lies
within MOVE_MAX of the chord, areas conserved, the teeth counts come out right (k reaches its count, j keeps its
mode), j keeps PREV_KEEP of itself; any refusal keeps the pieces, noted.
"""
import math
import os

import numpy as np

ON = os.environ.get("QSVG_TEETH_FIX", "0") == "1"
# QSVG_TEETH_FIX_COMMON=1 (default off, 2026-11-04): a neighbour holds a SURPLUS only above every count his records
# commonly give its letter (share >= COMMON_SHARE of that letter|form in `reported_teeth_table.json`'s dist), not
# above the bare mode. The mode is a coin toss where two counts are common: ر|fina owns 1 peak on 58 of his 139
# records and 2 on 54 (the head's hook and the tail). Against the mode, every خير whose medial ي the print draws
# flat read as "ي short 1, ر over 1" and the ي took the ر's head and its whole descender (adopt21: 7 new v3 `size`
# flags on ر, p27 p46 p57 p76 p89 p105 p161; his records p34 p346 p388 give the ر that ink).
COMMON = os.environ.get("QSVG_TEETH_FIX_COMMON", "0") == "1"
COMMON_SHARE = 0.2
COMMON_MIN = 5         # ... and on at least this many records (ط|init: 2 peaks on 1 of 5 records is not common)
# FINALS ONLY: a final's extra peak is its own tail curling up (ر و). Applied to medials it was measured wrong by eye:
# ص|medi (2 peaks on 13 of 61 of his records) took back the ب's tooth the fix had rightly given it in لصبح p230,
# لصبين p334, فتصبح p339, تصبحو p406.


def ceiling(key):
    """The most peaks the letter|form `key` owns without being over: the bare mode, or with COMMON the largest count
    his records give it on at least COMMON_SHARE of their letters (and COMMON_MIN records)."""
    from tools import reported_checks as RC
    mj = RC.teeth_table().get(key)
    if not COMMON or mj is None or not key.endswith("|fina"):
        return mj
    import json
    try:
        t = json.load(open(RC.TEETH_TABLE, encoding="utf-8"))
        dist = t["dist"].get(key) or {}
    except (OSError, ValueError, KeyError):
        return mj
    tot = sum(dist.values())
    common = [int(c) for c, n_ in dist.items() if tot and n_ / tot >= COMMON_SHARE and n_ >= COMMON_MIN]
    return max([mj] + common)
MOVE_MAX = 1.0        # u: the ink that changes owner lies between the chord and the farthest tip handed back,
                      # and no more than this past it
KEEP = 0.25           # each letter keeps this share of its area
DOWN = 6.0            # u: the chord's ray down to the outline below
FLAT = 0.15            # u: a valley point is within this of the lowest outline between the two tips
FOOT_LEN, FOOT_SLOPE = 0.25, 0.35   # the flat after a tooth's flank: under this slope over this length (u)
EPS = 0.02            # u: the valley's own height belongs to the lower band
CAP = 0.3             # u: the region handed back stops this far above the highest tip handed back


# QSVG_TEETH_FIX_NEAR=<u> (default off; 2026-11-03): the cut goes no further from the tip handed back than this, along
# the outline, horizontally. The valley rule cuts at the lowest point between the tips; where the neighbour's stroke
# RISES to the tooth over a long flank (منو: the م's exit climbs 1.2-1.5u to the ن's tip) that hands the whole flank
# to the teeth letter, and his blind A/B r026 p590 84:25:3 chose the build without the fix. His records, a one-tooth
# letter whose valley lies >= 0.5u from its tip (592 cuts): the neighbour's ink reaches within a median 0.20u of the
# tip (p75 0.56, p90 0.96); after a م (53) a median 0.13u, p90 0.38u. Value used: 0.4.
NEAR = float(os.environ.get("QSVG_TEETH_FIX_NEAR", "0") or 0)
# QSVG_TEETH_FIX_NEAR_RETRY=1 (default off; 2026-11-06, flags22 v3): where the NEAR cut DECLINES (p112 5:26:7 يتيهو:
# `area-not-conserved`, so the ت kept no tooth and the ي held two; adopt21, without NEAR, handed it back, 476px), retry
# the valley cut without NEAR. A NEAR cut that succeeds is untouched, so منو (the reason for NEAR) keeps it.
NEAR_RETRY = os.environ.get("QSVG_TEETH_FIX_NEAR_RETRY", "0") == "1"


class Decline(Exception):
    pass


def _R(main_d, pieces, chars):
    from tools import letters_lib as L
    from tools import reported_checks as RC
    polys = L.flatten(main_d)
    fr = RC.frame(polys)
    ink = RC.ras(polys, fr)
    lab = np.full(ink.shape, -1, np.int16)
    for k, d in enumerate(pieces):
        if d:
            m = RC._fit(RC.ras(L.flatten(d), fr), ink.shape)
            lab[m & ink & (lab < 0)] = k
    return {"polys": polys, "fr": fr, "ink": ink, "lab": lab, "chars": chars, "ds": [main_d]}


def _tips(R):
    from tools import reported_checks as RC
    return RC.owned_teeth(R, prom=RC.TOOTH_PROM, width=RC.TOOTH_WIDTH)


def faults(R, forms):
    """[(k, j, n)]: teeth letter k is short of n tips that neighbour j holds beyond its mode."""
    from tools import reported_checks as RC
    own = _tips(R)
    cnt = [len(o) for o in own]
    mode = RC.teeth_table()
    out = []
    for k, ch in enumerate(R["chars"]):
        e = RC.expected_teeth(ch, forms[k])
        if e is None or cnt[k] >= e:
            continue
        for j in (k - 1, k + 1):
            if not 0 <= j < len(cnt):
                continue
            mj = ceiling("%s|%s" % (R["chars"][j], forms[j]))
            if mj is not None and cnt[j] > mj:
                out.append((k, j, min(e - cnt[k], cnt[j] - mj)))
                break
    return out, own


def _valley(R, a, b, tol=0.1, near=0.0):
    """The lowest outline point between tips a and b (page points on the same outline, walked the short way)."""
    best = None
    for p in R["polys"]:
        P = np.asarray(p, float)
        if len(P) < 4:
            continue
        from tools.meem_vec import _resample_closed
        P = _resample_closed(P, 0.02)                   # the flattened outline is sparse along straight edges
        ia = int(np.argmin(np.hypot(P[:, 0] - a[0], P[:, 1] - a[1])))
        ib = int(np.argmin(np.hypot(P[:, 0] - b[0], P[:, 1] - b[1])))
        da = np.hypot(*(P[ia] - a[:2]))
        db = np.hypot(*(P[ib] - b[:2]))
        if da > tol or db > tol:
            continue
        n = len(P)
        f = (ib - ia) % n
        g = (ia - ib) % n
        # the short way by ARC LENGTH (vertex counts mislead: a long straight bottom edge has few vertices)
        seg_len = np.hypot(*(np.roll(P, -1, 0) - P).T)
        la = seg_len[(ia + np.arange(f)) % n].sum()
        lb = seg_len[(ib + np.arange(g)) % n].sum()
        idx = (ia + np.arange(f + 1)) % n if la <= lb else (ib + np.arange(g + 1)) % n
        seg = P[idx]
        if not np.allclose(seg[0], P[ia]):
            seg = seg[::-1]                             # walk from a (the tip handed back) toward b
        # the valley NEAREST a: the first point within FLAT of the lowest point between the two tips (his cut
        # before a teeth letter sits at the foot of its first tooth, not at the far end of a long flat stroke)
        ymin = float(seg[:, 1].min())
        i = int(np.nonzero(seg[:, 1] <= ymin + FLAT)[0][0])
        # ... or, sooner, the corner at the foot of the tooth's flank: the first point, walking down from a, past
        # which the outline runs flat (slope under FOOT_SLOPE over FOOT_LEN) after falling at least half the tooth
        drop = seg[0, 1] - ymin
        arc = np.r_[0, np.cumsum(np.hypot(*np.diff(seg, axis=0).T))]
        for q in range(1, i):
            if seg[0, 1] - seg[q, 1] < 0.5 * drop:
                continue
            if (seg[q, 0] - a[0]) * (b[0] - a[0]) <= 0:
                continue                                # a flank that curls back under its tooth: not yet past it
            e = int(np.searchsorted(arc, arc[q] + FOOT_LEN))
            if e >= len(seg):
                break
            dx, dy = abs(seg[e, 0] - seg[q, 0]), abs(seg[e, 1] - seg[q, 1])
            if dx > 1e-6 and dy / dx < FOOT_SLOPE:
                i = q
                break
        if near and abs(seg[i, 0] - a[0]) > near:
            # QSVG_TEETH_FIX_NEAR: no further from the tip than his cuts sit (see NEAR)
            q = int(np.nonzero(np.abs(seg[:i + 1, 0] - a[0]) >= near)[0][0])
            i = q
        if best is None or da + db < best[0]:
            best = (da + db, seg[i])
    if best is None:
        raise Decline("tips-not-on-one-outline")
    return best[1]


def _chord(R, V):
    """From the valley V straight down through the ink to the outline below."""
    from tools import meem_vec as MV
    O = np.array([[V[0], V[1] - 1e-3]])
    D = np.array([[0.0, -1.0]])
    t = MV.ray_exit(R["polys"], O, D)[0]
    if not np.isfinite(t) or t > DOWN or t < 0.05:
        raise Decline("no-bottom")
    return np.array(V, float), np.array([V[0], V[1] - 1e-3 - t])


def moved_mask(R, R2, k, j):
    """Ink that changed hands between k and j (a rounding seam with a third letter, where two pieces overlap by a
    hair and the raster's first owner flips, is no move)."""
    a, b = R["lab"], R2["lab"]
    return R["ink"] & (((a == j) & (b == k)) | ((a == k) & (b == j)))


SETTLE_A = 0.15       # u^2: a part the cut leaves detached from its letter, this small, goes to the letter it touches
ISLAND_A = 0.05       # u^2: a detached part this big that the cut CREATED (more parts than the letter had) declines


def _parts(p):
    from tools import meem_vec as MV
    return sorted(MV.components(p), key=lambda t: -t[0])


def _touches(q, other):
    import pathops
    from tools import meem_vec as MV
    n0 = len(MV.components(other))
    return len(MV.components(pathops.op(other, q, pathops.PathOp.UNION))) <= n0


def settle(nk, nj, pa, pb):
    """No new islands (his rule `island`): a part of either letter the cut has left detached from that letter's
    body, under SETTLE_A, goes to the other letter when it touches it; a bigger detached part than the letter had
    before declines the cut."""
    import pathops
    for _round in range(2):
        for X, Y in ((0, 1), (1, 0)):
            px = _parts((nk, nj)[X])
            if len(px) < 2:
                continue
            give = [q for a, q in px[1:] if a < SETTLE_A and _touches(q, (nk, nj)[Y])]
            if not give:
                continue
            keep = [px[0][1]] + [q for a, q in px[1:] if not any(q is g for g in give)]
            acc = keep[0]
            for q in keep[1:]:
                acc = pathops.op(acc, q, pathops.PathOp.UNION)
            other = (nk, nj)[Y]
            for q in give:
                other = pathops.op(other, q, pathops.PathOp.UNION)
            if X == 0:
                nk, nj = acc, other
            else:
                nj, nk = acc, other
    for new, old in ((nk, pa), (nj, pb)):
        big_new = sum(1 for a, _q in _parts(new) if a >= ISLAND_A)
        big_old = sum(1 for a, _q in _parts(old) if a >= ISLAND_A)
        if big_new > max(1, big_old):
            raise Decline("island")
    nk.simplify()
    nj.simplify()
    return nk, nj


def halfplane(A, Bm, toward, big=200.0):
    """The half-plane on `toward`'s side of the line through A and Bm, as a pathops quad; and (d, nrm)."""
    import pathops
    d = Bm - A
    d = d / np.hypot(*d)
    nrm = np.array([-d[1], d[0]])
    if nrm @ (np.asarray(toward, float) - A) < 0:
        nrm = -nrm
    q = [A - d * big, A + d * big, A + d * big + nrm * big, A - d * big + nrm * big]
    half = pathops.Path()
    half.moveTo(*q[0])
    for p in q[1:]:
        half.lineTo(*p)
    half.close()
    return half, d, nrm


def split(main_d, pieces, k, j, A, Bm, toward, region=None):
    """Letters k and j re-divided by the line through A, Bm: k gets their union on `toward`'s side (or, given
    `region`, a pathops path: their union inside it), j the rest. Exact path booleans; guards: the union stays on
    the run's outline, areas conserved, each keeps KEEP of itself. Returns (pieces, d, nrm)."""
    import pathops
    from tools import letters_lib as L
    half, d, nrm = halfplane(A, Bm, toward)
    pa, pb = L.to_path(pieces[k]), L.to_path(pieces[j])
    main = L.to_path(main_d)
    try:
        U0 = pathops.op(pa, pb, pathops.PathOp.UNION)
        U = pathops.op(U0, main, pathops.PathOp.INTERSECTION)
        if region is None:
            nk = pathops.op(U, half, pathops.PathOp.INTERSECTION)
        else:
            nk = pathops.op(U, region, pathops.PathOp.INTERSECTION)
        nj = pathops.op(U, nk, pathops.PathOp.DIFFERENCE)
        nk.simplify()
        nj.simplify()
    except pathops.PathOpsError as e:
        raise Decline("boolean-%s" % e)
    ua = abs(pa.area) + abs(pb.area)
    if abs(abs(U.area) - abs(U0.area)) > max(5e-3 * ua, 1e-3):
        raise Decline("union-off-outline")
    if abs(abs(nk.area) + abs(nj.area) - abs(U.area)) > max(1e-4 * ua, 1e-4):
        raise Decline("area-not-conserved")
    if abs(nk.area) < KEEP * abs(pa.area) or abs(nj.area) < KEEP * abs(pb.area):
        raise Decline("emptied")
    nk, nj = settle(nk, nj, pa, pb)
    out = list(pieces)
    out[k], out[j] = L.path_d(nk), L.path_d(nj)
    return out, d, nrm


def _hband(y0, y1):
    import pathops
    p = pathops.Path()
    for qi, (qx, qy) in enumerate([(-1e4, y1), (1e4, y1), (1e4, y0), (-1e4, y0)]):
        (p.moveTo if qi == 0 else p.lineTo)(qx, qy)
    p.close()
    return p


def band_region(main_d, pieces, k, j, half, vy, ytop, tips):
    """What k may take of the two letters' union: on its side of the chord, everything up to the valley's height,
    and above it only the parts (either side of the line) that hold a tip handed back (a neighbour's loop or stroke leaning over the chord's
    line above the valley is a part of its own, cut off by the valley: p6 علمتنا's م), never above `ytop`; plus
    what k already holds."""
    import pathops
    from tools import letters_lib as L
    from tools import meem_vec as MV
    U = pathops.op(L.to_path(pieces[k]), L.to_path(pieces[j]), pathops.PathOp.UNION)
    low = pathops.op(half, _hband(-1e4, vy + EPS), pathops.PathOp.INTERSECTION)
    # above the valley the tooth is whole whichever side of the chord's line it leans to (p6 علمتنا: the ت's
    # tooth leans over its own foot)
    up = pathops.op(U, _hband(vy + EPS, ytop), pathops.PathOp.INTERSECTION)
    keep = [q for _a, q in MV.components(up) if any(q.contains((float(t[0]), float(t[1]) - 0.05)) for t in tips)]
    region = low
    for q in keep:
        region = pathops.op(region, q, pathops.PathOp.UNION)
    return pathops.op(region, L.to_path(pieces[k]), pathops.PathOp.UNION)


def recut(main_d, pieces, R, forms, k, j, n, own, frame, near=None):
    """Pieces with k and j re-divided at the valley before the n tips of j nearest k."""
    import pathops
    from tools import letters_lib as L
    from tools import meem_vec as MV
    tj = sorted(own[j], key=lambda q: q[0])          # x ascending (left to right)
    # k left of j (k = j + 1, reading right to left): j's leftmost tips go back; else its rightmost
    left = k > j
    give = tj[:n] if left else tj[-n:]
    keep = tj[n:] if left else tj[:-n]
    if not keep:
        raise Decline("neighbour-keeps-no-tip")
    a = give[-1] if left else give[0]                # the given tip nearest j's kept ones
    b = keep[0] if left else keep[-1]
    V = _valley(R, np.array(a[:2]), np.array(b[:2]), near=NEAR if near is None else near)
    A, Bm = _chord(R, V)
    toward = 2 * np.asarray(V, float) - np.array(b[:2])     # k's side of the chord: away from j's kept tip
    # k's side of the chord, no higher than the tips handed back (a tall neighbour's stroke leaning over the
    # chord's line stays its own: p501 ظنا, p229 سلنا)
    import pathops
    half, _d, _n = halfplane(A, Bm, toward)
    ytop = max(t[1] for t in give) + CAP
    below = pathops.Path()
    for qi, (qx, qy) in enumerate([(-1e4, ytop), (1e4, ytop), (1e4, -1e4), (-1e4, -1e4)]):
        (below.moveTo if qi == 0 else below.lineTo)(qx, qy)
    below.close()
    region = band_region(main_d, pieces, k, j, half, V[1], ytop, give)
    out, d, nrm = split(main_d, pieces, k, j, A, Bm, toward, region=region)
    # the move stays at the chord
    R2 = _R(main_d, out, R["chars"])
    moved = moved_mask(R, R2, k, j)
    if moved.any():
        rr, cc = np.nonzero(moved)
        P = np.stack([R["fr"][0] + (cc + 0.5) / 12, R["fr"][1] + (rr + 0.5) / 12], 1)
        side = (P - A) @ nrm
        along = (P - A) @ d
        # the moved ink lies between the chord and the far edge of the ink k already held (j's ink tangled with
        # k's below the valley is k's joining stroke), no further
        kr, kc = np.nonzero((R["lab"] == k) & R["ink"])
        Kp = np.stack([R["fr"][0] + (kc + 0.5) / 12, R["fr"][1] + (kr + 0.5) / 12], 1)
        ks = (Kp - A) @ nrm
        ks = ks[ks > 0]
        reach = (float(ks.max()) if ks.size else 0.0) + MOVE_MAX
        if side.max() > reach or along.max() > np.hypot(*(Bm - A)) + MOVE_MAX \
                or P[:, 1].max() > ytop + 0.1:
            raise Decline("move-far-%.1f/%.1f/%.1f/%.1f" % (side.max() - reach, -side.min(),
                                                             along.max() - np.hypot(*(Bm - A)), P[:, 1].max() - ytop))
    f2, own2 = faults(R2, forms)
    from tools import reported_checks as RC
    e = RC.expected_teeth(R["chars"][k], forms[k])
    if len(own2[k]) < min(e, len(own[k]) + n):
        raise Decline("still-short-%d" % len(own2[k]))
    mj = RC.teeth_table().get("%s|%s" % (R["chars"][j], forms[j]), 0)
    if len(own2[j]) < mj:
        raise Decline("neighbour-short")
    return out, int(moved.sum())


def apply(main_d, pieces, chars, forms, notes=None, text="", index=None, frame=None):
    """Every tooth fault on this contour (neighbours on the contour only), fixed or noted."""
    if not any(c in "سشبتثنيئ" for c in chars):
        return pieces
    out = list(pieces)
    try:
        R = _R(main_d, out, chars)
        fs, own = faults(R, forms)
    except Exception as e:                      # noqa: BLE001
        if notes is not None:
            notes.append("teeth-fix-error:%s:%s" % (type(e).__name__, text))
        return pieces
    for k, j, n in fs:
        if index is not None and abs(index[k] - index[j]) != 1:
            continue
        try:
            try:
                got, px = recut(main_d, out, R, forms, k, j, n, own, frame)
            except Decline as e0:
                # QSVG_TEETH_FIX_NEAR_RETRY: the NEAR cut declined; the valley cut without it (see NEAR_RETRY)
                if not (NEAR and NEAR_RETRY):
                    raise
                got, px = recut(main_d, out, R, forms, k, j, n, own, frame, near=0)
                if notes is not None:
                    notes.append("teeth-fix-near-retry:%d<%d:%s:%s" % (k, j, e0, text))
            out = got
            R = _R(main_d, out, chars)
            _f, own = faults(R, forms)
            if notes is not None:
                notes.append("teeth-fix:%d<%d:%d:%dpx:%s" % (k, j, n, px, text))
        except Decline as e:
            if notes is not None:
                notes.append("teeth-fix-declined:%d<%d:%s:%s" % (k, j, e, text))
        except Exception as e:                  # noqa: BLE001
            if notes is not None:
                notes.append("teeth-fix-error:%d<%d:%s:%s" % (k, j, type(e).__name__, text))
    return out
