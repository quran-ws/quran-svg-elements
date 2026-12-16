#!/usr/bin/env python3
"""Scoreboard rows that read the DRAWN ink (review item 1, 2026-10-20).

The scoreboard's own provenance rows read the cut record (`model.drawn` / `model.copied`), which
says what the cut build MEANT the ink to be. The emitter can fail to realise a copy: it then
falls back to the model (`copy-unrealised` in the emit notes) and the run's ink is the model's,
while the record still says `copied`. On adopt11 that is 688 runs counted as copies that are
model ink. These rows read what was drawn instead. Nothing here changes an existing row.

    drawn_provenance   per multi-letter run: his cut / copy exact / copy raster / copy
                       raster-nochords / copy joint-partial / copy realised:<other how> /
                       model (copy unrealised) / model (copy unrealised, best < bar) /
                       model (copy not applied) / model, read from the cut records AND the emit
                       notes (`<page>.notes.json`), joined per word in run order. Any
                       `copy-realised:<how>:...:<text>` note is accepted, so a new realisation switch
                       is counted under its own name: QSVG_COPYBEST's `best-exact` / `best-raster` /
                       `best-raster-nochords` print as `copy realised:best-*`, and its below-the-bar
                       fallback (`copy-unrealised->model`) as `model (copy unrealised, best < bar)`.
    skipped            corrections the build was given and did not apply: hand records with no
                       run, copy sources the freeze excluded, the quarantine, rotation-plan entries
                       that left no note. `$W/skipped.json` (W = .cache/letters/merge-<tag>) is
                       read instead when it exists. The default arm has no tag of its own: it IS
                       the build last swapped in, so W is that build's (QSVG_SB_MERGE_TAG, default
                       the tag of the newest .cache/reports/<tag>_swap_done.md: adopt11 on
                       2026-10-20; QSVG_SB_MERGE_TAG= turns it off). The same W gives (c) its snapshot.
    hand_live          every OWNED record in the LIVE hand-cut file scored against this arm's
                       emitted ink (exp_audit_vs_truth.score_emitted), split by whether the build
                       had the record (same record in $W/handcuts.jsonl), had an older version
                       (renamed or re-cut since), or did not have it (new since the build).
    wrong_ink          the same scores at the wrong-ink threshold: .cache/letters/
                       wrong_ink_threshold.json when it exists, else min letter IoU < 0.5.

QSVG_SB_DRAWN=0 turns all four off (the scoreboard is then the one before this file).
QSVG_SB_LIVE_HANDCUTS points the live rows at another file (default docs/defects/letters_hand_cuts.jsonl).
"""
import collections
import json
import os

ON = os.environ.get("QSVG_SB_DRAWN", "1") != "0"
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
LIVE = os.environ.get("QSVG_SB_LIVE_HANDCUTS") or os.path.join(ROOT, "docs", "defects", "letters_hand_cuts.jsonl")
THRESHOLD = os.path.join(ROOT, ".cache", "letters", "wrong_ink_threshold.json")
DEFAULT_MIN_IOU = 0.5

HIS, EXACT, RASTER, NOCHORDS, PARTIAL = "his cut", "copy exact", "copy raster", "copy raster-nochords", "copy joint-partial"
UNREAL, UNAPPLIED, MODEL = "model (copy unrealised)", "model (copy not applied)", "model"
UNREAL_BAR = "model (copy unrealised, best < bar)"     # QSVG_COPYBEST: `copy-unrealised->model`
ORDER = [HIS, EXACT, RASTER, NOCHORDS, PARTIAL, UNREAL, UNREAL_BAR, UNAPPLIED, MODEL]
INK = {HIS: "his", EXACT: "copy", RASTER: "copy", NOCHORDS: "copy", PARTIAL: "copy",
       UNREAL: "model", UNREAL_BAR: "model", UNAPPLIED: "model", MODEL: "model"}


def ink_of(cls):
    return INK.get(cls, "copy" if cls.startswith("copy") else "model")


def _load(p):
    return json.load(open(p, encoding="utf-8"))


def _jsonl(p):
    return [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]


def shipped_tag():
    """(tag, file) of the build last swapped in as the default: the newest .cache/reports/<tag>_swap_done.md."""
    import glob
    fs = glob.glob(os.path.join(ROOT, ".cache", "reports", "*_swap_done.md"))
    if not fs:
        return "", None
    f = max(fs, key=os.path.getmtime)
    return os.path.basename(f)[:-len("_swap_done.md")], f


