#!/usr/bin/env python3
"""EXPERIMENT 1 -- can a reviewed cut be carried to another drawing of the same letters?

    python3 tools/exp_transfer.py --report

The hope is leverage: 174 answers that each fix one run are worth little, but if one answer
carries to every other drawing of خير, one review covers 28 instances.

WHAT THIS CAN AND CANNOT SHOW ON TODAY'S DATA. Of 93 reviewed runs, **19** share a letter
sequence with another reviewed run -- 81 distinct sequences, the commonest (لذ) seen four
times. So leave-one-out transfer can be MEASURED on 19 cases and no more. That is a probe, not
a verdict, and it is stated here so the number cannot be quoted as though it were the mushaf.

HOW A BOUNDARY MOVES. Never as geometry. The source's accepted chord is reduced to (where along
the run, at what angle), carried through the alignment, and then RE-WALKED in the destination by
`chord_at` -- the same call the browser makes when Abdullah turns a cut. So the destination's own
artwork supplies every coordinate; the transfer supplies only the proposal. A warped chord laid
down as coordinates would be a drawing of a cut, not a cut.

ALIGNMENT is anisotropic-similarity, fitted on the ink itself: Arabic runs stretch along the
line (a kashida is exactly that) and barely at all across it, so one isotropic scale cannot
match two drawings of the same letters. x and y are scaled separately, then a small ICP on the
contour points refines it. The joint neighbourhood is scored SEPARATELY from the whole run,
because a convincing whole-run fit can still be a dozen units out at one small medial letter --
which is the case this experiment exists to serve.
"""
import argparse
import json
import math
import os
import sys
import collections

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import letters_lib as L                  # noqa: E402
from tools import partition_sheet as PS             # noqa: E402
from tools import cand_bench as CB                  # noqa: E402

NEAR = 3.0          # units around a joint that decide whether the alignment is usable there


def contour_points(polys, step=0.25):
    return np.asarray(L.resample(polys, step), dtype=float)


def fit(src_pts, dst_pts, iters=12):
    """Anisotropic similarity src → dst: (sx, sy, tx, ty), refined by a small ICP.

    Starts from the bounding boxes, which is already close for two drawings of the same letters,
    then alternates nearest-neighbour matching with a least-squares update. No rotation: the
    baseline is the same in both drawings, and letting it rotate lets a bad match hide as a tilt.
    """
    s0, s1 = src_pts.min(0), src_pts.max(0)
    d0, d1 = dst_pts.min(0), dst_pts.max(0)
    sx = (d1[0] - d0[0]) / max(1e-6, s1[0] - s0[0])
    sy = (d1[1] - d0[1]) / max(1e-6, s1[1] - s0[1])
    tx, ty = d0[0] - s0[0] * sx, d0[1] - s0[1] * sy
    for _ in range(iters):
        cur = np.stack([src_pts[:, 0] * sx + tx, src_pts[:, 1] * sy + ty], 1)
        d = np.hypot(cur[:, None, 0] - dst_pts[None, :, 0], cur[:, None, 1] - dst_pts[None, :, 1])
        j = d.argmin(1)
        tgt = dst_pts[j]
        for k, (s, t) in enumerate(((0, 0), (1, 1))):
            a, b = src_pts[:, s], tgt[:, t]
            va = a - a.mean()
            sc = float((va * (b - b.mean())).sum() / max(1e-9, (va * va).sum()))
            off = float(b.mean() - sc * a.mean())
            if k == 0:
                sx, tx = sc, off
            else:
                sy, ty = sc, off
    return sx, sy, tx, ty


def local_error(src_pts, dst_pts, T, centre, near=NEAR):
    """How well the two drawings agree AROUND this joint, in destination units."""
    sx, sy, tx, ty = T
    cur = np.stack([src_pts[:, 0] * sx + tx, src_pts[:, 1] * sy + ty], 1)
    m = np.hypot(cur[:, 0] - centre[0], cur[:, 1] - centre[1]) < near
    if m.sum() < 5:
        return None
    sub = cur[m]
    d = np.hypot(sub[:, None, 0] - dst_pts[None, :, 0], sub[:, None, 1] - dst_pts[None, :, 1])
    return float(np.median(d.min(1)))


def to_page(polys, ch):
    """A reviewed chord comes back from the sheet in DISPLAY coordinates -- x measured from the
    run's left edge and y flipped about its top. Everything here works in page space, and the
    first run of this experiment abstained on all 46 attempts because the two frames were being
    mixed: the transferred point landed nowhere near the ink, `local_error` found fewer than
    five contour points around it, and reported honest nonsense."""
    x0, _y0, _x1, y1 = L.bbox(polys)
    return [[px + x0, y1 - py] for px, py in ch]


