#!/usr/bin/env python3
"""Judge v4: letter rules admitted on EYE evidence, per provenance, with the LR+ each was admitted at.

    python3 tools/judge_v4.py --arm adopt11                 # v4 flags on an arm, counts by provenance
    python3 tools/judge_v4.py --arm adopt11 --list 40       # + the first 40 flags
    python3 tools/judge_v4.py --calibrate                   # re-measure every rule on the truth sets
    python3 tools/judge_v4.py --mutate 200 --jobs 2         # mutation recall on 200 of his cuts
    python3 tools/judge_v4.py --mutation-table              # re-print it from the cache, catch = new / (n - d0)
    python3 tools/judge_v4.py --build-allo --arm adopt11    # pin the allograph norms (once)
    python3 tools/judge_v4.py --check-pool                  # the scoreboard cache vs the 809 eye-audit pool runs

READ-ONLY with respect to the build. It reads the scoreboard's per-page cache
(.cache/scoreboard/<arm>/NNN.json, written by tools/scoreboard.py), the arm's cut records, the
emitted SVG and its notes, and writes only under .cache/judge_v4/. It never changes a rule or a
number of the 10-rule judge or of judge v3; those stay in tools/scoreboard.py.

WHY A v4 (review item 10, .cache/reports/letters_review_2026-10-20.md). v3 was admitted on the
precision of each rule over runs Abdullah judged AFTER the rules had flagged them -- a sample the
rules chose -- and on 4 his-cut verdicts. By eye it is 28% precise; 2 of 31 on copies. v4 admits a
rule for a PROVENANCE CLASS (his cut / copy / model ink, the ink actually drawn) only when, on a
sample the rules did not choose, it meets BOTH

    LR+ = TPR / FPR >= 3          (Haldane +0.5 when a cell is 0; the 95% log-CI is reported)
    true hits >= 5                (a rule that caught 2 wrong runs has not shown anything)

The judge-free sample is the 624-run random draw of the 2026-10-20 eye audit (stratified by drawn
ink, 3 Opus judges, majority), with Abdullah's own blind verdict overriding the agents wherever he
judged the same sheet (he did on 159 sheets; agents are 95% precise when they say wrong and miss
about half of what he calls wrong). "Wrong" = his standard: a letter's colour covers another
letter's stroke; a sliver he names counts; the small waw/ya/alif drawn in the last letter's colour
(reported.json 61) and "fuzzy" are NOT cut defects and read as right.

CANDIDATE RULES (review item 10 (c)), each measured as its own row, never folded silently:
  swallowed:allo   `swallowed` re-scored against ALLOGRAPH norms: the long returning final ى
                   (width >= ALLO_SPLIT x the ى-last median, inside the empty band) and the lam of
                   lam-alif (ل followed by an alif) each get their own width median.
  pieces:island    a `pieces` flag whose letter still has an off-norm piece count when pieces under
                   ISLAND_U2 (0.5 u^2) are ignored; the rest are `pieces:crumb` (seam row).
  nodes:noraster   `nodes`, not counted on runs drawn by the raster fallback (copy-realised:raster*).
  chain:2sig       `chain`, only where the extent rule and the joint-x rule name the same chain end;
                   where they disagree the solid is `unsettled-3` and the rule is silent.
"""
import argparse
import collections
import json
import math
import os
import random
import re
import sys
from concurrent.futures import ProcessPoolExecutor

os.environ["QSVG_DEVICE"] = "cpu"
os.environ.pop("QSVG_ROOT", None)                    # letter tools read their caches from this repo
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np                                   # noqa: E402
from scipy import ndimage                            # noqa: E402
from tools import letters_lib as L                   # noqa: E402
from tools import scoreboard as SB                   # noqa: E402
from tools import audit_letter_geometry as AG        # noqa: E402
from tools import letter_chain as LC                 # noqa: E402

ROOT = L.ROOT
HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(ROOT, ".cache", "judge_v4")
CALIB = os.path.join(CACHE, "calibration.json")
ALLO = os.path.join(CACHE, "allograph_norms.json")
EYE = os.path.join(ROOT, ".cache", "eye_audit")
HIS_VERDICTS = os.path.join(ROOT, "docs", "defects", "volunteers", "eye_calibration.jsonl")
SB.CACHE = os.path.join(CACHE, "_sb")                # judge() writes its stacked tmp here, not in the shared cache

ALLO_SPLIT = 1.375          # ى-last width / median: 4,762 at 0.75-1.25x, 7 at 1.25-1.5x, 309 at 1.5-2.5x
ALIFS = set("اأإآٱ")
ISLAND_U2 = 0.5             # pieces: a crumb mode under 0.1 u^2, trough 0.3-0.6 u^2, second mode 1-1.26 u^2
PIECE_Z = 8                 # audit_letter_pieces.Z
MIN_LR, MIN_TP = 3.0, 5
CLASSES = ("his", "copy", "model")
CANDIDATES = ("swallowed:allo", "pieces:island", "pieces:crumb", "nodes:noraster", "chain:2sig")
BASE = [r[0] for r in SB.RULES]


# ---------------------------------------------------------------- the arm
def recs_of(arm):
    """The scoreboard's per-page records for an arm, read as they are (never recomputed here)."""
    d = os.path.join(ROOT, ".cache", "scoreboard", arm)
    if not os.path.isdir(d):
        sys.exit("no scoreboard cache for arm %s: run tools/scoreboard.py --arms %s first" % (arm, arm))
    out = {}
    for f in sorted(os.listdir(d)):
        if f[:3].isdigit() and f.endswith(".json"):
            out[int(f[:3])] = json.load(open(os.path.join(d, f), encoding="utf-8"))
    return out


def cfg_of(arm):
    return SB.arm(arm)


def stale_pages(cfg, recs):
    """Pages whose emitted SVG is newer than the scoreboard record: said aloud, never hidden."""
    out = []
    for p, r in recs.items():
        svg = os.path.join(cfg["svg"], "%03d.svg" % p)
        if os.path.exists(svg) and (r.get("stamp") or {}).get("svg") != SB._mtime(svg):
            out.append(p)
    return out


