#!/usr/bin/env python3
"""The letter-splitting scoreboard: how much is split, and how much of it the rules call wrong ink.

    python3 tools/scoreboard.py                                   # default arm, 604 pages
    python3 tools/scoreboard.py --arms default,famcopy,ctlg,ft16  # + accuracy rows for other arms
    python3 tools/scoreboard.py --jobs 8 --out docs/defects/scoreboard.json

Abdullah's target, 2026-10-05: 100% of multi-letter runs split, and 100% ACCURACY, where accuracy
means WRONG INK ONLY -- a letter holding another letter's ink; where exactly a joint falls is not
judged -- JUDGED BY THE AUDIT RULES, hand verification later. This is that gate, as one command.

COVERAGE is read from the cut records and the emitted SVG (runs, `data-unsplit`, words left whole,
blocking flags), plus the proof rows of `audit_letters` (count / ink / pixels) and the five rows of
`audit_glyph_link`.

ACCURACY is every letter-level rule there is, each run on the emitted letters and attributed to a
RUN -- (page, wid, data-run) -- so rules can be unioned:

    audit_letter_geometry  dot-side, mark-orphan, mark-band, swallowed, reversal, size, nodes,
                           ragged, stacked (mark-band and stacked are OFF in the tool by default;
                           they are switched on here so their rows exist, and said so)
    audit_rotation         runs whose letters are out of reading order
    audit_letters          the priors: marks, size, shape
    audit_letter_pieces    letters drawn in a piece count unlike their family's
    audit_letter_splits    runs whose share of the ink sits outside their family's main mode
    fix_stacked --report   the stacked-pair swap plan (a subset of the stacked census)

Each rule carries a CLASS -- proof, wrong-ink prior, boundary-quality prior, census -- set from the
tool's own docstring (`RULES` below says why, one line each). The UNION is proof + wrong-ink.

TABLES. Each arm is judged with its OWN geometry norms and size table when it has them, else the
untagged ones, and the report says which (CLAUDE.md: a cross-arm table invents regressions). The
default arm's geometry norms are whatever `geometry_norms.json` holds -- its date is printed.

CACHING. Every page's audit output is cached under .cache/scoreboard/<arm>/NNN.json with a stamp
(svg, cuts, tables, tool sources). A re-run recomputes only pages whose stamp changed; an on-disk
`audit_letters` page is reused when it is newer than the SVG and the tool, never rewritten. Nothing
outside .cache/scoreboard/ and the --out file is written.

Workers are CPU only (QSVG_DEVICE=cpu) and capped by free memory.
"""
import argparse
import collections
import datetime
import json
import os
import re
import sys
from concurrent.futures import ProcessPoolExecutor

os.environ["QSVG_DEVICE"] = "cpu"            # no audit needs the GPU; never open a CUDA context here
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import letters_lib as L                      # noqa: E402
from tools import audit_letter_geometry as AG           # noqa: E402
from tools import audit_rotation as AR                  # noqa: E402
from tools import audit_letters as AL                   # noqa: E402
from tools import audit_letter_pieces as AP             # noqa: E402
from tools import audit_glyph_link as GL                # noqa: E402
from tools import audit_letter_splits as AS             # noqa: E402
from tools import fix_stacked as FS                     # noqa: E402
from tools import scoreboard_drawn as SD                # noqa: E402
from tools import judge_fix as JF                       # noqa: E402

JF_REPORT = {}

VERSION = 4                 # 4: the chain rule is always on here, starved is a rule
HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(L.ROOT, ".cache", "scoreboard")
OUT = os.path.join(L.ROOT, "docs", "defects", "scoreboard.json")
ARMS = {"default": "", "famcopy": "famcopy", "ctlg": "ctlg", "ft16": "ft16", "nohand": "nohand", "p0": "p0",
        "nohand348": "nohand348"}
# The `chain` rule (audit_letter_geometry, QSVG_CHAIN, default off in the TOOL) is switched on
# HERE, like mark-band and stacked, because the judge admits it (VERSION 4, 2026-10-07). Caches
# and outputs no longer carry a "~chain" suffix: every board has the row.
AG.CHAIN = True
SUFFIX = ""
TOOLS = ["audit_letter_geometry.py", "audit_rotation.py", "audit_letters.py", "audit_letter_pieces.py",
         "audit_glyph_link.py", "audit_letter_splits.py", "fix_stacked.py", "letters_lib.py",
         "scoreboard.py", "letter_chain.py"]
SOFT_FLAGS = ("hand-cut-unmapped", "anchor-forced")     # emit_letters.SOFT_FLAGS: not blocking

PROOF, WRONG, BOUNDARY, CENSUS = "proof", "wrong-ink prior", "boundary prior", "census"
# (rule, tool, class, why -- from the tool's own docstring)
RULES = [
    ("dot-side", "geometry", PROOF,
     "'PROOF -- the letter says which side its dots go'; proves something is wrong, not which"),
    ("rotation", "audit_rotation", PROOF,
     "'an ordering PROOF, not a prior': later letter's ink right of an earlier one's"),
    ("mark-orphan", "geometry", WRONG,
     "'COMPARATIVE -- another letter of the word is nearer'; accuses the mark or the body"),
    ("mark-band", "geometry", WRONG,
     "comparative on the y axis; 'NOT a proof... a ranked queue'; OFF in the tool by default"),
    ("swallowed", "geometry", WRONG,
     "'two signals -- one letter spans its neighbour AND is oversized': the thief"),
    ("reversal", "geometry", WRONG,
     "'prior -- against this letter pair's own family': reading order broken for a pair"),
    ("size", "geometry", WRONG,
     "'prior -- width/height/area against this letter's family': ink lost to a neighbour"),
    ("nodes", "geometry", WRONG,
     "'prior -- path node count against its family': outline unlike the letter's own"),
    ("letters:size", "audit_letters", WRONG,
     "'priors': area outside 0.34-3.0x the family median, both tails"),
    ("letters:marks", "audit_letters", WRONG,
     "'priors': a letter's marks differ from the text's; noise for mark-bodied letters"),
    ("pieces", "audit_letter_pieces", WRONG,
     "'a group holding two disconnected pieces is a broken cut, not a letter'"),
    ("splits", "audit_letter_splits", WRONG,
     "share of ink in a minority mode of its family; 'a gap says ask, not fix'"),
    ("ragged", "geometry", BOUNDARY,
     "'nodes per unit of ink: a chord-shredded boundary' -- how the cut was made"),
    ("letters:shape", "audit_letters", BOUNDARY,
     "'a letter's ink is one piece, and the cut is straight across the stroke'"),
    ("chain", "geometry", PROOF,
     "QSVG_CHAIN: reading order is not a walk of the run's piece chain; the at-cause form of rotation"),
    ("starved", "cut records", WRONG,
     "the cut record's `model.starved`, or a letter under 2% of its run's ink (letter_model.MIN_SHARE)"),
    ("stacked", "geometry", CENSUS,
     "'census -- stacked pairs; REFUTED as a defect list'; OFF in the tool by default"),
    ("stacked-plan", "fix_stacked", CENSUS,
     "the stacked census narrowed to ح-body pairs; QSVG_STACKFIX off, not adopted"),
]
CLASS = {r[0]: r[2] for r in RULES}
UNION_CLASSES = (PROOF, WRONG)


# ---------------------------------------------------------------- arms
def _first(*paths):
    for p in paths:
        if p and os.path.exists(p):
            return p
    return None


