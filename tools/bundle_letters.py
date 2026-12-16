#!/usr/bin/env python3
"""The letter layer, packaged for the production bundle.

The letter build (`tools/emit_letters.py`, shipped arm in .cache/letters-svg/hafs-kfqc) is
emitted ON TOP OF the dev-profile word pages: it keeps everything the review loop needs --
data-eid, data-sig, data-qpc, the ayah polygons, and per-letter provenance (data-run, data-src,
data-conf). A consumer needs none of that, and the bundle never re-runs the letter model, so
the production profile is derived here by a TEXT transform of the letter build's own pages:

    to_production(svg)   -> the page a consumer gets (FORMAT.md §6.9)

It does exactly what the word emitter's production branch (`assign_words._PROD`) does to a
word page, and nothing else:

  * drops every <path class="ayahPolygon"> (dev only, FORMAT §2), and on p1-2 the translate
    group that held only them;
  * a word group keeps data-wid, data-w and data-uthmani only (the four derived text forms
    ship in index/by-page/NNN.json, FORMAT §6.1);
  * a path loses data-eid and data-sig (review handles; dev only);
  * a <g class="ligature"> wrapper is unwrapped, its children kept in place;
  * drops p17's page furniture, which lies wholly outside the viewBox (tools/page_furniture.py);

and, for the letter layer only:

  * a <g class="letter"> keeps data-index, data-text, data-at and data-unsplit, and loses
    data-run, data-src and data-conf (build provenance, not a property of the ink);
  * a path keeps data-cut and a mark's data-at, and loses data-fused="hamza", the flag
    build_letter_cuts._fused_hamza_bodies writes at the two fused-hamza sites (p324 21:28:4,
    p341 22:76:4). Decided 2026-10-21: STRIPPED, not shipped. It carries nothing the path
    does not already say -- it is written only beside data-kind="body" data-mark="hamza",
    and those two are the fact (one outline is the alif's body and the hamza; exactly 2
    body paths in the 604 adopt11 pages carry data-mark, both these). It is a build-side
    flag like data-run/src/conf, and the attribute name is already the word emitter's
    (assign_words writes data-fused="1" on a MARK for a compound mark drawn as one contour;
    0 occurrences in any page today, but a live code path), so shipping it would give one
    name two meanings. The dev profile keeps it, as it keeps the provenance.

No path's `d` changes, no element is added, removed or reordered. That the transform equals
the production emitter is MEASURED, not argued: to_production(dev word page) must be
byte-identical to `QSVG_PROFILE=production assign_page()` -- `--prove-words DEV PROD` below.

    python3 tools/bundle_letters.py --prove-words .cache/words-svg/hafs-kfqc STAGE 1 60
    python3 tools/bundle_letters.py --census .cache/letters-svg/hafs-kfqc 1 604
"""
import argparse
import os
import collections
import re
import sys

_G = re.compile(r"<g\b[^>]*>|</g>")
_POLY = re.compile(r'<path class="ayahPolygon"[^>]*/>')
# pages 1-2: the frame normalisation wraps the polygons in their own translate group, and the
# production emitter writes no such group (measured: the only difference on p1/p2)
_POLY_GROUP = re.compile(r'<g transform="[^"]*">(?:<path class="ayahPolygon"[^>]*/>)+</g>')
_WORD_OPEN = re.compile(r'<g class="word"([^>]*)>')
_LIG_OPEN = re.compile(r'<g class="ligature"[^>]*>')
_PATH_DEV = re.compile(r' data-(?:eid|sig)="[^"]*"')
_LETTER_OPEN = re.compile(r'<g class="letter"([^>]*)>')
_LETTER_DEV = re.compile(r' data-(?:run|src|conf)="[^"]*"')
# the letter build's own flag on a path (see the module docstring): exactly this value, so a
# word-level data-fused="1", should the word emitter ever write one, is left to the word
# emitter's own production branch and would show up in --prove-words rather than vanish
_PATH_LETTER_DEV = re.compile(r' data-fused="hamza"')
_ATTR = re.compile(r'([\w:-]+)="([^"]*)"')

# what a production letter group carries, in the order the letter emitter writes them
LETTER_ATTRS = ("data-text", "data-index", "data-unsplit", "data-at")
WORD_ATTRS = ("data-wid", "data-w", "data-uthmani")