def provenance(cfg, pages):
    """{(page, wid, run): (class, detail)} from the DRAWN ink: cut record + emit notes."""
    out = {}
    for p in pages:
        f = os.path.join(cfg["cuts"], "%03d.json" % p)
        if not os.path.exists(f):
            continue
        d = json.load(open(f, encoding="utf-8"))
        np_ = os.path.join(cfg["svg"], "%03d.notes.json" % p)
        notes = json.load(open(np_, encoding="utf-8")) if os.path.exists(np_) else {}
        for wid, w in d["words"].items():
            unreal = {x.split(":", 1)[1] for x in notes.get(wid, ()) if x.startswith("copy-unrealised:")}
            rast = {x.split(":", 2)[2]: x.split(":")[1] for x in notes.get(wid, ())
                    if x.startswith("copy-realised:")}
            for ri, r in enumerate(w["runs"]):
                if len(r["letters"]) < 2:
                    continue
                m = r.get("model") or {}
                c = m.get("copied")
                lev = (c.get("level") if isinstance(c, dict) else c) if c else None
                if m.get("drawn"):
                    v = ("his", "his")
                elif lev and r["text"] in unreal:
                    v = ("model", "model(unrealised copy:%s)" % lev)
                elif lev:
                    v = ("copy", "copy:%s%s" % (lev, (":" + rast[r["text"]]) if r["text"] in rast else ""))
                else:
                    v = ("model", "model")
                out[(p, wid, ri)] = v
    return out


def _parse_swallowed(why):
    m = re.match(r"(\S+) spans (\d+)% of (\S+) beside it, and is ([\d.]+)x the usual (\w+)", why)
    return (m.group(1), m.group(3), float(m.group(4)), m.group(5)) if m else None


# ---------------------------------------------------------------- allograph norms
def _allo_page(page):
    rows = AG.letters_of_page(page)
    by = collections.defaultdict(list)
    for r in rows:
        by[(r["wid"], r["run"])].append(r)
    out = []
    for rs in by.values():
        rs.sort(key=lambda r: r["idx"])
        for i, r in enumerate(rs):
            nxt = rs[i + 1]["ch"] if i + 1 < len(rs) else ""
            if r["ch"] in ("ى", "ل"):
                out.append([r["ch"], r["form"], nxt, r["bb"][2] - r["bb"][0]])
    return out


