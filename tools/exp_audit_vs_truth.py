#!/usr/bin/env python3
"""EXPERIMENT -- do the letter-level audit rules SEE wrong ink?

    python3 tools/exp_audit_vs_truth.py build          # ONE process, GPU: cuts + emit, `nohand` arm
    python3 tools/exp_audit_vs_truth.py audit --jobs 8 # the scoreboard's letter audits on that arm
    python3 tools/exp_audit_vs_truth.py score          # IoU against his ownership, confusion tables
    python3 tools/exp_audit_vs_truth.py report         # re-print docs/defects/exp_audit_vs_truth.json

Abdullah's target (2026-10-05): every run split, and no letter holding another letter's ink,
JUDGED BY THE AUDIT RULES. That is only a usable gate if the rules see wrong ink. This asks them,
on the one set of runs where the answer is known: the records in `letters_hand_cuts.jsonl` that
carry `owned` -- per-letter ownership he stated exactly.

THE ARM. The build uses a hand cut wherever one exists, so on the shipped build those runs are
right by construction and say nothing about the rules. They are re-cut here by the MODEL ALONE:
`build_letter_cuts._drawn_labels` answers None (no drawing, no Inkscape ownership) and family
copy is off, then the pages holding owned records are cut and emitted into the tagged arm
`QSVG_LETTERS_TAG=nohand`. Nothing is written to the default `cuts` / `letters-svg`. No existing
file is edited: the switch is made by rebinding the function in this process. The emitter calls
the same module's `_drawn_labels` when it re-derives the label map, so it is neutralised there too.
The arm has no size table of its own; `letter_model._sizes()` falls back to the untagged pinned
table and says so on stderr -- keep the log.

TRUTH. A letter whose emitted ink has IoU < 0.5 against his ownership is WRONG INK (the threshold
`score_models_heldout.WRONG` uses). Scored on the EMITTED ink of the arm -- what the audits read --
with `exp_family_copy.owner_map` / `ious` at Z=12; the model's raw label map is scored as well with
`score_models_heldout.score`, so the two can be compared. A run is COLD for the model when
`score_models_heldout.held_out(<model mtime>)` holds it, WARM otherwise ("not provably cold").

THE RULES are `tools/scoreboard.py`'s, run on the arm with the SHIPPED tables (geometry norms,
letter sizes, and the default arm's piece norms and share modes from docs/defects/scoreboard.json),
joined to the truth by (page, wid, run).

SELECTION BIAS: the owned runs were chosen flagged-first for the cut sheet, so the base rate of
wrong ink and every precision figure here describe that sample, not the mushaf. Recall -- the share
of wrong-ink runs a rule flags -- is the figure that transfers.
"""
import argparse
import collections
import datetime
import json
import os
import sys
import time

TAG = "nohand"
os.environ["QSVG_LETTERS_TAG"] = TAG       # before letters_lib: CUTS_DIR / LETTERS_SVG follow it
os.environ["QSVG_FAMCOPY"] = "0"           # family copy off (it is off by default; made explicit)

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import letters_lib as L          # noqa: E402

# QSVG_TRUTH_HANDCUTS: score against a hand-cut snapshot instead of the live file, so two arms built on
# the same snapshot can be judged on the same truth after the live file has grown (2026-10-13, ft18).
HAND = (os.environ.get("QSVG_TRUTH_HANDCUTS")
        or os.path.join(L.ROOT, "docs", "defects", "letters_hand_cuts.jsonl"))
WORK = os.path.join(L.ROOT, ".cache", "scoreboard", TAG)
TRUTH = os.path.join(WORK, "truth.jsonl")          # the owned records the arm was built for
BUILD_LOG = os.path.join(WORK, "build.json")
OUT = os.path.join(L.ROOT, "docs", "defects", "exp_audit_vs_truth.json")
WRONG = 0.5
CLEAN = 0.9


def owned_records(path=HAND):
    return [r for r in map(json.loads, (l for l in open(path, encoding="utf-8") if l.strip()))
            if r.get("owned")]


