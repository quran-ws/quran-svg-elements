#!/usr/bin/env python3
"""QSVG_COPY_RULECHECK (default off, 2026-11-02): a copy of his cut that the cut rules say is broken where the model's
own cut is not, is not drawn; the model's cut is.

The copy step carries ONE record of his onto every other instance of the same text (or skeleton, or joint). Where
the target is drawn in another proportion the carried cut lands on the wrong feature: p70 3:154:22 لو carried onto
the tighter لو of p11 2:71:7 runs the ل|و cut down the و's tail and leaves the و's head an island; p470 40:28:13 بى,
a wide ى, carried onto the curled ى of p6 2:34:9 leaves a skin of ب along the ى. The fit gate cannot see it (the
same source and the same fit are clean on other targets), so the realised copy is judged by the outcome: the gated
cut rules (tools/audit_cut_rules.py, his eye 84-97% precise) on the pieces as they will be drawn.

The rule, after the copy is realised and the reported-case fixes have run on it: if the gated rules flag the copy,
the model's cut of the same run (the same fixes applied) is judged too, and the model's is drawn when NONE of them flags it;
otherwise the copy stays. Never on his own cuts. Norms: the shipped build's (adopt20) features and his tables, as the
gate uses them, pickled once (`python3 tools/copy_rulecheck.py --build-ctx`).
"""
import os
import pickle
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ON = os.environ.get("QSVG_COPY_RULECHECK", "0") == "1"
CTX_PATH = os.path.join(ROOT, ".cache", "cut_rules", "ctx-adopt20.pkl")
_CTX = [None]


# The gated rules that read wrong ink. Left out: stair (a raster-traced edge, not ink in the wrong colour), teeth and
# cap-count (they fire where the print draws a tooth flat or shallow -- p2 منو's ن, p92 فيه's ي: no tooth on the outline
# to steal; on the leave-one-out pairs switching on them broke as many letters as it fixed).
STRONG = ("loop-split", "skip-contact", "long-cut", "ascender-split", "double-ink", "head-split", "sliver", "island",
          "loop-count", "cut-bump")


# What a replacement must not ADD (a fix or the model's alternative): the strong rules and the teeth rules -- a
# flat tooth fires on both sides alike, but a tooth a fix hands to a neighbour fires only on the new pieces.
GUARD = STRONG + ("teeth", "cap-count")


def gated():
    return list(STRONG)


def build_ctx(jobs=4):
    sys.path.insert(0, ROOT)
    from tools import audit_cut_rules as A
    from tools import cut_features as F
    A._HIS["keys"] = A.his_keys(F.load(A.ARM))
    ctx, _b = A.context(jobs)
    ctx.share = {}                       # consist is rejected; its arrays are most of the size
    pickle.dump(ctx, open(CTX_PATH, "wb"))
    return ctx


def ctx():
    if _CTX[0] is None:
        _CTX[0] = pickle.load(open(CTX_PATH, "rb"))
    return _CTX[0]


def judge(pieces, chars, page=0, wid="", ri=0, rules=None):
    """{rule: [why]} of the gated rules on these pieces (one body path per letter, the main contour's)."""
    from tools import audit_cut_rules as A
    from tools import cut_features as F
    lets = [{"ch": c, "idx": k, "at": None, "src": "copy", "body": [d] if d else [], "marks": []}
            for k, (c, d) in enumerate(zip(chars, pieces))]
    if len(lets) < 2 or any(not le["body"] for le in lets):
        return None
    r = F.run_features({"wid": wid, "run": ri, "letters": lets})
    if r is None:
        return None
    r["page"] = page
    h = A.judge(r, ctx(), set(rules or gated()))
    return {k: [x["why"] for x in v] for k, v in h.items()}


def choose(copy_pieces, model_fn, chars, page, wid, ri, text, notes=None):
    """The copy's pieces, or the model's when the rules flag the copy and none of them flags the model."""
    try:
        hc = judge(copy_pieces, chars, page, wid, ri, rules=GUARD)
    except Exception as e:                                   # noqa: BLE001
        if notes is not None:
            notes.append("copy-rulecheck-error:copy:%s:%s" % (type(e).__name__, text))
        return copy_pieces
    if not hc or not set(hc) & set(STRONG):
        return copy_pieces
    try:
        mp = model_fn()
        hm = judge(mp, chars, page, wid, ri, rules=GUARD) if mp is not None else None
    except Exception as e:                                   # noqa: BLE001
        if notes is not None:
            notes.append("copy-rulecheck-error:model:%s:%s" % (type(e).__name__, text))
        return copy_pieces
    if hm is None:
        return copy_pieces
    tag = "%s>%s" % ("+".join(sorted(hc)), "+".join(sorted(hm)) or "-")
    teeth = lambda h: sum(len(h.get(n, [])) for n in ("teeth", "cap-count"))
    if not set(hm) & set(STRONG) and teeth(hm) <= teeth(hc):
        if notes is not None:
            notes.append("copy-rulecheck-model:%s:%s" % (tag, text))
        return mp
    if notes is not None:
        notes.append("copy-rulecheck-kept:%s:%s" % (tag, text))
    return copy_pieces



def judge_k(pieces, chars, page=0, wid="", ri=0, rules=None):
    """{rule: [(letter k or None, why)]} of the given rules (default the strong ones) on these pieces, or None."""
    from tools import audit_cut_rules as A
    from tools import cut_features as F
    lets = [{"ch": c, "idx": k, "at": None, "src": "copy", "body": [d] if d else [], "marks": []}
            for k, (c, d) in enumerate(zip(chars, pieces))]
    if len(lets) < 2 or any(not le["body"] for le in lets):
        return None
    r = F.run_features({"wid": wid, "run": ri, "letters": lets})
    if r is None:
        return None
    r["page"] = page
    h = A.judge(r, ctx(), set(rules or gated()))
    return {k: [(x["k"], x["why"]) for x in v] for k, v in h.items()}


if __name__ == "__main__":
    if "--build-ctx" in sys.argv:
        c = build_ctx()
        print("ctx written", CTX_PATH, len(c.pair_q90), "pairs", len(c.holes), "letter forms")