def attrs(tag_inner):
    return dict(_ATTR.findall(tag_inner))


def _word_open_prod(m):
    a = attrs(m.group(1))
    return '<g class="word"%s>' % "".join(
        ' %s="%s"' % (k, a[k]) for k in WORD_ATTRS if k in a)


def _unwrap(s, open_re):
    """Remove every group whose open tag matches `open_re`, keeping its children in place."""
    out, pos, drop = [], 0, []      # drop: stack of booleans, one per open <g> on the path
    for t in _G.finditer(s):
        tok = t.group(0)
        out.append(s[pos:t.start()])
        pos = t.end()
        if tok == "</g>":
            if drop.pop():
                continue
            out.append(tok)
        else:
            d = bool(open_re.match(tok))
            drop.append(d)
            if not d:
                out.append(tok)
    out.append(s[pos:])
    return "".join(out)


def to_production(svg):
    """The production profile of a dev-profile page (word build or letter build)."""
    from page_furniture import drop_page_furniture   # p17's off-page ink, as the word emitter drops it
    s = _POLY.sub("", _POLY_GROUP.sub("", drop_page_furniture(svg)))
    if '<g class="ligature"' in s:
        s = _unwrap(s, _LIG_OPEN)
    s = _WORD_OPEN.sub(_word_open_prod, s)
    s = re.sub(r"<path\b[^>]*>",
               lambda m: _PATH_LETTER_DEV.sub("", _PATH_DEV.sub("", m.group(0))), s)
    s = _LETTER_OPEN.sub(lambda m: '<g class="letter"%s>' % _LETTER_DEV.sub("", m.group(1)), s)
    return s


# ------------------------------------------------------------- one character, one element (2026-10-23)
# Abdullah: "each unicode char in text should be split in svg" -- every character of the word's KFGQPC text
# (`data-qpc`) answered by its own element. tools/audit_bundle_text.py found four kinds of gap on v1.2.0's
# first bundle where the ink is present but grouped or labelled against the other spelling; this pass
# closes them on the dev page, before the production transform, moving and labelling paths only (the
# proof against the word page still runs after it: same ink, every path's `d` unchanged).
#   TATWEEL  (his rule: "tatweel should be part of prev letter") -- a tatweel has no shape of its own in this
#            print, it is the stretched joint of the letter before: an inkless tatweel letter group merges
#            into the previous letter group, and a tatweel offset no group claims is added to it.
#   HAMZA-MADDA  أٓ: uthmani spells ءَا, so the build files the hamza as an inkless letter group "ٔ" holding the
#            madda drawn as a "fatha"; the group merges into the alif (أ, the next group) and that mark is
#            the maddah of the following ٓ.
#   SAKTAH/SEEN  an unlinked saktah / seen-reading mark takes the word's only unclaimed ۜ.
#   The sajdah sign and line stay SEPARATE (Abdullah, 2026-10-23): an ayah-level sign, not linked to the
#   word's ۩, which stays a text-only character.
TATWEEL, HAMZA_ABOVE, MADDA, SEEN_SMALL, SAJDAH = "\u0640", "\u0654", "\u0653", "\u06dc", "\u06e9"
ALEF_HAMZA = "\u0623\u0625\u0622\u0672\u0673"
_DAT = re.compile(r' data-at="([\d ]*)"')


def _set_at(tag, ats):
    ats = " ".join(str(i) for i in sorted(set(ats)))
    if _DAT.search(tag):
        return _DAT.sub(' data-at="%s"' % ats, tag, count=1)
    return tag.replace("<path", '<path data-at="%s"' % ats, 1) if tag.startswith("<path") \
        else tag.replace('<g class="letter"', '<g class="letter" data-at="%s"' % ats, 1)