def default_model():
    """The model the shipped build was cut with, read from its own records."""
    d = json.load(open(os.path.join(L.ROOT, ".cache", "letters", "cuts", "001.json"), encoding="utf-8"))
    return d["model"]


def _no_drawing(*_a, **_k):
    return None


# ---------------------------------------------------------------- build
def build(force=False):
    os.chdir(L.ROOT)                          # the record's model path is relative to the root
    os.makedirs(WORK, exist_ok=True)
    recs = owned_records()
    with open(TRUTH, "w", encoding="utf-8") as f:
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    pages = sorted({r["page"] for r in recs})
    import tools.build_letter_cuts as BC
    from tools import emit_letters as E
    from tools import family_copy as FC
    from tools import letter_model as LM
    assert not FC.ON, "family copy must be off"
    BC._drawn_labels = _no_drawing            # hand cuts and Inkscape ownership: off
    model = default_model()
    BC.MODEL_PATH = model
    BC._init_model(model)
    E._MODEL, E._MODEL_PATH = BC.MODEL, model
    dev = str(next(BC.MODEL.parameters()).device)
    print("arm %s: %d owned runs on %d pages | model %s on %s | cuts -> %s | svg -> %s"
          % (TAG, len(recs), len(pages), model, dev, L.CUTS_DIR, L.LETTERS_SVG), flush=True)
    assert L.CUTS_DIR.endswith("cuts-" + TAG) and ("letters-svg-" + TAG) in L.LETTERS_SVG
    log = {"model": model, "device": dev, "pages": pages, "runs": len(recs),
           "started": datetime.datetime.now().isoformat(timespec="seconds"),
           "batch": LM._BATCH_MAX, "built": {}}
    for page in pages:
        cp = os.path.join(L.CUTS_DIR, "%03d.json" % page)
        sp = os.path.join(L.LETTERS_SVG, "%03d.svg" % page)
        if not force and os.path.exists(cp) and os.path.exists(sp) and os.path.getmtime(sp) >= os.path.getmtime(cp):
            continue
        t = time.time()
        s = BC._one(page)
        E._one(page)
        rec = json.load(open(cp, encoding="utf-8"))
        drawn = sum(1 for w in rec["words"].values() for r in w["runs"]
                    if (r.get("model") or {}).get("drawn") or (r.get("model") or {}).get("copied"))
        assert drawn == 0, "p%d: %d runs still carry a hand/copied ownership" % (page, drawn)
        log["built"][page] = round(time.time() - t, 1)
        print("p%03d runs %4d flagged %3d  %.1fs" % (page, s["multi_runs"], s["flagged_runs"],
                                                   time.time() - t), flush=True)
    log["finished"] = datetime.datetime.now().isoformat(timespec="seconds")
    old = json.load(open(BUILD_LOG, encoding="utf-8")) if os.path.exists(BUILD_LOG) else {}
    old_built = old.get("built", {})
    old_built.update({str(k): v for k, v in log["built"].items()})
    log["built"] = old_built
    json.dump(log, open(BUILD_LOG, "w", encoding="utf-8"), indent=1)


# ---------------------------------------------------------------- audit
def audit(jobs):
    """The scoreboard's per-page letter audits on the arm, with the SHIPPED tables."""
    from tools import scoreboard as SB
    truth = [json.loads(l) for l in open(TRUTH, encoding="utf-8")]
    pages = sorted({r["page"] for r in truth})
    cfg = SB.arm(TAG)
    assert not cfg["norms_own"] and not cfg["sizes_own"], "the arm was meant to use the shipped tables"
    board = json.load(open(SB.OUT, encoding="utf-8"))["arms"]["default"]
    recs = SB.collect(cfg, pages, jobs)
    flags, _pn, _sm = SB.judge(cfg, recs, pnorms=board["piece_norms"], smodes=board["split_modes"])
    return cfg, recs, flags, board


# ---------------------------------------------------------------- score
_GROUP = None


