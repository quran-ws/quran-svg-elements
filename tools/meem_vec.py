#!/usr/bin/env python3
"""QSVG_MEEM_VEC (default off, 2026-11-01): the م keeps its whole loop, cut on the loop's own outer curve.

His blind A/B on QSVG_MEEM_RING (raster recut of the ring band) rejected every tile: the cut came out jagged and
the ف of فما p229 still held the top of the م's loop. This is the vector form of the same rule, Abdullah's idea:
the loop's OUTER edge is drawn everywhere except where the incoming stroke joins it; complete that edge across the
junction and cut along it. Everything inside the completed curve is the م, the rest goes to the letter before.

Geometry, in page units, on the run's own outline:
  * the hole: the counter of the م's loop (a hole contour of the run whose ring is the م's);
  * the wall: from every hole point a ray along the outward normal to the first outline it meets; around the
    loop that distance is the wall's thickness, and where a stroke joins the loop it jumps (the ray runs on
    through the stroke). The sector of jumped rays facing the letter before is the entry gap;
  * the completion: across the gap, the hole contour offset outward by the wall thickness interpolated between
    the gap's two sides; its ends are the two outline points where the wall last held (snapped to a concave
    outline corner within SNAP when there is one -- corner to corner), so the curve leaves the outline exactly
    where the loop's edge does;
  * the cut: that curve, fitted as cubic Beziers, closes the outline arc on the م's side; the two letters' pieces
    are re-divided by it with path booleans on the exact curves (no raster, no staircase).

Measured against his records before it was wired: .cache/research/copycarry/REPORT.md section 23.
"""
import math
import os

import numpy as np

ON = os.environ.get("QSVG_MEEM_VEC", "0") == "1"
# QSVG_MEEM_VEC_CHORD=1: the comparison arm -- the same two ends joined by a straight chord instead of the curve
CHORD = os.environ.get("QSVG_MEEM_VEC_CHORD", "0") == "1"
# QSVG_MEEM_VEC_ENTRY=1 (default off, 2026-11-02): the rule only where the stroke enters the loop from ABOVE. His
# blind A/B on this rule (ab-adopt20-meemvec, 17 verdicts): every run where only the rule was right is entered from
# above (ع ح ج ه into the loop's top: entry direction 41-62 deg), every run where only the shipped cut was right
# is entered along the line (ل ك ن ج base into the loop's side: -9 to +3 deg): there his convention is a straight
# chord from the junction, slanting toward the letter before, and the completed curve bows into that letter's
# base. The entry direction is the mean outward normal of the gap; below ENTRY_DEG the run keeps its pieces.
ENTRY = os.environ.get("QSVG_MEEM_VEC_ENTRY", "0") == "1"
ENTRY_DEG = float(os.environ.get("QSVG_MEEM_VEC_ENTRY_DEG", "25") or 25)
# ... unless the ring itself is broken there (the م holds under ENTRY_RING of its ring band, p475 لحميم: the ح held
# 70% of it; the 8 runs he kept shipped all hold all of theirs): then the ring goes back on a straight chord between
# the curve's two ends, his convention for an entry along the line
ENTRY_RING = float(os.environ.get("QSVG_MEEM_VEC_ENTRY_RING", "0.95") or 0.95)
# QSVG_MEEM_VEC_INKGUARD=1 (default off, 2026-11-04): the re-divided pair may not draw ink the two pieces did not.
# p077 4:6:34 عليهم (adopt21's one letter-layer pixel-proof failure): the clip of the pieces' union to the run's
# outline (pathops INTERSECTION) closed 0.15 u^2 of the ه's lower counter -- the piece's hole ring and the source's
# coincide to 3 decimals and Skia resolves the coincident edges wrongly (U - U0 = 0.15 u^2 where neither operand has
# ink). The area check below (5e-3 x the pair) let it through at 0.150 against 0.163. With the switch on, ink added
# beyond the old pair (raster INK_Z per unit, 2x2 opened, > INK_TOL u^2) retries without the clip, then declines.
INKGUARD = os.environ.get("QSVG_MEEM_VEC_INKGUARD", "0") == "1"
INK_Z, INK_TOL = 32, 0.01

STEP = 0.04            # hole sampling, page units
GAP_K = 1.45           # a ray longer than GAP_K x the wall (and WALL_ADD past it) has left the loop
GAP_ADD = 0.30
SMOOTH = 0.08          # normal smoothing half-window, page units
FAN = 2.0              # degrees between rays where the counter turns sharply
SNAP = 0.25            # an end snaps to a concave outline corner within this distance along the outline
MIN_GAP = 0.15         # a gap shorter than this along the hole is noise
MIN_TURN = 10.0        # ... unless its rays turn through this many degrees (a fan at a sharp point)
LONG = 1.8             # a joining stroke: some ray of the gap runs past LONG x the wall
MIN_COS = 0.3          # the gap must face the letter before
PLAT_LEN = 0.5         # a gap ends where the ray is back at the wall: the median over the next PLAT_LEN
PLAT_K = 1.15
PLAT_WALL = 2.2
PLAT_ADD = 0.1
MAX_WALK = 3.0         # never walk more than this far along the counter from the junction