def _link_word(inner, qpc, st):
    groups = []
    for m in _LETTER_OPEN.finditer(inner):
        depth = 0
        for t in _G.finditer(inner, m.start()):
            depth += -1 if t.group(0) == "</g>" else 1
            if depth == 0:
                a = attrs(m.group(1))
                groups.append({"open": inner[m.start():m.end()], "body": inner[m.end():t.start()],
                               "s": m.start(), "e": t.end(), "text": a.get("data-text", ""),
                               "at": [int(x) for x in (a.get("data-at") or "").split()]})
                break
    if not groups:
        return inner
    head, tail = inner[:groups[0]["s"]], inner[groups[-1]["e"]:]
    seps = [inner[groups[i]["e"]:groups[i + 1]["s"]] for i in range(len(groups) - 1)]
    has_body = lambda g: 'data-kind="body"' in g["body"]
    changed = False
    # TATWEEL: merge an inkless tatweel group into the previous group
    k = 1
    while k < len(groups):
        g = groups[k]
        if not has_body(g) and (g["text"] == TATWEEL or (g["at"] and all(i < len(qpc) and qpc[i] == TATWEEL for i in g["at"]))):
            prev = groups[k - 1]
            prev["at"] = prev["at"] + g["at"]
            prev["text"] += TATWEEL
            prev["body"] += g["body"]
            del groups[k]; del seps[k - 1]
            st["tatweel-merged"] += 1; changed = True
            continue
        k += 1
    # HAMZA-MADDA: an inkless, unlinked hamza group merges into the alif after it
    k = 0
    while k < len(groups) - 1:
        g, nx = groups[k], groups[k + 1]
        if g["text"] == HAMZA_ABOVE and not g["at"] and not has_body(g) and nx["at"] \
                and qpc[nx["at"][0]:nx["at"][0] + 1] in tuple(ALEF_HAMZA):
            i = nx["at"][0] + 1
            body = g["body"]
            if i < len(qpc) and qpc[i] == MADDA and 'data-at="%d"' % i not in inner:
                def fix(m):
                    t = m.group(0)
                    if 'data-mark="fatha"' in t and not _DAT.search(t):
                        st["madda-linked"] += 1
                        return _set_at(t.replace('data-mark="fatha"', 'data-mark="maddah"'), [i])
                    return t
                body = re.sub(r"<path\b[^>]*>", fix, body)
            nx["body"] = body + nx["body"]
            del groups[k]
            if k < len(seps):
                del seps[k]
            st["hamza-merged"] += 1; changed = True
            continue
        k += 1
    # TATWEEL offsets no group claims: to the letter before them in the text
    claimed = {i for g in groups for i in g["at"]}
    for i, ch in enumerate(qpc):
        if ch == TATWEEL and i not in claimed:
            before = [g for g in groups if g["at"] and max(g["at"]) < i]
            if before:
                g = max(before, key=lambda g: max(g["at"]))
                g["at"] = g["at"] + [i]; g["text"] += TATWEEL
                st["tatweel-added"] += 1; changed = True
    if changed:
        out = [head]
        for n, g in enumerate(groups):
            op = re.sub(r' data-index="\d+"', ' data-index="%d"' % n, g["open"])
            op = re.sub(r' data-text="[^"]*"', ' data-text="%s"' % g["text"], op)
            if g["at"]:
                op = _set_at(op, g["at"])
            out.append(op + g["body"] + "</g>")
            if n < len(seps):
                out.append(seps[n])
        out.append(tail)
        inner = "".join(out)
    # SAKTAH / SEEN: unlinked marks take the word's only unclaimed character of their kind
    claimed = {int(x) for m in _DAT.finditer(inner) for x in m.group(1).split()}
    for names, ch in ((("saktah", "seen-reading"), SEEN_SMALL),):
        free = [i for i, c in enumerate(qpc) if c == ch and i not in claimed]
        if len(free) != 1:
            continue
        def link(m):
            t = m.group(0)
            if 'data-kind="mark"' in t and not _DAT.search(t) and any('data-mark="%s"' % n in t for n in names):
                st["%s-linked" % names[0]] += 1
                return _set_at(t, free)
            return t
        inner = re.sub(r"<path\b[^>]*>", link, inner)
    return inner


def text_link(svg, stats=None):
    """`svg` (a dev-profile letter page) with every KFGQPC character answered by its own element, as far
    as the ink allows without a new cut (see the block comment above). `stats` collects what moved."""
    st = stats if stats is not None else collections.Counter()
    parts, pos = [], 0
    for _wid, a, inner, s, e in word_groups(svg):
        qpc = a.get("data-qpc") or ""
        op_end = svg.index(">", s) + 1
        parts.append(svg[pos:op_end])
        parts.append(_link_word(inner, qpc, st) if qpc else inner)
        parts.append("</g>")
        pos = e
    parts.append(svg[pos:])
    return "".join(parts)


