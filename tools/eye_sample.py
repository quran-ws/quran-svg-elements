#!/usr/bin/env python3
"""The standing random sample for the eye estimate of wrong ink (review item 3, 2026-10-20).

The 2026-10-20 blind eye audit (`.cache/reports/eye_audit_adopt11.md`) and his calibration
(`eye_calibration_2026-10-20.md`) were built by hand. This makes the sample a tool, so the same
measurement can be taken on any arm (adopt12 tonight) and the numbers can be compared.

Three subcommands:

  census   provenance of the DRAWN ink of every multi-letter run of one arm. Classes (exclusive):
             his          the run applies his own cut (record `model.drawn`)
             copy-exact   a copy of his cuts, realised on the record's chords
             copy-raster  a copy realised by the raster fallback (`copy-realised:raster*` note)
             copy-other   a copy realised some other way (`copy-realised:<how>`, a new emit arm)
             unrealised   a copy the emitter could not draw as recorded, or a stale/unapplied one:
                          the ink is the MODEL's (`copy-unrealised` / `copy-stale` / `copy-unapplied`)
             partial      a realised copy at level joint-partial
             model        no hand cut and no copy: the model fallback
           Each run also carries tags a stratum can name: the class, `copy` and `copy:<level>`
           for every realised exact/raster copy, `<class>:<level>` for copies, `unrealised:<level>`.
           The classes read the cut record AND the emit notes, so a copy that fell back to the model
           is counted as model ink (the scoreboard's provenance row read the record alone; item 1).

  sample   a stratified random sample of one arm, written as a pool + the two sheet formats:
             <out>/pool.json, <out>/census.json
             <out>/png/NNNN_p<page>_<wid>_r<run>.png        one sheet per run (render_runs format)
             <out>/batches/batch_NNNN.json, <out>/batches.json  the agent judge sheets (8 per batch,
                                                            the format judge_workflow.js consumed)
             <out>/judge_workflow.js                       the 2026-10-20 protocol, paths filled in
             <out>/eyecal/sheet.json                       his eye sheet (scratchpad/eyecal2 server)
           and, unless --dry-run, appends the pool to docs/defects/volunteers/eye_pool.jsonl and one
           header row (strata, populations, seed, arm, census digest) to eye_sheets.jsonl.
           Every pool row carries `digest`: a hash of the run's emitted ink (each letter's index,
           text and path data, nothing else). A verdict carries the digest it was given on, so it
           can never be applied to ink that has since changed; a run whose ink is unchanged in a
           later build keeps the same digest and the verdict carries over.

  import-legacy   writes the 2026-10-20 audit into the same jsonl files (sheet
           `eye-adopt11-2026-10-20`, his calibration sheet `eyecal-2026-10-20`), digests taken from
           the arms the sheets were drawn from (adopt11, nohand348), so eye_estimate.py can
           reproduce that day's numbers from the files alone.

Usage (letter tools: unset QSVG_ROOT):
  python3 tools/eye_sample.py census --arm adopt12 [--jobs 3]
  python3 tools/eye_sample.py sample --arm adopt12 --sheet eye-adopt12-2026-10-21 --seed 1021 \\
      --strata his=50,copy:text=150,copy:joint=120,copy:skeleton=80,unrealised=60,model=150,partial=all \\
      [--his-strata his=20,copy:text=80,...] [--jobs 3] [--dry-run]
  python3 tools/eye_sample.py sample --arm adopt11 --n 150 --seed 7 --dry-run   # equal allocation
  python3 tools/eye_sample.py import-legacy
"""
import argparse, collections, hashlib, json, os, random, re, subprocess, sys, time
from concurrent.futures import ProcessPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# QSVG_EYE_VOL points the data files elsewhere (tests); the default is the volunteers dir
VOL = os.environ.get("QSVG_EYE_VOL") or os.path.join(ROOT, "docs", "defects", "volunteers")
POOL_JSONL = os.path.join(VOL, "eye_pool.jsonl")
SHEETS_JSONL = os.path.join(VOL, "eye_sheets.jsonl")
AGENTS_JSONL = os.path.join(VOL, "eye_agent_verdicts.jsonl")
CLASSES_JSONL = os.path.join(VOL, "eye_calibration_classes.jsonl")
LEGACY = os.path.join(ROOT, ".cache", "eye_audit")
CLASSES = ("his", "copy-exact", "copy-raster", "copy-other", "unrealised", "partial", "model")
# the 2026-10-20 strata, in its names: the default list, and the order a run is assigned in
DEFAULT_STRATA = ("his", "copy:text", "copy:joint", "copy:skeleton", "unrealised", "model", "partial")
PAL = ['#d62728', '#1f77b4', '#2ca02c', '#ff7f0e', '#9467bd', '#8c564b', '#e377c2', '#17becf', '#bcbd22', '#000000']
NAMES = ['RED', 'BLUE', 'GREEN', 'ORANGE', 'PURPLE', 'BROWN', 'PINK', 'CYAN', 'OLIVE', 'BLACK']