def arm(name):
    tag = ARMS.get(name, name)
    suf = "-" + tag if tag else ""
    base = os.path.join(L.ROOT, ".cache", "letters")
    norms = os.path.join(base, "geometry_norms%s.json" % suf)
    sizes = os.path.join(base, "letter_sizes%s.json" % suf)
    return {"name": name, "tag": tag, "cache": name + SUFFIX,
            "cuts": os.path.join(base, "cuts" + suf),
            "svg": os.path.join(L.ROOT, ".cache", "letters-svg" + suf, "hafs-kfqc"),
            "audit": os.path.join(base, "audit" + suf),
            "norms": _first(norms, os.path.join(base, "geometry_norms.json")),
            "norms_own": os.path.exists(norms),
            "sizes": _first(sizes, os.path.join(base, "letter_sizes.json")),
            "sizes_own": os.path.exists(sizes),
            "pixels": name == "default"}


def _mtime(p):
    return round(os.path.getmtime(p), 3) if p and os.path.exists(p) else None


def _iso(t):
    return datetime.datetime.fromtimestamp(t).isoformat(timespec="seconds") if t else None


def stamp(cfg, page):
    svg = os.path.join(cfg["svg"], "%03d.svg" % page)
    cuts = os.path.join(cfg["cuts"], "%03d.json" % page)
    disk = os.path.join(cfg["audit"], "%03d.json" % page)
    return {"v": VERSION, "svg": _mtime(svg), "cuts": _mtime(cuts),
            "norms": [cfg["norms"], _mtime(cfg["norms"])], "sizes": [cfg["sizes"], _mtime(cfg["sizes"])],
            "disk": _mtime(disk), "tools": max(_mtime(os.path.join(HERE, t)) or 0 for t in TOOLS),
            **({"chain": True} if AG.CHAIN else {})}


# ---------------------------------------------------------------- one page
_LOADED = {}


def _json(p):
    if p not in _LOADED:
        _LOADED[p] = json.load(open(p, encoding="utf-8")) if p and os.path.exists(p) else {}
    return _LOADED[p]


_LETTER_OPEN = re.compile(r'<g class="letter"([^>]*)>')
_RX_IDX = re.compile(r"^letter (\d+) ")
_RX_BASE = re.compile(r"(?:inside|of|in) (e[\w-]+)(?:,| do not| overlap| wanders)")


def _letters_audit(cfg, page, st):
    """audit_letters for one page: the on-disk output where it is fresh and was measured with
    this arm's own size table, else re-run here (never written back)."""
    disk = os.path.join(cfg["audit"], "%03d.json" % page)
    tool = _mtime(os.path.join(HERE, "audit_letters.py"))
    fresh = st["disk"] is not None and st["disk"] >= (st["svg"] or 0) and st["disk"] >= tool
    if fresh and cfg["sizes_own"]:
        return json.load(open(disk, encoding="utf-8")), "disk"
    r = AL.audit_page(page, do_pixels=cfg["pixels"] and not fresh)
    if fresh:                                   # proof rows that do not depend on the table
        d = json.load(open(disk, encoding="utf-8"))
        for k in ("pixels", "pixel_max", "pixel_bad", "pixel_max_fine"):
            if k in d:
                r[k] = d[k]
        return r, "rerun+disk-pixels"
    return r, "rerun"




def page_record(args):
    cfg, page = args
    L.LETTERS_SVG, L.CUTS_DIR = cfg["svg"], cfg["cuts"]
    AG._NORMS = _json(cfg["norms"]) or {"size": {}, "pair": {}}
    AG.BAND, AG.STACK = True, True
    AL._SIZES = _json(cfg["sizes"])
    st = stamp(cfg, page)
    rec = json.load(open(os.path.join(cfg["cuts"], "%03d.json" % page), encoding="utf-8"))
    runs, eid2run, word_flags = [], {}, {}
    for wid, w in rec["words"].items():
        if w.get("flags"):
            word_flags[wid] = w["flags"]
        for ri, r in enumerate(w["runs"]):
            for e in (r.get("eid") or []) + ([r["main"]] if r.get("main") else []):
                eid2run[(wid, e)] = ri
            if len(r["letters"]) < 2:
                continue
            m = r.get("model") or {}
            runs.append([wid, ri, r["text"], len(r["letters"]), r.get("flags", []), m.get("share"),
                         1 if m.get("drawn") else (2 if m.get("copied") else 0)])
    words, _ = L.read_words(page, svg_dir=cfg["svg"])
    idx2run, unsplit, skipped = {}, [], []
    word_build = None
    for w in words:
        groups = list(_LETTER_OPEN.finditer(w["inner"]))
        if not groups:
            if word_build is None:
                word_build = {x["wid"]: x for x in L.read_words(page)[0]}
            src = word_build.get(w["wid"]) or {"ligatures": []}
            multi = [g["text"] for g in src["ligatures"]
                     if len(g["text"]) > 1 and any(p["kind"] == "body" for p in g["paths"])]
            skipped.append([w["wid"], word_flags.get(w["wid"], []), multi])
            continue
        for m in groups:
            at = L.parse_attrs(m.group(1))
            run = at.get("data-run", "")
            ri = int(run) if run.isdigit() else None
            idx2run["%s|%s" % (w["wid"], at.get("data-index", ""))] = ri
            if at.get("data-unsplit") == "1":
                unsplit.append([w["wid"], ri, at.get("data-text", "")])
    notes_p = os.path.join(cfg["svg"], "%03d.notes.json" % page)
    notes = collections.Counter()
    reasons = []
    if os.path.exists(notes_p):
        for wid, v in json.load(open(notes_p, encoding="utf-8")).items():
            for x in v:
                notes[x.split(":")[0]] += 1
                if x.startswith("run-unsplit"):
                    reasons.append([wid, x.split(":", 2)[-1]])

    def run_of(wid, idx):
        return idx2run.get("%s|%s" % (wid, idx))

    # geometry (all checks on, including the two that are off by default)
    _p, gcount, gflags = AG.check_page(page)
    geom = [[f["wid"], run_of(f["wid"], f["idx"]), f["idx"], f["ch"], f["check"], f["why"],
             {k: f[k] for k in ("pair", "above", "after_idx", "run", "cov", "yfrac") if k in f}]
            for f in gflags]
    rot = [[r["wid"], int(r["run"]) if str(r["run"]).isdigit() else None, r["worst_u"], r["inversions"]]
           for r in AR.one_page(page)]
    la, la_src = _letters_audit(cfg, page, st)
    letters = []
    for wid, kind, msg in la.get("detail", []):
        m = _RX_IDX.match(msg)
        if m:
            ri = run_of(wid, m.group(1))
        else:
            b = _RX_BASE.search(msg)
            ri = eid2run.get((wid, b.group(1))) if b else None
        letters.append([wid, ri, kind, msg])
    pieces = [[r["wid"], run_of(r["wid"], r["index"]), r["index"], r["ch"], r["form"], r["pieces"]]
              for r in AP.page_rows(page)]
    _p, gl, nglyph, nmark, nwords = GL.audit_page(page)
    return {"page": page, "stamp": st, "runs": runs, "skipped": skipped, "unsplit": unsplit,
            "unsplit_reasons": reasons, "notes": dict(notes), "geom": geom, "rot": rot,
            "letters": letters, "letters_src": la_src,
            "letters_rows": {k: la.get(k, 0) for k in ("count", "ink", "pixels", "marks", "size",
                                                      "shape", "unsplit", "letters", "words")},
            "pixel_max": la.get("pixel_max_fine", la.get("pixel_max")),
            "pieces": pieces, "glyph": gl, "nglyph": nglyph, "nmark": nmark, "nwords": nwords}


def safe_jobs(jobs, per_gb=0.4, keep_gb=3.0):
    """Never fan out past what the free memory holds (a swap-thrash froze this machine before)."""
    try:
        avail = int(next(l for l in open("/proc/meminfo") if l.startswith("MemAvailable")).split()[1]) / 2 ** 20
    except Exception:
        return min(jobs, 4)
    return max(1, min(jobs, 8, int((avail - keep_gb) / per_gb)))