# ------------------------------------------------------------- the hizb sign is text (2026-10-31)
# Abdullah, 2026-10-31: the rubʿ sign ۞ (U+06DE) becomes part of the word TEXT, so its ink links 1-to-1
# to a character. QSVG_BUNDLE_HIZB=0 restores the earlier bundle byte for byte.
#
# What the text is. The KFGQPC word-by-word source (.cache/wbw/hafs.json, UthmanicHafs v3.0) keeps ۞ out
# of every word's `t` and records it as a mark {"k": "hizb", "at": "before"} on 199 words. The release it
# was read from (UthmanicHafs-v-3.0.docx) and the Complex's own v2.0 data (hafsData_v2-0.csv) both print
# it as "۞" + U+00A0 NO-BREAK SPACE + the word, 199 of 199, with an ordinary space before the sign. So
# the sign is its own token, bound to the word by a no-break space: the marked word's display forms
# (qpc, uthmani, imlaei) gain HIZB_PREFIX = "۞ "; rasm and search, the folded keys, do not.
#
# What the ink is. The word build emits the rosette as a standalone path in its own
# <g class="hizb-mark"> (division-mark in the v1.1.2 names) immediately before the ayah's first
# element -- outside every word group. That group moves, whole and verbatim, to be the marked word's
# first child; its path loses data-standalone (it now belongs to a word) and gains data-at="0", and
# every other data-at in the word shifts by len(HIZB_PREFIX). Regrouping is pixel-identical only when
# the group's ancestors and the word's carry the same transforms, so the move is made only then;
# anything else is counted out loud, never skipped in silence.
HIZB, HIZB_PREFIX = "۞", "۞ "
_HIZB_G = re.compile(r'<g class="(?:hizb-mark|division-mark)"([^>]*)>')
_HIZB_W = None
_HIZB_LINKED = re.compile(r'<path data-at="\d+"[^>]*data-mark="hizb"')


def hizb_words():
    """The global word ids (`w`) the KFGQPC source marks with the hizb sign before them."""
    global _HIZB_W
    if _HIZB_W is None:
        import json
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        name = "quran-text-hafs.json" if os.environ.get("QSVG_QTEXT") == "1" else "hafs.json"
        src = os.path.join(here, ".cache", "wbw", name)
        if not os.path.exists(src):
            src = os.path.join(os.environ.get("QSVG_ROOT", here), ".cache", "wbw", name)
        d = json.load(open(src, encoding="utf-8"))
        if d["words"] and isinstance(d["words"][0], str):
            # the current quran-text file: columnar, the signs in their own layer (qt_norm.load)
            import qt_norm
            _HIZB_W = {w["w"] for w in qt_norm.load(d)[0]
                       if any(m["side"] == "before" and m["sign"] == HIZB for m in w["marks"])}
        else:
            _HIZB_W = {w["w"] for w in d["words"]
                       if any(m.get("k") == "hizb" and m.get("at") == "before"
                              and m.get("sign") == HIZB for m in w.get("marks", []))}
    return _HIZB_W


def hizb_on():
    return os.environ.get("QSVG_BUNDLE_HIZB", "1") != "0"


def _frames(svg):
    """{offset of each <g> open tag: (transforms of its ancestors, of its ancestors and itself)}."""
    out, stack = {}, []
    for t in _G.finditer(svg):
        tok = t.group(0)
        if tok == "</g>":
            stack.pop()
            continue
        m = re.search(r' transform="([^"]*)"', tok)
        stack.append(m.group(1) if m else None)
        out[t.start()] = (tuple(x for x in stack[:-1] if x), tuple(x for x in stack if x))
    return out


_TR = re.compile(r"translate\(\s*([-\d.]+)[\s,]+([-\d.]+)\s*\)$")