def merge_tag(cfg):
    """(tag, how) of this arm's merge dir. An arm with a tag is its own; the default arm (tag "") is the
    build last swapped in: QSVG_SB_MERGE_TAG, else the shipped tag (set it empty for no merge dir)."""
    if cfg.get("tag"):
        return cfg["tag"], None
    if "QSVG_SB_MERGE_TAG" in os.environ:
        return os.environ["QSVG_SB_MERGE_TAG"], "QSVG_SB_MERGE_TAG"
    tag, f = shipped_tag()
    return tag, ("the build last swapped in, %s" % os.path.relpath(f, ROOT)) if f else None


def merge_dir(cfg):
    """The pipeline's work dir for this arm ($W in build_letters_pipeline.sh), or None."""
    tag = merge_tag(cfg)[0]
    d = os.path.join(ROOT, ".cache", "letters", "merge-%s" % tag) if tag else None
    return d if d and os.path.isdir(d) else None


def _mt(p):
    return round(os.path.getmtime(p), 3) if p and os.path.exists(p) else None


# ---------------------------------------------------------------- (a) provenance by drawn ink
def page_drawn(cut_rec, notes):
    """{(wid, ri): class} for every multi-letter run of one page, plus a Counter of join checks.

    The emitter writes, per copied run in run order, one replay note `<why>:<level>:<text>`
    (`copy-applied` when the replay worked, else `copy-stale` / `copy-unapplied` / ...), then at
    most one outcome (tools/emit_letters.py `_realise_copy`):

        copy-realised:<how>:<text>                         raster / raster-nochords (exact needs no note)
        copy-unrealised:<text>                             under COPY_DRAWN on all three attempts: the model drew it
        copy-realised:best-<how>:<run>:<min iou>:<text>    QSVG_COPYBEST: the best attempt shipped (min >= the bar)
        copy-unrealised->model:<run>:<best|none>:<text>    QSVG_COPYBEST: best < the bar, the model drew it

    Every copy note ENDS in the run text, and a run text carries no colon, so the text is the last colon
    field whatever stands between. `copy-unrealised->model` comes with the run's `copy-applied` WITHDRAWN,
    so it stands in that note's place: it opens the run (the replay worked) and closes it (the model drew
    it). Replay notes are matched to the word's copied runs in order by text; an outcome goes to the last
    opened copy of its text, and the LAST outcome stands. The run index a COPYBEST note carries is
    checked against that match (`run index differs from the order match`), not used for it.

    A run `_realise_by_body` drew (QSVG_BODYREAL on an anchor-forced run, QSVG_BODYREAL2 on any multi-body
    run with a stated ownership) leaves `body-realised:<text>:<home>` and NO replay note: the ink is the
    stated ownership realised body by body. On a copied run that is the copy's ink, `copy realised:body`,
    not `model (copy not applied)` (added 2026-10-21; adopt11 has 0 such runs, its 14 body-realised runs
    are his drawings)."""
    out, chk = {}, collections.Counter()
    for wid, w in cut_rec["words"].items():
        runs = w["runs"]
        copies = [ri for ri, r in enumerate(runs) if (r.get("model") or {}).get("copied")
                  and not (r.get("model") or {}).get("drawn")]
        state, outcome, opened, used = {}, {}, {}, set()
        body = collections.Counter()              # body-realised:<text>:<home>, by run text
        for x in notes.get(wid, []):
            if x.startswith("body-realised:"):
                body[x.split(":")[1]] += 1
                continue
            if not x.startswith("copy-"):
                continue
            parts = x.split(":")
            kind, text = parts[0], parts[-1]
            if kind == "copy-unrealised":
                if text in opened:
                    outcome[opened[text]] = "unrealised"
                else:
                    chk["outcome note with no copy"] += 1
                continue
            if kind == "copy-realised":
                how = parts[1] if len(parts) >= 3 else "?"
                if text in opened:
                    outcome[opened[text]] = "realised:" + how
                    if how.startswith("best-") and (len(parts) != 5 or parts[2] != str(opened[text])):
                        chk["run index differs from the order match"] += 1
                else:
                    chk["outcome note with no copy"] += 1
                continue
            if len(parts) < 3:
                chk["copy note unparsed"] += 1
                continue
            ri = next((i for i in copies if i not in used and runs[i]["text"] == text), None)
            if ri is None:
                chk["replay note with no copied run"] += 1
                continue
            used.add(ri)
            opened[text] = ri
            chk["replay:" + kind] += 1
            if kind == "copy-unrealised->model":
                state[ri], outcome[ri] = "copy-applied", "unrealised, best < bar"
                if len(parts) != 4 or parts[1] != str(ri):
                    chk["run index differs from the order match"] += 1
                continue
            state[ri] = kind
        by_body = set()                           # runs the body notes account for, in run order
        for ri, r in enumerate(runs):
            m = r.get("model") or {}
            if (m.get("drawn") or m.get("copied")) and ri not in state and body[r["text"]] > 0:
                body[r["text"]] -= 1
                by_body.add(ri)
        for ri, r in enumerate(runs):
            if len(r["letters"]) < 2:
                continue
            m = r.get("model") or {}
            if m.get("drawn"):
                cls = HIS
            elif m.get("copied"):
                c = m["copied"]
                level = c.get("level") if isinstance(c, dict) else c
                if ri not in state:
                    if ri in by_body:
                        chk["copy realised by body (no replay note)"] += 1
                        cls = "copy realised:body"
                    else:
                        chk["copied run with no replay note"] += 1
                        cls = UNAPPLIED
                elif state[ri] != "copy-applied":
                    cls = UNAPPLIED
                else:
                    o = outcome.get(ri)
                    if o == "unrealised":
                        cls = UNREAL
                    elif o == "unrealised, best < bar":
                        cls = UNREAL_BAR
                    elif o is None:
                        cls = PARTIAL if level == "joint-partial" else EXACT
                    elif level == "joint-partial":
                        cls = PARTIAL
                    else:
                        how = o.split(":", 1)[1]
                        cls = {"raster": RASTER, "raster-nochords": NOCHORDS}.get(how, "copy realised:" + how)
                chk["copy level:%s" % level] += 1
            else:
                cls = MODEL
            out[(wid, ri)] = cls
    return out, chk


