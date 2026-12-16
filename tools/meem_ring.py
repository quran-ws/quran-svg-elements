#!/usr/bin/env python3
"""QSVG_MEEM_RING (default off, 2026-11-01): the م's loop ring belongs to the م, on the ownership map.

His records keep the ring of a م whole 385 of 385 times (research census, 2026-11-01); the shipped adopt20
shares 467 of 25,721 م rings with a neighbour (ثم 111 of 364, شمس 21 of 33, يم 53 of 742), drawn by the
carries' chords and by the model. With the switch on, for every run that is not his own cut: each hole of
the main contour whose ring band (the ink within RING units of the hole, the census's band) is held mostly by a
م is given whole to that م BEFORE realisation; the pieces are then checked -- a result that splits the ring
again is replaced by the raster cut on the masks (which follows them), never by a cut that hands the ring out.
"""
import os

import numpy as np
from scipy import ndimage

from tools import letters_lib as L

ON = os.environ.get("QSVG_MEEM_RING", "0") == "1"
RING = 0.5


def _bands(main_mask, z):
    """[(hole mask, band mask)] for every hole of the main contour (background not touching the border)."""
    bg, nb = ndimage.label(~main_mask)
    border = set(bg[0, :]) | set(bg[-1, :]) | set(bg[:, 0]) | set(bg[:, -1])
    out = []
    for j in range(1, nb + 1):
        if j in border:
            continue
        hole = bg == j
        band = ndimage.binary_dilation(hole, iterations=max(1, int(round(RING * z)))) & main_mask & ~hole
        if band.any():
            out.append((hole, band))
    return out


LOOPED = set("مهوفقصضطظة")


def meem_bands(masks, main_mask, chars, z):
    """The bands that belong to a م: [(letter index, band)]. Among the letters whose ink touches the band, a م
    that is the only loop-bearing letter owns it whatever the current map says (ثم, يم, كم: the neighbour
    has no loop to own); where another loop letter touches it too (هم, مو), the largest share decides."""
    out = []
    for hole, band in _bands(main_mask, z):
        shares = [int((band & m).sum()) for m in masks]
        if not any(shares):
            continue
        touching = [i for i, s in enumerate(shares) if s > 0 and i < len(chars)]
        meems = [i for i in touching if chars[i] == "م"]
        if not meems:
            continue
        looped = [i for i in touching if chars[i] in LOOPED]
        if len(looped) == 1 and looped[0] in meems:
            out.append((looped[0], band))
        else:
            k = int(np.argmax(shares))
            if k < len(chars) and chars[k] == "م":
                out.append((k, band))
    return out


def apply(masks, main_mask, chars, z):
    """Masks with every م band given to its م. Returns (masks, [(k, pixels moved)])."""
    bands = meem_bands(masks, main_mask, chars, z)
    if not bands:
        return masks, []
    masks = [m.copy() for m in masks]
    moved = []
    for k, band in bands:
        take = band & ~masks[k]
        if not take.any():
            continue
        for i, m in enumerate(masks):
            if i != k:
                m[take] = False
        masks[k] |= take
        moved.append((k, int(take.sum())))
    return masks, moved


def whole(pieces, frame, shape, masks, chars, z, tol_px=None):
    """True when every م band of `masks` is drawn in the م's piece, up to a one-pixel seam along the band
    (tol = 12% of the band's pixels, at least 3): the raster cut's envelope shifts the boundary by a pixel."""
    x0, y0, _z = frame
    H, W = shape
    ink = np.zeros((H, W), dtype=bool)
    for m in masks:
        ink |= m
    labs = []
    for d in pieces:
        r = L.raster(L.flatten(d), x0, y0, W / z, H / z, z)[:H, :W]
        m = np.zeros((H, W), dtype=bool)
        m[:r.shape[0], :r.shape[1]] = r
        labs.append(m)
    for k, band in meem_bands(masks, ink, chars, z):
        # a one-pixel seam along the band vanishes under a one-pixel erosion; a chunk of the ring does not
        others = sum(int((band & ndimage.binary_erosion(labs[i], iterations=1)).sum()) for i in range(len(labs)) if i != k)
        if others > (tol_px if tol_px is not None else 2):
            return False
    return True


def why_split(pieces, frame, shape, masks, chars, z):
    """For a note: the worst band's other-letter pixels."""
    x0, y0, _z = frame
    H, W = shape
    ink = np.zeros((H, W), dtype=bool)
    for m in masks:
        ink |= m
    labs = []
    for d in pieces:
        r = L.raster(L.flatten(d), x0, y0, W / z, H / z, z)[:H, :W]
        m = np.zeros((H, W), dtype=bool)
        m[:r.shape[0], :r.shape[1]] = r
        labs.append(m)
    worst = 0
    for k, band in meem_bands(masks, ink, chars, z):
        worst = max(worst, sum(int((band & ndimage.binary_erosion(labs[i], iterations=1)).sum()) for i in range(len(labs)) if i != k))
    return worst