def _emitted(page, svg_dir):
    """{wid: {data-index: (data-run, unsplit, [body polys])}} from an arm's SVG."""
    import re
    global _GROUP
    _GROUP = _GROUP or re.compile(r'<g class="letter"([^>]*)>(.*?)</g>', re.S)
    path_rx = re.compile(r'<path ([^>]*?)/>', re.S)
    words, _ = L.read_words(page, svg_dir=svg_dir)
    out = {}
    for w in words:
        d = {}
        for m in _GROUP.finditer(w["inner"]):
            at = L.parse_attrs(m.group(1))
            polys = []
            for p in path_rx.findall(m.group(2)):
                pa = L.parse_attrs(p)
                if pa.get("data-kind") == "body" and pa.get("d"):
                    polys += L.flatten(pa["d"])
            d[int(at.get("data-index", -1))] = (at.get("data-run", ""), at.get("data-unsplit") == "1", polys)
        out[w["wid"]] = d
    return out


# ---------------------------------------------------------------- the chain: is a naming possible?
# 2026-10-05, premise change from the coordinator: the cut page proposes names rightmost-piece-
# first, and in a stacked pair the ح-body reaches further right than the letter drawn above it,
# so a saved cut can carry the PAGE's naming over his chords. Measured, never edited: the truth
# is scored twice, as saved and relabelled by the piece chain (tools/letter_chain.py); a solid
# of exactly two pieces is UNSETTLED and keeps its saved naming.
from tools.letter_chain import chain, relabel      # noqa: E402


def pair_geometry(abb, bbb):
    """(cov, yfrac) of two letter boxes -- audit_letter_geometry check 9's formula, verbatim."""
    ax0, ay0, ax1, ay1 = abb
    bx0, by0, bx1, by1 = bbb
    narrow = min(ax1 - ax0, bx1 - bx0)
    short = min(ay1 - ay0, by1 - by0)
    if narrow <= 1e-6 or short <= 1e-6:
        return None
    return ((min(ax1, bx1) - max(ax0, bx0)) / narrow, (min(ay1, by1) - max(ay0, by0)) / short)


def _pairs(lab, fr, chars):
    """Adjacent letter pairs of a label map, by check 9's test and its STACK_COV/STACK_Y."""
    import numpy as np
    from tools import audit_letter_geometry as AG
    from tools import exp_family_copy as XF
    boxes = []
    for k in range(len(chars)):
        yy, xx = np.nonzero(lab == k)
        boxes.append(None if not len(xx) else
                     (float(fr[0] + xx.min() / XF.Z), float(fr[1] + yy.min() / XF.Z),
                      float(fr[0] + (xx.max() + 1) / XF.Z), float(fr[1] + (yy.max() + 1) / XF.Z)))
    out = []
    for k in range(len(chars) - 1):
        a, b = boxes[k], boxes[k + 1]
        pg = pair_geometry(a, b) if a and b else None
        if pg is None:
            continue
        cov, yfrac = pg
        out.append({"k": k, "pair": chars[k] + chars[k + 1], "cov": round(cov, 3), "yfrac": round(yfrac, 3),
                    "stacked": bool(cov >= AG.STACK_COV and yfrac <= AG.STACK_Y),
                    "contained": bool(cov >= AG.STACK_COV),
                    # check 9's own rule for which is on top: the higher bottom edge
                    "upper": "first" if a[1] > b[1] else "second"})
    return out


def truth_geometry(truth):
    """Per owned run, from his ownership alone (no build): the chain verdict on his saved naming,
    and the adjacent pairs under the saved naming and under the chain's.
    {(page, wid, text): {chain, pairs, pairs_relab}}"""
    from tools import exp_family_copy as XF
    out = {}
    for r in truth:
        g = XF.run_geometry(r["page"], r["wid"], r["text"])
        if g is None:
            continue
        polys, chars = g
        lab, ink, fr = XF.owner_map(r, polys, len(chars))
        ch = chain(lab, ink, len(chars))
        out[(r["page"], r["wid"], r["text"])] = {
            "chain": ch, "pairs": _pairs(lab, fr, chars),
            "pairs_relab": _pairs(relabel(lab, ink, ch), fr, chars)}
    return out