def drawn_provenance(cfg, pages):
    """{(page, wid, ri): class} over the arm, and the join checks summed."""
    out, chk = {}, collections.Counter()
    for p in pages:
        cp = os.path.join(cfg["cuts"], "%03d.json" % p)
        npth = os.path.join(cfg["svg"], "%03d.notes.json" % p)
        if not os.path.exists(cp):
            continue
        if not os.path.exists(npth):
            chk["notes file missing"] += 1
            notes = {}
        else:
            notes = _load(npth)
        d, c = page_drawn(_load(cp), notes)
        chk.update(c)
        for (wid, ri), cls in d.items():
            out[(p, wid, ri)] = cls
    return out, chk


def by_drawn(keys, drawn):
    """Counter of drawn classes over run keys (page, wid, ri)."""
    return collections.Counter(drawn.get(k, "?") for k in keys)


def ink_totals(counter):
    t = collections.Counter()
    for cls, n in counter.items():
        t[ink_of(cls)] += n
    return t


def realisation(c):
    """What became of the recorded copies, from a Counter of drawn classes: every class but his cut and
    model is a run the cut record calls copied. `other` holds the classes past adopt11's six -- QSVG_COPYBEST's
    `copy realised:best-*` and `model (copy unrealised, best < bar)`, or any new `copy realised:<how>` --
    copy ink first."""
    six = (EXACT, RASTER, NOCHORDS, PARTIAL, UNREAL, UNAPPLIED)
    other = sorted((k for k in c if k not in six and k not in (HIS, MODEL)), key=lambda k: (ink_of(k) != "copy", k))
    return {"recorded": sum(v for k, v in c.items() if k not in (HIS, MODEL)),
            "exact": c.get(EXACT, 0), "raster": c.get(RASTER, 0), "raster-nochords": c.get(NOCHORDS, 0),
            "joint-partial": c.get(PARTIAL, 0), "other": {k: c[k] for k in other},
            "unrealised": c.get(UNREAL, 0), "not applied": c.get(UNAPPLIED, 0)}


# ---------------------------------------------------------------- (b) skipped corrections
def _hand_key(r):
    return (r["page"], r["wid"], r["text"])