def collect(cfg, pages, jobs=8, log=print):
    """Per-page records for an arm, computing only the pages whose stamp changed."""
    d = os.path.join(CACHE, cfg.get("cache", cfg["name"]))
    os.makedirs(d, exist_ok=True)
    out, todo, stale = {}, [], []
    for p in pages:
        f = os.path.join(d, "%03d.json" % p)
        if os.path.exists(f):
            try:
                r = json.load(open(f, encoding="utf-8"))
                if r.get("stamp") == stamp(cfg, p):
                    out[p] = r
                    continue
                # an arm whose cut records are gone (nohand348's, deleted after 2026-11-06) cannot be
                # re-audited; its last record is used as it stands, and said so below
                if not os.path.exists(os.path.join(cfg["cuts"], "%03d.json" % p)):
                    out[p] = r
                    stale.append(p)
                    continue
            except Exception:
                pass
        todo.append(p)
    if stale:
        log("  %s: %d pages have no cut record on disk; their cached audit (stamp of %s) is used unchanged"
            % (cfg["name"], len(stale), _iso((out[stale[0]].get("stamp") or {}).get("tools"))))
    if todo:
        n = safe_jobs(jobs)
        log("  %s: auditing %d of %d pages with %d workers" % (cfg["name"], len(todo), len(pages), n))
        with ProcessPoolExecutor(n) as ex:
            for r in ex.map(page_record, [(cfg, p) for p in todo], chunksize=2):
                json.dump(r, open(os.path.join(d, "%03d.json" % r["page"]), "w", encoding="utf-8"),
                          ensure_ascii=False)
                out[r["page"]] = r
    else:
        log("  %s: all %d pages cached" % (cfg["name"], len(pages)))
    return out


# ---------------------------------------------------------------- rules -> flags
def piece_norms(recs):
    """audit_letter_pieces' norm: the dominant piece count per (letter, form), mushaf-wide."""
    by = collections.defaultdict(collections.Counter)
    for r in recs.values():
        for wid, ri, idx, ch, form, n in r["pieces"]:
            by[ch + "|" + form][n] += 1
    return {k: c.most_common(1)[0][0] for k, c in by.items()}


def split_modes(recs):
    """audit_letter_splits' modes: per family (run text, MIN_FAMILY+ runs, one letter count) and
    boundary, the MAIN mode where the share leaves an empty band of GAP. {text: {k: [lo, hi]}}."""
    fam = collections.defaultdict(list)
    for r in recs.values():
        for wid, ri, text, n, flags, share, own in r["runs"]:
            if share and len(share) >= 2:
                fam[text].append(share)
    out = {}
    for text, items in fam.items():
        if len(items) < AS.MIN_FAMILY or any(len(s) != len(items[0]) for s in items):
            continue
        for k in range(len(items[0]) - 1):
            ms = AS.modes([s[k] for s in items])
            if len(ms) >= 2:
                main = max(ms, key=lambda m: m[2])
                out.setdefault(text, {})[str(k)] = [main[0], main[1]]
    return out




STARVED_SHARE = 0.02


def judge(cfg, recs, pnorms=None, smodes=None):
    """{rule: [flag…]}, every flag {page, wid, run (None if unattributable), what}."""
    pnorms = pnorms if pnorms is not None else piece_norms(recs)
    smodes = smodes if smodes is not None else split_modes(recs)
    fl = collections.defaultdict(list)
    stacked = []
    for p, r in sorted(recs.items()):
        for wid, ri, idx, ch, check, why, extra in r["geom"]:
            fl[check].append({"page": p, "wid": wid, "run": ri, "idx": idx, "what": "%s: %s" % (ch, why)})
            if check == "stacked":
                stacked.append(dict(page=p, wid=wid, idx=idx, check=check, **extra))
        for wid, ri, worst, inv in r["rot"]:
            fl["rotation"].append({"page": p, "wid": wid, "run": ri, "what": "worst %.2fu, %d inversions" % (worst, inv)})
        for wid, ri, kind, msg in r["letters"]:
            if kind in ("marks", "size", "shape"):
                fl["letters:" + kind].append({"page": p, "wid": wid, "run": ri, "what": msg})
        for wid, ri, idx, ch, form, n in r["pieces"]:
            want = pnorms.get(ch + "|" + form)
            if want is not None and n != want:
                fl["pieces"].append({"page": p, "wid": wid, "run": ri, "idx": idx,
                                     "what": "%s %s in %d pieces, family %d" % (ch, form, n, want)})
        for wid, ri, text, n, flags, share, own in r["runs"]:
            for k, (lo, hi) in (smodes.get(text) or {}).items():
                if share and len(share) > int(k) + 1 and not (lo <= share[int(k)] <= hi):
                    fl["splits"].append({"page": p, "wid": wid, "run": ri,
                                         "what": "%s after %s: share %.3f outside %.3f-%.3f"
                                                 % (text, k, share[int(k)], lo, hi)})
    # starved: read from the cut records themselves (no audit tool carries it)
    for p in sorted(recs):
        cp = os.path.join(cfg["cuts"], "%03d.json" % p)
        if not os.path.exists(cp):          # cut records gone: the share the audit cached is all there is
            for wid, ri, text, n, flags, sh, own in recs[p]["runs"]:
                if n >= 2 and sh and min(sh) < STARVED_SHARE:
                    fl["starved"].append({"page": p, "wid": wid, "run": ri,
                                          "what": "starved None, share %s (cached; no cut record)" % sh})
            continue
        d = json.load(open(cp, encoding="utf-8"))
        for wid, w in d["words"].items():
            for ri, r in enumerate(w["runs"]):
                m = r.get("model") or {}
                sh = m.get("share") or []
                if len(r["letters"]) >= 2 and (m.get("starved") or (sh and min(sh) < STARVED_SHARE)):
                    fl["starved"].append({"page": p, "wid": wid, "run": ri,
                                          "what": "starved %s, share %s" % (m.get("starved"), sh)})
    # the judge fixes (tools/judge_fix.py, QSVG_JUDGE_FIX, default on 2026-11-15): which flags a rule
    # keeps, after every rule has run; QSVG_JUDGE_FIX=0 is the judge as it was
    if JF.any_on():
        JF_REPORT[cfg["name"]] = JF.apply(cfg, recs, fl)
    # fix_stacked's own filter and plan, on these flags rather than its stale file
    tmp =os.path.join(CACHE, cfg.get("cache", cfg["name"]), "_stacked_flags.json")
    os.makedirs(os.path.dirname(tmp), exist_ok=True)
    json.dump(stacked, open(tmp, "w", encoding="utf-8"), ensure_ascii=False)
    FS.FLAGS = tmp
    for x in FS.plan(FS.rows()):
        fl["stacked-plan"].append({"page": x["page"], "wid": x["wid"], "run": int(x["run"]),
                                   "what": "%s swap %s" % (x["pair"], x["li"])})
    return dict(fl), pnorms, smodes