def arm_dirs(arm):
    """(cuts dir, letters-svg dir) of an arm, as letters_lib resolves QSVG_LETTERS_TAG."""
    t = "" if arm in ("", "default") else "-" + arm
    return (os.path.join(ROOT, ".cache", "letters", "cuts" + t),
            os.path.join(ROOT, ".cache", "letters-svg" + t, "hafs-kfqc"))


# ---------------------------------------------------------------- census

def _copy_states(notes_w):
    """{text: [state, ...]} in note order. A state is {apply, level, real}: apply is the copy note
    (copy-applied / copy-stale / copy-unapplied), real is exact / raster / raster-nochords /
    unrealised. The emitter writes one apply note per copied run and then, for the same run, at most
    one copy-realised / copy-unrealised note (emit_letters._realise_copy)."""
    st = collections.defaultdict(list)
    for x in notes_w or []:
        p = x.split(":")
        if p[0] in ("copy-applied", "copy-stale", "copy-unapplied") and len(p) >= 3:
            st[":".join(p[2:])].append({"apply": p[0], "level": p[1], "real": None})
        elif p[0] == "copy-realised" and len(p) >= 3:
            t = ":".join(p[2:])
            open_ = [s for s in st.get(t, []) if s["real"] is None]
            if open_:
                open_[-1]["real"] = p[1]
        elif p[0] == "copy-unrealised" and len(p) >= 2:
            t = ":".join(p[1:])
            open_ = [s for s in st.get(t, []) if s["real"] is None]
            if open_:
                open_[-1]["real"] = "unrealised"
    return st


def classify(m, state):
    """(class, level, tags) of one run from its record's `model` block and its copy state."""
    if m.get("drawn"):
        return "his", None, ["his"]
    c = m.get("copied")
    if not c:
        return "model", None, ["model"]
    lev = (c.get("level") if isinstance(c, dict) else str(c)) or "copy?"
    if state is None:
        cls, extra = "unrealised", ["unrealised:no-note"]      # recorded copy the emit never noted
    elif state["apply"] != "copy-applied":
        cls, extra = "unrealised", ["unrealised:" + state["apply"]]
    elif state["real"] == "unrealised":
        cls, extra = "unrealised", []
    elif lev == "joint-partial":
        cls, extra = "partial", ["partial:" + ("raster" if (state["real"] or "").startswith("raster") else "exact")]
    elif (state["real"] or "").startswith("raster"):
        cls, extra = "copy-raster", ["copy", "copy:" + lev, "real:" + state["real"]]
    elif state["real"] is not None:              # a realisation this tool does not know yet (a new emit arm):
        cls, extra = "copy-other", ["copy", "copy:" + lev, "real:" + state["real"]]   # visible, not folded in
    else:
        cls, extra = "copy-exact", ["copy", "copy:" + lev]
    return cls, lev, [cls, "%s:%s" % (cls, lev)] + extra


def census_page(args):
    cuts, svg, page = args
    rec = json.load(open(os.path.join(cuts, "%03d.json" % page), encoding="utf-8"))
    npth = os.path.join(svg, "%03d.notes.json" % page)
    notes = json.load(open(npth, encoding="utf-8")) if os.path.exists(npth) else {}
    rows = []
    for wid, w in rec["words"].items():
        st = _copy_states(notes.get(wid))
        used = collections.Counter()
        for ri, r in enumerate(w["runs"]):
            if len(r["letters"]) < 2:
                continue
            m = r.get("model") or {}
            state = None
            if m.get("copied") and not m.get("drawn"):
                lst = st.get(r["text"], [])
                k = used[r["text"]]
                used[r["text"]] += 1
                state = lst[k] if k < len(lst) else None
            cls, lev, tags = classify(m, state)
            rows.append([page, wid, ri, r["text"], len(r["letters"]), cls, lev, tags])
    return rows