def skipped(cfg, pages):
    W = merge_dir(cfg)
    S = {"merge_dir": W}
    tag, how = merge_tag(cfg)
    if how:
        S["merge_tag"] = [tag, how]
    if W and os.path.exists(os.path.join(W, "skipped.json")):
        S["source"] = os.path.join(W, "skipped.json")
        S["file"] = _load(S["source"])
        return S
    S["source"] = "computed from the cut records, the emit notes and %s" % (W or "(no merge dir)")
    if not W:
        return S
    # hand records the build was given, by what the cut records did with them
    hp = os.path.join(W, "handcuts.jsonl")
    if os.path.exists(hp):
        recs = {}
        for r in _jsonl(hp):
            recs[_hand_key(r)] = r                      # the last record of a run counts
        by_word = collections.defaultdict(list)
        for k in recs:
            by_word[(k[0], k[1])].append(k)
        st, listed = collections.Counter(), []
        for (p, wid), keys in sorted(by_word.items()):
            cp = os.path.join(cfg["cuts"], "%03d.json" % p)
            w = _load(cp)["words"].get(wid) if os.path.exists(cp) else None
            runs = (w or {}).get("runs", [])
            for k in keys:
                kind = "owned" if recs[k].get("owned") else "chords"
                hit = [r for r in runs if r["text"] == k[2]]
                if any((r.get("model") or {}).get("drawn") for r in hit):
                    s = "applied by name"
                elif not hit and kind == "chords" and any((r.get("model") or {}).get("drawn") for r in runs):
                    s = "applied by place (no run of that name; a run of the word is drawn)"
                elif not hit:
                    s = "no-run (the word build has no run of that name)"
                else:
                    s = "run found, not drawn"
                st[(kind, s)] += 1
                if not s.startswith("applied"):
                    listed.append([k[0], k[1], k[2], kind, s])
        S["hand"] = {"file": hp, "records": len(recs), "status": [[a, b, c] for (a, b), c in sorted(st.items())],
                     "not_applied": listed}
    # copy sources the freeze excluded, and the quarantine
    sp = os.path.join(W, "sources.json")
    if os.path.exists(sp):
        f = _load(sp)
        v = f.get("verdicts") or {}
        S["freeze"] = {"file": sp, "sources": sum(1 for x in v.values() if x is None),
                       "excluded": collections.Counter(x for x in v.values() if x is not None).most_common(),
                       "excluded_runs": sorted([k, x] for k, x in v.items() if x is not None),
                       "quarantine_pairs": len(f.get("quarantine") or {})}
    # the rotation plan: every entry should leave rotation-fixed or rotation-skipped behind
    rp = os.path.join(W, "rotation_fix.json")
    if os.path.exists(rp):
        plan = _load(rp).get("runs", [])
        noted = {}
        for p in sorted({x["page"] for x in plan}):
            npth = os.path.join(cfg["svg"], "%03d.notes.json" % p)
            if not os.path.exists(npth):
                continue
            for wid, v in _load(npth).items():
                for x in v:
                    if x.startswith(("rotation-fixed:", "rotation-skipped:")):
                        parts = x.split(":")
                        noted[(p, wid, parts[1])] = parts[0] + (":" + parts[2] if parts[0] == "rotation-skipped" else "")
        rs = collections.Counter()
        silent = []
        for x in plan:
            k = (x["page"], x["wid"], str(x["run"]))
            s = noted.get(k, "silent (no note: the plan's letters did not match)")
            rs[s.split(":")[0] + (":" + s.split(":")[1] if s.startswith("rotation-skipped") else "")] += 1
            if k not in noted:
                silent.append([x["page"], x["wid"], str(x["run"]), "".join(x.get("letters", []))])
        S["rotation"] = {"file": rp, "planned": len(plan), "status": rs.most_common(), "silent": silent}
    # notes that say a correction stood down
    nc = collections.Counter()
    for p in pages:
        npth = os.path.join(cfg["svg"], "%03d.notes.json" % p)
        if os.path.exists(npth):
            for v in _load(npth).values():
                for x in v:
                    if x.startswith(("copy-stale", "copy-unapplied", "stacked-stale", "rotation-stale",
                                     "drawn-unapplied", "extra-missing")):
                        nc[x.split(":")[0]] += 1
    S["notes"] = dict(nc)
    return S


# ---------------------------------------------------------------- (c) + (d) his live records
def _xt():
    from tools import scoreboard as SB
    return SB._xt()