# ---------------------------------------------------------------- summary
def summarise(cfg, recs, flags):
    runs = {(p, w, ri): (text, n, flags_, own)
            for p, r in recs.items() for w, ri, text, n, flags_, share, own in r["runs"]}
    S = {"arm": cfg["name"], "pages": len(recs), "multi_runs": len(runs)}
    # coverage
    unsplit = {(p, w, ri) for p, r in recs.items() for w, ri, t in r["unsplit"]}
    S["unsplit_runs"] = len(unsplit & set(runs))
    S["unsplit_groups"] = sum(len(r["unsplit"]) for r in recs.values())
    S["unsplit_reasons"] = collections.Counter(
        re.sub(r":\d+$", "", why) for r in recs.values() for w, why in r["unsplit_reasons"]).most_common()
    sk = [(p, w, f, m) for p, r in recs.items() for w, f, m in r["skipped"]]
    S["skipped_words"] = len(sk)
    S["skipped_multi_runs"] = sum(len(m) for _p, _w, _f, m in sk)
    S["skipped_by_flag"] = collections.Counter(
        "+".join(sorted({x.split(":")[0] for x in f})) or "(none)" for _p, _w, f, _m in sk).most_common()
    rf = collections.Counter()
    for (text, n, f, own) in runs.values():
        for x in f:
            fam = ":".join(x.split(":")[:2]) if x.startswith("cut-failed") else x.split(":")[0]
            rf[(fam, not x.startswith(SOFT_FLAGS))] += 1
    S["run_flags"] = [[f, b, c] for (f, b), c in rf.most_common()]
    S["owned_runs"] = collections.Counter({1: "hand-drawn", 2: "family-copied", 0: "model"}[o]
                                          for (_t, _n, _f, o) in runs.values())
    total = S["multi_runs"] + S["skipped_multi_runs"]
    S["split_runs"] = S["multi_runs"] - S["unsplit_runs"]
    S["coverage"] = [S["split_runs"], total]
    S["letters_proof"] = {k: sum(r["letters_rows"].get(k, 0) for r in recs.values())
                          for k in ("count", "ink", "pixels", "unsplit", "letters", "words")}
    S["letters_proof"]["pages_failing"] = sum(
        1 for r in recs.values() if r["letters_rows"].get("count") or r["letters_rows"].get("ink")
        or r["letters_rows"].get("pixels"))
    S["letters_src"] = collections.Counter(r["letters_src"] for r in recs.values())
    gl = collections.Counter()
    for r in recs.values():
        gl.update(r["glyph"])
    S["glyph_link"] = dict(gl)
    S["glyphs"], S["marks_text"] = sum(r["nglyph"] for r in recs.values()), sum(r["nmark"] for r in recs.values())
    S["emit_notes"] = dict(sum((collections.Counter(r["notes"]) for r in recs.values()), collections.Counter()))
    # accuracy, per rule
    rows = {}
    for rule, tool, cls, why in RULES:
        fs = flags.get(rule, [])
        rr = {(f["page"], f["wid"], f["run"]) for f in fs if (f["page"], f["wid"], f["run"]) in runs}
        rows[rule] = {"tool": tool, "class": cls, "why": why, "flags": len(fs),
                      "words": len({(f["page"], f["wid"]) for f in fs}), "runs": len(rr)}
    S["rules"] = rows
    per_run = collections.defaultdict(set)
    for rule, fs in flags.items():
        if CLASS.get(rule) in UNION_CLASSES:
            for f in fs:
                k = (f["page"], f["wid"], f["run"])
                if k in runs:
                    per_run[k].add(rule)
    S["union"] = {"runs": len(per_run), "words": len({k[:2] for k in per_run}),
                  "of_runs": S["multi_runs"], "of_split_runs": S["split_runs"]}
    no_band = {k: v - {"mark-band"} for k, v in per_run.items() if v - {"mark-band"}}
    S["union_default_on"] = {"runs": len(no_band), "words": len({k[:2] for k in no_band})}
    S["union_proof"] = len({k for k, v in per_run.items() if any(CLASS[x] == PROOF for x in v)})
    inst = collections.Counter(t for (t, n, f, o) in runs.values())
    fam = collections.Counter(runs[k][0] for k in per_run)
    S["families"] = [[t, c, inst[t]] for t, c in fam.most_common(30)]
    S["flagged_runs"] = sorted([k[0], k[1], k[2], runs[k][0], sorted(v)] for k, v in per_run.items())
    if SD.ON:                       # review item 1 (2026-10-20): rows that read the DRAWN ink; additive
        drawn, chk = SD.drawn_provenance(cfg, sorted(recs))
        _DRAWN[cfg["name"]] = drawn
        c = collections.Counter(drawn[k] for k in runs if k in drawn)
        S["drawn"] = {"classes": dict(c), "ink": dict(SD.ink_totals(c)), "checks": dict(chk),
                      "missing": len(set(runs) - set(drawn)), "realisation": SD.realisation(c)}
        S["skipped"] = SD.skipped(cfg, sorted(recs))
    return S


_DRAWN = {}


def fmt_n(x):
    return "{:,}".format(x)


def pct(a, b):
    return "%.2f%%" % (100.0 * a / b) if b else "-"


def print_board(cfg, S, others=()):
    print("\n=== %s arm: %d pages ===" % (cfg["name"], S["pages"]))
    print("COVERAGE")
    print("  multi-letter runs in the cut records      %s" % fmt_n(S["multi_runs"]))
    print("  words left whole (no letter groups)       %s words, %s multi-letter runs in them; by word flag: %s"
          % (fmt_n(S["skipped_words"]), fmt_n(S["skipped_multi_runs"]),
             ", ".join("%s %d" % (k, v) for k, v in S["skipped_by_flag"])))
    print("  runs emitted data-unsplit                 %s  (%s)" % (
        fmt_n(S["unsplit_runs"]), ", ".join("%s %d" % (k, v) for k, v in S["unsplit_reasons"])))
    print("  run flags in the cut records              %s" % ", ".join(
        "%s%s %d" % (f, "" if b else " (soft)", c) for f, b, c in S["run_flags"]))
    a, b = S["coverage"]
    print("  SPLIT: %s of %s multi-letter runs = %s" % (fmt_n(a), fmt_n(b), pct(a, b)))
    lp = S["letters_proof"]
    print("  audit_letters proof rows: count %d  ink %d  pixels %d  (pages failing %d; sources %s)"
          % (lp["count"], lp["ink"], lp["pixels"], lp["pages_failing"], dict(S["letters_src"])))
    g = S["glyph_link"]
    print("  glyph-link: no ink %s | joined (sharing) %s | drawn as mark %s  of %s glyphs; marks unlinked %s of %s;"
          " ink with no character %s" % (
              fmt_n(g.get("glyph-without-ink", 0)), fmt_n(g.get("glyph-sharing-ink", 0)),
              fmt_n(g.get("glyph-drawn-as-a-mark", 0)), fmt_n(S["glyphs"]),
              fmt_n(g.get("mark-without-ink", 0)), fmt_n(S["marks_text"]),
              fmt_n(g.get("ink-without-a-glyph", 0))))
    print("ACCURACY (flags / words / multi-letter runs)%s" % ("".join("   %-18s" % o["arm"] for o in others)))
    for rule, tool, cls, why in RULES:
        r = S["rules"][rule]
        extra = "".join("   %6s/%6s/%6s" % (fmt_n(o["rules"][rule]["flags"]), fmt_n(o["rules"][rule]["words"]),
                                              fmt_n(o["rules"][rule]["runs"])) for o in others)
        print("  %-14s %-16s %7s %7s %7s%s" % (rule, cls, fmt_n(r["flags"]), fmt_n(r["words"]),
                                               fmt_n(r["runs"]), extra))
    u = S["union"]
    print("  UNION proof+wrong-ink: %s runs (%s of %s multi-letter runs), %s words; without mark-band %s runs;"
          " proof only %s runs" % (fmt_n(u["runs"]), pct(u["runs"], u["of_runs"]), fmt_n(u["of_runs"]),
                                   fmt_n(u["words"]), fmt_n(S["union_default_on"]["runs"]), fmt_n(S["union_proof"])))
    print("  top families (flagged runs / instances): " + ", ".join(
        "%s %d/%d" % (t, c, n) for t, c, n in S["families"]))
    SD.print_drawn(S)
    SD.print_skipped(S)


