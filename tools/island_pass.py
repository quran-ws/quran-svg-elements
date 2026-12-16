"""QSVG_ISLANDS (default OFF, p6 2026-10-08): a letter left in two disconnected pieces on one
contour, where the text does not allow it, gives its smaller pieces to the letter each touches most.

Allowed: one extra piece of a ك lying wholly inside the bounding box of the ك's largest piece
(the kaf-stroke rule's position test, `build_letter_cuts.KAFSTROKE`). Dots are marks, not body, so
nothing else is allowed. "Touches" = pixels of the other letter inside the island's 8-neighbour
dilation (shared boundary length, in raster cells). An island touching no other letter stays.

Works on a list of disjoint boolean masks over ONE contour (the emitter's `masks`, already
restricted to the main body), so a letter owning a whole separate body path is never an island.
"""
import os

import numpy as np
from scipy import ndimage

ON = os.environ.get("QSVG_ISLANDS", "0") == "1"
EIGHT = np.ones((3, 3), dtype=bool)


def _inside(a, b, tol=1):
    return a[0].start >= b[0].start - tol and a[0].stop <= b[0].stop + tol and \
        a[1].start >= b[1].start - tol and a[1].stop <= b[1].stop + tol


def islands(mask):
    """[(component mask, size)] of one letter, largest first."""
    lab, n = ndimage.label(mask, structure=EIGHT)
    if n < 2:
        return lab, n, []
    sizes = np.bincount(lab.ravel())[1:]
    order = list(np.argsort(-sizes) + 1)
    return lab, n, order


def merge(masks, chars, keep=None):
    """(new masks, moves). `keep(k)` -> True forbids touching letter k's islands (a copy whose
    island is HIS ownership). moves: [(from k, to j, px, allowed_kaf)]."""
    masks = [m.copy() for m in masks]
    moves = []
    for k in range(len(masks)):
        if keep is not None and keep(k):
            continue
        lab, n, order = islands(masks[k])
        if n < 2:
            continue
        sl = ndimage.find_objects(lab)
        main = sl[order[0] - 1]
        for c in order[1:]:
            if chars and k < len(chars) and chars[k] == "ك" and _inside(sl[c - 1], main):
                moves.append((k, None, int((lab == c).sum()), True))
                continue
            comp = lab == c
            dil = ndimage.binary_dilation(comp, structure=EIGHT) & ~comp
            touch = [int((dil & masks[j]).sum()) if j != k else -1 for j in range(len(masks))]
            j = int(np.argmax(touch))
            if touch[j] <= 0:
                moves.append((k, None, int(comp.sum()), False))
                continue
            masks[k] &= ~comp
            masks[j] |= comp
            moves.append((k, j, int(comp.sum()), False))
    return masks, moves


def his_island_letters(lab, ink):
    """Letters a STATED ownership itself leaves in pieces on one ink component (his, not an artefact)."""
    out = set()
    comp, nc = ndimage.label(ink, structure=EIGHT)
    for k in set(int(v) for v in np.unique(lab)) - {-1}:
        for c in range(1, nc + 1):
            m = (lab == k) & (comp == c)
            if m.any() and ndimage.label(m, structure=EIGHT)[1] > 1:
                out.add(k)
    return out
