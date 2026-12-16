#!/usr/bin/env python3
"""Is a run's naming a traversal of its piece chain?

Inside one SOLID (a connected region of the run's ink), the letter pieces that share a cut edge
are neighbours, and in a run they form a CHAIN. Read in order, the letters must walk that chain
from the end that lies further right (the script runs right to left). A naming that is not such
a walk names some piece out of order -- whatever the pieces' centres or edges say.

Why this exists (2026-10-05). The cut page proposes letter names rightmost-piece-first, and in a
stacked pair the ح-body reaches further right than the letter drawn above it, so the page's
naming can sit on top of correct chords. `audit_rotation` compares letter CENTRES, which fails
the same way: in a stacked ل+ح-body pair named along the chain, the bowl's centre lies right of
the stem's. The chain asks the question by topology instead -- which piece touches which -- so
it does not depend on how far right any piece reaches. Except in one place: a solid of exactly
TWO pieces has two ends and nothing but "further right" to choose between them, which is the
rule in question. Those are UNSETTLED and never guessed.

    chain(lab, ink, n)      -> {status, solids}
    relabel(lab, ink, ch)   -> the label map renamed by the chain, solid by solid
    run_labels(groups, z)   -> (lab, ink, frame) for emitted letter groups of one run
"""
import collections

import numpy as np
from scipy import ndimage

CHAIN_MIN_PX = 12        # a label's ink in a solid below this (Z=12: 0.08 u^2) is a seam crumb
EDGE_MIN_PX = 3          # contact pixels for two pieces to share a cut edge
EIGHT = np.ones((3, 3), dtype=bool)


def chain(lab, ink, n=None):
    """{status, solids}. status: 'consistent' | 'relabelled' (some solid's naming is not a walk
    of its chain; its `perm` maps saved -> chain label) | 'not-a-chain' (a piece touches three or
    more, or the contact graph is not a path) | 'unsettled-2' | 'single' (no solid holds two)."""
    sol, ns = ndimage.label(ink, structure=EIGHT)
    solids = []
    for s in range(1, ns + 1):
        S = sol == s
        labs, cnt = np.unique(lab[S], return_counts=True)
        present = [int(l) for l, c in zip(labs, cnt) if l >= 0 and c >= CHAIN_MIN_PX]
        if len(present) < 2:
            continue
        masks = {l: S & (lab == l) for l in present}
        dil = {l: ndimage.binary_dilation(masks[l], structure=EIGHT) for l in present}
        edges = sorted((x, y) for x in present for y in present
                       if x < y and int((dil[x] & masks[y]).sum()) >= EDGE_MIN_PX)
        deg = collections.Counter(v for e in edges for v in e)
        info = {"solid": s, "labels": present, "edges": edges}
        if len(present) == 2:
            info["status"] = "unsettled-2"
            # recorded, not used: which piece reaches further right -- the cut page's default
            # names that one first, so a saved naming that does NOT is a deliberate choice
            info["rightmost"] = max(present, key=lambda l: int(np.nonzero(masks[l])[1].max()))
        elif len(edges) != len(present) - 1 or any(deg[l] == 0 or deg[l] > 2 for l in present):
            info["status"] = "not-a-chain"
        else:
            ends = [l for l in present if deg[l] == 1]
            start = max(ends, key=lambda l: int(np.nonzero(masks[l])[1].max()))   # x grows with column
            adj = collections.defaultdict(list)
            for x, y in edges:
                adj[x].append(y)
                adj[y].append(x)
            order, prev = [start], None
            while len(order) < len(present):
                nxt = [v for v in adj[order[-1]] if v != prev]
                prev = order[-1]
                order.append(nxt[0])
            info["order"] = order
            if order == sorted(order):
                info["status"] = "consistent"
            else:
                info["status"] = "relabelled"
                info["perm"] = {str(l): t for l, t in zip(order, sorted(order))}
        solids.append(info)
    st = [x["status"] for x in solids]
    status = ("relabelled" if "relabelled" in st else "not-a-chain" if "not-a-chain" in st
              else "unsettled-2" if "unsettled-2" in st else "consistent" if st else "single")
    return {"status": status, "solids": solids}


def relabel(lab, ink, ch):
    """The label map with every relabelled solid renamed by its chain."""
    out = lab.copy()
    if ch["status"] != "relabelled":
        return out
    sol, _ = ndimage.label(ink, structure=EIGHT)
    for x in ch["solids"]:
        if x["status"] != "relabelled":
            continue
        S = sol == x["solid"]
        for a, b in x["perm"].items():
            out[S & (lab == int(a))] = b
    return out


def run_labels(polys_by_letter, z=12):
    """(lab, ink, frame) of one run from each letter's body outlines, in reading order. Label k is
    the k-th entry; a seam pixel goes to the first letter holding it."""
    from tools import letters_lib as L
    allp = [q for ps in polys_by_letter for q in ps]
    x0, y0, x1, y1 = L.bbox(allp)
    fr = (x0 - 1, y0 - 1, x1 - x0 + 2, y1 - y0 + 2)
    lab, ink = None, None
    for k, ps in enumerate(polys_by_letter):
        m = L.raster([list(p) for p in ps], *fr, z) if ps else None
        if lab is None:
            shape = m.shape if m is not None else L.raster([list(p) for p in allp[:1]], *fr, z).shape
            lab = np.full(shape, -1, dtype=np.int16)
            ink = np.zeros(shape, dtype=bool)
        if m is None:
            continue
        h, w = min(m.shape[0], lab.shape[0]), min(m.shape[1], lab.shape[1])
        mm = np.zeros(lab.shape, dtype=bool)
        mm[:h, :w] = m[:h, :w]
        lab[mm & (lab < 0)] = k
        ink |= mm
    return lab, ink, fr