# ---------------------------------------------------------------- the judge
# Abdullah's accuracy target is judged BY THE RULES, so a rule only counts while it is silent on
# his own correct cuts. That is decided here, per arm, by calibration -- never by a list.
#
#   correct cut   an owned run (letters_hand_cuts.jsonl `owned`; 348 records on 2026-10-07) whose emitted ink in THIS arm has every letter at IoU >= 0.9 against
#                 his ownership. In an arm that applies his cut, that is his cut as emitted.
#   two truths    his ownership AS SAVED, and the same ownership RELABELLED by the chain
#                 (exp_audit_vs_truth.chain): the cut page names pieces rightmost-first, which
#                 in a stacked pair can put the page's naming over his chords. Every row below
#                 is given under both; a two-piece solid is unsettled and keeps its saved naming.
#   admitted      a proof or wrong-ink rule that fires on at most 1 in 100 of the correct cuts
#                 and flags at least one wrong-ink run (zero false alarms until 2026-10-07).
#   stacked       the geometry audit's own `stacked` census: on this arm's ink for the
#                 calibration and the mushaf; on HIS ownership for the recall side, where the
#                 arm is the model's and his geometry is the truth.
#   recall        on arm RECALL_ARM (the same runs cut by the model alone); wrong ink = a letter
#                 below IoU 0.5 against the truth in question.
#
# The admitted set is chosen on the same cuts it is then scored on, which the output says.
#
# THE JUDGE'S DEFINITION is FIXED, so "accuracy by the judge" means the same thing on every arm.
# Calibrated 2026-10-07 (.cache/reports/p5_judge.md) on his 348 owned records, names settled
# (chain and saved truth agree on every one): 344 are correct cuts in the default build (every
# letter IoU >= 0.9; 33 stacked), and arm `nohand348` (ft14, hand cuts and all copies off, CPU,
# all 249 pages of the 348 records) holds 61 wrong-ink runs (a letter IoU < 0.5; 11 stacked).
# Admitted = false alarms on the 344 at most 1 in 100 (<= 3) AND recall >= 1:
#   rule          FA/344  recall/61       rule          FA/344  recall/61
#   dot-side         0       3            nodes            3      26
#   mark-orphan      3      25            letters:size     1      24
#   swallowed        3      24            pieces           3      12
#   reversal         3      13            chain            0       7
#   size             1      38            starved          0       2
# Union: 16 of 344 correct cuts flagged (4.7%), recall 53/61 (10 of 11 stacked), 6,653 of
# 89,844 default runs. Not admitted: rotation 21 FA (all stacked: centres of a nested pair),
# letters:marks 21 (the text's mark expectation, not body ink), mark-band 45, splits 4 (share
# modes learned from the build's own population). ragged (2/33) and letters:shape (1/3) pass
# the numbers but are boundary priors -- how a cut was made, not whose ink -- so they stay out.
JUDGE_RULES = ("dot-side", "mark-orphan", "swallowed", "reversal", "size", "nodes", "letters:size",
               "pieces", "chain", "starved")
JUDGE_CALIBRATED = "2026-10-07"
# JUDGE V3 (2026-10-08): a SECOND calibration, on his eye. Abdullah judged flagged runs by eye
# (docs/defects/volunteers/cut_verdicts.jsonl: 71 lines, 70 runs, the last verdict of a run counts).
# On runs that apply HIS cut (prov "his cut") he said 37 right, 8 wrong, 1 unsure. A rule that fires
# on a run he calls right is a false alarm there; its precision is wrong / (right + wrong) over the
# his-cut runs it fired on. A rule of the 10 is DROPPED when that precision is under 0.5; a rule
# that fired on none of them keeps its place (no evidence against it). Measured 2026-10-08:
#   rule          right wrong  precision          rule          right wrong  precision
#   pieces          11    4      0.27  DROP       letters:size     1    2      0.67
#   nodes            8    3      0.27  DROP       size             1    2      0.67
#   mark-orphan      7    1      0.12  DROP       chain            0    1      1.00
#   reversal         7    1      0.12  DROP       dot-side, starved: fired on no his-cut verdict
#   swallowed        4    2      0.33  DROP
# On the 24 model-cut runs he judged, all 24 were wrong (no rule can be refuted there).
# Small numbers: every precision above rests on 1 to 15 runs. JUDGE_RULES stays as the
# "10-rule union" row for continuity; judge v3 is printed beside it whenever the verdict file
# exists (or --judge-v3), and the precision is re-measured from that file on every run so a
# drift from the fixed set below is said out loud.
JUDGE_V3_RULES = ("dot-side", "size", "letters:size", "chain", "starved")
JUDGE_V3_CALIBRATED = "2026-10-08"
JUDGE_V3_MIN_PRECISION = 0.5
VERDICTS = os.environ.get("QSVG_JUDGE_VERDICTS",
                          os.path.join(L.ROOT, "docs", "defects", "volunteers", "cut_verdicts.jsonl"))


def verdict_calibration(path=None):
    """Per rule of JUDGE_RULES: [right, wrong] on his-cut runs he judged by eye; None without a file."""
    path = path or VERDICTS
    if not os.path.exists(path):
        return None
    last = {}
    for line in open(path, encoding="utf-8"):
        if line.strip():
            v = json.loads(line)
            last[(v["page"], v["wid"], v["run"])] = v
    out = {r: [0, 0] for r in JUDGE_RULES}
    for v in last.values():
        if v.get("prov") == "his cut" and v.get("verdict") in ("right", "wrong"):
            for r in v.get("rules", ()):
                if r in out:
                    out[r][v["verdict"] == "wrong"] += 1
    return {"file": path, "runs": len(last),
            "his": dict(collections.Counter(v["verdict"] for v in last.values() if v.get("prov") == "his cut")),
            "model": dict(collections.Counter(v["verdict"] for v in last.values() if v.get("prov") != "his cut")),
            "rules": out}


def _v3_measured(vc):
    """The rules the file says to keep now: precision >= JUDGE_V3_MIN_PRECISION, or never fired."""
    return [r for r in JUDGE_RULES
            if not sum(vc["rules"][r]) or vc["rules"][r][1] / sum(vc["rules"][r]) >= JUDGE_V3_MIN_PRECISION]
RECALL_ARM = "nohand348"
TIER_A = ("letters:size", "reversal", "rotation", "dot-side")
TIER_B = TIER_A + ("size", "swallowed", "mark-orphan")
CLEAN, WRONG_INK = 0.9, 0.5
# The chain's naming is THE truth wherever the chain decides it (Abdullah, 2026-10-05: the tall
# stroke is the ل, the upper hook the ي/ت; his other stacked cuts carry the cut page's default).
# "saved" is kept beside it for the record.
TRUTHS = (("chain", "iou_relab", "pairs_relab"), ("saved", "iou", "pairs"))


def _xt():
    """tools/exp_audit_vs_truth, imported without letting it re-tag this process."""
    keep = {k: os.environ.get(k) for k in ("QSVG_LETTERS_TAG", "QSVG_FAMCOPY")}
    from tools import exp_audit_vs_truth as XT
    for k, v in keep.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    return XT


# Which truth each side reads (2026-10-07). The ARM side (correct cuts, false alarms, the
# hand-regression row) reads his CURRENT owned records: the 251-record snapshot made it report
# runs he had since re-cut as regressions (p76 لحسا, p136 لحق, p556 لحمد, re-cut 2026-10-05
# 17:21). The RECALL side keeps the snapshot `exp_audit_vs_truth.TRUTH` (written by its
# `build`, 2026-10-05 14:24, 251 records), because arm `nohand` was cut only for those runs'
# pages; scoring it on newer records would read pages it never built. Since 2026-10-07 the recall
# arm is `nohand348`, built for the pages of all 348 records, so both sides read the CURRENT file.
def _truth_path(side):
    XT = _xt()
    return XT.HAND if side == "current" else XT.TRUTH