def live_scores(cfg, cache_dir, log=print):
    """Every owned record of the live file scored against this arm's emitted ink (cached)."""
    XT = _xt()
    truth = [r for r in _jsonl(LIVE) if r.get("owned")]
    _last = {}
    for r in truth:                         # the latest record of a run wins (as the cut, emit and freeze read it)
        _last[(r.get("page"), r.get("wid"), r.get("text"))] = r
    truth = list(_last.values())
    gst = [LIVE, _mt(LIVE), _mt(os.path.join(HERE, "exp_audit_vs_truth.py")), _mt(os.path.join(HERE, "letter_chain.py")),
           _mt(os.path.abspath(__file__))]
    gf = os.path.join(os.path.dirname(cache_dir), "truth_geometry-live.json")
    g = _load(gf) if os.path.exists(gf) else {}
    if g.get("stamp", [])[:4] != gst[:4]:
        log("  measuring the %d owned runs of the live file: chain and pairs" % len(truth))
        g = {"stamp": gst, "runs": [[p, w, t, v] for (p, w, t), v in XT.truth_geometry(truth).items()]}
        json.dump(g, open(gf, "w", encoding="utf-8"), ensure_ascii=False)
    tg = {(p, w, t): v for p, w, t, v in g["runs"]}
    have = [r for r in truth if os.path.exists(os.path.join(cfg["svg"], "%03d.svg" % r["page"]))]
    pages = sorted({r["page"] for r in have})
    st = {"truth": gst[:2], "tool": gst[2:], "svg": [_mt(os.path.join(cfg["svg"], "%03d.svg" % p)) for p in pages]}
    f = os.path.join(cache_dir, "calib_iou-live.json")
    got = _load(f) if os.path.exists(f) else {}
    if got.get("stamp") != st:
        log("  %s: scoring the %d owned live records against its emitted ink" % (cfg["name"], len(have)))
        got = {"stamp": st, "rows": score_live(have, cfg["svg"], tg)}
        os.makedirs(cache_dir, exist_ok=True)
        json.dump(got, open(f, "w", encoding="utf-8"), ensure_ascii=False)
    return truth, got["rows"]


def score_live(truth, svg_dir, tg):
    """exp_audit_vs_truth.score_emitted, line for line, plus each letter's LOST share: the pixels
    his record gives the letter that the build does not draw in it, over the pixels his record
    gives it (body ink, the run's frame at exp_family_copy.Z = 12) -- the convention's metric
    (.cache/letters/wrong_ink_threshold.json, `lost_share`; its score_eyecal.py: lost = c & ~d).

    Page by page, keeping nothing across pages. The 2026-10-20 version held every page's parsed words
    AND its emitted letters (`_emitted`, every body polygon of every letter group) in two dicts for the
    whole loop, exactly as exp_audit_vs_truth.score_emitted still does, and that climbs linearly with
    the pages the records touch: measured 2026-10-21, the old row alone reached the 4 GB scope cap at
    ~120 MB/s and was OOM-killed. Rows come back in the order of `truth`, unchanged."""
    import numpy as np
    from tools import letters_lib as L
    from tools import build_letter_labels as B
    from tools import exp_family_copy as XF
    XT = _xt()
    rows = [None] * len(truth)
    by_page = collections.defaultdict(list)
    for i, r in enumerate(truth):
        by_page[r["page"]].append(i)
    for page in sorted(by_page):
        words = {x["wid"]: x for x in L.read_words(page)[0]}
        em_page = None                               # parsed on first need, dropped with the page
        for i in by_page[page]:
            r = truth[i]
            wid, text = r["wid"], r["text"]
            w = words.get(wid)
            row = {"page": page, "wid": wid, "text": text}
            rows[i] = row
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
                em_page = XT._emitted(page, svg_dir)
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
                lab_b[mm & ink & (lab_b < 0)] = k
            row["iou"] = [round(x, 4) for x in XF.ious(lab_b, lab_t, ink, n)]
            row["lost"] = [round(int(((lab_t == k) & ink & (lab_b != k)).sum()) / max(1, int(((lab_t == k) & ink).sum())), 4)
                           for k in range(n)]
            row["uncovered"] = int((ink & (lab_b < 0)).sum())
            row["status"] = "scored"
            g = (tg or {}).get((page, wid, text))
            if g is not None:
                lab_r = XT.relabel(lab_t, ink, g["chain"])
                row["chain"] = g["chain"]["status"]
                row["iou_relab"] = [round(x, 4) for x in XF.ious(lab_b, lab_r, ink, n)]
                row["chain_emitted"] = XT.chain(lab_b, ink, n)["status"]
    return rows


def _poly_multiset(r):
    return sorted(json.dumps(v, sort_keys=True) for v in (r.get("owned") or {}).values())