def _translate_delta(fa, fw):
    """"translate(dx dy)" that carries ink drawn under frame chain `fa` into chain `fw` unchanged, when
    the two differ only in their last transform and both of those are plain translations (two
    translate groups of one line: p17 2:106:1, p144 6:127:1). Exact decimal arithmetic. Else None."""
    from decimal import Decimal
    if len(fa) != len(fw) or not fa or fa[:-1] != fw[:-1]:
        return None
    a, b = _TR.match(fa[-1]), _TR.match(fw[-1])
    if not a or not b:
        return None
    dx, dy = (Decimal(a.group(k)) - Decimal(b.group(k)) for k in (1, 2))
    return "translate(%s %s)" % tuple(format(v.normalize(), "f") if v else "0" for v in (dx, dy))


def _group_end(svg, start):
    depth = 0
    for t in _G.finditer(svg, start):
        depth += -1 if t.group(0) == "</g>" else 1
        if depth == 0:
            return t.end()
    raise ValueError("unclosed group at %d" % start)


def _shift_at(inner, k):
    return _DAT.sub(lambda m: ' data-at="%s"' % " ".join(str(int(x) + k) for x in m.group(1).split()),
                    inner)


def _prefix_word_open(tag):
    """The word open tag with the display forms (either vocabulary) prefixed with the sign."""
    def fix(m):
        v = m.group(2)
        return m.group(0) if v.startswith(HIZB) else ' %s="%s%s"' % (m.group(1), HIZB_PREFIX, v)
    return re.sub(r' (data-(?:qpc|uthmani|rasm-uthmani|imlaei|rasm-imlai))="([^"]*)"', fix, tag)


def hizb_link(svg, stats=None):
    """`svg` (any profile, either vocabulary) with each hizb rosette moved into the word it stands
    before, linked to the ۞ that word's text now begins with (see the block comment above)."""
    st = stats if stats is not None else collections.Counter()
    marked = hizb_words()
    words = word_groups(svg)
    frames = None
    moves = []                      # (group start, group end, word index)
    for g in _HIZB_G.finditer(svg):
        ga = attrs(g.group(1))
        aid = ga.get("data-aid") or ga.get("data-ayah-key")
        nxt = next((i for i, w in enumerate(words) if w[3] > g.start()), None)
        if nxt is None:
            st["hizb-no-word-after"] += 1
            continue
        wid, wa = words[nxt][0], words[nxt][1]
        if int(wa.get("data-w") or 0) not in marked or wid.rsplit(":", 1)[0] != aid:
            st["hizb-not-before-its-word"] += 1
            continue
        if frames is None:
            frames = _frames(svg)
        # the rosette's ink is drawn under its ancestors now, under the word's frame after the move
        fa, fw = frames[g.start()][0], frames[words[nxt][3]][1]
        xf = None
        if fa != fw:
            xf = _translate_delta(fa, fw)
            if xf is None:
                st["hizb-frame-differs"] += 1
                continue
            st["hizb-frame-compensated"] += 1
        moves.append((g.start(), _group_end(svg, g.start()), nxt, xf))
    if not moves:
        return svg
    by_word = {i: (s, e, xf) for s, e, i, xf in moves}
    out, pos = [], 0
    cut = sorted([(s, e) for s, e, _, _ in moves] + [(w[3], w[4]) for i, w in enumerate(words) if i in by_word])
    for s, e in cut:
        out.append(svg[pos:s])
        pos = e
        if any(s == m[0] for m in moves):
            continue                                    # the rosette leaves its old place
        i = next(k for k, w in enumerate(words) if w[3] == s)
        gs, ge, xf = by_word[i]
        grp = svg[gs:ge]
        if xf:
            grp = grp.replace(">", ' transform="%s">' % xf, 1)
        grp = re.sub(r'(<path\b[^>]*data-mark="hizb")([^>]*>)',
                     lambda m: (m.group(1) + m.group(2)).replace(' data-standalone="1"', "")
                     .replace("<path", '<path data-at="0"', 1), grp)
        open_end = svg.index(">", s) + 1
        out.append(_prefix_word_open(svg[s:open_end]))
        out.append(grp + _shift_at(svg[open_end:e - len("</g>")], len(HIZB_PREFIX)) + "</g>")
        st["hizb-linked"] += 1
    out.append(svg[pos:])
    return "".join(out)