def his_pairs(truth):
    """{(page, wid, text): pairs on his SAVED naming} -- see truth_geometry."""
    return {k: v["pairs"] for k, v in truth_geometry(truth).items()}


def score_emitted(truth, svg_dir=None, tg=None):
    """Per owned run: per-letter IoU of an arm's EMITTED ink (this arm's by default) against
    his ownership as SAVED (`iou`) and, with `tg` (truth_geometry), against the chain's naming
    of the same ownership (`iou_relab`); `chain_emitted` is the chain verdict on the arm's own
    naming of the run."""
    svg_dir = svg_dir or L.LETTERS_SVG
    import numpy as np
    from tools import build_letter_labels as B
    from tools import exp_family_copy as XF
    # Page by page, keeping nothing across pages (2026-10-21). Until then this held every page's
    # `_emitted` (every body polygon of every letter group) in one dict for the whole loop AND
    # re-read the page's words once per RECORD: over the live file's 494 pages the dict alone climbed
    # at ~120 MB/s to a 4 GB scope cap and was OOM-killed (.cache/reports/scoreboard-judge_2026-10-21.md
    # §2.2). The truth file is in ingest order, not page order, so a one-page cache would not do; the
    # records are grouped by page here and the rows come back in the order of `truth`, unchanged.
    rows = [None] * len(truth)
    by_page = collections.defaultdict(list)
    for ix, r in enumerate(truth):
        by_page[r["page"]].append(ix)
    for page in sorted(by_page):
        words = {x["wid"]: x for x in L.read_words(page)[0]}
        em_page = None                               # parsed on first need, dropped with the page
        for ix in by_page[page]:
            r = truth[ix]
            wid, text = r["wid"], r["text"]
            w = words.get(wid)
            row = {"page": page, "wid": wid, "text": text}
            rows[ix] = row
            if w is None:
                row["status"] = "no-word"
                continue
            letters, runs = B.align_runs(w)
            got = next(((ri, lig, idx) for ri, (lig, idx) in enumerate(runs or []) if lig["text"] == text), None)
            if got is None:
                row["status"] = "no-run"
                continue
            ri, lig, idx = got
            polys = [q for p in lig["paths"] if p["kind"] == "body" and p["d"] for q in L.flatten(p["d"])]
            chars = [letters[i]["ch"] for i in idx]
            n = len(idx)
            row.update(run=ri, chars="".join(chars), n=n)
            lab_t, ink, fr = XF.owner_map(r, polys, n)
            if em_page is None:
                em_page = _emitted(page, svg_dir)
            em = em_page.get(wid) or {}
            if not em:
                row["status"] = "word-unsplit"
                continue
            if any(em.get(i, ("", False, []))[1] for i in idx) or any(i not in em for i in idx):
                row["status"] = "run-unsplit"
                continue
            if any(em[i][0] != str(ri) for i in idx):
                row["status"] = "run-mismatch"
                continue
            lab_b = np.full(ink.shape, -1, dtype=np.int16)
            for k, i in enumerate(idx):
                if not em[i][2]:
                    continue
                m = XF.ras(em[i][2], fr)
                h, w_ = min(m.shape[0], ink.shape[0]), min(m.shape[1], ink.shape[1])
                mm = np.zeros(ink.shape, dtype=bool)
                mm[:h, :w_] = m[:h, :w_]
                lab_b[mm & ink & (lab_b < 0)] = k      # a seam pixel goes to the first letter holding it
            row["iou"] = [round(x, 4) for x in XF.ious(lab_b, lab_t, ink, n)]
            row["uncovered"] = int((ink & (lab_b < 0)).sum())
            row["status"] = "scored"
            g = (tg or {}).get((page, wid, text))
            if g is not None:
                lab_r = relabel(lab_t, ink, g["chain"])
                row["chain"] = g["chain"]["status"]
                row["iou_relab"] = [round(x, 4) for x in XF.ious(lab_b, lab_r, ink, n)]
                row["chain_emitted"] = chain(lab_b, ink, n)["status"]
    return rows