def truth_geometry(log=print, side="current"):
    """exp_audit_vs_truth.truth_geometry, cached on the truth file and the tool."""
    XT = _xt()
    tp = _truth_path(side)
    truth = [r for r in (json.loads(l) for l in open(tp, encoding="utf-8") if l.strip()) if r.get("owned")]
    # the latest record of a run wins, as in the cut, the emit and the freeze (2026-10-31: the two renamed لى records of
    # cut-v14 were scored as well as the records they replace, and the replaced ones read as regressions)
    last = {}
    for r in truth:
        last[(r.get("page"), r.get("wid"), r.get("text"))] = r
    truth = list(last.values())
    st = [tp, _mtime(tp), _mtime(os.path.join(HERE, "exp_audit_vs_truth.py")),
          _mtime(os.path.join(HERE, "letter_chain.py"))]
    f = os.path.join(CACHE, "truth_geometry-%s.json" % side)
    got = json.load(open(f, encoding="utf-8")) if os.path.exists(f) else {}
    if got.get("stamp") != st:
        log("  measuring his %d owned runs: chain and pairs, on his ownership" % len(truth))
        got = {"stamp": st, "runs": [[p, w, t, v] for (p, w, t), v in XT.truth_geometry(truth).items()]}
        json.dump(got, open(f, "w", encoding="utf-8"), ensure_ascii=False)
    return truth, {(p, w, t): v for p, w, t, v in got["runs"]}


def calibration(cfg, log=print, side="current"):
    """Per owned run: this arm's emitted ink against his ownership, saved and relabelled."""
    XT = _xt()
    truth, tg = truth_geometry(log, side)
    # An arm built for a page subset (nohand348: the pages of the 348 records of 2026-10-07) is
    # scored only on the records whose page it built; his later records are not in it. Said aloud.
    have = [r for r in truth if os.path.exists(os.path.join(cfg["svg"], "%03d.svg" % r["page"]))]
    if len(have) < len(truth):
        log("  %s: %d of %d owned runs are on pages this arm did not build; scored on %d"
            % (cfg["name"], len(truth) - len(have), len(truth), len(have)))
        truth = have
    pages = sorted({r["page"] for r in truth})
    d = os.path.join(CACHE, cfg["name"])
    os.makedirs(d, exist_ok=True)
    st = {"truth": [_truth_path(side), _mtime(_truth_path(side))], "tool": [_mtime(os.path.join(HERE, "exp_audit_vs_truth.py")),
                                              _mtime(os.path.join(HERE, "letter_chain.py"))],
          "svg": [_mtime(os.path.join(cfg["svg"], "%03d.svg" % p)) for p in pages]}
    f = os.path.join(d, "calib_iou-%s.json" % side)
    got = json.load(open(f, encoding="utf-8")) if os.path.exists(f) else {}
    if got.get("stamp") != st:
        log("  %s: scoring %d owned runs against its emitted ink" % (cfg["name"], len(truth)))
        got = {"stamp": st, "rows": XT.score_emitted(truth, cfg["svg"], tg)}
        json.dump(got, open(f, "w", encoding="utf-8"), ensure_ascii=False)
    return got["rows"], tg


def _by_run(flags):
    out = collections.defaultdict(set)
    for rule, fs in flags.items():
        for f in fs:
            out[(f["page"], f["wid"], f["run"])].add(rule)
    return out


def judge_section(cfg, recs, flags, S, board, jobs=8, log=print, v3=False):
    rows, tg = calibration(cfg, log, "current")
    nrows, ntg = calibration(arm(RECALL_ARM), log, "current")
    arm_runs = _by_run(flags)
    arm_stacked = {k for k, v in arm_runs.items() if "stacked" in v}
    ncfg = arm(RECALL_ARM)
    npages = sorted({r["page"] for r in nrows})
    nrecs = collect(ncfg, npages, jobs, log)
    nflags, _pn, _sm = judge(ncfg, nrecs, pnorms=board["piece_norms"], smodes=board["split_modes"])
    nb = _by_run(nflags)
    runs = {(p, w, ri) for p, r in recs.items() for w, ri, *_ in r["runs"]}
    key = lambda r: (r["page"], r["wid"], r["run"])                           # noqa: E731
    tkey = lambda r: (r["page"], r["wid"], r["text"])                         # noqa: E731
    arm_st = lambda r: key(r) in arm_stacked                                  # noqa: E731
    scored = [r for r in rows if r["status"] == "scored"]
    nscored = [r for r in nrows if r["status"] == "scored"]
    J = {"arm": cfg["name"], "scored": len(scored), "status": dict(collections.Counter(r["status"] for r in rows)),
         "chain": dict(collections.Counter((tg.get(tkey(r)) or {}).get("chain", {}).get("status") for r in rows)),
         "relabelled": [[r["page"], r["wid"], r["text"]] for r in rows
                        if (tg.get(tkey(r)) or {}).get("chain", {}).get("status") == "relabelled"],
         # two-piece solids: the chain cannot settle them. `default` = the saved naming names the
         # piece that reaches further right first, as the cut page's default would.
         "unsettled": [[k[0], k[1], k[2], "".join(k[2][i] for i in s_["labels"] if i < len(k[2])),
                        s_.get("rightmost") == min(s_["labels"])]
                       for k, g in sorted(tg.items()) for s_ in g["chain"]["solids"]
                       if s_["status"] == "unsettled-2"],
         "truths": {}}
    for tname, ik, pk in TRUTHS:
        his_st = lambda r: any(x["stacked"] for x in (tg.get(tkey(r)) or {}).get(pk, []))  # noqa: E731
        his_stn = lambda r: any(x["stacked"] for x in (ntg.get(tkey(r)) or {}).get(pk, []))  # noqa: E731
        clean = [r for r in scored if min(r[ik]) >= CLEAN]
        wrong = [r for r in nscored if min(r[ik]) < WRONG_INK]
        T = {"clean": len(clean), "clean_stacked": sum(1 for r in clean if arm_st(r)),
             "clean_stacked_his": sum(1 for r in clean if his_st(r)),
             "wrong_nohand": len(wrong), "wrong_nohand_stacked": sum(1 for r in wrong if his_stn(r)),
             "rules": {}}
        admitted = []
        for rule, _tool, cls, _why in RULES:
            fa = [r for r in clean if rule in arm_runs.get(key(r), ())]
            rc = [r for r in wrong if rule in nb.get(key(r), ())]
            fl = {k for k in arm_runs if rule in arm_runs[k] and k in runs}
            verdict = "-"
            if cls in UNION_CLASSES and not fl and not any(rule in v for v in nb.values()):
                verdict = "not run"            # a rule that fired nowhere (its switch is off) proves nothing
            elif cls in UNION_CLASSES:
                # the definition's criterion (2026-10-07): at most 1 in 100 correct cuts, and it
                # catches at least one wrong run
                ok = len(fa) <= len(clean) // 100 and rc
                verdict = "ADMITTED" if ok else "NOT ADMITTED"
                if ok:
                    admitted.append(rule)
            T["rules"][rule] = {
                "class": cls, "verdict": verdict,
                "fa": [len(fa), sum(1 for r in fa if arm_st(r)), sum(1 for r in fa if not arm_st(r))],
                "fa_runs": [[r["page"], r["wid"], r["text"], arm_st(r)] for r in fa],
                "recall": [len(rc), sum(1 for r in rc if his_stn(r)), sum(1 for r in rc if not his_stn(r))],
                "mushaf": [len(fl), len(fl & arm_stacked), len(fl - arm_stacked)]}
        union = {k for k in runs if any(x in arm_runs.get(k, ()) for x in admitted)}
        T["admitted"] = admitted
        T["union"] = {"runs": len(union), "stacked": len(union & arm_stacked), "of": S["split_runs"]}
        T["union_recall"] = [sum(1 for r in wrong if any(x in nb.get(key(r), ()) for x in admitted)),
                             sum(1 for r in wrong if his_stn(r) and any(x in nb.get(key(r), ()) for x in admitted))]
        for name, tier in (("tier A", TIER_A), ("tier A+B", TIER_B)):
            T[name] = {"fa": [sum(1 for r in clean if arm_runs.get(key(r), set()) & set(tier)),
                              sum(1 for r in clean if arm_st(r) and arm_runs.get(key(r), set()) & set(tier))],
                       "recall": [sum(1 for r in wrong if nb.get(key(r), set()) & set(tier)), len(wrong)]}
        T["hand_regression"] = [[r["page"], r["wid"], r["text"], r[ik], r.get("chain"), r.get("chain_emitted")]
                                for r in scored if min(r[ik]) < WRONG_INK]
        J["truths"][tname] = T
    # the FIXED judge (JUDGE_RULES), comparable across arms; the per-arm `admitted` above is the
    # diagnostic that says whether the calibration still holds on this arm
    T = J["truths"]["chain"]
    clean = [r for r in scored if min(r["iou_relab"]) >= CLEAN]
    wrong = [r for r in nscored if min(r["iou_relab"]) < WRONG_INK]
    union = {k for k in runs if any(x in arm_runs.get(k, ()) for x in JUDGE_RULES)}
    prov = collections.Counter()
    for p in sorted({k[0] for k in union}):
        d = json.load(open(os.path.join(cfg["cuts"], "%03d.json" % p), encoding="utf-8"))
        for wid, w in d["words"].items():
            for ri, r in enumerate(w["runs"]):
                if (p, wid, ri) in union:
                    m = r.get("model") or {}
                    c = m.get("copied")
                    prov["his cut" if m.get("drawn") else
                         ("copy:%s" % (c.get("level") if isinstance(c, dict) else c) if c else "model")] += 1
    J["fixed"] = {"rules": list(JUDGE_RULES), "calibrated": JUDGE_CALIBRATED, "recall_arm": RECALL_ARM,
                  "runs": len(union), "of": S["split_runs"], "provenance": dict(prov),
                  "fa": [sum(1 for r in clean if arm_runs.get(key(r), set()) & set(JUDGE_RULES)), len(clean)],
                  "recall": [sum(1 for r in wrong if nb.get(key(r), set()) & set(JUDGE_RULES)), len(wrong)]}
    if v3:
        vc = verdict_calibration()
        u3 = {k for k in runs if any(x in arm_runs.get(k, ()) for x in JUDGE_V3_RULES)}
        p3 = collections.Counter()
        for p in sorted({k[0] for k in u3}):
            d = json.load(open(os.path.join(cfg["cuts"], "%03d.json" % p), encoding="utf-8"))
            for wid, w in d["words"].items():
                for ri, r in enumerate(w["runs"]):
                    if (p, wid, ri) in u3:
                        m = r.get("model") or {}
                        c = m.get("copied")
                        p3["his cut" if m.get("drawn") else
                           ("copy:%s" % (c.get("level") if isinstance(c, dict) else c) if c else "model")] += 1
        J["v3"] = {"rules": list(JUDGE_V3_RULES), "calibrated": JUDGE_V3_CALIBRATED,
                   "min_precision": JUDGE_V3_MIN_PRECISION, "verdicts": vc,
                   "measured_keep": _v3_measured(vc) if vc else None,
                   "runs": len(u3), "of": S["split_runs"], "provenance": dict(p3),
                   "fa": [sum(1 for r in clean if arm_runs.get(key(r), set()) & set(JUDGE_V3_RULES)), len(clean)],
                   "recall": [sum(1 for r in wrong if nb.get(key(r), set()) & set(JUDGE_V3_RULES)), len(wrong)]}
    if SD.ON and cfg["name"] in _DRAWN:
        dr = _DRAWN[cfg["name"]]
        J["fixed"]["drawn"] = dict(SD.by_drawn(union, dr))
        if v3:
            J["v3"]["drawn"] = dict(SD.by_drawn(u3, dr))
        J["hand_live"], J["wrong_ink_his"] = SD.his_rows(cfg, os.path.join(CACHE, cfg["name"]), log)
    J["judge_fix"] = {"state": JF.state(), "arm": JF_REPORT.get(cfg["name"]), "recall_arm": JF_REPORT.get(RECALL_ARM)}
    return J