# ------------------------------------------------------------- reading a page

def word_groups(svg):
    """[(wid, open_tag_attrs, inner_text, start, end)] for every <g class="word">, in order.

    `start`/`end` bound the whole group including its own tags."""
    out = []
    for m in _WORD_OPEN.finditer(svg):
        depth = 0
        for t in _G.finditer(svg, m.start()):
            depth += -1 if t.group(0) == "</g>" else 1
            if depth == 0:
                a = attrs(m.group(1))
                # the word key under either vocabulary: this branch's data-wid, or
                # data-word-key once tools/vocab_rename.py has run (the v1.1.2 names)
                out.append((a.get("data-wid") or a.get("data-word-key"), a,
                            svg[m.end():t.start()], m.start(), t.end()))
                break
    return out


def outside_words(svg):
    """The page with every word group's CONTENT removed (open/close tags kept)."""
    parts, pos = [], 0
    for _wid, _a, _inner, a, b in word_groups(svg):
        parts.append(svg[pos:svg.index(">", a) + 1])      # up to and including the open tag
        parts.append("</g>")
        pos = b
    parts.append(svg[pos:])
    return "".join(parts)


def letter_groups(inner):
    """[(attrs, inner)] for each <g class="letter"> directly inside a word's text."""
    out = []
    for m in _LETTER_OPEN.finditer(inner):
        depth = 0
        for t in _G.finditer(inner, m.start()):
            depth += -1 if t.group(0) == "</g>" else 1
            if depth == 0:
                out.append((attrs(m.group(1)), inner[m.end():t.start()]))
                break
    return out


def paths(text):
    """[attrs] of every <path> in `text` (attrs include 'd')."""
    return [attrs(m.group(1)) for m in re.finditer(r"<path\b([^>]*?)/?>", text)]


# ------------------------------------------------------------- ink conservation

def _key(a):
    """A path's identity for conservation: every attribute but the glyph link (data-at), which
    the letter build adds, and data-cut, which marks a piece the cutter produced."""
    return tuple(sorted((k, v) for k, v in a.items() if k not in ("data-at", "data-cut")))


STEPS = 48          # flatten steps per curve segment; 12 left polyline error at the 1-px level
# How far a cut piece may stray from the outline it was cut from, in page units. 1/8 unit
# measured as 2 px at 16 px/u: on p223 11:17:2 a piece whose vertices all sit within 0.007u
# of its source read as 1 px "added" at 8 px/u with a 1-px dilation (grid quantisation), and
# 0 at 16 px/u r=2 and 32 px/u r=4 -- the same tolerance on finer grids.
TOL_U, Z = 0.125, 16


