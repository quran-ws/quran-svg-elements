#!/usr/bin/env python3
"""Every cut a run could take, walked on the GPU: all places x all angles in one pass.

`partition_sheet.chord_at` walks out from a point in 0.03u steps and asks the exact contours
"am I still inside?" at every step -- a full even-odd crossing test per step, in Python. That
is why the angle sweep is 41 angles wide and one angle survives each place: the search is
priced per candidate, so the generator cannot afford to keep alternatives.

On the card the price is per RUN. The run's ink is rastered once, and then every (place, angle,
step) sample is one gather from that raster: 40 places x 41 angles x 470 steps is 1.5M samples,
which is nothing. Keeping five angles per place costs the same as keeping one.

WHAT THIS IS AND IS NOT. The raster SHORTLISTS -- it is a picture, it has a pixel size, and a
chord that ends half a pixel early is wrong by half a pixel. Every chord that survives is
re-walked against the exact contours by the CPU code that already exists, and only that
version is ever handed to the cutter. The GPU never decides; it proposes.
"""
import math
import os
import sys

import numpy as np
import torch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import letters_lib as L          # noqa: E402

Z = float(os.environ.get("QSVG_CHORD_Z", "32"))     # raster pixels per unit for the shortlist
STEP = 1.0 / Z
LIM = 14.0


def _device():
    from tools.letter_model import pick_device
    return pick_device()


def chords(polys, places, angles, z=Z, lim=LIM, device=None):
    """places: [(x, y)] in page units; angles: degrees from vertical.

    → array (P, A, 2, 2): for each place and angle, the two endpoints of the chord through it,
    walked until the ink ends. A chord whose place is not on ink comes back zero-length and is
    dropped by the caller.
    """
    dev = device or _device()
    x0, y0, x1, y1 = L.bbox(polys)
    ox, oy = x0 - 1.0, y0 - 1.0
    w, h = (x1 - x0) + 2.0, (y1 - y0) + 2.0
    ink = torch.from_numpy(np.ascontiguousarray(L.raster(polys, ox, oy, w, h, z))).to(dev)
    P = torch.tensor(np.asarray(places, dtype=np.float32), device=dev)          # (P, 2)
    th = torch.tensor(np.radians(np.asarray(angles, dtype=np.float32)), device=dev)
    d = torch.stack([torch.sin(th), -torch.cos(th)], 1)                         # (A, 2)
    nT = int(lim * z)
    t = (torch.arange(1, nT + 1, device=dev, dtype=torch.float32) / z)          # (T,)
    H, W = ink.shape
    out = torch.zeros(len(places), len(angles), 2, 2, device=dev)
    for si, sgn in enumerate((1.0, -1.0)):
        # (P, A, T, 2) sample points
        pts = P[:, None, None, :] + sgn * d[None, :, None, :] * t[None, None, :, None]
        c = ((pts[..., 0] - ox) * z).long()
        r = ((pts[..., 1] - oy) * z).long()
        good = (c >= 0) & (c < W) & (r >= 0) & (r < H)
        c = c.clamp(0, W - 1)
        r = r.clamp(0, H - 1)
        on = ink[r, c] & good                                                   # (P, A, T)
        # the walk stops at the FIRST step off the ink: a running product does exactly that,
        # and unlike `argmin` it does not step over a hole and keep going on the far side
        run = torch.cumprod(on.to(torch.uint8), dim=2).bool()
        steps = run.sum(2).float() / z                                          # (P, A)
        out[:, :, si, :] = P[:, None, :] + sgn * d[None, :, :] * steps[..., None]
    return out.cpu().numpy()


def search(polys, places, angles, min_len=0.6, max_len=4.5, per_place=5, sep=14.0,
           device=None):
    """The shortlist: for each place, up to `per_place` chords whose angles differ by `sep`.

    Ranked shortest-first WITHIN a place -- a cut is the narrowest crossing there -- but the
    alternatives are kept, which is the whole point. Returns [(place_index, angle, length,
    [A, B])], ordered place-major so a caller can truncate to a budget without losing places.
    """
    if not places or not angles:
        return []
    ends = chords(polys, places, angles, device=device)
    out = []
    for pi in range(len(places)):
        opts = []
        for ai, ang in enumerate(angles):
            a, b = ends[pi, ai, 0], ends[pi, ai, 1]
            ln = float(math.hypot(a[0] - b[0], a[1] - b[1]))
            if ln < min_len or ln > max_len:
                continue
            opts.append((ln, float(ang), [list(map(float, a)), list(map(float, b))]))
        opts.sort()
        kept = []
        for ln, ang, ch in opts:
            if any(min(abs(ang - k[1]) % 180, 180 - abs(ang - k[1]) % 180) < sep for k in kept):
                continue
            kept.append((pi, ang, ln, ch))
            if len(kept) >= per_place:
                break
        out.append(kept)
    inter = []
    for rank in range(per_place):
        for kept in out:
            if rank < len(kept):
                inter.append(kept[rank])
    return inter