# ----------------------------------------------------------------------------- polygon helpers
def _area(p):
    x, y = p[:, 0], p[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


def _resample_closed(poly, step):
    P = np.asarray(poly, float)
    Q = np.roll(P, -1, 0)
    seg = np.hypot(*(Q - P).T)
    out = []
    for a, b, l in zip(P, Q, seg):
        k = max(1, int(math.ceil(l / step)))
        t = np.arange(k)[:, None] / k
        out.append(a + (b - a) * t)
    return np.concatenate(out)


def point_in(poly, pt):
    x, y = pt
    P = np.asarray(poly, float)
    Q = np.roll(P, -1, 0)
    c = ((P[:, 1] > y) != (Q[:, 1] > y))
    with np.errstate(divide="ignore", invalid="ignore"):
        xi = P[:, 0] + (y - P[:, 1]) * (Q[:, 0] - P[:, 0]) / (Q[:, 1] - P[:, 1])
    return bool(np.count_nonzero(c & (x < xi)) % 2)


def inside_polys(polys, pt):
    """Even-odd: inside the ink of the run."""
    return sum(point_in(p, pt) for p in polys if len(p) >= 3) % 2 == 1


def _edges(polys):
    A, B = [], []
    for p in polys:
        if len(p) < 3:
            continue
        P = np.asarray(p, float)
        A.append(P)
        B.append(np.roll(P, -1, 0))
    return np.concatenate(A), np.concatenate(B)


def ray_exit(polys, O, D, edges=None):
    """For rays O + t D (D unit), the smallest t > 1e-4 at which each meets an outline edge (inf if none)."""
    A, B = edges if edges is not None else _edges(polys)
    E = B - A                                       # (m, 2)
    # solve O + t D = A + s E   ->  t = cross(A - O, E) / cross(D, E), s = cross(A - O, D) / cross(D, E)
    den = D[:, None, 0] * E[None, :, 1] - D[:, None, 1] * E[None, :, 0]
    AO = A[None, :, :] - O[:, None, :]
    tn = AO[..., 0] * E[None, :, 1] - AO[..., 1] * E[None, :, 0]
    sn = AO[..., 0] * D[:, None, 1] - AO[..., 1] * D[:, None, 0]
    with np.errstate(divide="ignore", invalid="ignore"):
        t = tn / den
        s = sn / den
    ok = (np.abs(den) > 1e-12) & (t > 1e-4) & (s >= 0) & (s <= 1)
    t = np.where(ok, t, np.inf)
    return t.min(1)


# ----------------------------------------------------------------------------- the loop and its gap
def hole_frame(hole):
    """Hole points (closed, STEP apart, counter-clockwise in the page frame) and their outward normals. At a
    sharp point of the counter (the teardrop's tip) the normal sweeps a wide angle over a few points: the sweep
    is filled with rays from the same place, FAN degrees apart, so the tip's fan is sampled like a curve."""
    H = _resample_closed(hole, STEP)
    if _area(H) < 0:
        H = H[::-1]
    n = len(H)
    k = max(1, int(round(SMOOTH / STEP)))
    T = H[(np.arange(n) + k) % n] - H[(np.arange(n) - k) % n]
    T /= np.maximum(1e-12, np.hypot(*T.T))[:, None]
    N = np.stack([T[:, 1], -T[:, 0]], 1)            # CCW polygon: (ty, -tx) points out of the hole
    Ho, No = [], []
    for i in range(n):
        j = (i + 1) % n
        Ho.append(H[i])
        No.append(N[i])
        a0, a1 = math.atan2(N[i][1], N[i][0]), math.atan2(N[j][1], N[j][0])
        da = (a1 - a0 + math.pi) % (2 * math.pi) - math.pi
        m = int(abs(da) / math.radians(FAN))
        for q in range(1, m + 1):
            t = q / (m + 1)
            a = a0 + da * t
            Ho.append(H[i] + (H[j] - H[i]) * t)
            No.append(np.array([math.cos(a), math.sin(a)]))
    return np.array(Ho), np.array(No)


def _runs(mask):
    """Cyclic runs of True: [(start, length)]."""
    n = len(mask)
    if mask.all():
        return [(0, n)]
    if not mask.any():
        return []
    s = int(np.argmin(mask))                         # start scanning at a False
    out = []
    i = 0
    while i < n:
        j = (s + i) % n
        if mask[j]:
            st = j
            ln = 0
            while i < n and mask[(s + i) % n]:
                ln += 1
                i += 1
            out.append((st, ln))
        else:
            i += 1
    return out


def wall_profile(polys, hole, edges=None):
    """Hole points, normals and the ray length to the first OTHER outline (the hole's own edges are skipped: at
    the teardrop's sharp tip a smoothed normal grazes them)."""
    H, N = hole_frame(hole)
    hb = np.r_[np.asarray(hole, float).min(0), np.asarray(hole, float).max(0)]

    def _same(p):
        P = np.asarray(p, float)
        return np.abs(np.r_[P.min(0), P.max(0)] - hb).max() < 0.05
    others = [p for p in polys if len(p) >= 3 and not _same(p)]
    r = ray_exit(others, H, N)
    return H, N, r


def gaps(H, N, r):
    """The sectors of the hole where the ray has left the loop: [(start, length)] and the reference wall."""
    fin = np.isfinite(r)
    if fin.sum() < len(r) * 0.3:
        return [], None
    w = float(np.median(r[fin]))
    thr = max(GAP_K * w, w + GAP_ADD)
    g = ~fin | (r > thr)
    out = []
    for s, ln in _runs(g):
        idx = (s + np.arange(ln)) % len(H)
        arc = float(np.hypot(*np.diff(H[idx], axis=0).T).sum()) if ln > 1 else 0.0
        ang = ln * FAN if arc < 1e-9 else 0.0
        a0, a1 = math.atan2(N[idx[0]][1], N[idx[0]][0]), math.atan2(N[idx[-1]][1], N[idx[-1]][0])
        turn = abs((a1 - a0 + math.pi) % (2 * math.pi) - math.pi)
        if arc >= MIN_GAP or math.degrees(turn) >= MIN_TURN or ang >= MIN_TURN:
            out.append((s, ln))
    return out, w


def completion(polys, hole, prev_pts, corners=None, edges=None, ring_sh=None):
    """The completed outer curve across the gap facing `prev_pts` (page points of the letter before's ink).
    Returns dict(curve=(m,2) points E0..E1, E0, E1, gap=(s, ln), wall=(w0, w1), why=None) or dict(why=...)."""
    edges = edges if edges is not None else _edges(polys)
    H, N, r = wall_profile(polys, hole, edges)
    gs, w = gaps(H, N, r)
    if not gs:
        return {"why": "no-gap"}
    n = len(H)
    P = np.asarray(prev_pts, float).reshape(-1, 2)
    if not len(P):
        return {"why": "no-prev-ink"}
    # the gap facing the letter before: its mean ray direction against the direction from the hole to that
    # letter's nearest ink (the nearest third of its points within 6u); a joining stroke's rays run long
    c = H.mean(0)
    dP = np.hypot(P[:, 0] - c[0], P[:, 1] - c[1])
    near = P[dP <= np.quantile(dP, 0.34) + 1e-9] if len(P) > 3 else P
    v = near.mean(0) - c
    if not np.all(np.isfinite(v)) or np.hypot(*v) < 1e-9:
        return {"why": "no-prev-direction"}
    v /= max(1e-12, np.hypot(*v))
    best = None
    for s, ln in gs:
        idx = (s + np.arange(ln)) % n
        g = N[idx].mean(0)
        g /= max(1e-12, np.hypot(*g))
        cos = float(g @ v)
        rmax = float(np.max(np.where(np.isfinite(r[idx]), r[idx], 9.0)))
        if rmax < LONG * w:
            continue
        if best is None or cos > best[0]:
            best = (cos, s, ln)
    if best is None:
        return {"why": "no-long-gap"}
    if not np.isfinite(best[0]) or best[0] < MIN_COS:
        return {"why": "gap-not-facing-prev"}
    _, s, ln = best
    idx = (s + np.arange(ln)) % n
    rr = np.where(np.isfinite(r), r, 99.0)
    seed = int(idx[np.argmax(rr[idx])])
    seg = np.hypot(*(np.roll(H, -1, 0) - H).T)               # arclength step i -> i+1 (0 inside a fan)
    i0 = _plateau(rr, seg, seed, -1, w)
    i1 = _plateau(rr, seg, seed, +1, w)
    if i0 is None or i1 is None:
        return {"why": "gap-edge-open"}
    cnt = (i1 - i0) % n
    ids = (i0 + np.arange(cnt + 1)) % n
    along = False
    if ENTRY:
        g = N[ids].mean(0)
        along = math.degrees(math.atan2(g[1], g[0])) < ENTRY_DEG
        if along and (ring_sh is None or ring_sh >= ENTRY_RING):
            return {"why": "entry-along-line"}
    w0, w1 = float(rr[i0]), float(rr[i1])
    t = np.linspace(0.0, 1.0, len(ids))
    wt = w0 + (w1 - w0) * t
    curve = H[ids] + N[ids] * wt[:, None]
    E0, E1 = curve[0].copy(), curve[-1].copy()
    out = {"curve": curve, "E0": E0, "E1": E1, "gap": (int(i0), int(cnt)), "wall": (w0, w1), "wref": w,
           "hole_idx": ids, "why": None, "along": along}
    if corners is not None and len(corners):
        out["E0"], out["snap0"] = _snap(E0, corners)
        out["E1"], out["snap1"] = _snap(E1, corners)
    return out


def _plateau(rr, seg, seed, step, w):
    """Walking from the junction's longest ray along the counter (step -1 / +1): the first ray back at the wall --
    within the loop's own threshold (GAP_K x the median wall, GAP_ADD past it), or no longer than PLAT_K x (and
    PLAT_ADD past) the median ray over the next PLAT_LEN of counter when that median is itself wall-like (under
    PLAT_WALL x the median wall: a thick bottom, not a stroke the rays run along)."""
    n = len(rr)
    i = seed
    walked = 0.0
    while walked < MAX_WALK:
        # the median ray over the next PLAT_LEN of counter
        j, ahead, vals = i, 0.0, []
        while ahead < PLAT_LEN and len(vals) < n:
            vals.append(rr[j])
            ahead += seg[j if step > 0 else (j - 1) % n]
            j = (j + step) % n
        med = float(np.median(vals))
        if rr[i] <= max(GAP_K * w, w + GAP_ADD):
            return i
        if med <= PLAT_WALL * w and rr[i] <= max(PLAT_K * med, med + PLAT_ADD):
            return i
        walked += seg[i if step > 0 else (i - 1) % n]
        i = (i + step) % n
    return None


def _snap(E, corners):
    C = np.asarray(corners, float).reshape(-1, 2)
    d = np.hypot(C[:, 0] - E[0], C[:, 1] - E[1])
    j = int(d.argmin())
    if d[j] <= SNAP:
        return C[j].copy(), True
    return E, False


def bend_to_ends(curve, E0, E1):
    """The curve moved so its ends sit at E0 and E1, the shift fading linearly along it."""
    c = np.asarray(curve, float).copy()
    t = np.linspace(0, 1, len(c))[:, None]
    return c + (1 - t) * (np.asarray(E0) - c[0]) + t * (np.asarray(E1) - c[-1])


# ----------------------------------------------------------------------------- Bezier fit of the curve
def fit_cubics(pts, tol=0.02, depth=0):
    """Cubic Beziers [(p0, c1, c2, p3)] through the polyline `pts` (ends fixed, end tangents from the
    polyline), split in two where the max deviation exceeds `tol`."""
    pts = np.asarray(pts, float)
    p0, p3 = pts[0], pts[-1]
    k = max(1, min(len(pts) // 6, 3))
    t0 = pts[k] - pts[0]
    t1 = pts[-1 - k] - pts[-1]
    t0 /= max(1e-12, np.hypot(*t0))
    t1 /= max(1e-12, np.hypot(*t1))
    seg = np.hypot(*np.diff(pts, axis=0).T)
    u = np.r_[0, np.cumsum(seg)]
    u = u / max(1e-12, u[-1])
    b0, b1, b2, b3 = (1 - u) ** 3, 3 * u * (1 - u) ** 2, 3 * u ** 2 * (1 - u), u ** 3
    # least squares for the two handle lengths a0, a1: pts ~ (b0+b1) p0 + b1 a0 t0 + b2 a1 t1 + (b2+b3) p3
    R = pts - np.outer(b0 + b1, p0) - np.outer(b2 + b3, p3)
    Am = np.stack([np.concatenate([b1 * t0[0], b1 * t0[1]]), np.concatenate([b2 * t1[0], b2 * t1[1]])], 1)
    rhs = np.concatenate([R[:, 0], R[:, 1]])
    try:
        (a0, a1), *_ = np.linalg.lstsq(Am, rhs, rcond=None)
    except np.linalg.LinAlgError:
        a0 = a1 = u[-1] / 3
    L = float(seg.sum())
    a0 = float(np.clip(a0, 0.05 * L, 0.6 * L))
    a1 = float(np.clip(a1, 0.05 * L, 0.6 * L))
    c1, c2 = p0 + a0 * t0, p3 + a1 * t1
    tt = np.linspace(0, 1, 64)[:, None]
    B = (1 - tt) ** 3 * p0 + 3 * tt * (1 - tt) ** 2 * c1 + 3 * tt ** 2 * (1 - tt) * c2 + tt ** 3 * p3
    err = np.hypot(B[:, None, 0] - pts[None, :, 0], B[:, None, 1] - pts[None, :, 1]).min(0).max()
    if err > tol and len(pts) >= 8 and depth < 4:
        m = len(pts) // 2
        return fit_cubics(pts[:m + 1], tol, depth + 1) + fit_cubics(pts[m:], tol, depth + 1)
    return [(p0, c1, c2, p3)]


def sample_cubics(cubics, per=24):
    out = []
    for p0, c1, c2, p3 in cubics:
        tt = np.linspace(0, 1, per + 1)[:, None]
        B = (1 - tt) ** 3 * p0 + 3 * tt * (1 - tt) ** 2 * c1 + 3 * tt ** 2 * (1 - tt) * c2 + tt ** 3 * p3
        out.append(B if not out else B[1:])
    return np.concatenate(out)


# ----------------------------------------------------------------------------- the emitter's step
RING = 0.5             # the census's ring band: a م's ring is shared when another letter holds ink within it
MOVE_MAX = 5.0         # every pixel that changes owner lies within this many units of the hole (a shipped cut
                       # far down the joining stroke gives that stroke back: 2.5-4.5u on 400 runs of the 286 pages)
HUG = 0.12            # u: a cut end that stays within HUG of the outline for longer than HUG / sin(SHALLOW)
SHALLOW = 30.0        # meets the edge at under SHALLOW degrees: it is cut back there and dropped onto the edge
FRAG = 0.02           # u^2: a crumb of the م beyond the cut goes to the letter before
PREV_KEEP = 0.25       # the letter before keeps at least this share of its area
CLEAR = 0.08           # the cut keeps this far from the counter (its ring is the م's)


class Decline(Exception):
    pass


def _pix_pts(mask, frame):
    x0, y0, z = frame
    rr, cc = np.nonzero(mask)
    return np.stack([x0 + (cc + 0.5) / z, y0 + (rr + 0.5) / z], 1)


def _raster_d(d, frame, shape):
    from tools import letters_lib as L
    x0, y0, z = frame
    H, W = shape
    r = L.raster(L.flatten(d), x0, y0, W / z, H / z, z)[:H, :W]
    m = np.zeros((H, W), dtype=bool)
    m[:r.shape[0], :r.shape[1]] = r
    return m


def concave_corners(polys, ink, frame):
    """Outline corners (copy_dtw's: > 40 deg turning over 0.1u) where the ink is the larger side: the inner
    corner where a stroke meets a loop."""
    from tools import copy_dtw as CD
    x0, y0, z = frame
    H, W = ink.shape
    c = CD.outline_corners(polys)
    out = []
    for x, y, _t in c:
        r0, c0 = int((y - y0) * z), int((x - x0) * z)
        win = ink[max(0, r0 - 4):r0 + 5, max(0, c0 - 4):c0 + 5]
        if win.size and win.mean() >= 0.5:
            out.append((x, y))
    return np.array(out).reshape(-1, 2)


def _holes(subs, polys):
    """Indices of the subpaths that are counters (inside an odd number of others)."""
    from tools import path_split as PS
    samp = [PS.sample_contour(s) for s in subs]
    out = []
    for i in range(len(subs)):
        depth = sum(1 for j in range(len(subs)) if j != i and PS.point_in(samp[j], samp[i][0]))
        if depth % 2 == 1:
            out.append(i)
    return out


LOOPED = set("مهوفقصضطظةعغ")


def meem_hole(masks, k, hole_polys, frame, chars=None):
    """The counter whose ring (ink within RING of it) is the م's (letter k): the one the م holds the most of,
    accepted when it holds a third of it, or when every other letter touching the ring has no loop of its own
    (ثم, يم: the shipped carry gave the ring to a letter that cannot own one). None otherwise."""
    best = None
    x0, y0, z = frame
    Hh, Ww = masks[0].shape
    for hi, hp in hole_polys:
        Hs, Ns = hole_frame(hp)
        pts = Hs + Ns * (RING * 0.5)
        cc = np.floor((pts[:, 0] - x0) * z).astype(int)
        rr = np.floor((pts[:, 1] - y0) * z).astype(int)
        ok = (rr >= 0) & (rr < Hh) & (cc >= 0) & (cc < Ww)
        if not ok.any():
            continue
        own = [int(m[rr[ok], cc[ok]].sum()) for m in masks]
        tot = sum(own)
        if tot == 0:
            continue
        sh = own[k] / tot
        others = [i for i, o in enumerate(own) if i != k and o / tot > 0.03]
        loopless = chars is not None and all(chars[i] not in LOOPED for i in others if i < len(chars))
        if sh >= 1 / 3 or (loopless and sh > 0.05):
            if best is None or sh > best[0]:
                best = (sh, hi, hp)
    if best is None:
        return None
    LAST_RING[0] = best[0]
    return best[1], best[2]


LAST_RING = [None]     # the م's share of its ring band in the last meem_hole call (read by the ENTRY gate)


def _dist_to_edges(P, edges):
    A, B = edges
    E = B - A
    L2 = np.maximum(1e-12, (E ** 2).sum(1))
    out = []
    for p in np.asarray(P, float):
        t = np.clip(((p - A) * E).sum(1) / L2, 0, 1)
        q = A + E * t[:, None]
        out.append(float(np.hypot(*(q - p).T).min()))
    return np.array(out)


def _curve_inside(cpts, polys, hole, edges):
    """The cut runs inside the ink, crosses no outline between its ends, and keeps CLEAR off the counter."""
    if len(cpts) < 3:
        return "short"
    inner = cpts[1:-1]
    if not all(inside_polys(polys, p) for p in inner[:: max(1, len(inner) // 24)]):
        return "leaves-ink"
    A, B = edges
    E = B - A
    for p, q in zip(cpts[1:-2], cpts[2:-1]):
        d = q - p
        den = d[0] * E[:, 1] - d[1] * E[:, 0]
        AO = A - p
        with np.errstate(divide="ignore", invalid="ignore"):
            t = (AO[:, 0] * E[:, 1] - AO[:, 1] * E[:, 0]) / den
            s = (AO[:, 0] * d[1] - AO[:, 1] * d[0]) / den
        if np.any((np.abs(den) > 1e-12) & (t > 0) & (t < 1) & (s >= 0) & (s <= 1)):
            return "crosses-outline"
    H = _resample_closed(hole, STEP)
    dmin = np.hypot(cpts[:, None, 0] - H[None, :, 0], cpts[:, None, 1] - H[None, :, 1]).min()
    if dmin < CLEAR:
        return "touches-counter"
    return None


def trim_ends(c, edges):
    """A completion whose end runs along the outline (meets the edge at under SHALLOW degrees) cut back to where it
    stands HUG off the edge; the caller then drops that end onto the outline."""
    curve0 = bend_to_ends(c["curve"], c["E0"], c["E1"])
    dd = _dist_to_edges(curve0, edges)
    n_ = len(curve0)
    arc = np.r_[0, np.cumsum(np.hypot(*np.diff(curve0, axis=0).T))]

    def _leave(idx):
        """First index (walking `idx`) at which the curve stands HUG off the outline, and the arclength to it."""
        for i in idx:
            if dd[i] >= HUG:
                return i
        return None
    i0 = _leave(range(1, n_ // 2 + 1))
    i1 = _leave(range(n_ - 2, n_ // 2 - 1, -1))
    cut0 = i0 is not None and arc[i0] > HUG / math.sin(math.radians(SHALLOW))
    cut1 = i1 is not None and (arc[-1] - arc[i1]) > HUG / math.sin(math.radians(SHALLOW))
    if cut0 or cut1:
        a_ = i0 if cut0 else 0
        b_ = i1 if cut1 else n_ - 1
        return dict(c, curve=curve0[a_:b_ + 1], E0=curve0[a_] if cut0 else c["E0"], E1=curve0[b_] if cut1 else c["E1"],
                 trimmed=(bool(cut0), bool(cut1)))
    return c


def cut_curve(main_d, masks, k, frame, corners=None, chars=None):
    """The completed outer curve of the م (letter k on this contour) across the entry from letter k-1, as
    (E0, cubics, hole polygon, info) or raises Decline."""
    from tools import letters_lib as L
    from tools import path_split as PS
    subs = L.parse_d(main_d)
    polys = L.flatten(main_d)
    hs = _holes(subs, polys)
    hole_polys = [(i, np.asarray(PS.sample_contour(subs[i], per=16), float)) for i in hs]
    if not hole_polys:
        raise Decline("no-counter")
    got = meem_hole(masks, k, hole_polys, frame, chars)
    if got is None:
        raise Decline("counter-not-meem")
    hi, hole = got
    prev = _pix_pts(masks[k - 1], frame)
    if not len(prev):
        raise Decline("no-prev-ink")
    ink = np.zeros(masks[0].shape, dtype=bool)
    for m in masks:
        ink |= m
    if corners is None:
        corners = concave_corners(polys, ink, frame)
    edges = _edges(polys)
    c = completion(polys, hole, prev, corners=corners, edges=edges, ring_sh=LAST_RING[0])
    if c["why"] is not None:
        raise Decline(c["why"])
    # an end that runs along the outline (the curve meeting the edge at a shallow angle) is cut back to where it
    # leaves it by HUG, then dropped square onto the outline: no long thin wedge between the cut and the edge
    # (the `sliver` rule's "skin", p304 فجمعنهم)
    c = trim_ends(c, edges)
    # the cut's ends ON the outline, exactly (the nearest point of the curve itself)
    from tools import copy_dtw as CD
    ends = []
    for E in (c["E0"], c["E1"]):
        bestd = None
        for sub in subs:
            _i, _t, Pp, dd = CD._nearest_on_sub(sub, tuple(E))
            if bestd is None or dd < bestd[0]:
                bestd = (dd, Pp)
        if bestd[0] > HUG + 0.05:
            raise Decline("end-off-outline")
        ends.append(np.asarray(bestd[1], float))
    curve = bend_to_ends(c["curve"], ends[0], ends[1])
    if CHORD or c.get("along"):
        # an entry along the line whose ring is broken (ENTRY): the ring goes back, but on his straight chord
        # between the same two ends -- the curve bows into the letter before's base there (his A/B, 8 runs)
        a, b = ends
        cubics = [(a, a + (b - a) / 3, a + 2 * (b - a) / 3, b)]
    else:
        cubics = fit_cubics(curve)
    cpts = sample_cubics(cubics)
    bad = _curve_inside(cpts, polys, hole, edges)
    if bad:
        raise Decline(bad)
    return cubics, hole, hi, c


def _side_region(main_d, cubics, hole):
    """The closed path on the م's side of the cut: the outer outline from E1 round to E0 the way that keeps the
    counter inside, closed by the cut E0 -> E1. Exact on the outline's curves."""
    from tools import copy_dtw as CD
    from tools import letters_lib as L
    from tools import path_split as PS
    E0, E1 = tuple(cubics[0][0]), tuple(cubics[-1][3])
    subs = L.parse_d(main_d)
    best = None
    for si, sub in enumerate(subs):
        i0, t0, P0, d0 = CD._nearest_on_sub(sub, E0)
        i1, t1, P1, d1 = CD._nearest_on_sub(sub, E1)
        if best is None or d0 + d1 < best[0]:
            best = (d0 + d1, si, (i0, t0, P0, d0), (i1, t1, P1, d1))
    _, si, (i0, t0, P0, d0), (i1, t1, P1, d1) = best
    if d0 > 0.02 or d1 > 0.02:
        raise Decline("ends-off-outline")
    sub = subs[si]
    start, segs = PS.contour_segments(sub)
    fwd = [("C", (float(c1[0]), float(c1[1]), float(c2[0]), float(c2[1]), float(p3[0]), float(p3[1])))
           for _p0, c1, c2, p3 in cubics]
    back = [("C", (float(c2[0]), float(c2[1]), float(c1[0]), float(c1[1]), float(p0[0]), float(p0[1])))
            for p0, c1, c2, _p3 in reversed(cubics)]
    hc = np.asarray(hole, float).mean(0)
    cands = []
    # region A: outline E1 -> E0, then the cut E0 -> E1 ; region B: outline E0 -> E1, then the cut back E1 -> E0
    arcA = CD._arc(start, segs, i1, t1, i0, t0)
    arcB = CD._arc(start, segs, i0, t0, i1, t1)
    for arc, close, P_start in ((arcA, fwd, P1), (arcB, back, P0)):
        reg = [("M", tuple(arc[0][0]))] + [sg for _p, sg in arc]
        # the arc ends at the cut's start point; the cut's own ends are E0/E1, which sit within 0.02 of it
        reg += close
        poly = PS.sample_contour(reg, per=16)
        cands.append((PS.point_in(poly, (float(hc[0]), float(hc[1]))), reg))
    ins = [reg for isin, reg in cands if isin]
    if len(ins) != 1:
        raise Decline("side-ambiguous")
    return PS.to_d([ins[0]])


def components(p):
    """A pathops path as its connected components: [(area, path)], each an outer contour with its holes."""
    import pathops
    cs = []
    for c in p.contours:
        q = pathops.Path()
        q.addPath(c)
        cs.append((abs(q.area), q.clockwise, q, c.firstPoints[0] if c.firstPoints else None))
    if not cs:
        return []
    outer_cw = max(cs, key=lambda t: t[0])[1]
    outers = [t for t in cs if t[1] == outer_cw]
    holes = [t for t in cs if t[1] != outer_cw]
    groups = [[o] for o in outers]
    for h in holes:
        inside = [g for g in groups if h[3] is not None and g[0][2].contains(h[3])]
        (min(inside, key=lambda g: g[0][0]) if inside else groups[0]).append(h)
    out = []
    for g in groups:
        q = pathops.Path()
        for t in g:
            q.addPath(t[2])
        q.fillType = pathops.FillType.EVEN_ODD
        out.append((g[0][0] - sum(t[0] for t in g[1:]), q))
    return out


def _union(paths):
    import pathops
    acc = None
    for q in paths:
        acc = q if acc is None else pathops.op(acc, q, pathops.PathOp.UNION)
    return acc


def _settle(nk, np_):
    """The letter before keeps its body: a part of it the cut has left detached (the crescent of ink outside the
    completed curve and inside the loop's thick corner, his p5 ثم) is the م's; a crumb of the م on the far side
    (under FRAG u^2) is the letter before's."""
    import pathops
    cp, cm = components(np_), components(nk)
    if len(cp) > 1:
        cp.sort(key=lambda t: -t[0])
        keep, give = [cp[0][1]], []
        n0 = len(components(nk))
        for _a, q in cp[1:]:
            # only a part that touches the م (their union is one piece fewer than the two apart)
            (give if len(components(pathops.op(nk, q, pathops.PathOp.UNION))) <= n0 else keep).append(q)
        if give:
            np_ = _union(keep)
            nk = _union([nk] + give)
    cm = components(nk)
    if len(cm) > 1:
        cm.sort(key=lambda t: -t[0])
        n0 = len(components(np_))
        crumbs = [q for a_, q in cm[1:] if a_ < FRAG and len(components(pathops.op(np_, q, pathops.PathOp.UNION))) <= n0]
        if crumbs:
            keep = [cm[0][1]] + [q for a_, q in cm[1:] if not any(q is c_ for c_ in crumbs)]
            nk = _union(keep)
            np_ = _union([np_] + crumbs)
    nk.simplify()
    np_.simplify()
    return nk, np_


def recut(main_d, pieces, masks, k, frame, corners=None, chars=None):
    """Pieces with letters k-1 and k re-divided along the م's completed outer curve. Raises Decline."""
    import pathops
    from tools import letters_lib as L
    cubics, hole, hi, info = cut_curve(main_d, masks, k, frame, corners, chars)
    side = L.to_path(_side_region(main_d, cubics, hole))
    side.fillType = pathops.FillType.WINDING
    a, b = L.to_path(pieces[k - 1]), L.to_path(pieces[k])
    main = L.to_path(main_d)
    def _added(da, db, ea, eb):
        """u^2 of ink pieces (da, db) draw beyond pieces (ea, eb), on one raster (INK_Z per unit, 2x2 opened)."""
        from scipy import ndimage
        P = [L.flatten(x) for x in (da, db, ea, eb)]
        allp = [q for ps in P for q in ps]
        bx0, by0, bx1, by1 = L.bbox(allp)
        fr = (bx0 - 0.5, by0 - 0.5, bx1 - bx0 + 1, by1 - by0 + 1)
        R_ = [L.raster(ps, *fr, INK_Z) for ps in P]
        h, w = min(r.shape[0] for r in R_), min(r.shape[1] for r in R_)
        R_ = [r[:h, :w] for r in R_]
        add = (R_[0] | R_[1]) & ~(R_[2] | R_[3])
        return float(ndimage.binary_opening(add, structure=np.ones((2, 2), bool)).sum()) / (INK_Z * INK_Z)
    try:
        # the two pieces' union clipped to the run's own outline: the pieces are written to 3 decimals, the side
        # region follows the exact outline, and a piece's edge standing 0.0005 outside it would come back as a
        # hairline of the letter before along the whole م (his p110 لمسيح: "ل touches س")
        U0 = pathops.op(a, b, pathops.PathOp.UNION)
        U = pathops.op(U0, main, pathops.PathOp.INTERSECTION)
        nk = pathops.op(U, side, pathops.PathOp.INTERSECTION)
        np_ = pathops.op(U, side, pathops.PathOp.DIFFERENCE)
        nk.simplify()
        np_.simplify()
        nk, np_ = _settle(nk, np_)
    except pathops.PathOpsError as e:
        raise Decline("boolean-%s" % e)
    ua = abs(a.area) + abs(b.area)
    if abs(abs(U.area) - abs(U0.area)) > max(5e-3 * ua, 1e-3):        # (the raster pieces may overlap a hair)
        raise Decline("union-off-outline")
    if abs(abs(nk.area) + abs(np_.area) - abs(U.area)) > max(1e-4 * ua, 1e-4):
        raise Decline("area-not-conserved")
    if abs(np_.area) < 0.05 or abs(nk.area) < 0.05:
        raise Decline("empty-piece")
    dk, dp = L.path_d(nk), L.path_d(np_)
    if INKGUARD and _added(dk, dp, pieces[k - 1], pieces[k]) > INK_TOL:
        # the clip drew ink: the same division of the unclipped union (the pieces' own ink), else no re-cut
        try:
            nk = pathops.op(U0, side, pathops.PathOp.INTERSECTION)
            np_ = pathops.op(U0, side, pathops.PathOp.DIFFERENCE)
            nk.simplify()
            np_.simplify()
            nk, np_ = _settle(nk, np_)
        except pathops.PathOpsError as e:
            raise Decline("inkguard-boolean-%s" % e)
        dk, dp = L.path_d(nk), L.path_d(np_)
        if _added(dk, dp, pieces[k - 1], pieces[k]) > INK_TOL:
            raise Decline("adds-ink")
        if abs(np_.area) < 0.05 or abs(nk.area) < 0.05:
            raise Decline("empty-piece")
    # the move stays at the loop: every pixel that changes owner within MOVE_MAX of the counter
    shape = masks[0].shape
    old_k, new_k = _raster_d(pieces[k], frame, shape), _raster_d(dk, frame, shape)
    from scipy import ndimage
    moved = ndimage.binary_opening(old_k ^ new_k, structure=np.ones((2, 2), bool))   # a rounding pixel is no move
    if moved.any():
        mp = _pix_pts(moved, frame)
        Hs = _resample_closed(hole, 0.1)
        far = np.hypot(mp[:, None, 0] - Hs[None, :, 0], mp[:, None, 1] - Hs[None, :, 1]).min(1)
        if far.max() > MOVE_MAX:
            raise Decline("move-far-%.1f" % far.max())
    # the letter before keeps a real share of itself (the ring it held is not all of it)
    if abs(np_.area) < PREV_KEEP * abs(a.area):
        raise Decline("prev-emptied")
    out = list(pieces)
    out[k - 1], out[k] = dp, dk
    z = frame[2]
    return out, {"moved_px": int(moved.sum()), "gain_u2": round(float((new_k & ~old_k).sum()) / (z * z), 3),
                 "loss_u2": round(float((old_k & ~new_k).sum()) / (z * z), 3), "snap": (bool(info.get("snap0")), bool(info.get("snap1")))}


def apply(main_d, pieces, masks, chars, frame, notes=None, text="", index=None):
    """Every م on this contour entered from the letter before it (`index`: the run's letter index of each piece,
    so a letter on another contour is not taken for the one before): re-cut on the loop's completed outer
    curve. A run it cannot do keeps its pieces, noted."""
    out = list(pieces)
    corners = None
    for k in range(1, len(chars)):
        if chars[k] != "م" or not chars[k - 1]:
            continue
        if index is not None and index[k] != index[k - 1] + 1:
            continue
        try:
            if corners is None:
                from tools import letters_lib as L
                ink = np.zeros(masks[0].shape, dtype=bool)
                for m in masks:
                    ink |= m
                corners = concave_corners(L.flatten(main_d), ink, frame)
            out, info = recut(main_d, out, masks, k, frame, corners, chars)
            if notes is not None:
                notes.append("meem-vec:%d:%d:%.3f:%.3f:%s" % (k, info["moved_px"], info["gain_u2"], info["loss_u2"], text))
        except Decline as e:
            if notes is not None:
                notes.append("meem-vec-declined:%d:%s:%s" % (k, e, text))
        except Exception as e:                         # noqa: BLE001  -- a geometry failure keeps the pieces
            if notes is not None:
                notes.append("meem-vec-error:%d:%s:%s" % (k, type(e).__name__, text))
    return out