def build_status(cfg, truth):
    """{key: 'in the build' | 'renamed since the build' | 're-cut since the build' | 'new since the build'}
    against the hand-cut snapshot the build read ($W/handcuts.jsonl)."""
    W = merge_dir(cfg)
    hp = os.path.join(W, "handcuts.jsonl") if W else None
    if not hp or not os.path.exists(hp):
        return {_hand_key(r): "build snapshot unknown" for r in truth}, None
    snap = {}
    for r in _jsonl(hp):
        if r.get("owned"):
            snap[_hand_key(r)] = r
    out = {}
    for r in truth:
        k = _hand_key(r)
        s = snap.get(k)
        if s is None:
            out[k] = "new since the build"
        elif s.get("owned") == r.get("owned"):
            out[k] = "in the build"
        elif _poly_multiset(s) == _poly_multiset(r):
            out[k] = "renamed since the build"
        else:
            out[k] = "re-cut since the build"
    return out, hp


def threshold():
    """(rule, describe): rule(chars, ious) -> [flagged letter indices]."""
    if os.path.exists(THRESHOLD):
        try:
            t = _load(THRESHOLD)
        except Exception as e:                       # noqa: BLE001
            t, err = None, str(e)
        else:
            err = None
        if isinstance(t, dict) and t.get("metric") == "lost_share" and isinstance(t.get("threshold"), (int, float)):
            th = t["threshold"]

            def rule(chars, ious, lost=None):
                return [k for k, v in enumerate(lost or []) if v > th]
            eq = (t.get("equivalent_on_this_data") or {}).get("per_letter_min_iou")
            return rule, "%s: lost_share > %.2f (the file's stated IoU equivalent: min IoU < %s)" % (THRESHOLD, th, eq)
        if isinstance(t, dict):
            glob = next((t[k] for k in ("min_iou", "threshold", "iou", "wrong_ink_iou", "default")
                         if isinstance(t.get(k), (int, float))), None)
            per = next((t[k] for k in ("per_letter", "by_letter", "letters") if isinstance(t.get(k), dict)), {})
            per = {ch: (v if isinstance(v, (int, float)) else (v or {}).get("min_iou")) for ch, v in per.items()}
            per = {ch: v for ch, v in per.items() if isinstance(v, (int, float))}
            if glob is not None or per:
                g = glob if glob is not None else DEFAULT_MIN_IOU

                def rule(chars, ious, lost=None):
                    return [k for k, v in enumerate(ious) if v < per.get(chars[k] if k < len(chars) else "", g)]
                return rule, "%s (min IoU %.3f%s)" % (THRESHOLD, g, ", %d per-letter values" % len(per) if per else "")
            err = err or "no min-IoU field it can read (keys %s)" % sorted(t)
        else:
            err = err or "not a JSON object"
        note = "; %s exists but %s, so the fallback is used" % (THRESHOLD, err)
    else:
        note = " (%s does not exist yet)" % THRESHOLD

    def rule(chars, ious, lost=None):
        return [k for k, v in enumerate(ious) if v < DEFAULT_MIN_IOU]
    return rule, "fallback: min letter IoU < %.1f%s" % (DEFAULT_MIN_IOU, note)