def print_judge(J):
    def fr(c, n):
        return "%d/%d" % (c, n)
    s, r_ = J["truths"]["chain"], J["truths"]["saved"]
    print("\nJUDGE (%s arm). Truth = his ownership named by the CHAIN | as saved (for the record)" % J["arm"])
    print("  chain verdict on his saved naming: %s; relabelled runs %d"
          % (", ".join("%s %d" % kv for kv in sorted(J["chain"].items(), key=str)), len(J["relabelled"])))
    for tn, T in (("chain", s), ("saved", r_)):
        print("  [%s] correct cuts here (every letter IoU >= %.1f in this arm): %d of %d scored, %d stacked"
              " (census on this arm's ink; %d on his ownership); recall base %d wrong-ink runs in arm nohand,"
              " %d stacked on his ownership" % (tn, CLEAN, T["clean"], J["scored"], T["clean_stacked"],
                                                T["clean_stacked_his"], T["wrong_nohand"], T["wrong_nohand_stacked"]))
    print("  %-14s %-15s %-25s %-29s %s" % ("rule", "class", "false alarms st+not", "recall all (st)",
                                             "mushaf runs (st/not)"))
    print("  %-14s %-15s %-25s %-29s" % ("", "", "chain | saved", "chain | saved"))
    for rule, _t, cls, _w in RULES:
        a, b = s["rules"][rule], r_["rules"][rule]
        m = a["mushaf"]
        print("  %-14s %-15s %-25s %-29s %s (%s/%s)  %s" % (
            rule, cls, "%d+%d | %d+%d" % (a["fa"][1], a["fa"][2], b["fa"][1], b["fa"][2]),
            "%s (%d) | %s (%d)" % (fr(a["recall"][0], s["wrong_nohand"]), a["recall"][1],
                                   fr(b["recall"][0], r_["wrong_nohand"]), b["recall"][1]),
            fmt_n(m[0]), fmt_n(m[1]), fmt_n(m[2]),
            "" if a["verdict"] == "-" else "%s | %s" % (a["verdict"], b["verdict"])))
    for name in ("tier A", "tier A+B"):
        print("  %-8s false alarms %d (%d stacked) | %d (%d stacked); recall %s | %s" % (
            name, s[name]["fa"][0], s[name]["fa"][1], r_[name]["fa"][0], r_[name]["fa"][1],
            fr(*s[name]["recall"]), fr(*r_[name]["recall"])))
    for tn, T in (("chain", s), ("saved", r_)):
        u = T["union"]
        print("  [%s] ADMITTED: %s" % (tn, ", ".join(T["admitted"]) or "none"))
        print("  [%s] JUDGE union: %s of %s split runs flagged (%s stacked) -> accuracy by the judge %s;"
              " its recall on nohand %s (%d stacked)" % (
                  tn, fmt_n(u["runs"]), fmt_n(u["of"]), fmt_n(u["stacked"]), pct(u["of"] - u["runs"], u["of"]),
                  fr(T["union_recall"][0], T["wrong_nohand"]), T["union_recall"][1]))
    print("  CAUTION: the admitted set was chosen on the same %d owned cuts it is scored on; recall"
          " and silence are in-sample." % J["scored"])
    F = J["fixed"]
    print("  JUDGE (fixed set, calibrated %s): %s of %s split runs flagged -> ACCURACY BY THE JUDGE %s;"
          " recall on %s %d/%d; false alarms on this arm's correct cuts %d/%d; by provenance %s" % (
              F["calibrated"], fmt_n(F["runs"]), fmt_n(F["of"]), pct(F["of"] - F["runs"], F["of"]),
              F["recall_arm"], F["recall"][0], F["recall"][1], F["fa"][0], F["fa"][1],
              ", ".join("%s %d" % kv for kv in sorted(F["provenance"].items(), key=lambda kv: -kv[1]))))
    print("    rules: %s" % ", ".join(F["rules"]))
    if "v3" in J:
        V = J["v3"]
        print("  JUDGE V3 (calibrated %s on his eye: a rule of the 10 stays while wrong/(right+wrong) >= %.1f on"
              " his-cut verdicts): %s of %s split runs flagged -> ACCURACY BY JUDGE V3 %s; recall on %s %d/%d;"
              " false alarms on this arm's correct cuts %d/%d; by provenance %s" % (
                  V["calibrated"], V["min_precision"], fmt_n(V["runs"]), fmt_n(V["of"]),
                  pct(V["of"] - V["runs"], V["of"]), F["recall_arm"], V["recall"][0], V["recall"][1],
                  V["fa"][0], V["fa"][1],
                  ", ".join("%s %d" % kv for kv in sorted(V["provenance"].items(), key=lambda kv: -kv[1]))))
        print("    rules: %s" % ", ".join(V["rules"]))
        vc = V["verdicts"]
        if vc:
            print("    his verdicts (%s, %d runs): his cut %s; model %s" % (
                vc["file"], vc["runs"], vc["his"], vc["model"]))
            for r in JUDGE_RULES:
                a, b = vc["rules"][r]
                print("    %-14s right %2d wrong %2d  precision %s  %s" % (
                    r, a, b, "%.2f" % (b / (a + b)) if a + b else "  - ", "kept" if r in V["rules"] else "dropped"))
            if V["measured_keep"] != list(JUDGE_V3_RULES):
                print("    NOTE: the verdict file now keeps %s, not the fixed set; re-calibrate judge v3"
                      % ", ".join(V["measured_keep"]))
    SD.print_judge_drawn(J)
    jf = J.get("judge_fix") or {}
    print("  JUDGE FIXES (tools/judge_fix.py; QSVG_JUDGE_FIX=0 is the judge without them): on %s; off %s; "
          "flags before->after on this arm: %s" % (
              ", ".join(k for k, v in (jf.get("state") or {}).items() if v) or "none",
              ", ".join(k for k, v in (jf.get("state") or {}).items() if not v) or "none",
              "; ".join("%s %s" % (r, "->".join(map(str, ba))) for x in (jf.get("arm") or {}).values()
                        for r, ba in x.items()) or "-"))
    un = J["unsettled"]
    dflt = collections.Counter(x[3] for x in un if x[4])
    print("UNSETTLED (two-piece solids, saved naming kept): %d; %d name the further-right piece first, as the"
          " cut page's default would (%s); %d do not, so the naming was chosen: %s" % (
              len(un), sum(dflt.values()), ", ".join("%s %d" % kv for kv in dflt.most_common()),
              sum(1 for x in un if not x[4]), "; ".join("p%d %s %s" % (x[0], x[1], x[2]) for x in un if not x[4])))
    for tn, T in (("chain", s), ("saved", r_)):
        hr = T["hand_regression"]
        print("HAND-REGRESSION [%s]: %d owned runs hold wrong ink in this arm (a letter IoU < %.1f); status %s"
              % (tn, len(hr), WRONG_INK, J["status"]))
        for p, w, t, i, ch, che in hr:
            print("  p%-4d %-11s %-8s %-30s chain(saved) %-12s chain(emitted) %s"
                  % (p, w, t, " ".join("%.2f" % v for v in i), ch, che))
    SD.print_his(J)