def census(arm, jobs=3, pages=range(1, 605)):
    cuts, svg = arm_dirs(arm)
    if not os.path.isdir(cuts) or not os.path.isdir(svg):
        sys.exit("arm %r: no %s or %s" % (arm, cuts, svg))
    rows = []
    with ProcessPoolExecutor(max(1, min(jobs, 3))) as ex:
        for rr in ex.map(census_page, [(cuts, svg, p) for p in pages], chunksize=8):
            rows.extend(rr)
    return rows


def assign_strata(rows, names):
    """{stratum: [row, ...]}: a run goes to the FIRST named stratum whose tag it carries."""
    out = collections.OrderedDict((n, []) for n in names)
    out["(none)"] = []
    for r in rows:
        tags = set(r[7])
        for n in names:
            if n in tags:
                out[n].append(r)
                break
        else:
            out["(none)"].append(r)
    return out


# ---------------------------------------------------------------- ink, digest, render

_cache = {}


def page_svg(svg, p):
    k = (svg, p)
    if k not in _cache:
        if len(_cache) > 6:
            _cache.clear()
        _cache[k] = open(os.path.join(svg, "%03d.svg" % p), encoding="utf-8").read()
    return _cache[k]


def word_span(s, wid):
    i0 = s.find('<g class="word" data-wid="%s"' % wid)
    if i0 < 0:
        return None, None
    depth, j = 0, i0
    for mm in re.finditer(r'<g[ >]|</g>', s[i0:]):
        depth += -1 if mm.group(0) == '</g>' else 1
        if depth == 0:
            j = i0 + mm.end()
            break
    return i0, j


def _letter_groups(w):
    """[(attrs, inner)] of every <g class="letter"> in a word's XML (letters do not nest)."""
    out = []
    for mm in re.finditer(r'<g class="letter"([^>]*)>(.*?)</g>', w, re.S):
        out.append((mm.group(1), mm.group(2)))
    return out


def _attr(a, k):
    m = re.search(r'%s="([^"]*)"' % k, a)
    return m.group(1) if m else None