def compare_word_ink(letter_inner, ref_inner, z=Z):
    """Prove one word's letter-layer ink against the same word in the word-level page.

    Every path that is not a cut piece must appear in the reference VERBATIM (all attributes
    and `d`, as a multiset), so marks and uncut letter ink are proven exactly. One exception
    is named, not hidden: a path whose geometry (`d`, fill) is the reference's but whose
    LABEL changed (`data-kind`/`data-mark`) counts as `relabel` -- the fused-hamza sites,
    where the letter build files the hamza that draws an alef's seat as that letter's body:
    `data-kind="body" data-mark="hamza"` against the word page's `data-kind="mark"
    data-mark="hamza"` (the build's own `data-fused` flag is stripped by to_production). The reference
    paths left over are the contours the cutter divided; the cut pieces must cover exactly
    them, measured as an evenodd raster at `z` px per unit: the union of the pieces against
    the union of the sources. Returns a dict:

        extra     non-cut paths in the letter word that the reference does not have
        relabel   [(from, to)] paths with the reference's geometry under another label
        sources   reference paths the letter word does not carry verbatim (the cut sources)
        pieces    cut pieces in the letter word
        ink_px    source ink pixels; xor_px  pixels where pieces and sources disagree
        lost_px   source ink farther than TOL_U from any piece (ink removed or moved)
        added_px  piece ink farther than TOL_U from any source (ink added or moved)
    """
    from collections import Counter
    lp, rp = paths(letter_inner), paths(ref_inner)
    ref = Counter(_key(a) for a in rp)
    pieces, unmatched = [], []
    for a in lp:
        if a.get("data-cut") == "1":
            pieces.append(a)
            continue
        k = _key(a)
        if ref[k] > 0:
            ref[k] -= 1
        else:
            unmatched.append(a)
    geom = lambda a: (a.get("d"), a.get("fill"), a.get("fill-rule"))
    extra, relabel = 0, []
    for a in unmatched:
        hit = next((k for k, n in ref.items() if n > 0 and geom(dict(k)) == geom(a)), None)
        if hit is None:
            extra += 1
            continue
        ref[hit] -= 1
        h = dict(hit)
        relabel.append(("%s/%s" % (h.get("data-kind"), h.get("data-mark")),
                        "%s/%s" % (a.get("data-kind"), a.get("data-mark"))))
    sources = [dict(k) for k, n in ref.items() for _ in range(n)]
    res = {"extra": extra, "relabel": relabel, "sources": len(sources),
           "pieces": len(pieces), "ink_px": 0, "xor_px": 0, "lost_px": 0, "added_px": 0}
    if not sources and not pieces:
        return res
    if not sources or not pieces:
        res["xor_px"] = res["lost_px"] = res["added_px"] = -1   # a piece from nothing, or ink with no piece
        return res
    import numpy as np
    from scipy import ndimage
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from tools import letters_lib as L
    sp = [L.flatten(a["d"], STEPS) for a in sources]
    pp = [L.flatten(a["d"], STEPS) for a in pieces]
    x0, y0, x1, y1 = L.bbox([q for ps in sp + pp for q in ps])
    fr = (x0 - 1, y0 - 1, x1 - x0 + 2, y1 - y0 + 2)
    acc_s = np.logical_or.reduce([L.raster(ps, *fr, z) for ps in sp])
    acc_p = np.logical_or.reduce([L.raster(ps, *fr, z) for ps in pp])
    res["ink_px"] = int(acc_s.sum())
    res["xor_px"] = int((acc_s ^ acc_p).sum())
    # The pieces are the cutter's output, re-approximated curves along the outer contour: a
    # boundary pixel can flip either way (that count doubles with the zoom -- a perimeter).
    # Ink missing or moved by more than TOL_U survives a TOL_U dilation of the other side;
    # boundary jitter does not.
    grow = ndimage.generate_binary_structure(2, 2)
    r = max(1, int(round(TOL_U * z)))
    res["lost_px"] = int((acc_s & ~ndimage.binary_dilation(acc_p, grow, iterations=r)).sum())
    res["added_px"] = int((acc_p & ~ndimage.binary_dilation(acc_s, grow, iterations=r)).sum())
    return res