def his_rows(cfg, cache_dir, log=print):
    """(c) hand realisation over the live file, (d) wrong ink against his records."""
    XT = _xt()
    truth, rows = live_scores(cfg, cache_dir, log)
    status, snap = build_status(cfg, truth)
    allrec = _jsonl(LIVE)
    rule, used = threshold()
    H = {"file": LIVE, "records": len(allrec), "owned": len(truth),
         "chord_records": sum(1 for r in allrec if not r.get("owned")), "snapshot": snap,
         "by_build": dict(collections.Counter(status.values())), "threshold": used}
    bands = collections.defaultdict(collections.Counter)
    real, artefacts, chain_only, wrong, after = [], [], [], [], []
    for r in rows:
        k = (r["page"], r["wid"], r["text"])
        bs = status.get(k, "?")
        if r["status"] != "scored":
            bands[bs][r["status"]] += 1
            if bs == "in the build":
                artefacts.append([r["page"], r["wid"], r["text"], r["status"], "the record matches no run of the word build"
                                  if r["status"] == "no-run" else r["status"]])
            continue
        lo = min(r["iou"])
        bands[bs][">=0.9" if lo >= 0.9 else ("0.5-0.9" if lo >= 0.5 else "<0.5")] += 1
        lo_c = min(r.get("iou_relab") or r["iou"])
        if bs == "in the build":
            if lo < 0.5:
                real.append([r["page"], r["wid"], r["text"], r["iou"]])
            elif lo_c < 0.5:
                chain_only.append([r["page"], r["wid"], r["text"], r.get("iou_relab")])
        elif lo < 0.5 and bs == "new since the build":
            after.append([r["page"], r["wid"], r["text"], r["iou"]])
        elif lo < 0.5:
            artefacts.append([r["page"], r["wid"], r["text"], bs, "the build read an older version of the record"])
        fl = rule(r.get("chars") or r["text"], r["iou"], r.get("lost"))
        if fl:
            chars = r.get("chars") or r["text"]
            wrong.append({"page": r["page"], "wid": r["wid"], "text": r["text"], "build": bs, "min_iou": lo,
                          "max_lost": max(r.get("lost") or [0]), "iou": r["iou"], "lost": r.get("lost"),
                          "letters": "".join(chars[k] for k in fl if k < len(chars))})
    H["bands"] = {k: dict(v) for k, v in bands.items()}
    H["regressions"], H["artefacts"], H["chain_only"], H["cut_after"] = real, artefacts, chain_only, after
    wrong.sort(key=lambda x: (-x["max_lost"], x["min_iou"]))
    D = {"threshold": used, "scored": sum(1 for r in rows if r["status"] == "scored"),
         "unscored": dict(collections.Counter(r["status"] for r in rows if r["status"] != "scored")),
         "flagged": len(wrong), "by_build": dict(collections.Counter(x["build"] for x in wrong)),
         "worst": wrong[:20], "all": wrong,
         "also": {"min IoU < %.2f" % t: sum(1 for r in rows if r["status"] == "scored" and min(r["iou"]) < t)
                  for t in (0.5, 0.78)}}
    return H, D


# ---------------------------------------------------------------- printing
def fmt(c):
    return ", ".join("%s %s" % (k, "{:,}".format(v)) for k, v in c)


def print_drawn(S):
    D = S.get("drawn")
    if not D:
        return
    c = D["classes"]
    print("PROVENANCE BY DRAWN INK (cut records + emit notes; the 'owned' row above reads the record only)")
    print("  " + fmt([(k, c.get(k, 0)) for k in ORDER if c.get(k)] +
                     [(k, v) for k, v in sorted(c.items()) if k not in ORDER]))
    t = D["ink"]
    print("  by ink: his %s | copies %s | model ink %s  (sum %s of %s multi-letter runs)" % (
        "{:,}".format(t.get("his", 0)), "{:,}".format(t.get("copy", 0)), "{:,}".format(t.get("model", 0)),
        "{:,}".format(sum(t.values())), "{:,}".format(S["multi_runs"])))
    r = D["realisation"]
    print("  copy realisation: recorded %s = exact %s + raster %s + raster-nochords %s + joint-partial %s%s"
          " + unrealised %s + not applied %s" % tuple(
              ["{:,}".format(r[k]) for k in ("recorded", "exact", "raster", "raster-nochords", "joint-partial")] +
              ["".join(" + %s %s" % (k, "{:,}".format(v)) for k, v in r["other"].items())] +
              ["{:,}".format(r[k]) for k in ("unrealised", "not applied")]))
    print("  join checks: %s" % ", ".join("%s %s" % kv for kv in sorted(D["checks"].items())))
    n = S.get("emit_notes", {})
    print("  emit notes: rotation-fixed %d, rotation-skipped %d, body-realised %d, mark-unslotted %d, mark-order %d"
          % tuple(n.get(k, 0) for k in ("rotation-fixed", "rotation-skipped", "body-realised", "mark-unslotted",
                                         "mark-order")))