def transfer(src_polys, src_cut, dst_polys, max_local=1.5):
    """One proposal, or None with the reason it abstained."""
    src_cut = to_page(src_polys, src_cut)
    sp, dp = contour_points(src_polys), contour_points(dst_polys)
    T = fit(sp, dp)
    sx, sy, tx, ty = T
    m = CB._mid(src_cut)
    c = [m[0] * sx + tx, m[1] * sy + ty]
    err = local_error(sp, dp, T, c)
    if err is None:
        return None, "no-overlap"
    if err > max_local:
        return None, "local-misfit:%.2f" % err
    # The angle travels as a DIRECTION VECTOR through the same anisotropic scale -- a stretched
    # drawing really does tilt its cuts -- and is then converted back into the parameter
    # `chord_at` takes, which is not the angle `_ang` reports: chord_at walks along
    # (sin th, -cos th), so `_ang` returns (180 - th) mod 180. Reading one as the other put every
    # transferred cut at the right place pointing the wrong way, and the first honest run of this
    # experiment scored 0 of 37 with a median position error of 0.19u, which is what a
    # position-right/angle-wrong failure looks like.
    vx = (src_cut[-1][0] - src_cut[0][0]) * sx
    vy = (src_cut[-1][1] - src_cut[0][1]) * sy
    ang = math.degrees(math.atan2(vx, -vy))
    ch = PS.chord_at(dst_polys, c, ang)              # destination geometry draws it
    ln = PS._len(ch)
    if ln < PS.MIN_LEN or ln > PS.MAX_LEN or not PS.solid(dst_polys, ch):
        return None, "invalid-in-destination"
    return {"chord": ch, "angle": ang, "local_err": err, "scale": [sx, sy]}, None


def reviewed():
    out = []
    for line in open(CB.VERDICTS, encoding="utf-8"):
        if not line.strip():
            continue
        r = json.loads(line)
        if r.get("verdict") == "pick" and r.get("picked_cuts"):
            out.append(r)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--json", default="docs/defects/exp_transfer.json")
    ap.add_argument("--max-local", type=float, default=1.5)
    a = ap.parse_args()
    rows = reviewed()
    by = collections.defaultdict(list)
    for r in rows:
        by[r.get("run", "")].append(r)
    groups = {k: v for k, v in by.items() if len(v) > 1}
    print("%d reviewed runs | %d sequences seen more than once, covering %d runs"
          % (len(rows), len(groups), sum(len(v) for v in groups.values())))

    res = []
    for seq, members in sorted(groups.items()):
        for tgt in members:
            dst_polys, want = CB.geometry(tgt["page"], tgt["wid"])
            if not dst_polys:
                continue
            x0, y0, x1, y1 = L.bbox(dst_polys)
            his = [c for c in tgt["picked_cuts"]]
            for src in members:
                if src is tgt:
                    continue                      # never the target's own answer
                src_polys, _ = CB.geometry(src["page"], src["wid"])
                if not src_polys:
                    continue
                for sc in src["picked_cuts"]:
                    prop, why = transfer(src_polys, sc, dst_polys, a.max_local)
                    rec = {"seq": seq, "to": [tgt["page"], tgt["wid"]],
                           "from": [src["page"], src["wid"]], "abstain": why}
                    if prop:
                        ch = [[px - x0, y1 - py] for px, py in prop["chord"]]
                        best = min(((math.hypot(*(np.array(CB._mid(ch)) - np.array(CB._mid(h)))),
                                     CB._angdiff(CB._ang(ch), CB._ang(h))) for h in his),
                                   default=(99, 99))
                        rec.update({"chord": ch, "local_err": prop["local_err"],
                                    "pos_err": best[0], "ang_err": best[1]})
                    res.append(rec)
    json.dump(res, open(a.json, "w"), ensure_ascii=False, indent=1)
    made = [r for r in res if "chord" in r]
    print("\n%d transfer attempts: %d proposals, %d abstentions"
          % (len(res), len(made), len(res) - len(made)))
    ab = collections.Counter(r["abstain"].split(":")[0] for r in res if r["abstain"])
    for k, v in ab.most_common():
        print("   abstained %-22s %d" % (k, v))
    if made:
        ok = [r for r in made if r["pos_err"] <= 1.0 and r["ang_err"] <= 15]
        print("\nproposals landing on a cut he accepted (<=1.0u, <=15deg): %d of %d  (%.1f%%)"
              % (len(ok), len(made), 100 * len(ok) / len(made)))
        pe = sorted(r["pos_err"] for r in made)
        print("   position error p50 %.2fu  p90 %.2fu" % (pe[len(pe) // 2], pe[int(.9 * (len(pe) - 1))]))
    print("\nwritten to %s" % a.json)


if __name__ == "__main__":
    main()