def prove_page(letter_svg, word_svg, z=Z):
    """Prove one production letter page against the production WORD page of the same build.

    Returns {problem: [detail, ...]} -- empty when the page passes:
      words     the two pages do not hold the same word groups, in the same order
      outside   anything outside the word groups' content differs (header ink, medallions,
                lines, ayah groups, the word groups' own open tags); data-decomposition is
                the one attribute expected to differ, "letter" against "word"
      extra     a non-cut path in a letter word the word page does not have verbatim
      ink       a word whose cut pieces lose or add ink farther than TOL_U from the outline
                they were cut from
    and, NOT a failure, reported so it is never silent:
      relabel   a path drawn exactly as in the word page under another label (wid:from>to)
      noletter  a word holding letter ink (data-kind="body") with no letter group, or a body
                path outside every letter group
    """
    bad = {}
    # A bundle page may carry the v1.1.2 vocabulary (tools/vocab_rename.py, run at bundle
    # time) while the word page it is proven against is the staged one, in this branch's
    # names. Names are not ink: when the two differ, both go through the same idempotent
    # rename first, so the proof reads the same page under one vocabulary. When they agree
    # nothing is touched.
    import vocab_rename as _VR
    if _VR.sniff(letter_svg) != _VR.sniff(word_svg):
        letter_svg, word_svg = _VR.rename_svg(letter_svg), _VR.rename_svg(word_svg)
    if _HIZB_LINKED.search(letter_svg):
        # the bundle moved each hizb rosette into its word (hizb_link): the word page gets the same
        # regrouping, so the proof below still compares every path verbatim. The move itself
        # changes no path and no frame (hizb_link refuses or compensates one that would).
        word_svg = hizb_link(word_svg)
    lw, rw = word_groups(letter_svg), word_groups(word_svg)
    if [w[0] for w in lw] != [w[0] for w in rw]:
        bad.setdefault("words", []).append("%d vs %d word groups" % (len(lw), len(rw)))
        return bad
    lo = outside_words(letter_svg).replace(
        'data-decomposition="letter"', 'data-decomposition="word"', 1)
    ro = outside_words(word_svg)
    if lo != ro:
        i = next((k for k in range(min(len(lo), len(ro))) if lo[k] != ro[k]),
                 min(len(lo), len(ro)))
        bad.setdefault("outside", []).append("first difference at char %d" % i)
    for (wid, _a, li, _s, _e), (_w2, _a2, ri, _s2, _e2) in zip(lw, rw):
        if 'data-kind="body"' in li:
            loose = re.sub(r'<g class="letter"[^>]*>.*?</g>', "", li, flags=re.S)
            if '<g class="letter"' not in li or 'data-kind="body"' in loose:
                bad.setdefault("noletter", []).append(wid)
        r = compare_word_ink(li, ri, z)
        if r["extra"]:
            bad.setdefault("extra", []).append("%s:%d" % (wid, r["extra"]))
        for f, t in r["relabel"]:
            bad.setdefault("relabel", []).append("%s:%s>%s" % (wid, f, t))
        if r["lost_px"] or r["added_px"]:
            bad.setdefault("ink", []).append("%s:lost=%d,added=%d,sources=%d,pieces=%d" % (
                wid, r["lost_px"], r["added_px"], r["sources"], r["pieces"]))
    return bad


def prove_page_files(job):
    """ProcessPool entry: (page, letter_prod_path, word_prod_path) -> (page, problems, n_letters).

    `problems` may hold the key "relabel", which is reported and is not a failure."""
    page, lpath, wpath = job
    with open(lpath, encoding="utf-8") as fh:
        ls = fh.read()
    with open(wpath, encoding="utf-8") as fh:
        ws = fh.read()
    return page, prove_page(ls, ws), ls.count('<g class="letter"')


# -------------------------------------------------------------------- CLI

def _prove_words(dev_dir, prod_dir, first, last):
    bad = []
    for p in range(first, last + 1):
        dev = open(os.path.join(dev_dir, "%03d.svg" % p), encoding="utf-8").read()
        prod = open(os.path.join(prod_dir, "%03d.svg" % p), encoding="utf-8").read()
        got = to_production(dev)
        if got != prod:
            i = next((k for k in range(min(len(got), len(prod))) if got[k] != prod[k]),
                     min(len(got), len(prod)))
            bad.append(p)
            print("p%03d DIFFERS at char %d (%d vs %d chars)\n  transform: %r\n  emitter:   %r"
                  % (p, i, len(got), len(prod), got[max(0, i - 80):i + 80],
                     prod[max(0, i - 80):i + 80]))
    n = last - first + 1
    print("to_production(dev) == production emitter: %d of %d pages%s"
          % (n - len(bad), n, "" if not bad else "; differ %s" % bad[:10]))
    return 1 if bad else 0


def _census(letters_dir, first, last):
    import collections
    c = collections.Counter()
    for p in range(first, last + 1):
        s = to_production(open(os.path.join(letters_dir, "%03d.svg" % p),
                               encoding="utf-8").read())
        c["pages"] += 1
        c["bytes"] += len(s.encode())
        c["letters"] += s.count('<g class="letter"')
        c["unsplit"] += s.count('data-unsplit="1"')
    print(dict(c))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--prove-words", nargs=2, metavar=("DEV_DIR", "PROD_DIR"))
    ap.add_argument("--census", metavar="LETTERS_DIR")
    ap.add_argument("first", nargs="?", type=int, default=1)
    ap.add_argument("last", nargs="?", type=int, default=604)
    a = ap.parse_args(argv)
    if a.prove_words:
        return _prove_words(*a.prove_words, a.first, a.last)
    if a.census:
        return _census(a.census, a.first, a.last)
    ap.error("nothing to do")


if __name__ == "__main__":
    sys.exit(main())