def build_allo(arm, jobs):
    cfg = cfg_of(arm)
    L.LETTERS_SVG = cfg["svg"]
    norms = json.load(open(cfg["norms"], encoding="utf-8"))
    rows = []
    with ProcessPoolExecutor(jobs) as ex:
        for r in ex.map(_allo_page, range(1, 605), chunksize=4):
            rows += r
    med = lambda k: norms["size"][k]["w"]["median"]                    # noqa: E731
    yl = [w / med("ى|last") for ch, f, n, w in rows if ch == "ى" and f == "last"]
    hist = collections.Counter(min(int(x / 0.125), 24) for x in yl)
    long_ = [x * med("ى|last") for x in yl if x >= ALLO_SPLIT]
    out = {"arm": arm, "norms": cfg["norms"], "split": ALLO_SPLIT,
           "ya_last": {"median": med("ى|last"), "n": len(yl),
                       "hist_0.125": {"%.3f" % (k * 0.125): v for k, v in sorted(hist.items())},
                       "long_median": float(np.median(long_)) if long_ else None, "long_n": len(long_)},
           "lam_alif": {}}
    for form in ("first", "middle", "last", "only"):
        ws = [w for ch, f, n, w in rows if ch == "ل" and f == form and n in ALIFS]
        other = [w for ch, f, n, w in rows if ch == "ل" and f == form and n not in ALIFS]
        if len(ws) >= AG.MIN_N:
            out["lam_alif"][form] = {"median": float(np.median(ws)), "n": len(ws),
                                     "other_median": float(np.median(other)) if other else None,
                                     "family_median": med("ل|" + form) if ("ل|" + form) in norms["size"] else None}
    os.makedirs(CACHE, exist_ok=True)
    json.dump(out, open(ALLO, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return out


def allo():
    return json.load(open(ALLO, encoding="utf-8")) if os.path.exists(ALLO) else None


# ---------------------------------------------------------------- candidate rules
def _pieces_page(args):
    """Per flagged letter (wid, idx): component areas in u^2 (audit_letter_pieces' raster)."""
    svg_dir, page, want = args
    L.LETTERS_SVG = svg_dir
    words, _ = L.read_words(page, svg_dir)
    out = {}
    for w in words:
        for m in AG._LETTER.finditer(w["inner"]):
            at = L.parse_attrs(m.group(1))
            key = "%s|%s" % (w["wid"], at.get("data-index", ""))
            if key not in want:
                continue
            polys = []
            for pa in (L.parse_attrs(p) for p in AG._PATH.findall(m.group(2))):
                if pa.get("data-kind") == "body" and pa.get("d"):
                    polys += L.flatten(pa["d"])
            if not polys:
                continue
            x0, y0, x1, y1 = L.bbox(polys)
            mk = L.raster(polys, x0 - 0.5, y0 - 0.5, x1 - x0 + 1, y1 - y0 + 1, PIECE_Z)
            lab, n = ndimage.label(mk, structure=np.ones((3, 3), dtype=bool))
            sizes = ndimage.sum(mk, lab, range(1, n + 1)) if n else []
            out[key] = sorted((float(s) / PIECE_Z ** 2 for s in sizes), reverse=True)
    return page, out


def _orient_disagree(polys_by_letter):
    """True when, in some solid of >= 3 pieces, the chain end with the rightmost ink and the end
    whose joint lies furthest right are different pieces (chainalt probe, 2026-10-20)."""
    lab, ink, _fr = LC.run_labels(polys_by_letter, AG.CHAIN_Z)
    sol, ns = ndimage.label(ink, structure=LC.EIGHT)
    for s in range(1, ns + 1):
        S = sol == s
        labs, cnt = np.unique(lab[S], return_counts=True)
        present = [int(l) for l, c in zip(labs, cnt) if l >= 0 and c >= LC.CHAIN_MIN_PX]
        if len(present) < 3:
            continue
        masks = {l: S & (lab == l) for l in present}
        dil = {l: ndimage.binary_dilation(masks[l], structure=LC.EIGHT) for l in present}
        edges = {}
        for x in present:
            for y in present:
                if x < y:
                    c = dil[x] & masks[y]
                    if int(c.sum()) >= LC.EDGE_MIN_PX:
                        edges[(x, y)] = float(np.nonzero(c)[1].mean())
        deg = collections.Counter(v for e in edges for v in e)
        if len(edges) != len(present) - 1 or any(deg[l] == 0 or deg[l] > 2 for l in present):
            continue
        ends = [l for l in present if deg[l] == 1]
        a = max(ends, key=lambda l: int(np.nonzero(masks[l])[1].max()))
        jx = {l: [v for e, v in edges.items() if l in e][0] for l in ends}
        b = max(ends, key=lambda l: jx[l])
        if a != b:
            return True
    return False


def _chain_page(args):
    svg_dir, page, runs = args
    L.LETTERS_SVG = svg_dir
    rows = AG.letters_of_page(page, keep_polys=True)
    by = collections.defaultdict(list)
    for r in rows:
        by[(r["wid"], r["run"])].append(r)
    out = {}
    for wid, run in runs:
        rs = sorted(by.get((wid, str(run)), []), key=lambda r: r["idx"])
        if len(rs) >= 3:
            out["%s|%s" % (wid, run)] = _orient_disagree([r["polys"] for r in rs])
    return page, out


def candidate_flags(arm, recs, flags, prov, jobs=2, log=print, cfg=None):
    """{run: set(candidate rules)} for one arm; the slow parts cached under .cache/judge_v4/<arm>/."""
    cfg = cfg or cfg_of(arm)
    d = os.path.join(CACHE, arm)
    os.makedirs(d, exist_ok=True)
    out = collections.defaultdict(set)
    key = lambda f: (f["page"], f["wid"], f["run"])                       # noqa: E731
    # swallowed:allo
    A = allo()
    norms = json.load(open(cfg["norms"], encoding="utf-8"))
    for p, r in recs.items():
        for wid, ri, idx, ch, check, why, extra in r["geom"]:
            if check != "swallowed":
                continue
            got = _parse_swallowed(why)
            if not got or A is None:
                continue
            one, two, swell, form = got
            if one == "ى" and form == "last" and A["ya_last"]["long_median"] and swell >= ALLO_SPLIT:
                swell = swell * A["ya_last"]["median"] / A["ya_last"]["long_median"]
            elif one == "ل" and two in ALIFS and form in A["lam_alif"]:
                swell = swell * norms["size"]["ل|" + form]["w"]["median"] / A["lam_alif"][form]["median"]
            if swell >= AG.SWALLOW_BIG:
                out[(p, wid, ri)].add("swallowed:allo")
    # pieces:island / pieces:crumb
    pf = collections.defaultdict(dict)
    for f in flags.get("pieces", []):
        m = re.search(r"pieces, family (\d+)", f["what"])
        pf[f["page"]]["%s|%s" % (f["wid"], f["idx"])] = (int(m.group(1)) if m else 1, f["run"])
    cf = os.path.join(d, "pieces_areas.json")
    st = [SB._mtime(os.path.join(cfg["svg"], "%03d.svg" % p)) for p in sorted(pf)]
    got = json.load(open(cf, encoding="utf-8")) if os.path.exists(cf) else {}
    if got.get("stamp") != st:
        log("  %s: piece areas on %d flagged letters, %d pages" % (arm, sum(map(len, pf.values())), len(pf)))
        areas = {}
        with ProcessPoolExecutor(jobs) as ex:
            for p, a in ex.map(_pieces_page, [(cfg["svg"], p, set(v)) for p, v in sorted(pf.items())]):
                areas[str(p)] = a
        got = {"stamp": st, "areas": areas}
        json.dump(got, open(cf, "w", encoding="utf-8"))
    for p, v in pf.items():
        for k, (want, ri) in v.items():
            a = got["areas"].get(str(p), {}).get(k)
            if a is None:
                continue
            n = max(1, sum(1 for s in a if s >= ISLAND_U2))
            out[(p, k.split("|")[0], ri)].add("pieces:island" if n != want else "pieces:crumb")
    # nodes:noraster
    for f in flags.get("nodes", []):
        k = key(f)
        if not prov.get(k, ("", ""))[1].endswith((":raster", ":raster-nochords")):
            out[k].add("nodes:noraster")
    # chain:2sig
    cr = collections.defaultdict(set)
    for f in flags.get("chain", []):
        if f["run"] is not None:
            cr[f["page"]].add((f["wid"], f["run"]))
    cf = os.path.join(d, "chain_orient.json")
    st = [SB._mtime(os.path.join(cfg["svg"], "%03d.svg" % p)) for p in sorted(cr)]
    got = json.load(open(cf, encoding="utf-8")) if os.path.exists(cf) else {}
    if got.get("stamp") != st:
        log("  %s: chain orientation on %d flagged runs" % (arm, sum(map(len, cr.values()))))
        res = {}
        with ProcessPoolExecutor(jobs) as ex:
            for p, a in ex.map(_chain_page, [(cfg["svg"], p, sorted(v)) for p, v in sorted(cr.items())]):
                res[str(p)] = a
        got = {"stamp": st, "disagree": res}
        json.dump(got, open(cf, "w", encoding="utf-8"))
    for p, v in cr.items():
        for wid, ri in v:
            if not got["disagree"].get(str(p), {}).get("%s|%s" % (wid, ri), False):
                out[(p, wid, ri)].add("chain:2sig")
    return out


def all_flags(arm, jobs=2, log=print):
    """(runs, by_run rules, prov) for an arm: every scoreboard rule plus the candidates."""
    cfg = cfg_of(arm)
    recs = recs_of(arm)
    st = stale_pages(cfg, recs)
    if st:
        log("  WARNING %s: %d pages emitted after their scoreboard record (first %s); run "
            "tools/scoreboard.py --arms %s to refresh" % (arm, len(st), st[:5], arm))
    flags, _pn, _sm = SB.judge(cfg, recs)
    by = SB._by_run(flags)
    prov = provenance(cfg, sorted(recs))
    for k, v in candidate_flags(arm, recs, flags, prov, jobs, log).items():
        by[k] |= v
    runs = {(p, w, ri): (t, n) for p, r in recs.items() for w, ri, t, n, _f, _s, _o in r["runs"]}
    return runs, by, prov


# ---------------------------------------------------------------- truth sets
def _letters_named(s):
    if isinstance(s, list):
        return [int(x) for x in s]
    s = (s or "").strip()
    if s.startswith("["):
        return [int(x) for x in re.findall(r"\d+", s)]
    return None if not s else "text"


def his_truth():
    """{sheet id: (truth, kind)}: his last verdict per sheet. kind: real | sliver | smallmark | fuzzy."""
    sheet = {x["id"]: x for x in json.load(open(os.path.join(EYE, "eyecal_sheet_2026-10-20.json")))}
    last = {}
    for l in open(HIS_VERDICTS, encoding="utf-8"):
        if l.strip():
            v = json.loads(l)
            last[v["id"]] = v
    out = {}
    for i, v in last.items():
        if v["verdict"] == "right":
            out[i] = ("right", "right")
            continue
        note = (v.get("note") or "").lower()
        named = _letters_named(v.get("wrong_letters"))
        n = len(sheet[i]["letters"]) if i in sheet else 0
        if "fuzzy" in note:
            out[i] = ("right", "fuzzy")
        elif "small" in note and ("waw" in note or "yaa" in note or "aliph" in note) and \
                (not named or named == [n] or "cut is correct" in note):
            out[i] = ("right", "smallmark")
        elif "small part" in note:
            out[i] = ("wrong", "sliver")
        else:
            out[i] = ("wrong", "real")
    return out, sheet


def truth_sets():
    """The sets every rule is measured on. Each row: (key, arm, class, detail, truth, why)."""
    pool = {m["id"]: m for m in json.load(open(os.path.join(EYE, "pool_meta.json")))}
    cal = {m["id"]: m for m in json.load(open(os.path.join(EYE, "pool_cal_meta.json")))}
    final = json.load(open(os.path.join(EYE, "eye_analysis.json")))["final"]
    his, sheet = his_truth()

    def pclass(ink):
        return "his" if ink == "his" else "copy" if ink.startswith("copy") else "model"

    S = {"random": [], "his159": [], "his159_free": [], "iou120": []}
    for i, m in pool.items():
        if not any(w.startswith("sample:") for w in m["why"]):
            continue
        if i in his:
            t, kind = his[i][0], "his:" + his[i][1]
        else:
            t, kind = final[str(i)]["maj"], "agents"
        if t in ("right", "wrong"):
            S["random"].append(((m["page"], m["wid"], m["run"]), "adopt11", pclass(m["ink"]), m["ink"], t, kind))
    for i, (t, kind) in his.items():
        if i in pool:
            m = pool[i]
            row = ((m["page"], m["wid"], m["run"]), "adopt11", pclass(m["ink"]), m["ink"], t, kind)
            free = any(w.startswith("sample:") for w in m["why"])
        else:
            m = cal[i]
            row = ((m["page"], m["wid"], m["run"]), "nohand348", "model", "model(nohand348 ft14)", t, kind)
            free = True
        S["his159"].append(row)
        if free:
            S["his159_free"].append(row)
    for i, m in cal.items():
        S["iou120"].append(((m["page"], m["wid"], m["run"]), "nohand348", "model", "model(nohand348 ft14)",
                            m["truth"], "iou %.3f" % m["min_iou"]))
    return S


def wilson(k, n, z=1.96):
    if n == 0:
        return [0.0, 0.0, 0.0]
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [p, max(0.0, c - h), min(1.0, c + h)]


def lr_plus(tp, fn, fp, tn):
    """[LR+, lo, hi]: the raw ratio (0 when nothing is caught, inf when nothing is a false alarm),
    and a 95% log-CI with Haldane +0.5 in every cell when any is 0. None without wrong runs."""
    if tp + fn == 0 or fp + tn == 0:
        return None
    tpr, fpr = tp / (tp + fn), fp / (fp + tn)
    lr = 0.0 if tp == 0 else (float("inf") if fp == 0 else tpr / fpr)
    a, b, c, d = (tp + .5, fn + .5, fp + .5, tn + .5) if 0 in (tp, fn, fp, tn) else (tp, fn, fp, tn)
    hl = (a / (a + b)) / (c / (c + d))
    se = math.sqrt(1 / a - 1 / (a + b) + 1 / c - 1 / (c + d))
    return [lr, hl * math.exp(-1.96 * se), hl * math.exp(1.96 * se)]


def lr_mh(strata):
    """Mantel-Haenszel LR+ over strata [(tp, fn, fp, tn)…] with the Greenland-Robins 95% CI: the
    free sample pools two inks (adopt11 at ~3% wrong, nohand348 controls at 50%) whose flag rates
    differ, and a crude pooled ratio would credit a rule for firing more on the noisier arm."""
    st = [(a, b, c, d) for a, b, c, d in strata if a + b > 0 and c + d > 0]
    if not st:
        return None
    if len(st) == 1:
        return lr_plus(*st[0])
    num = sum(a * (c + d) / (a + b + c + d) for a, b, c, d in st)
    den = sum(c * (a + b) / (a + b + c + d) for a, b, c, d in st)
    lr = 0.0 if num == 0 else (float("inf") if den == 0 else num / den)
    hs = [tuple(x + .5 for x in s_) if 0 in s_ else s_ for s_ in st]
    n_ = sum(a * (c + d) / (a + b + c + d) for a, b, c, d in hs)
    d_ = sum(c * (a + b) / (a + b + c + d) for a, b, c, d in hs)
    v = sum(((a + b) * (c + d) * (a + c) - a * c * (a + b + c + d)) / (a + b + c + d) ** 2
            for a, b, c, d in hs) / (n_ * d_)
    hl = n_ / d_
    se = math.sqrt(max(v, 0))
    return [lr, hl * math.exp(-1.96 * se), hl * math.exp(1.96 * se)]


def table(rows, by_arm, rules):
    """{class|'all': {rule: {tp, fn, fp, tn, lr, prec}}}; lr is Mantel-Haenszel over the arms the
    rows come from (one arm: the plain ratio)."""
    out = {}
    for cls in CLASSES + ("all",):
        rs = [r for r in rows if cls == "all" or r[2] == cls]
        nw = sum(1 for r in rs if r[4] == "wrong")
        nr = len(rs) - nw
        T = {"_n": [len(rs), nw, nr]}
        for rule in rules:
            hit = lambda r: rule_fires(rule, by_arm[r[1]].get(r[0], set()), r[2])     # noqa: E731
            cells = []
            for a in sorted({r[1] for r in rs}):
                ra = [r for r in rs if r[1] == a]
                w_ = sum(1 for r in ra if r[4] == "wrong")
                tp_ = sum(1 for r in ra if r[4] == "wrong" and hit(r))
                fp_ = sum(1 for r in ra if r[4] == "right" and hit(r))
                cells.append((tp_, w_ - tp_, fp_, len(ra) - w_ - fp_))
            tp = sum(c[0] for c in cells)
            fp = sum(c[2] for c in cells)
            T[rule] = {"tp": tp, "fn": nw - tp, "fp": fp, "tn": nr - fp,
                       "lr": lr_mh(cells) if rs else None, "by_arm": cells,
                       "prec": wilson(tp, tp + fp)}
        out[cls] = T
    return out


UNIONS = {"10-rule": SB.JUDGE_RULES, "v3": SB.JUDGE_V3_RULES}


def rule_fires(rule, have, cls=None):
    """`v4` fires on a run when a rule admitted for the run's class fires (any class if None)."""
    if rule in UNIONS:
        return bool(have & set(UNIONS[rule]))
    if rule == "v4":
        return bool(have & set(V4.get(cls, ()) if cls else V4.get("_any", ())))
    return rule in have


V4 = {}


PARENT = {"swallowed:allo": "swallowed", "nodes:noraster": "nodes", "chain:2sig": "chain",
          "pieces:island": "pieces", "pieces:crumb": "pieces"}
MIN_LO = 1.0                # the review's bar: the LR+ CI's lower bound above 1


def admitted(T):
    """{class: {rule: lr}}: LR+ >= MIN_LR, CI lower bound > MIN_LO and >= MIN_TP true hits on table T
    (one truth set). A rule and its refinement are never both admitted: the one whose CI lower bound
    is higher stays."""
    out = {}
    for cls in CLASSES:
        ok = {r: v for r, v in T[cls].items()
              if not r.startswith("_") and r not in UNIONS and r != "v4" and v["lr"]
              and v["lr"][0] >= MIN_LR and v["lr"][1] > MIN_LO and v["tp"] >= MIN_TP}
        for r in list(ok):
            fam = PARENT.get(r, r)
            rivals = [x for x in ok if PARENT.get(x, x) == fam]
            best = max(rivals, key=lambda x: (ok[x]["lr"][1], ok[x]["tp"], x in PARENT))
            if r != best:
                ok.pop(r)
        out[cls] = {r: round(v["lr"][0], 2) if v["lr"][0] != float("inf") else float("inf")
                    for r, v in ok.items()}
    return out


def calibrate(jobs=2, log=print):
    rules = BASE + list(CANDIDATES) + list(UNIONS)
    by_arm, provs, runs_of = {}, {}, {}
    for a in ("adopt11", "nohand348"):
        log("arm %s" % a)
        runs_of[a], by, prov = all_flags(a, jobs, log)
        by_arm[a], provs[a] = by, prov
    S = truth_sets()
    seen = {(r[0], r[1]) for r in S["random"]}
    S["free"] = S["random"] + [r for r in S["his159_free"] if (r[0], r[1]) not in seen]
    C = {"rules": rules, "min_lr": MIN_LR, "min_tp": MIN_TP, "sets": {k: len(v) for k, v in S.items()},
         "tables": {k: table(v, by_arm, rules) for k, v in S.items()}}
    C["admitted"] = admitted(C["tables"]["free"])
    C["admitted_random_only"] = admitted(C["tables"]["random"])
    C["admitted_on"] = "free = the 624 random runs + his flag-independent verdicts (nohand348 controls)"
    V4.clear()
    V4.update(C["admitted"])
    V4["_any"] = sorted({r for v in C["admitted"].values() for r in v})
    for k, v in S.items():
        tv = table(v, by_arm, ["v4"])
        for cls in tv:
            C["tables"][k][cls]["v4"] = tv[cls]["v4"]
    # recall on the 39 runs the blind audit found wrong, and on nohand348's IoU-wrong runs; false
    # alarms on his correct cuts in adopt11 (scoreboard calib rows, min IoU >= 0.9)
    wv = json.load(open(os.path.join(EYE, "wrong_vs_cutlist.json")))
    pool = {(m["page"], m["wid"]): m for m in json.load(open(os.path.join(EYE, "pool_meta.json")))}
    w39 = []
    for p, wid, text, _prov, *_ in wv["wrong_on_list"] + wv["wrong_new"]:
        m = pool.get((p, wid))
        if m and m["text"] == text:
            w39.append((p, wid, m["run"]))
    def rows_of(arm, pred):
        f = os.path.join(ROOT, ".cache", "scoreboard", arm, "calib_iou-current.json")
        return [(int(r["page"]), r["wid"], int(r["run"])) for r in json.load(open(f))["rows"]
                if r["status"] == "scored" and pred(min(r["iou_relab"]))]
    clean = rows_of("adopt11", lambda x: x >= SB.CLEAN)
    nwrong = rows_of("nohand348", lambda x: x < SB.WRONG_INK)
    C["gates"] = {}
    pa = lambda k: provs["adopt11"].get(k, ("model",))[0]               # noqa: E731
    for rule in rules + ["v4"]:
        C["gates"][rule] = {
            "recall_eye39": [sum(1 for k in w39 if rule_fires(rule, by_arm["adopt11"].get(k, set()), pa(k))), len(w39)],
            "recall_nohand348": [sum(1 for k in nwrong if rule_fires(rule, by_arm["nohand348"].get(k, set()), "model")),
                                 len(nwrong)],
            "fa_his_clean": [sum(1 for k in clean if rule_fires(rule, by_arm["adopt11"].get(k, set()), pa(k))),
                             len(clean)]}
    C["eye39"] = [[k[0], k[1], k[2], provs["adopt11"].get(k, ("?", "?"))[1], sorted(by_arm["adopt11"].get(k, ()))]
                  for k in w39]
    # mushaf counts on adopt11 by provenance (multi-letter runs only, as the scoreboard counts)
    C["runs_by_class"] = dict(collections.Counter(provs["adopt11"].get(k, ("?",))[0] for k in runs_of["adopt11"]))
    C["runs_by_detail"] = dict(collections.Counter(provs["adopt11"].get(k, ("?", "?"))[1] for k in runs_of["adopt11"]))
    C["mushaf"] = {}
    for rule in rules + ["v4"]:
        c = collections.Counter(provs["adopt11"].get(k, ("?",))[0] for k, v in by_arm["adopt11"].items()
                                if k in runs_of["adopt11"] and rule_fires(rule, v, provs["adopt11"].get(k, ("model",))[0]))
        C["mushaf"][rule] = dict(c)
    import datetime
    C["made"] = datetime.datetime.now().isoformat(timespec="seconds")
    os.makedirs(CACHE, exist_ok=True)
    json.dump(C, open(CALIB, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return C


def load_v4():
    if not os.path.exists(CALIB):
        sys.exit("no calibration: run tools/judge_v4.py --calibrate")
    C = json.load(open(CALIB, encoding="utf-8"))
    V4.clear()
    V4.update(C["admitted"])
    V4["_any"] = sorted({r for v in C["admitted"].values() for r in v})
    return C


def v4_flags(arm, jobs=2, log=print):
    """[(run, class, detail, [(rule, lr)…])] -- a run is flagged when a rule admitted for ITS class fires."""
    C = load_v4()
    runs, by, prov = all_flags(arm, jobs, log)
    out = []
    for k in sorted(runs, key=lambda k: (k[0], k[1], k[2])):
        cls, det = prov.get(k, ("model", "model(no record)"))
        hit = [(r, C["admitted"][cls][r]) for r in sorted(by.get(k, ())) if r in C["admitted"].get(cls, {})]
        if hit:
            out.append((k, cls, det, hit))
    return out, runs, prov, C


MUTATION = os.path.join(CACHE, "mutation.json")


def print_mutation(M):
    """Section (d) of the report: per rule, how often it fires at each delta, the NEW fires (silent on
    the unmoved re-cut d0) and the catch rate WITH ITS DENOMINATOR, new / (n - d0): the runs the rule
    was silent on at d0. The refuter's correction of 2026-10-20: without the denominator the rows read
    as one scale, and they are not (at 2u: v4 18/77, 10-rule 20/99, v3 10/190)."""
    n = M["n"]
    print("%d runs; share each rule catches (fires after the move, not on the unmoved re-cut); "
          "catch = new / (n - d0), the runs the rule was silent on at d0" % n)
    for r, v in M["rules"].items():
        den = n - v["d0"]
        print("  %-16s orig %3d  d0 %3d  %s" % (r, v["orig"], v["d0"], "  ".join(
            "d%s fires %3d new %3d catch %3d/%-3d (%s)" % (
                d, v["d%s" % d], v["new_d%s" % d], v["new_d%s" % d], den,
                "%.0f%%" % (100.0 * v["new_d%s" % d] / den) if den else "-")
            for d in M["deltas"] if d)))


# ---------------------------------------------------------------- pool check
def check_pool(log=print):
    """The 809-run equality check behind reading the scoreboard cache as it is: every adopt11 run
    of the 2026-10-20 eye audit's pool (`.cache/eye_audit/pool_meta.json`) must be a run of the
    scoreboard's adopt11 cache, and the rules that cache fires on it today (`scoreboard.judge`)
    must equal the `rules` the pool recorded when its sheets were drawn. Returns the number of
    pool runs that fail either test."""
    cfg = cfg_of("adopt11")
    recs = recs_of("adopt11")
    st = stale_pages(cfg, recs)
    if st:
        log("  WARNING adopt11: %d pages emitted after their scoreboard record (first %s)" % (len(st), st[:5]))
    flags, _pn, _sm = SB.judge(cfg, recs)
    by = SB._by_run(flags)
    runs = {(p, w, ri) for p, r in recs.items() for w, ri, _t, _n, _f, _s, _o in r["runs"]}
    pool = json.load(open(os.path.join(EYE, "pool_meta.json"), encoding="utf-8"))
    differ, missing = [], []
    for m in pool:
        k = (m["page"], m["wid"], m["run"])
        if k not in runs:
            missing.append(k)
        want, got = set(m.get("rules") or ()), by.get(k, set())
        if want != got:
            differ.append((k, sorted(want), sorted(got)))
    log("pool_meta.json, %d adopt11 runs: the scoreboard cache's flags equal the pool's on %d, differ on %d; "
        "%d not a run of the cache" % (len(pool), len(pool) - len(differ), len(differ), len(missing)))
    for k, want, got in differ[:10]:
        log("  differ  p%03d %s r%s: pool %s, cache today %s" % (k[0], k[1], k[2], want, got))
    for k in missing[:10]:
        log("  missing p%03d %s r%s" % k)
    return len({d[0] for d in differ} | set(missing))


# ---------------------------------------------------------------- mutation recall
def _run_from_svg(svg_text, wid, run):
    """[(attrs, body_d_list, group_span)] for each letter group of (wid, run) in reading order."""
    i = svg_text.find('data-wid="%s"' % wid)
    if i < 0:
        return None
    j = svg_text.find('<g class="word"', i + 10)
    seg_end = j if j > 0 else len(svg_text)
    out = []
    for m in AG._LETTER.finditer(svg_text, i, seg_end):
        at = L.parse_attrs(m.group(1))
        if at.get("data-run") != str(run):
            continue
        bodies = [L.parse_attrs(p) for p in AG._PATH.findall(m.group(2))]
        out.append((at, [b for b in bodies if b.get("data-kind") == "body"], m.span(2), m.group(2)))
    out.sort(key=lambda g: int(g[0].get("data-index", 0)))
    return out


def _mutate_one(args):
    """Re-cut one of his runs with joint k moved by `delta` u (sign: + into the later letter).
    Returns (key, {delta: [new inner per letter group] | error})."""
    page, wid, run, k, sign, deltas, z = args
    L.LETTERS_SVG = SB.arm("adopt11")["svg"]
    s = open(os.path.join(L.LETTERS_SVG, "%03d.svg" % page), encoding="utf-8").read()
    gs = _run_from_svg(s, wid, run)
    if not gs or len(gs) < 2 or k >= len(gs) - 1:
        return (page, wid, run), {"error": "no groups"}
    rec = json.load(open(os.path.join(SB.arm("adopt11")["cuts"], "%03d.json" % page)))["words"][wid]["runs"][run]
    main = rec.get("main")
    words, _ = L.read_words(page)
    w = next((x for x in words if x["wid"] == wid), None)
    md = None
    for lig in (w or {}).get("ligatures", []):
        for p in lig["paths"]:
            if p.get("eid") == main:
                md = p["d"]
    if md is None:
        return (page, wid, run), {"error": "no main"}
    if any(not str(b.get("data-eid", "")).startswith(main) for g in gs for b in g[1]):
        return (page, wid, run), {"error": "ink outside main"}
    polys = [[q for b in g[1] for q in L.flatten(b["d"])] for g in gs]
    if any(not p for p in polys):
        return (page, wid, run), {"error": "empty letter"}
    mpolys = L.flatten(md)
    x0, y0, x1, y1 = L.bbox(mpolys)
    fx, fy, fw, fh = x0 - 1, y0 - 1, x1 - x0 + 2, y1 - y0 + 2
    ink = L.raster(mpolys, fx, fy, fw, fh, z)
    masks = []
    taken = np.zeros_like(ink)
    for p in polys:
        m = L.raster(p, fx, fy, fw, fh, z)[:ink.shape[0], :ink.shape[1]] & ink & ~taken
        taken |= m
        masks.append(m)
    res = {}
    for delta in deltas:
        mm = [m.copy() for m in masks]
        if delta:
            give, take = (k, k + 1) if sign > 0 else (k + 1, k)        # + : letter k takes from k+1
            src = mm[take]
            front = ndimage.binary_dilation(mm[give], structure=LC.EIGHT) & src
            if not front.any():
                res[delta] = "no contact"
                continue
            grown = front
            for _ in range(int(round(delta * z))):
                nxt = ndimage.binary_dilation(grown, structure=LC.EIGHT) & src
                if (nxt == grown).all():
                    break
                grown = nxt
            if grown.sum() >= 0.9 * src.sum():
                res[delta] = "letter consumed"
                continue
            mm[give] = mm[give] | grown
            mm[take] = src & ~grown
        try:
            pieces = L.cut_run_masks(md, mm, [[] for _ in range(len(mm) - 1)], (fx, fy, z))
        except Exception as e:                                          # noqa: BLE001
            res[delta] = "cut: %s" % str(e)[:80]
            continue
        moved = float(sum((a ^ b).sum() for a, b in zip(mm, masks))) / 2 / z ** 2
        res[delta] = {"pieces": pieces, "moved_u2": round(moved, 3),
                      "areas": [abs(L.area(p)) for p in pieces]}
    return (page, wid, run), res


def mutate(n, jobs=2, seed=20261020, deltas=(0, 2, 4), log=print):
    """Mutation recall: n of his clean cuts (adopt11, min IoU >= 0.9), one joint each moved by
    each delta and re-cut through letters_lib.cut_run_masks; delta 0 is the same re-cut unmoved
    (the control: the re-cut itself changes outlines). Every rule is then run on the mutated pages."""
    f = os.path.join(ROOT, ".cache", "scoreboard", "adopt11", "calib_iou-current.json")
    clean = [(int(r["page"]), r["wid"], int(r["run"]), int(r["n"])) for r in json.load(open(f))["rows"]
             if r["status"] == "scored" and min(r["iou_relab"]) >= SB.CLEAN and int(r["n"]) >= 2]
    rnd = random.Random(seed)
    rnd.shuffle(clean)
    seen_w, pick = set(), []
    for p, wid, run, nl in clean:
        if (p, wid) in seen_w:
            continue
        seen_w.add((p, wid))
        pick.append((p, wid, run, rnd.randrange(nl - 1), rnd.choice((1, -1)), deltas, 8))
        if len(pick) >= int(n * 1.3):                  # some refuse: the ink is not all in `main`
            break
    log("mutating %d runs (want %d), deltas %s" % (len(pick), n, deltas))
    done = {}
    with ProcessPoolExecutor(jobs) as ex:
        for key, res in ex.map(_mutate_one, pick, chunksize=2):
            if all(isinstance(res.get(d), dict) for d in deltas) and len(done) < n:
                done[key] = res
    log("  %d runs re-cut at every delta" % len(done))
    base = SB.arm("adopt11")
    # glyph-link is not a letter rule and is the slowest part of a page record: skipped here
    SB.GL.audit_page = lambda page: (page, [], 0, 0, 0)
    out = {"n": len(done), "deltas": list(deltas), "seed": seed, "runs": {}, "rules": {}}
    pick_of = {(p, w, r): (k, s) for p, w, r, k, s, _d, _z in pick}
    by_delta = {}
    for d in deltas:
        mdir = os.path.join(CACHE, "mut", "d%s" % d, "hafs-kfqc")
        os.makedirs(mdir, exist_ok=True)
        pages = sorted({k[0] for k in done})
        for p in pages:
            s = open(os.path.join(base["svg"], "%03d.svg" % p), encoding="utf-8").read()
            edits = []
            for (pp, wid, run), res in done.items():
                if pp != p:
                    continue
                gs = _run_from_svg(s, wid, run)
                for g, piece in zip(gs, res[d]["pieces"]):
                    at, bodies, span, inner = g
                    keep = AG._PATH.sub(lambda m: "" if L.parse_attrs(m.group(1)).get("data-kind") == "body"
                                        else m.group(0), inner)
                    nb = '<path data-eid="%s" data-kind="body" d="%s" fill="#231f20" fill-rule="evenodd" ' \
                         'data-cut="1"/>' % (bodies[0].get("data-eid", ""), piece)
                    edits.append((span, nb + keep))
            for (a, b), txt in sorted(edits, reverse=True):
                s = s[:a] + txt + s[b:]
            open(os.path.join(mdir, "%03d.svg" % p), "w", encoding="utf-8").write(s)
            nf = os.path.join(base["svg"], "%03d.notes.json" % p)
            if os.path.exists(nf):
                open(os.path.join(mdir, "%03d.notes.json" % p), "w").write(open(nf).read())
        cfg = dict(base, name="mut-d%s" % d, cache="mut-d%s" % d, svg=mdir,
                   audit=os.path.join(CACHE, "mut", "_noaudit"), pixels=False, sizes_own=False)
        log("  delta %s: auditing %d pages" % (d, len(pages)))
        recs = {}
        with ProcessPoolExecutor(jobs) as ex:
            for r in ex.map(SB.page_record, [(cfg, p) for p in pages], chunksize=4):
                recs[r["page"]] = r
                if len(recs) % 25 == 0:
                    log("    %d of %d pages" % (len(recs), len(pages)))
        flags, _pn, _sm = SB.judge(cfg, recs, pnorms=SB.piece_norms(recs_of("adopt11")),
                                   smodes=SB.split_modes(recs_of("adopt11")))
        by = SB._by_run(flags)
        prov = provenance(base, pages)
        for k, v in candidate_flags("mut-d%s" % d, recs, flags, prov, jobs, log, cfg=cfg).items():
            by[k] |= v
        # starved, on the mutated ink itself (the cut record's share cannot see a mutation)
        for k, res in done.items():
            a = res[d]["areas"]
            if a and min(a) / max(1e-9, sum(a)) < SB.STARVED_SHARE:
                by[k].add("starved")
            else:
                by[k].discard("starved")
        by_delta[d] = by
    orig = all_flags("adopt11", jobs, log)[1]
    rules = BASE + list(CANDIDATES) + list(UNIONS) + (["v4"] if V4 else [])
    for rule in rules:
        row = {"orig": sum(1 for k in done if rule_fires(rule, orig.get(k, set())))}
        for d in deltas:
            row["d%s" % d] = sum(1 for k in done if rule_fires(rule, by_delta[d].get(k, set())))
        # caught = fires after the move and did not fire on the unmoved re-cut
        for d in deltas:
            if d:
                row["new_d%s" % d] = sum(1 for k in done if rule_fires(rule, by_delta[d].get(k, set()))
                                         and not rule_fires(rule, by_delta[0].get(k, set())))
        out["rules"][rule] = row
    for k, res in done.items():
        out["runs"]["%s|%s|%s" % k] = {"joint": pick_of[k][0], "sign": pick_of[k][1],
                                       "moved_u2": {str(d): res[d]["moved_u2"] for d in deltas},
                                       "rules": {str(d): sorted(by_delta[d].get(k, ())) for d in deltas},
                                       "orig": sorted(orig.get(k, ()))}
    json.dump(out, open(os.path.join(CACHE, "mutation.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return out


# ---------------------------------------------------------------- CLI
def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--arm")
    ap.add_argument("--list", type=int, default=0)
    ap.add_argument("--calibrate", action="store_true")
    ap.add_argument("--mutate", type=int, default=0)
    ap.add_argument("--build-allo", action="store_true")
    ap.add_argument("--mutation-table", action="store_true",
                    help="re-print section (d) from the cached mutation.json, every catch rate with its denominator")
    ap.add_argument("--check-pool", action="store_true",
                    help="the scoreboard's adopt11 cache against the eye audit's 809 pool runs (exit 1 on any difference)")
    ap.add_argument("--jobs", type=int, default=2)
    a = ap.parse_args()
    jobs = max(1, min(a.jobs, 3))
    if a.check_pool:
        sys.exit(1 if check_pool() else 0)
    if a.build_allo:
        A = build_allo(a.arm or "adopt11", jobs)
        print(json.dumps({k: v for k, v in A.items()}, ensure_ascii=False, indent=1)[:3000])
        return
    if a.calibrate:
        C = calibrate(jobs)
        print("admitted (LR+ >= %.0f, CI low > %.0f, true hits >= %d; %s):" % (MIN_LR, MIN_LO, MIN_TP, C["admitted_on"]))
        for cls in CLASSES:
            print("  %-6s %s" % (cls, C["admitted"][cls] or "(none)"))
        print("written to", CALIB)
        return
    if a.mutate or a.mutation_table:
        if a.mutate:
            if os.path.exists(CALIB):
                load_v4()
            M = mutate(a.mutate, jobs)
        else:
            M = json.load(open(MUTATION, encoding="utf-8"))
        print_mutation(M)
        return
    if not a.arm:
        ap.error("--arm TAG, --calibrate, --mutate N, --mutation-table, --build-allo or --check-pool")
    out, runs, prov, C = v4_flags(a.arm, jobs)
    pc = collections.Counter(prov.get(k, ("model",))[0] for k in runs)
    fc = collections.Counter(c for _k, c, _d, _h in out)
    rc = collections.Counter((c, r) for _k, c, _d, h in out for r, _lr in h)
    print("judge v4 on %s: %d of %d multi-letter runs flagged (calibrated %s on the judge-free sample, "
          "LR+ >= %.0f, CI low > %.0f, >= %d true hits per class)"
          % (a.arm, len(out), len(runs), C.get("made", CALIB), MIN_LR, MIN_LO, MIN_TP))
    for cls in CLASSES:
        print("  %-6s %6d of %6d runs   admitted: %s" % (cls, fc[cls], pc[cls], ", ".join(
            "%s (LR+ %.1f): %d" % (r, lr, rc[(cls, r)]) for r, lr in sorted(C["admitted"][cls].items()))
            or "(no rule admitted for this class)"))
    for k, cls, det, hit in out[:a.list]:
        print("  p%03d %-10s r%s %-8s %-30s %s" % (k[0], k[1], k[2], runs[k][0], det,
                                                   ", ".join("%s (LR+ %.1f)" % h for h in hit)))


if __name__ == "__main__":
    main()