SUSPECT = (("p30", "لحر"), ("p370", "لجمعا"), ("p550", "يخر"), ("p556", "لحمد"), ("p600", "لربه"),
           ("p76", "لحسا"), ("p136", "لحق"))      # sent back to him 2026-10-05 (spec, "seven suspect")
SETS = {"hfam": "cut-by-hand-hfam", "lh": "cut-by-hand-lh", "lj": "cut-by-hand-lj"}
H_BODY = set("حجخ")


def _arm_boxes(svg_dir, page, wid):
    """{data-index: body box} of one word in an arm's emitted SVG."""
    from tools import audit_letter_geometry as AG
    keep = L.LETTERS_SVG
    L.LETTERS_SVG = svg_dir
    try:
        return {r["idx"]: r["bb"] for r in AG.letters_of_page(page) if r["wid"] == wid}
    finally:
        L.LETTERS_SVG = keep


def naming(truth, tg, model_svg=None):
    """What HIS stacked cuts say about the naming, without settling it.

    Population: every owned run with a pair the census calls stacked on his ownership, plus every
    run of the sealed-mode ح-body set and the لح/لج sets (for those, the pair is the first one whose
    second letter is a ح-body, stacked by the census or not). Per pair: which letter he named the
    HIGHER ink (check 9's rule: the higher bottom edge) and, where the model-only arm emitted the
    run, which one the model named higher."""
    import re
    from tools import build_letter_labels as B
    sets = collections.defaultdict(set)
    for tag, d in SETS.items():
        for f in os.listdir(os.path.join(L.ROOT, "docs", "defects", d)):
            m = re.match(r"p(\d+)_([\d-]+)_(.+)\.svg$", f)
            if m:
                sets[(int(m.group(1)), m.group(2).replace("-", ":"), m.group(3))].add(tag)
    suspect = {(int(p[1:]), t) for p, t in SUSPECT}
    rows = []
    for r in truth:
        k = (r["page"], r["wid"], r["text"])
        g = tg.get(k) or {"pairs": [], "pairs_relab": [], "chain": {"status": "-"}}
        pairs = g["pairs"]
        relab = {x["k"]: x for x in g["pairs_relab"]}
        chosen = [x for x in pairs if x["stacked"]]
        if k in sets and not chosen:
            chosen = [next((x for x in pairs if x["pair"][1] in H_BODY), None)]
            chosen = [x for x in chosen if x]
        for x in chosen:
            row = {"page": r["page"], "wid": r["wid"], "text": r["text"], "pair": x["pair"], "k": x["k"],
                   "cov": x["cov"], "yfrac": x["yfrac"], "stacked": x["stacked"], "upper": x["upper"],
                   "sets": sorted(sets.get(k, ())), "suspect": (r["page"], r["text"]) in suspect,
                   "chain": g["chain"]["status"],
                   "upper_chain": (relab.get(x["k"]) or {}).get("upper")}
            if model_svg:
                w = next((y for y in L.read_words(r["page"])[0] if y["wid"] == r["wid"]), None)
                letters, runs = B.align_runs(w) if w else (None, None)
                got = next((idx for lig, idx in (runs or []) if lig["text"] == r["text"]), None)
                if got:
                    bx = _arm_boxes(model_svg, r["page"], r["wid"])
                    a, b = bx.get(got[x["k"]]), bx.get(got[x["k"] + 1])
                    if a and b:
                        row["model_upper"] = "first" if a[1] > b[1] else "second"
            rows.append(row)
    return rows


def score_model(truth, model, device):
    """The model's raw label map on the same runs, by score_models_heldout.score itself, on the
    device the arm was built on (the scoreboard import pins QSVG_DEVICE=cpu for its workers)."""
    from tools import letter_model as LM
    from tools import score_models_heldout as SH
    LM.DEVICE = device or "cuda"
    return {(p, w, t): i for p, w, t, _c, i in SH.score(model, truth)}


