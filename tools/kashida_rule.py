#!/usr/bin/env python3
"""QSVG_KASHIDA_PREV (default off, 2026-10-28): a stretched joint stroke belongs to the previous letter.

Abdullah on p446 ستفتهم and p487 بهم: "stealing part of prev kashida that should be with prev letter". His
records say the same: at a joint whose connecting stroke runs flat for 1.2u or more into a loop or alif letter
(كم, هم, لم, ما, نا ...), his cut gives a median 0.85-0.91 of the stretch to the previous letter
(.cache/research/copycarry/results/fam_conventions.json, 2,451 flat joints).

With the switch on, every run that is not his own cut is checked joint by joint on its ownership masks: where
the stroke between letter j and letter j+1 is flat for KASHIDA_MIN units and the current boundary leaves less
than KASHIDA_PREV of the stretch to letter j, the boundary moves to the stretch's far end -- one chord across
the stroke there, square to it -- and the masks are relabelled to match. The emitter then splits the outline
exactly on that chord (`cut_run_masks_exact`); if it refuses, the run is left exactly as it was.
"""
import os

import numpy as np
from scipy import ndimage

from tools import letters_lib as L

ON = os.environ.get("QSVG_KASHIDA_PREV", "0") == "1"
KASHIDA_MIN = float(os.environ.get("QSVG_KASHIDA_MIN", "1.2") or 1.2)      # units of flat stroke
KASHIDA_PREV = float(os.environ.get("QSVG_KASHIDA_SHARE", "0.8") or 0.8)    # the previous letter's share
INTO = set("مهوفقصضطظاأإآٱ")                                              # the next letter: a loop or an alif


def _joint_point(masks, i, ink):
    A = masks[i] & ink
    Bn = ndimage.binary_dilation(masks[i + 1] & ink, structure=np.ones((3, 3), bool))
    bd = A & Bn
    if not bd.any():
        return None
    rr, cc = np.nonzero(bd)
    return int(round(rr.mean())), int(round(cc.mean()))


def flat_stretch(ink, r0, c0, z):
    """(left col, right col, band rows) of the flat stroke through (r0, c0), or None."""
    H, W = ink.shape
    if not (0 <= r0 < H and 0 <= c0 < W and ink[r0, c0]):
        # the boundary row may sit on the band's edge: take the ink column's band nearest r0
        col = np.nonzero(ink[:, c0])[0] if 0 <= c0 < W else np.zeros(0, int)
        if not len(col):
            return None
        r0 = int(col[np.argmin(np.abs(col - r0))])
    span = int(4 * z)

    def band(c):
        if not (0 <= c < W):
            return None
        lab = ndimage.label(ink[:, c])[0]
        b = lab[r0] if 0 <= r0 < H else 0
        if not b:
            return None
        rows = np.nonzero(lab == b)[0]
        return int(rows.min()), int(rows.max())
    base = band(c0)
    if base is None:
        return None
    h0 = base[1] - base[0] + 1

    def flat(c):
        b = band(c)
        return b is not None and (b[1] - b[0] + 1) <= 1.3 * h0 and abs(b[0] - base[0]) <= 0.3 * h0 + 1
    lo = c0
    while lo - 1 >= max(0, c0 - span) and flat(lo - 1):
        lo -= 1
    hi = c0
    while hi + 1 < min(W, c0 + span) and flat(hi + 1):
        hi += 1
    if (hi - lo + 1) / z < KASHIDA_MIN:
        return None
    return lo, hi, base


def apply(masks, chars, chords, frame, notes=None, text=""):
    """New (masks, chords, moved joints). chars = the letters on the main contour in reading order; chords =
    one list of polylines per joint (the record's). Reading order runs right to left: the previous letter is
    to the RIGHT of the joint (higher column)."""
    x0, y0, z = frame
    ink = np.zeros(masks[0].shape, dtype=bool)
    for m in masks:
        ink |= m
    masks = [m.copy() for m in masks]
    chords = [list(c) for c in chords]
    moved = []
    for i in range(len(masks) - 1):
        if i + 1 >= len(chars) or chars[i + 1] not in INTO:
            continue
        jp = _joint_point(masks, i, ink)
        if jp is None:
            continue
        r0, c0 = jp
        got = flat_stretch(ink, r0, c0, z)
        if got is None:
            continue
        lo, hi, base = got
        # the stretch runs from hi (right, the previous letter's side) to lo (left, the next letter's side);
        # the current boundary at c0 leaves (c0 - lo) / (hi - lo) of it to the next letter
        share_prev = (hi - c0) / max(1, hi - lo)
        if share_prev >= KASHIDA_PREV:
            continue
        c_new = lo + max(1, int(round(0.08 * z)))          # just inside the stretch's far end
        # relabel: the stretch's band between c_new and the current boundary goes to letter i
        sel = np.zeros(ink.shape, dtype=bool)
        sel[base[0] - 1:base[1] + 2, c_new:c0 + 1] = True
        sel &= ink & masks[i + 1]
        if not sel.any():
            continue
        masks[i] |= sel
        masks[i + 1] &= ~sel
        # the chord: across the band at c_new, from a little above to a little below the stroke
        xc = x0 + (c_new + 0.5) / z
        ya, yb = y0 + (base[0] - 2) / z, y0 + (base[1] + 3) / z
        chords[i] = [[(xc, ya), (xc, yb)]]
        moved.append(i)
        if notes is not None:
            notes.append("kashida-prev:%d:%.2f:%s" % (i, share_prev, text))
    return masks, chords, moved