def ink_digest(svg, page, wid, ri):
    """sha1[:16] of the run's emitted ink: per letter of the run, in data-index order, its index,
    its text, and every path's data-kind and d. Labels that are not ownership (data-src, data-conf,
    mark names) are left out, so a verdict carries over a rebuild that leaves the ink unchanged."""
    s = page_svg(svg, page)
    i0, j = word_span(s, wid)
    if i0 is None:
        return None, 0
    parts = []
    for a, inner in _letter_groups(s[i0:j]):
        if _attr(a, "data-run") != str(ri):
            continue
        paths = re.findall(r'<path([^>]*)>', inner)
        parts.append((int(_attr(a, "data-index") or -1), _attr(a, "data-text") or "",
                      [(_attr(p, "data-kind") or "", _attr(p, " d") or "") for p in paths]))
    if not parts:
        return None, 0
    parts.sort()
    h = hashlib.sha1(json.dumps(parts, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]
    return h, len(parts)


def word_svg(svg, p, wid, ri, colour):
    """The 2026-10-20 render (render_runs.py): the word alone, the run's letters coloured by RANK
    within the run (colour k = the run's k-th letter in reading order), other letters grey."""
    s = page_svg(svg, p)
    head = s[:s.find('>', s.find('<svg')) + 1]
    i0, j = word_span(s, wid)
    if i0 is None:
        raise KeyError((p, wid))
    stack = []
    for mm in re.finditer(r'<g[^>]*>|</g>', s[:i0]):
        if mm.group(0) == '</g>':
            stack.pop()
        else:
            stack.append(mm.group(0))
    trs = [re.search(r'transform="([^"]+)"', g).group(1) for g in stack if 'transform=' in g]
    w = s[i0:j].replace('fill="#231f20"', '')
    run_idx = sorted({int(_attr(g, "data-index")) for g in re.findall(r'<g class="letter"[^>]*>', w)
                      if _attr(g, "data-run") == str(ri)})
    rank = {ix: k for k, ix in enumerate(run_idx)}

    def col(mm):
        g = mm.group(0)
        idx = int(_attr(g, "data-index"))
        c = (PAL[rank[idx] % len(PAL)] if idx in rank else '#c8c8c8') if colour else '#333333'
        return g[:-1] + ' fill="%s">' % c
    w = re.sub(r'<g class="letter"[^>]*>', col, w)
    body = ''.join('<g transform="%s">' % t for t in trs) + '<g fill="%s">%s</g>' % (
        '#c8c8c8' if colour else '#333333', w) + '</g>' * len(trs)
    return head + body + '</svg>', run_idx


def _png(svgtext, path, z=10):
    t = path + '.svg'
    open(t, 'w', encoding='utf-8').write(svgtext)
    subprocess.run(['rsvg-convert', '-z', str(z), '-b', 'white', '-o', path, t], check=True)
    subprocess.run(['convert', path, '-trim', '+repage', '-bordercolor', 'white', '-border', '16', path], check=True)
    os.remove(t)


def render_one(args):
    """One sheet: left the word in the artwork's ink, right the run coloured, header, legend."""
    svg, out, row = args
    p, wid, ri, text, i = row["page"], row["wid"], row["run"], row["text"], row["id"]
    name = '%04d_p%03d_%s_r%d.png' % (i, p, wid.replace(':', '-'), ri)
    base = os.path.join(out, name[:-4])
    if os.path.exists(base + '.png'):
        return name, None
    try:
        sg, _ = word_svg(svg, p, wid, ri, False)
        sc, _ = word_svg(svg, p, wid, ri, True)
    except KeyError:
        return None, 'word not found'
    _png(sg, base + '_a.png')
    _png(sc, base + '_b.png')
    tiles = []
    for k, ch in enumerate(text):
        t = base + '_t%d.png' % k
        subprocess.run(['convert', '-size', '230x64', 'xc:white', '-fill', PAL[k % len(PAL)], '-draw', 'rectangle 6,8 54,56',
                        '-fill', 'black', '-font', 'DejaVu-Sans', '-pointsize', '20', '-annotate', '+62+30',
                        '%d %s' % (k + 1, NAMES[k % len(NAMES)]), '-pointsize', '34', '-annotate', '+62+60', ch, t], check=True)
        tiles.append(t)
    lab, hdr = base + '_l.png', base + '_h.png'
    subprocess.run(['convert', '-size', '1800x36', 'xc:white', '-font', 'DejaVu-Sans', '-pointsize', '22', '-fill', 'black',
                    '-annotate', '+5+26', '#%d   page %d   word %s   run %d   letters in the run: %d   (grey = other letters, not judged)'
                    % (i, p, wid, ri, len(text)), hdr], check=True)
    subprocess.run(['convert'] + tiles + ['+append', lab], check=True)
    for t in tiles:
        os.remove(t)
    subprocess.run(['convert', base + '_a.png', '-resize', 'x360', '(', '-size', '40x360', 'xc:white', ')', base + '_b.png',
                    '-resize', 'x360', '+append', '-background', 'white', '-gravity', 'west', hdr, '-append', lab, '-append',
                    base + '.png'], check=True)
    for s in ('_a.png', '_b.png', '_l.png', '_h.png'):
        os.remove(base + s)
    return name, None


def digest_rows(svg, rows):
    """Fill row['digest'] and row['n_letters_drawn'] (single process; the page text is cached)."""
    for r in sorted(rows, key=lambda r: r["page"]):
        r["digest"], r["n_letters_drawn"] = ink_digest(svg, r["page"], r["wid"], r["run"])


# ---------------------------------------------------------------- sampling

def parse_strata(spec):
    """'his=50,copy:text=150,partial=all' -> [(name, size or None)]; a name alone means 'allocate'."""
    out = []
    for part in [x for x in (spec or "").split(",") if x.strip()]:
        if "=" in part:
            n, v = part.rsplit("=", 1)
            out.append((n.strip(), None if v.strip() in ("", "auto") else ("all" if v.strip() == "all" else int(v))))
        else:
            out.append((part.strip(), None))
    return out


def allocate(spec, pops, n_total):
    """Fixed sizes as given; 'all' = the whole stratum; unsized strata share n_total minus the fixed
    sizes EQUALLY (capped by population, the remainder handed on): equal allocation makes every
    stratum's own rate equally precise, which is what a per-provenance estimate needs."""
    size = {}
    for name, v in spec:
        if v == "all":
            size[name] = pops[name]
        elif v is not None:
            size[name] = min(v, pops[name])
    free = [name for name, v in spec if v is None]
    left = max(0, (n_total or 0) - sum(size.values()))
    while free and left > 0:
        share = max(1, left // len(free))
        progressed, nxt = False, []
        for name in free:
            give = min(share, pops[name] - size.get(name, 0), left)
            progressed |= give > 0
            size[name] = size.get(name, 0) + give
            left -= give
            if size[name] < pops[name]:
                nxt.append(name)
            if left <= 0:
                break
        if not progressed:
            break
        free = nxt
    for name in free:
        size.setdefault(name, 0)
    return size


def draw(groups, size, seed):
    """Per stratum a simple random sample without replacement, reproducible from the seed: the
    stratum's runs are sorted by key first, so the draw does not depend on census order."""
    rng = random.Random(seed)
    picked = []
    for name, rows in groups.items():
        if name == "(none)" or not size.get(name):
            continue
        rows = sorted(rows, key=lambda r: (r[0], r[1], r[2]))
        sub = rng.sample(rows, size[name]) if size[name] < len(rows) else rows
        picked.extend((name, r) for r in sorted(sub, key=lambda r: (r[0], r[1], r[2])))
    return picked


def legend(text):
    return [{"n": k + 1, "ch": ch, "colour": PAL[k % len(PAL)], "name": NAMES[k % len(NAMES)]} for k, ch in enumerate(text)]


def _workflow_js(sheet_dir, n_batches):
    src = open(os.path.join(LEGACY, "judge_workflow.js"), encoding="utf-8").read()
    src = re.sub(r"const SP = '[^']*'", "const SP = '%s'" % sheet_dir, src)
    src = src.replace("${SP}/render/batches/", "${SP}/batches/")
    src = src.replace("const N = args.n", "const N = (args && args.n) || %d" % n_batches)
    return src


def cmd_census(a):
    t = time.time()
    rows = census(a.arm, a.jobs)
    by = collections.Counter(r[5] for r in rows)
    lev = collections.Counter("%s:%s" % (r[5], r[6]) for r in rows if r[6])
    print("arm %s: %d multi-letter runs in %.0fs" % (a.arm, len(rows), time.time() - t))
    for c in CLASSES:
        print("  %-12s %6d" % (c, by.get(c, 0)))
    for k, v in sorted(lev.items()):
        print("    %-26s %6d" % (k, v))
    groups = assign_strata(rows, [n for n, _ in parse_strata(a.strata)] or list(DEFAULT_STRATA))
    print("strata:", {k: len(v) for k, v in groups.items()})
    if a.out:
        json.dump({"arm": a.arm, "runs": len(rows), "classes": dict(by), "levels": dict(lev),
                   "strata": {k: len(v) for k, v in groups.items()}}, open(a.out, "w"), indent=1)


def cmd_sample(a):
    t0 = time.time()
    cuts, svg = arm_dirs(a.arm)
    spec = parse_strata(a.strata) or [(n, None) for n in DEFAULT_STRATA]
    rows = census(a.arm, a.jobs)
    groups = assign_strata(rows, [n for n, _ in spec])
    pops = {k: len(v) for k, v in groups.items()}
    if pops["(none)"]:
        print("WARNING: %d runs carry none of the named strata; the estimate will not cover them"
              % pops["(none)"], file=sys.stderr)
    size = allocate(spec, pops, a.n)
    picked = draw(groups, size, a.seed)
    sheet = a.sheet or "eye-%s-%s-s%d" % (a.arm, time.strftime("%Y%m%d"), a.seed)
    out = a.out or os.path.join(ROOT, ".cache", "eye_audit", sheet)
    os.makedirs(os.path.join(out, "png"), exist_ok=True)
    os.makedirs(os.path.join(out, "batches"), exist_ok=True)
    os.makedirs(os.path.join(out, "eyecal"), exist_ok=True)
    pool = []
    for i, (name, r) in enumerate(picked):
        pool.append({"sheet": sheet, "id": i, "arm": a.arm, "page": r[0], "wid": r[1], "run": r[2], "text": r[3],
                     "letters": r[4], "prov": r[5], "level": r[6], "tags": r[7], "stratum": name,
                     "design": "random", "stratum_pop": pops[name], "stratum_n": size[name]})
    digest_rows(svg, pool)
    bad = [p for p in pool if not p["digest"]]
    if bad:
        print("WARNING: %d sampled runs have no emitted letters for their run index: %s"
              % (len(bad), [(p["page"], p["wid"], p["run"]) for p in bad[:10]]), file=sys.stderr)
    # render (rsvg-convert + ImageMagick subprocesses; <= 3 workers)
    errs = 0
    if not a.no_render:
        with ProcessPoolExecutor(max(1, min(a.jobs, 3))) as ex:
            for p, (name, err) in zip(pool, ex.map(render_one, [(svg, os.path.join(out, "png"), p) for p in pool], chunksize=4)):
                p["png"] = name
                if err:
                    p["render_error"] = err
                    errs += 1
    # agent judge sheets: batches of 8 in a seeded shuffle (strata mixed, the judges blind to them)
    order = list(range(len(pool)))
    random.Random(a.seed + 1).shuffle(order)
    batches = []
    for b in range(0, len(order), a.batch):
        bt = [{"id": pool[i]["id"], "page": pool[i]["page"], "wid": pool[i]["wid"], "run": pool[i]["run"],
               "text": pool[i]["text"], "png": os.path.join(out, "png", pool[i]["png"]) if pool[i].get("png") else None}
              for i in order[b:b + a.batch]]
        json.dump(bt, open(os.path.join(out, "batches", "batch_%04d.json" % (b // a.batch)), "w", encoding="utf-8"),
                  ensure_ascii=False, indent=0)
        batches.append(bt)
    json.dump(batches, open(os.path.join(out, "batches.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    open(os.path.join(out, "judge_workflow.js"), "w", encoding="utf-8").write(_workflow_js(out, len(batches)))
    # his eye sheet: all of the pool, or a stratified subset (--his-strata), in its own shuffle
    his_ids = [p["id"] for p in pool]
    if a.his_strata:
        hs = dict((n, v) for n, v in parse_strata(a.his_strata))
        rng = random.Random(a.seed + 2)
        his_ids = []
        for name in groups:
            ids = [p["id"] for p in pool if p["stratum"] == name]
            k = hs.get(name)
            k = len(ids) if k in (None, "all") else min(k, len(ids))
            his_ids += sorted(rng.sample(ids, k))
    random.Random(a.seed + 3).shuffle(his_ids)
    eyecal = [{"id": pool[i]["id"], "page": pool[i]["page"], "wid": pool[i]["wid"], "run": pool[i]["run"],
               "text": pool[i]["text"], "png": pool[i].get("png"), "digest": pool[i]["digest"], "sheet": sheet,
               "hidden": {"kind": "sample:" + pool[i]["stratum"], "prov": pool[i]["prov"], "stratum": pool[i]["stratum"]},
               "letters": legend(pool[i]["text"])} for i in his_ids]
    json.dump(eyecal, open(os.path.join(out, "eyecal", "sheet.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    for p in pool:
        p["his_sheet"] = p["id"] in set(his_ids)
    cdig = hashlib.sha1(json.dumps(sorted((r[0], r[1], r[2], r[5]) for r in rows), ensure_ascii=False).encode()).hexdigest()[:16]
    header = {"sheet": sheet, "arm": a.arm, "seed": a.seed, "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
              "design": "stratified-random", "his_design": "random", "runs": len(rows), "census_digest": cdig,
              "strata": {n: {"population": pops[n], "n": size.get(n, 0)} for n, _ in spec},
              "unassigned": pops["(none)"], "n": len(pool), "his_n": len(his_ids), "dir": out,
              "classes": dict(collections.Counter(r[5] for r in rows))}
    json.dump(pool, open(os.path.join(out, "pool.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=0)
    json.dump(header, open(os.path.join(out, "census.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if not a.dry_run:
        _append(SHEETS_JSONL, [header])
        _append(POOL_JSONL, pool)
    print("sheet %s: %d runs (%s), %d batches, his sheet %d, render errors %d, %.0fs -> %s%s"
          % (sheet, len(pool), ", ".join("%s %d/%d" % (n, size.get(n, 0), pops[n]) for n, _ in spec), len(batches),
             len(his_ids), errs, time.time() - t0, out, " (dry run: volunteers jsonl untouched)" if a.dry_run else ""))


def _append(path, rows):
    with open(path, "a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------- the 2026-10-20 audit as data

LEGACY_SHEET = "eye-adopt11-2026-10-20"
LEGACY_HIS = "eyecal-2026-10-20"
# populations of the 2026-10-20 strata (eye_audit_adopt11.md), its names -> the census names here
LEGACY_POP = {"his": 1493, "text": 50244, "joint": 20226, "skeleton": 4955, "model": 12231, "unrealised": 688,
              "joint-partial": 14}
LEGACY_NAME = {"his": "his", "text": "copy:text", "joint": "copy:joint", "skeleton": "copy:skeleton",
               "model": "model", "unrealised": "unrealised", "joint-partial": "partial"}


def his_class(v):
    """The class of one of his 'wrong' verdicts, from his own words (the 2026-10-20 sheet had one
    'wrong' button; the eyecal2 server records the class directly). small-letter: the suffix
    ۥ/ۦ/small alif drawn in the last letter's colour, not a cut defect (reported.json 61) -- only
    when he named at most one letter; sliver: 'took/steal small part'; render: 'fuzzy'. Everything
    else he called wrong is wrong ink by the protocol."""
    if v.get("verdict") != "wrong":
        return v.get("verdict")
    note = (v.get("note") or "") + " " + (v.get("wrong_letters") if isinstance(v.get("wrong_letters"), str) else "")
    nl = v.get("wrong_letters")
    nsel = len(nl) if isinstance(nl, list) else len(re.findall(r"\d", nl or ""))
    if re.search(r"small part", note):
        return "sliver"
    if re.search(r"fuzzy", note):
        return "render"
    if re.search(r"small (waw|yaa|ya|aliph|alif)", note) and nsel <= 1:
        return "small-letter"
    return "wrong"


def cmd_import_legacy(a):
    meta = json.load(open(os.path.join(LEGACY, "pool_meta.json"), encoding="utf-8"))
    cal = json.load(open(os.path.join(LEGACY, "pool_cal_meta.json"), encoding="utf-8"))
    res = json.load(open(os.path.join(LEGACY, "eye_result.json"), encoding="utf-8"))
    sheet_his = json.load(open(os.path.join(LEGACY, "eyecal_sheet_2026-10-20.json"), encoding="utf-8"))
    for f in (POOL_JSONL, AGENTS_JSONL, SHEETS_JSONL, CLASSES_JSONL):
        if os.path.exists(f) and any(LEGACY_SHEET in l or LEGACY_HIS in l for l in open(f, encoding="utf-8")):
            sys.exit("%s already holds the 2026-10-20 sheet; not appending twice" % f)
    _, svg11 = arm_dirs("adopt11")
    _, svgnh = arm_dirs("nohand348")
    pool = []
    for m in meta:
        sw = [w for w in m.get("why", []) if w.startswith("sample:")]
        st = LEGACY_NAME[sw[0].split(":", 1)[1]] if sw else None
        ink = m.get("ink") or m.get("prov")
        prov = ("unrealised" if ink.startswith("model(unrealised") else "partial" if ink == "copy:joint-partial"
                else "copy" if ink.startswith("copy:") else ink)
        pool.append({"sheet": LEGACY_SHEET, "id": m["id"], "arm": "adopt11", "page": m["page"], "wid": m["wid"],
                     "run": m["run"], "text": m["text"], "letters": m.get("letters"), "prov": prov, "ink": ink,
                     "stratum": st, "design": "random" if st else "census", "why": m.get("why"),
                     "stratum_pop": LEGACY_POP[sw[0].split(":", 1)[1]] if sw else None,
                     "v3": m.get("v3"), "rules": m.get("rules")})
    for m in cal:
        pool.append({"sheet": LEGACY_SHEET, "id": m["id"], "arm": m["arm"], "page": m["page"], "wid": m["wid"],
                     "run": m["run"], "text": m["text"], "stratum": None, "design": "control", "why": m.get("why"),
                     "truth": m["truth"], "truth_basis": "min IoU to his cut %.4f" % m["min_iou"]})
    for p in pool:
        p["digest"], p["n_letters_drawn"] = ink_digest(svgnh if p["arm"] == "nohand348" else svg11,
                                                       p["page"], p["wid"], p["run"])
    pool.sort(key=lambda p: p["id"])
    dig = {p["id"]: p["digest"] for p in pool}
    agents = []
    for b in res:
        for j, jv in enumerate(b["judges"]):
            for v in jv:
                agents.append({"sheet": LEGACY_SHEET, "id": v["id"], "batch": b["batch"], "judge": j + 1, "model": "opus",
                               "verdict": v["verdict"], "confidence": v.get("confidence"),
                               "wrong_letters": v.get("wrong_letters", []), "note": v.get("note", ""),
                               "digest": dig.get(v["id"]), "protocol": "2026-10-20 judge_workflow.js"})
    last = {}
    for l in open(os.path.join(VOL, "eye_calibration.jsonl"), encoding="utf-8"):
        v = json.loads(l)
        if v.get("sheet") == LEGACY_HIS:
            last[v["id"]] = v
    kind = {x["id"]: x["hidden"]["kind"] for x in sheet_his}
    classes = [{"sheet": LEGACY_HIS, "pool_sheet": LEGACY_SHEET, "id": i, "page": v["page"], "wid": v["wid"],
                "run": v["run"], "text": v["text"], "verdict": v["verdict"], "class": his_class(v),
                "basis": "his note, tools/eye_sample.py his_class()", "kind": kind.get(i), "digest": dig.get(i),
                "t": v["t"]} for i, v in sorted(last.items())]
    hdr_strata = {LEGACY_NAME[k]: {"population": v, "n": sum(1 for p in pool if p["stratum"] == LEGACY_NAME[k])}
                  for k, v in LEGACY_POP.items()}
    headers = [{"sheet": LEGACY_SHEET, "arm": "adopt11", "seed": None, "created": "2026-10-20",
                "design": "stratified-random + v3 census + controls", "his_design": None, "runs": sum(LEGACY_POP.values()),
                "strata": hdr_strata, "n": len(pool), "dir": os.path.expanduser("~/Documents/quran-svg-backups/2026-10-20-eye-audit/pool"),
                "source": ".cache/eye_audit/{pool_meta,pool_cal_meta,eye_result}.json", "report": ".cache/reports/eye_audit_adopt11.md"},
               {"sheet": LEGACY_HIS, "pool_sheet": LEGACY_SHEET, "arm": "adopt11", "created": "2026-10-20",
                "design": "calibration: selected by the agents' verdict", "his_design": "selected-by-agent-verdict",
                "selection": {"pool:judges-wrong": "all 39 the agents called wrong",
                              "pool:judges-right": "60 random agent-right runs (48 from the random strata, 12 v3 census)",
                              "control:*": "60 nohand348 controls with IoU truth"},
                "n": len(sheet_his), "verdicts": "docs/defects/volunteers/eye_calibration.jsonl",
                "report": ".cache/reports/eye_calibration_2026-10-20.md"}]
    _append(SHEETS_JSONL, headers)
    _append(POOL_JSONL, pool)
    _append(AGENTS_JSONL, agents)
    _append(CLASSES_JSONL, classes)
    print("imported: %d pool rows (%d without a digest), %d agent votes, %d of his verdicts classed %s"
          % (len(pool), sum(1 for p in pool if not p["digest"]), len(agents), len(classes),
             dict(collections.Counter(c["class"] for c in classes))))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("census")
    c.add_argument("--arm", default="default")
    c.add_argument("--jobs", type=int, default=3)
    c.add_argument("--strata", default="")
    c.add_argument("--out")
    s = sub.add_parser("sample")
    s.add_argument("--arm", default="default")
    s.add_argument("--n", type=int, default=0, help="total runs, shared equally by strata given without a size")
    s.add_argument("--seed", type=int, default=20261021)
    s.add_argument("--strata", default="", help="name=size,...; name alone = equal share of --n; size 'all'")
    s.add_argument("--his-strata", default="", help="his eye sheet as a stratified subset of the pool (default all)")
    s.add_argument("--sheet")
    s.add_argument("--out")
    s.add_argument("--batch", type=int, default=8)
    s.add_argument("--jobs", type=int, default=3)
    s.add_argument("--no-render", action="store_true")
    s.add_argument("--dry-run", action="store_true", help="write the sheet dir only, not the volunteers jsonl")
    sub.add_parser("import-legacy")
    a = ap.parse_args()
    if os.environ.get("QSVG_ROOT"):
        print("note: QSVG_ROOT is set; letter tools read this repo's caches regardless", file=sys.stderr)
    if getattr(a, "jobs", 3) > 3:
        a.jobs = 3
    {"census": cmd_census, "sample": cmd_sample, "import-legacy": cmd_import_legacy}[a.cmd](a)


if __name__ == "__main__":
    main()