def confusion(rows, key):
    """[wrong&flagged, wrong&not, right&flagged, right&not] for a predicate on a row."""
    c = [0, 0, 0, 0]
    for r in rows:
        f = key(r)
        c[(0 if f else 1) if r["wrong"] else (2 if f else 3)] += 1
    return c


def score(jobs, skip_model=False):
    from tools import scoreboard as SB
    from tools import score_models_heldout as SH
    os.chdir(L.ROOT)
    truth = [json.loads(l) for l in open(TRUTH, encoding="utf-8")]
    blog = json.load(open(BUILD_LOG, encoding="utf-8"))
    model = blog["model"]
    mt = datetime.datetime.fromtimestamp(os.path.getmtime(model)).isoformat(timespec="seconds")
    cold = SH.held_out(mt)
    cfg, recs, flags, board = audit(jobs)
    rows = score_emitted(truth)
    # reference only: the SHIPPED build on the same runs, where his ownership is applied
    shipped = {(r["page"], r["wid"], r["text"]): r for r in score_emitted(truth, SB.arm("default")["svg"])}
    for r in rows:
        s = shipped.get((r["page"], r["wid"], r["text"])) or {}
        r["iou_shipped"] = s.get("iou")
        r["status_shipped"] = s.get("status")
    if skip_model and os.path.exists(OUT):        # reuse the raw-model IoUs: no CUDA context
        prev = json.load(open(OUT, encoding="utf-8"))
        assert prev.get("model") == model, "the stored raw-model scores are for another model"
        raw = {(r["page"], r["wid"], r["text"]): r["iou_model"] for r in prev["runs"] if r.get("iou_model")}
    else:
        raw = score_model(truth, model, blog.get("device"))
    tg = truth_geometry(truth)
    by_run = collections.defaultdict(set)
    for rule, fs in flags.items():
        for f in fs:
            by_run[(f["page"], f["wid"], f["run"])].add(rule)
    for r in rows:
        r["cold"] = (r["page"], r["wid"], r["text"]) in cold
        r["iou_model"] = [round(x, 4) for x in raw.get((r["page"], r["wid"], r["text"]), [])] or None
        g = tg.get((r["page"], r["wid"], r["text"])) or {}
        r["his_pairs"] = g.get("pairs", [])
        r["his_stacked"] = any(x["stacked"] for x in r["his_pairs"])
        r["chain"] = (g.get("chain") or {}).get("status")
        if r["status"] != "scored":
            continue
        r["wrong"] = min(r["iou"]) < WRONG
        r["clean"] = min(r["iou"]) >= CLEAN
        r["rules"] = sorted(by_run.get((r["page"], r["wid"], r["run"]), ()))
    scored = [r for r in rows if r["status"] == "scored"]
    cls = {x[0]: x[2] for x in SB.RULES}
    union = lambda r: any(cls[x] in SB.UNION_CLASSES for x in r["rules"])          # noqa: E731
    union_on = lambda r: any(cls[x] in SB.UNION_CLASSES and x != "mark-band" for x in r["rules"])  # noqa: E731
    anyrule = lambda r: bool(r["rules"])                                             # noqa: E731
    tables = {}
    for name, sel in (("all", scored), ("cold", [r for r in scored if r["cold"]]),
                      ("warm", [r for r in scored if not r["cold"]])):
        t = {"union": confusion(sel, union), "union-default-on": confusion(sel, union_on),
             "any-rule": confusion(sel, anyrule)}
        for rule, _tool, _c, _w in SB.RULES:
            t[rule] = confusion(sel, lambda r, rule=rule: rule in r["rules"])
        tables[name] = t
    misses = [r for r in scored if r["wrong"] and not union(r)]
    false_alarms = {rule: [[r["page"], r["wid"], r["text"]] for r in scored
                           if r["clean"] and rule in r["rules"]] for rule, *_ in SB.RULES}
    agree = collections.Counter()
    for r in scored:
        if r["iou_model"]:
            agree[(r["wrong"], min(r["iou_model"]) < WRONG)] += 1
    ship = [r for r in rows if r.get("iou_shipped")]
    shipped_wrong = [[r["page"], r["wid"], r["text"], r["iou_shipped"]] for r in ship
                     if min(r["iou_shipped"]) < WRONG]
    out = {"made": datetime.datetime.now().isoformat(timespec="seconds"), "arm": TAG, "model": model,
           "model_mtime": mt, "device": blog.get("device"), "build": {k: blog.get(k) for k in
                                                                   ("started", "finished", "batch")},
           "tables_used": {"norms": cfg["norms"], "sizes": cfg["sizes"],
                           "piece_norms_and_split_modes": "docs/defects/scoreboard.json arms.default"},
           "wrong": WRONG, "clean": CLEAN, "status": dict(collections.Counter(r["status"] for r in rows)),
           "rules": [{"rule": r, "class": c} for r, _t, c, _w in SB.RULES],
           "tables": tables, "misses": misses, "false_alarms": false_alarms,
           "emitted_vs_model_wrong": [[a, b, c] for (a, b), c in agree.items()],
           "shipped": {"scored": len(ship), "wrong": shipped_wrong,
                       "status": dict(collections.Counter(r.get("status_shipped") for r in rows))},
           "runs": rows}
    json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    report(out)
    print("\nwrote", OUT)