def build_info(cfg):
    import glob
    cuts = sorted(glob.glob(os.path.join(cfg["cuts"], "[0-9][0-9][0-9].json")))
    svgs = sorted(glob.glob(os.path.join(cfg["svg"], "[0-9][0-9][0-9].svg")))
    models = collections.Counter(json.load(open(f, encoding="utf-8")).get("model") for f in cuts)
    ct, st = [os.path.getmtime(f) for f in cuts], [os.path.getmtime(f) for f in svgs]
    return {"models": dict(models), "cuts_dir": os.path.realpath(cfg["cuts"]),
            "cuts_mtime": [_iso(min(ct)), _iso(max(ct))] if ct else None,
            "svg_mtime": [_iso(min(st)), _iso(max(st))] if st else None,
            "norms": [cfg["norms"], _iso(_mtime(cfg["norms"])), cfg["norms_own"]],
            "sizes": [cfg["sizes"], _iso(_mtime(cfg["sizes"])), cfg["sizes_own"]]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arms", default="default")
    ap.add_argument("--first", type=int, default=1)
    ap.add_argument("--last", type=int, default=604)
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--arm", help="one arm (a name above or any QSVG_LETTERS_TAG), alone; writes "
                                  "docs/defects/scoreboard-<arm>.json unless --out is given")
    ap.add_argument("--no-judge", action="store_true", help="skip the JUDGE and HAND-REGRESSION rows")
    ap.add_argument("--judge-v3", action="store_true", help="print judge v3 even without the verdict file "
                    "(it is printed whenever %s exists; QSVG_JUDGE_VERDICTS points elsewhere)" % VERDICTS)
    ap.add_argument("--out")
    a = ap.parse_args()
    pages = list(range(a.first, a.last + 1))
    names = [a.arm] if a.arm else a.arms.split(",")
    if not a.out:
        base = OUT if names == ["default"] or not a.arm else OUT.replace(".json", "-%s.json" % a.arm)
        a.out = base.replace(".json", "%s.json" % SUFFIX)
    out = {"made": datetime.datetime.now().isoformat(timespec="seconds"), "pages": [pages[0], pages[-1]],
           "rules": [{"rule": r, "tool": t, "class": c, "why": w} for r, t, c, w in RULES], "arms": {}}
    sums = {}
    dflt = None
    flags_of = {}
    for name in names:
        cfg = arm(name)
        info = build_info(cfg)
        print("%s: model %s | cuts %s (%s) | svg %s | norms %s%s | sizes %s%s" % (
            name, info["models"], info["cuts_mtime"], info["cuts_dir"], info["svg_mtime"],
            os.path.basename(cfg["norms"] or "-"), "" if cfg["norms_own"] else " (UNTAGGED, not its own)",
            os.path.basename(cfg["sizes"] or "-"), "" if cfg["sizes_own"] else " (UNTAGGED, not its own)"))
        recs = collect(cfg, pages, a.jobs)
        flags, pn, sm = judge(cfg, recs)
        S = summarise(cfg, recs, flags)
        S["build"] = info
        if name == "default":
            S["piece_norms"], S["split_modes"] = pn, sm
            dflt = (cfg, S)
        sums[name] = S
        out["arms"][name] = S
        flags_of[name] = (cfg, recs, flags)
    if dflt:
        print_board(dflt[0], dflt[1], [sums[n] for n in names if n != "default"])
    else:
        for n in names:
            print_board(arm(n), sums[n])
    if not a.no_judge and (a.first, a.last) == (1, 604):
        board = sums["default"] if "default" in sums else json.load(open(OUT, encoding="utf-8"))["arms"]["default"]
        for n in names:
            if n in ("nohand", RECALL_ARM):
                continue
            cfg, recs, flags = flags_of[n]
            J = judge_section(cfg, recs, flags, sums[n], board, a.jobs,
                              v3=a.judge_v3 or os.path.exists(VERDICTS))
            sums[n]["judge"] = J
            print_judge(J)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    json.dump(out, open(a.out, "w", encoding="utf-8"), ensure_ascii=False)
    print("\nwrote", a.out)


if __name__ == "__main__":
    main()