def print_skipped(S):
    K = S.get("skipped")
    if not K:
        return
    print("SKIPPED CORRECTIONS (%s)" % K["source"])
    if K.get("merge_tag"):
        print("  merge dir of this arm: tag %s (%s)" % tuple(K["merge_tag"]))
    if "file" in K:
        f = K["file"]
        if isinstance(f, dict):
            for k, v in f.items():
                print("  %s: %s" % (k, len(v) if isinstance(v, (list, dict)) else v))
        elif isinstance(f, list):
            key = next((k for k in ("why", "reason", "status", "kind") if f and isinstance(f[0], dict) and k in f[0]), None)
            print("  %d entries%s" % (len(f), (": " + fmt(collections.Counter(x.get(key) for x in f).most_common())) if key else ""))
        return
    h = K.get("hand")
    if h:
        print("  hand records the build read (%s, %d runs): %s" % (h["file"], h["records"],
              "; ".join("%s %s %d" % (a, b, c) for a, b, c in h["status"])))
        for p, w, t, kind, s in h["not_applied"]:
            print("    p%-4d %-11s %-10s %-6s %s" % (p, w, t, kind, s))
    f = K.get("freeze")
    if f:
        print("  freeze: %d copy sources; excluded %s; quarantined pairs %d" % (
            f["sources"], fmt(f["excluded"]) or "none", f["quarantine_pairs"]))
        for k, x in f["excluded_runs"]:
            print("    %-28s %s" % (k, x))
    r = K.get("rotation")
    if r:
        print("  rotation plan: %d entries -> %s" % (r["planned"], fmt(r["status"])))
        for p, w, ri, t in r["silent"]:
            print("    p%-4d %-11s run %s %s: SKIPPED WITHOUT A NOTE" % (p, w, ri, t))
    print("  notes that stood a correction down: %s" % (fmt(sorted(K["notes"].items())) or "none"))


def print_his(J):
    H, D = J.get("hand_live"), J.get("wrong_ink_his")
    if not H:
        return
    print("HAND REALISATION, LIVE FILE (%s: %d records = %d owned + %d chord records; chord records carry no "
          "polygons and are not IoU-scored; build snapshot %s)" % (H["file"], H["records"], H["owned"],
                                                                  H["chord_records"], H["snapshot"]))
    for bs in ("in the build", "renamed since the build", "re-cut since the build", "new since the build",
               "build snapshot unknown"):
        if bs in H["bands"]:
            b = H["bands"][bs]
            print("  %-26s %4d: %s" % (bs, sum(b.values()), ", ".join(
                "%s %d" % (k, b[k]) for k in (">=0.9", "0.5-0.9", "<0.5") if k in b) +
                "".join(", %s %d" % (k, v) for k, v in sorted(b.items()) if k not in (">=0.9", "0.5-0.9", "<0.5"))))
    print("  REAL REGRESSIONS (in the build, a letter IoU < 0.5 as saved): %d" % len(H["regressions"]))
    for p, w, t, i in H["regressions"]:
        print("    p%-4d %-11s %-10s %s" % (p, w, t, " ".join("%.2f" % v for v in i)))
    print("  ARTEFACTS (not build faults): %d" % len(H["artefacts"]))
    for p, w, t, s, why in H["artefacts"]:
        print("    p%-4d %-11s %-10s %-24s %s" % (p, w, t, s, why))
    print("  CUT AFTER THE BUILD (the build never read these records; its ink there is the wrong ink he cut away,"
          " not a realisation fault): %d with a letter IoU < 0.5: %s" % (
              len(H["cut_after"]), "; ".join("p%d %s" % (p, t) for p, w, t, _i in H["cut_after"])))
    print("  [chain] truth only (saved is fine, the chain rule renames his answer): %d %s" % (
        len(H["chain_only"]), "; ".join("p%d %s %s" % (p, w, t) for p, w, t, _i in H["chain_only"])))
    print("WRONG INK VS HIS RECORDS (%s): %d of %d scored owned runs flagged; by build status %s; unscored %s"
          % (D["threshold"], D["flagged"], D["scored"], D["by_build"], D["unscored"] or "none"))
    print("  for reference, the same runs by IoU alone: %s" % ", ".join("%s: %d" % kv for kv in D["also"].items()))
    for x in D["worst"]:
        print("    p%-4d %-11s %-10s lost max %.2f min IoU %.2f  letters %-5s %-20s IoU %s | lost %s" % (
            x["page"], x["wid"], x["text"], x["max_lost"], x["min_iou"], x["letters"], x["build"],
            " ".join("%.2f" % v for v in x["iou"]), " ".join("%.2f" % v for v in x["lost"] or [])))


def print_judge_drawn(J):
    for key, name in (("fixed", "10-rule judge"), ("v3", "judge v3")):
        if key in J and "drawn" in J[key]:
            d = J[key]["drawn"]
            t = ink_totals(collections.Counter(d))
            print("  %s by DRAWN ink: his %d, copies %d, model ink %d (%s)" % (
                name, t.get("his", 0), t.get("copy", 0), t.get("model", 0),
                ", ".join("%s %d" % (k, d[k]) for k in ORDER if d.get(k)) +
                "".join(", %s %d" % (k, v) for k, v in sorted(d.items()) if k not in ORDER)))