def report(d):
    def rec(c):
        return "%5.1f%% (%d/%d)" % (100.0 * c[0] / max(c[0] + c[1], 1), c[0], c[0] + c[1])

    print("model %s (mtime %s) on %s | status %s" % (d["model"], d["model_mtime"], d["device"], d["status"]))
    for name in ("all", "cold", "warm"):
        t = d["tables"][name]
        u = t["union"]
        print("\n[%s] %d runs scored, %d wrong ink (a letter IoU < %.1f)" % (
            name, sum(u), u[0] + u[1], d["wrong"]))
        print("  %-16s %-16s %18s  %6s %6s %6s %6s" % ("rule", "class", "RECALL", "W&F", "W&notF",
                                                     "R&F", "R&notF"))
        cls = {r["rule"]: r["class"] for r in d["rules"]}
        for k in ["union", "union-default-on", "any-rule"] + [r["rule"] for r in d["rules"]]:
            c = t[k]
            print("  %-16s %-16s %18s  %6d %6d %6d %6d" % (k, cls.get(k, "-"), rec(c), *c))
    print("\nMISSES (wrong ink, no proof/wrong-ink flag): %d" % len(d["misses"]))
    for r in d["misses"]:
        bad = ["%s %.2f" % (r["chars"][k], v) for k, v in enumerate(r["iou"]) if v < d["wrong"]]
        print("  p%-4d %-11s %-8s %s  %s  other rules: %s" % (
            r["page"], r["wid"], r["text"], "cold" if r["cold"] else "warm", ", ".join(bad),
            ",".join(r["rules"]) or "-"))
    print("\nFALSE ALARMS (flagged, every letter >= %.1f):" % d["clean"])
    for rule, xs in d["false_alarms"].items():
        if xs:
            print("  %-14s %3d  %s" % (rule, len(xs), "; ".join("p%d %s %s" % tuple(x) for x in xs[:6])))
    print("\nemitted-ink wrong vs raw-model wrong (emitted, model, runs):", d["emitted_vs_model_wrong"])
    s = d.get("shipped") or {}
    print("SHIPPED build (his ownership applied) on the same runs: %d scored, %d with a letter < %.1f %s"
          % (s.get("scored", 0), len(s.get("wrong", [])), d["wrong"], s.get("status")))
    for p, w, t, i in s.get("wrong", []):
        print("  p%-4d %-11s %-8s %s" % (p, w, t, " ".join("%.2f" % x for x in i)))


NAMING_OUT = os.path.join(L.ROOT, "docs", "defects", "stacked_naming.json")


def naming_report(rows):
    """Per letter pair: how many of his cuts name the higher ink the FIRST letter and how many
    the SECOND, the minority listed. Counts only; which is right is his answer, not this one's."""
    by = collections.defaultdict(list)
    for r in rows:
        by[r["pair"]].append(r)
    print("%-6s %4s %6s %7s  %-14s %-26s %s" % ("pair", "runs", "first", "second", "model 1st/2nd",
                                                "his naming vs the chain", "upper under the chain 1st/2nd"))
    out = []
    for pair, rs in sorted(by.items(), key=lambda kv: -len(kv[1])):
        c = collections.Counter(r["upper"] for r in rs)
        m = collections.Counter(r.get("model_upper") for r in rs if r.get("model_upper"))
        minority = "first" if c["first"] < c["second"] else "second" if c["second"] < c["first"] else None
        ch = collections.Counter(r["chain"] for r in rs)
        uc = collections.Counter(r.get("upper_chain") for r in rs if r["chain"] == "relabelled")
        uc.update(r["upper"] for r in rs if r["chain"] != "relabelled")
        print("%-6s %4d %6d %7d  %-14s %-26s %d/%d" % (
            pair, len(rs), c["first"], c["second"], "%d/%d" % (m["first"], m["second"]),
            " ".join("%s %d" % kv for kv in sorted(ch.items())), uc["first"], uc["second"]))
        for r in rs:
            if minority and r["upper"] == minority:
                print("        minority: p%-4d %-11s %-7s upper=%s chain=%s cov %.2f yfrac %.2f %s%s%s" % (
                    r["page"], r["wid"], r["text"], r["upper"], r["chain"], r["cov"], r["yfrac"],
                    "stacked" if r["stacked"] else "NOT stacked by the census",
                    " [%s]" % ",".join(r["sets"]) if r["sets"] else "", " SUSPECT" if r["suspect"] else ""))
        out.append({"pair": pair, "runs": len(rs), "first": c["first"], "second": c["second"],
                    "model_first": m["first"], "model_second": m["second"], "minority": minority,
                    "chain": dict(ch), "chain_first": uc["first"], "chain_second": uc["second"]})
    sus = [r for r in rows if r["suspect"]]
    print("the seven suspect cuts in this population: %d -- %s" % (len(sus), "; ".join(
        "p%d %s %s upper=%s chain=%s" % (r["page"], r["text"], r["pair"], r["upper"], r["chain"]) for r in sus)))
    for r in rows:
        if r["chain"] != "consistent":
            print("   %-11s p%-4d %-11s %-7s %s upper(saved)=%s upper(chain)=%s%s%s" % (
                r["chain"], r["page"], r["wid"], r["text"], r["pair"], r["upper"], r.get("upper_chain"),
                " [%s]" % ",".join(r["sets"]) if r["sets"] else "", " SUSPECT" if r["suspect"] else ""))
    return out


def naming_step():
    from tools import scoreboard as SB
    truth = [json.loads(l) for l in open(TRUTH, encoding="utf-8")]
    rows = naming(truth, truth_geometry(truth), SB.arm(TAG)["svg"])
    table = naming_report(rows)
    json.dump({"made": datetime.datetime.now().isoformat(timespec="seconds"), "table": table, "runs": rows},
              open(NAMING_OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    print("wrote", NAMING_OUT)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("step", choices=["build", "audit", "score", "report", "all", "naming"])
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--skip-model", action="store_true",
                    help="score: reuse the raw-model IoUs already in the output (no GPU)")
    a = ap.parse_args()
    if a.step in ("build", "all"):
        build(a.force)
    if a.step == "audit":
        cfg, recs, flags, _b = audit(a.jobs)
        print("%d pages audited; flags by rule: %s" % (len(recs), {k: len(v) for k, v in flags.items()}))
    if a.step in ("score", "all"):
        score(a.jobs, a.skip_model)
    if a.step == "report":
        report(json.load(open(OUT, encoding="utf-8")))
    if a.step == "naming":
        naming_step()


if __name__ == "__main__":
    main()
