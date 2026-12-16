#!/usr/bin/env python3
"""Shared geometry and text tables for the letter-level decomposition.

Spec: docs/superpowers/specs/2026-09-05-letter-level-decomposition-design.md

What lives here:
  * path parsing / flattening / evenodd rasterising of the page paths (which are in
    the page-path coordinate system: y UP, under the page's flipping matrix);
  * `cut_run()` — split one run contour by cut polylines into per-letter pieces, all
    boundary curves the run's own except the cut line (this is why the pixel gate
    holds: measured 2026-09-04, max alpha diff 17/255 with no overlap);
  * `letters_of()` — the per-letter expectation (marks, dots, joining) read from the
    uthmani text with the SAME tables `assign_words.py` uses. The tables are parsed
    out of that file's source at import time rather than copied, so they cannot drift.
  * `letters_of_qpc()` — the same thing keyed on the KFGQPC text instead, with the text
    OFFSET of every letter and every mark, and with what counts as a glyph, what joins
    what and what each mark is called all ASKED of the font and the mushaf rather than
    tabulated (`glyph_map()`, `body_code_points()`, `joining()`, `qpc_mark_labels()`);
    `align_to_qpc()` pairs it against a cut built on uthmani. See docs/GLYPH-LINK.md.
  * `read_words()` — the word-level SVG as data.
"""
import ast
import io
import json
import math
import os
import re
import subprocess
import unicodedata

import numpy as np
import pathops
from PIL import Image, ImageDraw

ROOT = os.environ.get("QSVG_ROOT") or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.dirname(os.path.abspath(__file__))
# QSVG_WORDS_SVG=<dir> reads the word build from elsewhere (a word-pipeline arm under test);
# unset, the shipped .cache/words-svg/hafs-kfqc as always.
WORDS_SVG = (os.environ.get("QSVG_WORDS_SVG")
             or os.path.join(ROOT, ".cache", "words-svg", "hafs-kfqc"))
# QSVG_LETTERS_TAG=<tag> keeps a second build side by side (cuts-<tag>, letters-svg-<tag>)
BUILD_TAG = os.environ.get("QSVG_LETTERS_TAG", "")
CUTS_DIR = os.path.join(ROOT, ".cache", "letters", "cuts" + ("-" + BUILD_TAG if BUILD_TAG else ""))
LETTERS_SVG = os.path.join(ROOT, ".cache", "letters-svg" + ("-" + BUILD_TAG if BUILD_TAG else ""), "hafs-kfqc")

NUM = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_CMD = re.compile(r"([MmLlHhVvCcSsQqTtZz])([^MmLlHhVvCcSsQqTtZz]*)")


class CutError(Exception):
    def __init__(self, why, **info):
        super().__init__(why)
        self.why = why
        self.info = info


# ----------------------------------------------------------------------------
# tables, parsed from assign_words.py so they cannot drift from the pipeline
# ----------------------------------------------------------------------------
def _pipeline_tables():
    src = open(os.path.join(TOOLS, "assign_words.py"), encoding="utf-8").read()
    tree = ast.parse(src)
    want = {"HARAKA", "DOTS", "NONJOIN", "HAMZA_MAP"}
    out = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name) and node.targets[0].id in want:
            v = node.value
            # the tables are literals, except NONJOIN = set("…"): unwrap that one call
            if isinstance(v, ast.Call) and isinstance(v.func, ast.Name) and v.func.id == "set":
                out[node.targets[0].id] = set(ast.literal_eval(v.args[0]))
            else:
                out[node.targets[0].id] = ast.literal_eval(v)
    missing = want - set(out)
    if missing:
        raise RuntimeError("assign_words.py tables not found: %s" % sorted(missing))
    return out


_T = _pipeline_tables()
HARAKA, DOTS, NONJOIN, HAMZA_MAP = _T["HARAKA"], _T["DOTS"], _T["NONJOIN"], _T["HAMZA_MAP"]
if os.environ.get("QSVG_YAAJOIN", "1") == "0":      # the old table, for A/B (see assign_words)
    NONJOIN.add("ى")

# the emitter's names for two HARAKA labels that are spelled differently in the table
_EMIT_NAME = {"small-circle": "sifr-mustadir", "pause": "waqf"}
# the pause family as the emitter writes it (word-level marks, never a letter's)
WORD_LEVEL = ("waqf-", "wasl-awla", "muanaqah", "hizb", "seen-reading")


HAMZA_SEAT = os.environ.get("QSVG_HAMZA_SEAT", "1") != "0"

# QSVG_COV=1: coverage repairs for runs the letter pipeline used to leave whole (2026-10-05).
# Four causes, each a rule rather than a list: a sign that is not a letter is never a letter
# (`letters_of`), the run grouping can be re-read off the ink when the word build's ligature
# texts disagree with it (`build_letter_cuts._regroup_by_pieces`), a word flag that only the
# tajweed cutter reads does not block a model-mode word (`emit_letters._word_blocked`), and the
# raster cutter's overlap/reproduce refusals are re-measured finer before they are final
# (`_fine_check`). With it off (`QSVG_COV=0`) every one of these paths is the build before it.
# DEFAULT ON since 2026-10-06: adopted by Abdullah on the adopt1 measurements (docs/LETTERS-STATE.md).
COV = os.environ.get("QSVG_COV", "1") != "0"


_WIDTHS = None


def glyph_widths():
    """{code point: advance in font units} — what the KFGQPC font draws and what combines.

    Built once by `tools/build_glyph_widths.py` from the Hafs font. A code point with a
    non-zero advance is a glyph that occupies space and therefore has ink of its own; a zero
    advance combines onto the glyph before it. This is the font's own answer to a question the
    pipeline has been answering from a hand-kept table -- which is how the tatweel came to be
    dropped despite being 670 units wide.
    """
    global _WIDTHS
    if _WIDTHS is None:
        f = os.path.join(ROOT, ".cache", "glyph_widths.json")
        _WIDTHS = {}
        if os.path.exists(f):
            d = json.load(open(f, encoding="utf-8"))
            _WIDTHS = {int(k, 16): v for k, v in d["widths"].items()}
    return _WIDTHS


_GMAP = None
_BODY_CP = None
_JOIN = None
_QPCLAB = None


def glyph_map():
    """{KFGQPC word text: [(cluster, advance, glyph name)…]} — the text SHAPED.

    Built once by `tools/build_glyph_map.py` with the Printing Complex's own Hafs font, which
    runs the script's real rules over the text: what merges into a ligature, what combines
    onto what, and how wide each result is. Cached because the font is private and the public
    pipeline needs the mapping as data.

    Do not reach for `glyph_widths()` instead. A raw `hmtx` advance is the ISOLATED glyph's
    width, and for a mark that is the width of a form nobody ever draws -- the sukun circle
    measures 1,442 units there and 0 once shaped.
    """
    global _GMAP
    if _GMAP is None:
        f = os.path.join(ROOT, ".cache", "glyph_map.json")
        _GMAP = json.load(open(f, encoding="utf-8"))["words"] if os.path.exists(f) else {}
    return _GMAP


def body_code_points():
    """The code points that STAND ON THE LINE, read off the shaped corpus.

    A character that shapes to an advancing glyph occupies horizontal space; one that shapes
    to a zero advance rides on the glyph before it. Over the mushaf's 21,526 word texts, all
    78 code points that ever appear alone in a cluster fall cleanly on one side or the other
    -- **not one is ever both**. That is an empty band of the strongest kind available here,
    and it is why this is derived rather than tabulated: the answer was never a judgement.

    51 stand on the line (every letter, the tatweel, the digits, ۞, ۩, and -- confirming a
    rule this project paid for twice -- the small waw ۥ and small yeh ۦ). 27 combine: the
    harakat, the maddah, U+0654 hamza-above, the dagger alef, and every waqf sign.
    """
    global _BODY_CP
    if _BODY_CP is None:
        body, mark = set(), set()
        for t, gs in glyph_map().items():
            cl = {}
            for c, a, _n in gs:
                cl.setdefault(c, []).append(a)
            keys = sorted(cl)
            for i, c in enumerate(keys):
                end = keys[i + 1] if i + 1 < len(keys) else len(t)
                if end - c != 1:
                    continue                    # a merged cluster says nothing about one char
                (body if sum(cl[c]) > 0 else mark).add(t[c])
        _BODY_CP = body - mark
    return _BODY_CP


def joining():
    """{character: (joins to the next, joins to the previous)} — asked of the font.

    Built with the glyph map: a character shaped alone, then with a joining letter on each
    side, changes form exactly when it joins on that side. It replaces the hand-kept
    thirteen-character non-joiner string for KFGQPC-keyed work and differs from it twice --
    a bare ء is non-joining (the table never said so, because the old decomposition filed a
    bare hamza as a mark, which predicted two runs for ءَامَنَ where the ink draws three), and
    ى is dual-joining (which only shows word-medially, where this text does not write it).
    """
    global _JOIN
    if _JOIN is None:
        f = os.path.join(ROOT, ".cache", "glyph_map.json")
        d = json.load(open(f, encoding="utf-8")) if os.path.exists(f) else {}
        _JOIN = {k: tuple(v) for k, v in (d.get("joining") or {}).items()}
    return _JOIN


def qpc_mark_labels():
    """{KFGQPC combining character: the ink's name for the mark it draws}.

    Built by `tools/build_mark_label_map.py` from the mushaf itself. Needed because the two
    texts do not encode the same mark the same way: KFGQPC writes U+06E1 for a sukun and
    U+0652 for the silent circle, where uthmani writes U+0652 and U+06DF. Reading the uthmani
    HARAKA table against a KFGQPC text therefore calls 3,841 circles `sukun`, and every waqf
    sign simply `waqf`.
    """
    global _QPCLAB
    if _QPCLAB is None:
        f = os.path.join(ROOT, ".cache", "qpc_mark_labels.json")
        d = json.load(open(f, encoding="utf-8")) if os.path.exists(f) else {}
        _QPCLAB = {chr(int(k, 16)): v["label"] for k, v in d.items() if v.get("label")}
    return _QPCLAB


def glyphs_of(text):
    """The text as SHAPED GLYPHS, each linked to the characters it draws.

    [{'at': offset of the first character, 'chars': the body characters this glyph draws,
      'ch': the first of them, 'advance': font units, 'names': [glyph names],
      'marks': [(character, offset)…]}…] in reading order.

    This is the goal's own unit -- "our goal is simply to map the KFGQPC Word text to the SVG,
    so every glyph or text element is linked to its exact visual shape" (Abdullah, 2026-09-14)
    -- and everything it returns carries the text offset it came from, which is what "match
    KFGQPC character-for-character" needs.

    `chars` is normally one character. It is two when the script draws two as one shape: a lam
    followed by an alef. That is not a defect to be normalised away, it is the fact that the
    uthmani-keyed `letters_of` cannot see, and it is why ٱلۡأٓخِرِ is five glyphs there and six
    letters here.

    Falls back to the raw-advance table when a text is not in the map, so nothing breaks on a
    word the map was built before.
    """
    gs = glyph_map().get(text)
    if gs is None:
        return _glyphs_of_widths(text)
    bodycp = body_code_points()
    cl = {}
    for c, a, n in gs:
        cl.setdefault(c, []).append((a, n))
    keys = sorted(cl)
    out = []
    for i, c in enumerate(keys):
        end = keys[i + 1] if i + 1 < len(keys) else len(text)
        span = text[c:end]
        adv = sum(a for a, _ in cl[c])
        chars = "".join(ch for ch in span if ch in bodycp and ch != " ")
        marks = [(ch, c + k) for k, ch in enumerate(span)
                 if ch not in bodycp and ch != " "]
        if not chars:
            if out:                             # a mark cluster: give it to the glyph before
                out[-1]["marks"] += marks
                continue
            if not marks:
                continue
        out.append({"at": c, "chars": chars, "ch": chars[0] if chars else span[0],
                    "advance": adv, "names": [n for _a, n in cl[c]], "marks": marks})
    return out


def _glyphs_of_widths(text):
    """`glyphs_of` from the raw advance table — the fallback for a text the map has not seen."""
    w = glyph_widths()
    out = []
    for i, ch in enumerate(text):
        if ch == " ":
            continue
        adv = w.get(ord(ch))
        if adv is None:
            adv = 0 if unicodedata.category(ch) == "Mn" else 1
        if adv > 0:
            out.append({"at": i, "chars": ch, "ch": ch, "advance": adv,
                        "names": [], "marks": []})
        elif out:
            out[-1]["marks"].append((ch, i))
        else:
            out.append({"at": i, "chars": "", "ch": ch, "advance": 0,
                        "names": [], "marks": []})
    return out


def letters_of_qpc(qpc):
    """The word decomposed on the KFGQPC text, one entry per character that stands on the line.

    Same shape as `letters_of`, so the pipeline can take either, plus two keys neither the old
    decomposition nor the emitted SVG had: `at`, the character's offset in the KFGQPC text,
    and `glyph`, which shaped glyph draws it. That is the goal itself -- "our goal is simply to
    map the KFGQPC Word text to the SVG, so every glyph or text element is linked to its exact
    visual shape", "you need to match KFGQPC character-for-character" (Abdullah, 2026-09-14).

    Three levels have to be kept apart, and `letters_of` conflates the first two:

      A CHARACTER is what the text writes. أ is one character.
      A GLYPH is what the script draws. ل followed by أ is ONE glyph, and two characters.
      The INK of a glyph is a body contour plus marks of its own -- أ draws an alef and a
      hamza -- which is what HAMZA_MAP says, and it stays: the hamza is the character's own
      mark, not a character of its own.

    So a letter object is one body character, carrying the marks that ride on it, and letters
    drawn as one shape share a `glyph` number. Every mark carries its own offset too, in
    `mark_at`, paired with `marks`.
    """
    bodycp = body_code_points()
    out, pend, pend_at = [], [], []
    for gi, g in enumerate(glyphs_of(qpc)):
        span = qpc[g["at"]:g["at"] + len(g["chars"]) + len(g["marks"])]
        # walk the cluster in TEXT order so every mark lands on the character it is written
        # after -- in the merged لأ of ٱلۡأٓخِرِ the sukun is the lam's and the maddah the
        # alef's, and handing the whole cluster's marks to its last character moves one.
        n = len([c for c in g["chars"]])
        seen = 0
        for off in range(g["at"], g["at"] + len(span) if span else g["at"]):
            ch = qpc[off]
            if ch == " ":
                continue
            if ch in bodycp:
                seen += 1
                if ch in HAMZA_MAP:
                    base, extra = HAMZA_MAP[ch][0], [HAMZA_MAP[ch][1][0]]
                else:
                    base, extra = ch, []
                # an implied mark -- the hamza inside أ, the wasla inside ٱ -- has no
                # character of its own, so its offset is the letter's: it is part of that
                # character's shape, which is exactly what the link is meant to say.
                out.append({"ch": base, "src": ch, "at": off, "glyph": gi,
                            "advance": g["advance"] if seen == n else 0,
                            "marks": pend + extra,
                            "mark_at": pend_at + [off] * len(extra),
                            "dots": DOTS.get(base, (None,))[0],
                            "joins_next": joining().get(ch, (base not in NONJOIN,))[0],
                            "joins_prev": joining().get(ch, (0, True))[1],
                            "body": True})
                pend, pend_at = [], []
                continue
            lab = qpc_mark_labels().get(ch)
            if not lab:
                lab = HARAKA.get(ch, (None,))[0]
                lab = _EMIT_NAME.get(lab, lab)
            if not lab or lab == "waqf" or any(lab.startswith(p) for p in WORD_LEVEL):
                continue                        # a pause sign is word-level, not a letter's
            lab = _EMIT_NAME.get(lab, lab)
            # The two glyphs the font calls marks and the ink draws as letters. The font is
            # right that neither stands on the line -- both ride on the glyph before it -- and
            # Abdullah is right that each is its own piece of ink to be named: "this
            # data-eid=e235 will not be welded but its own letter", and the small alef is a
            # letter "when not above ى" (2026-09-14). Different questions, both answered: a
            # letter object of its own, `body` False because it does not advance.
            if lab == "hamza" and out and out[-1]["ch"] == "\u0640":
                # a hamza on a tatweel SEAT: the seat is the letter, the hamza is its ink
                out[-1].update({"ch": "\u0621", "dots": None, "body": False,
                                "joins_next": False, "seat": True})
                out[-1]["marks"].append(lab)
                out[-1]["mark_at"].append(off)
                continue
            if HAMZA_SEAT and lab == "small-alef" and (not out or out[-1]["ch"] != "\u0649"):
                out.append({"ch": "\u0670", "src": ch, "at": off, "glyph": gi, "advance": 0,
                            "marks": pend, "mark_at": pend_at, "dots": None,
                            "joins_next": False, "body": False, "seat": True})
                pend, pend_at = [], []
                continue
            if out:
                out[-1]["marks"].append(lab)
                out[-1]["mark_at"].append(off)
            else:
                pend.append(lab)
                pend_at.append(off)
    if out:
        out[-1]["joins_next"] = False
        if out[-1]["ch"] == "\u064a":          # final ya is dotless in this script
            out[-1]["dots"] = None
        if pend:
            out[-1]["marks"] += pend
    return out


def letters_of(uthmani):
    """[{'ch','marks':[label…],'dots':label|None,'joins_next':bool,'body':bool}] in
    reading order. Mirrors segment_word(): a space or tatweel breaks/is skipped, a bare
    ء is a mark-only letter, hamza carriers are drawn dotless with a hamza/wasla/maddah
    mark, a word-final ي is drawn dotless, pause signs are word-level (not returned)."""
    out, pend, seat = [], [], False
    for ch in uthmani:
        if ch == "ـ":                       # tatweel
            # A tatweel is a SEAT: what lands on it is a glyph standing on the line, not a
            # diacritic over a letter. 772 of the 773 U+0654 in the mushaf sit on one, and
            # every one of them was being filed as a mark of whatever letter came nearest --
            # on p3 ٱلْـَٔاخِرِ, two letters away, on the lam. "this data-eid=e235 will not be
            # welded but its own letter" (Abdullah, 2026-09-14). The precomposed أ إ ؤ ئ are
            # untouched: their hamza IS part of the letter, and the spelling says so by
            # writing them as one code point. QSVG_HAMZA_SEAT=0 reverts.
            seat = HAMZA_SEAT
            continue
        if ch == " ":
            if out:
                out[-1]["joins_next"] = False
            continue
        if ch in HARAKA:
            label, _pos = HARAKA[ch]
            label = _EMIT_NAME.get(label, label)
            if label == "waqf":
                continue                          # word-level, handled by the emitter
            if seat and label == "hamza":
                # the seat's own glyph: a letter, like a bare ء on the line
                out.append({"ch": "ء", "src": ch, "marks": pend + ["hamza"], "dots": None,
                            "joins_next": False, "body": False, "seat": True})
                pend, seat = [], False
                continue
            if label == "small-alef" and (seat or not out or out[-1]["ch"] != "ى"):
                # The dagger alef is a letter drawn small, EXCEPT over an alef maksura, where
                # the ى is already the alef's carrier and the dagger only says how to read it:
                # "when not above ى" (Abdullah, 2026-09-14). Of the 9,725 in the mushaf 5,924
                # sit on a tatweel seat and 1,560 over a waw, thal, reh, dal, zain or hamza --
                # those 7,484 are letters -- and 2,241 sit over ى and stay marks.
                out.append({"ch": "ٰ", "src": ch, "marks": pend, "dots": None,
                            "joins_next": False, "body": False, "seat": True})
                pend, seat = [], False
                continue
            if seat or not out:
                pend.append(label)                # a haraka on the seat belongs to its glyph
            else:
                out[-1]["marks"].append(label)
            continue
        if ch == "ء":                        # ء on the line: mark-only letter
            out.append({"ch": ch, "marks": pend + ["hamza"], "dots": None,
                        "joins_next": False, "body": False})
            pend = []
            continue
        if ch in HAMZA_MAP:
            base, extra = HAMZA_MAP[ch]
            marks = [extra[0]]
        elif "ء" <= ch <= "ي" or ch == "ى":
            base, marks = ch, []
        elif COV and not unicodedata.category(ch).startswith("L"):
            # Not a letter by its own Unicode property: the sajdah sign ۩ (So), and the
            # reading signs the HARAKA table has no row for -- imalah U+06EA, ishmam/tashil
            # U+06EC, the small high noon U+06E8, the small low seen U+06E3 (all Mn). None
            # stands in a run: ۩ is ejected from the word as a sign of its own (policy P5),
            # and the rest are marks the emitter places by position. Raising here left the
            # WHOLE word unsplit for one sign -- 20 words on 2026-10-05. A character that
            # IS a letter and is unknown still raises.
            continue
        else:
            raise ValueError("unknown letter %r in %r" % (ch, uthmani))
        dots = DOTS.get(base, (None,))[0]
        out.append({"ch": base, "src": ch, "marks": pend + marks, "dots": dots,
                    "joins_next": base not in NONJOIN, "body": True})
        pend, seat = [], False
    if out:
        out[-1]["joins_next"] = False
        if out[-1]["ch"] == "ي":            # final ya is dotless in this script
            out[-1]["dots"] = None
        if pend:
            out[-1]["marks"] += pend
    return out


# Uthmani and KFGQPC write the same letter differently often enough that pairing the two
# sequences by equality gives up on one word in six. These are the same LETTER drawn the same
# way, differing only in which code point the text chose, and each was read off the 6,727 words
# where the two decompositions disagree rather than assumed: ى/ي is 4,145 of them on its own.
_SAME = [set("\u064a\u0649"),                     # ya / alef maksura -- both drawn dotless here
         set("\u0627\u0671\u0623\u0625\u0622\u0670"),   # alef, wasla, the hamza carriers, dagger
         set("\u0621\u0624\u0626\u0640"),               # bare hamza, its carriers, its seat
         set("\u0647\u0629"),                     # heh / teh marbuta
         set("\u0648\u06e5"), set("\u064a\u06e6")]       # waw / small waw, ya / small ya
_SAMEIX = {}
for _g in _SAME:
    for _c in _g:
        _SAMEIX.setdefault(_c, set()).update(_g)


def align_to_qpc(letters, qpc):
    """[the KFGQPC letter it draws, or None] — one per letter of a cut built on another text.

    The pipeline cuts the ink on the uthmani spelling and the goal is stated on the KFGQPC
    one: "every glyph or text element is linked to its exact visual shape", "match KFGQPC
    character-for-character" (Abdullah, 2026-09-14). Until the cut itself is keyed on KFGQPC
    the two sequences have to be paired, and pairing them by equality stamps nothing on 17% of
    words -- ى against ي alone is 4,145 of them.

    Needleman-Wunsch over the two letter sequences: an exact character match is free, a match
    within a family (`_SAME`) costs a little, anything else is a gap. An unmatched letter gets
    None rather than a guess, because a wrong offset is worse than no offset -- it claims a
    link to the wrong shape, which is the one thing this mapping exists to be right about.
    """
    b = letters_of_qpc(qpc)
    A = [l.get("ch") for l in letters]
    B = [l.get("ch") for l in b]
    n, m = len(A), len(B)
    NEG = -1e9
    sc = [[0.0] * (m + 1) for _ in range(n + 1)]
    bt = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        sc[i][0] = -i
        bt[i][0] = 1
    for j in range(1, m + 1):
        sc[0][j] = -j
        bt[0][j] = 2
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            if A[i - 1] == B[j - 1]:
                d = sc[i - 1][j - 1] + 2.0
            elif B[j - 1] in _SAMEIX.get(A[i - 1], ()):
                d = sc[i - 1][j - 1] + 1.2
            else:
                d = NEG
            u, le = sc[i - 1][j] - 1.0, sc[i][j - 1] - 1.0
            best = max(d, u, le)
            sc[i][j] = best
            bt[i][j] = 0 if best == d else (1 if best == u else 2)
    out = [None] * n
    i, j = n, m
    while i > 0 and j > 0:
        k = bt[i][j]
        if k == 0:
            out[i - 1] = b[j - 1]
            i -= 1
            j -= 1
        elif k == 1:
            i -= 1
        else:
            j -= 1
    return out


def runs_of(letters):
    """Letter indices grouped into connected runs (the ligature groups).

    A join needs BOTH sides to accept it, and only the left side used to be asked. That is
    invisible while a bare ء is filed as a mark (it breaks the run for being mark-only), and
    wrong the moment it is read as the glyph it is: ش joins forward, so شَيۡءٖ came out as one
    run where the ink draws two. `joins_prev` is present on KFGQPC-keyed letters and absent on
    uthmani-keyed ones, where the old behaviour stands unchanged.
    """
    runs, cur = [], []
    for i, l in enumerate(letters):
        if not l["body"]:
            if cur:
                runs.append(cur)
                cur = []
            runs.append([i])
            continue
        if cur and not l.get("joins_prev", True):
            runs.append(cur)
            cur = []
        cur.append(i)
        if not l["joins_next"]:
            runs.append(cur)
            cur = []
    if cur:
        runs.append(cur)
    return runs


# ----------------------------------------------------------------------------
# paths
# ----------------------------------------------------------------------------
def parse_d(d):
    """→ list of subpaths; each is [('M',(x,y)), ('L',(x,y)) | ('Q',(cx,cy,x,y)) |
    ('C',(x1,y1,x2,y2,x,y)) …]. Everything absolute; Z closes (no segment emitted)."""
    subs, cur = [], None
    cx = cy = sx = sy = 0.0
    last_c = None        # last control point for S/T reflection, with its kind
    for cmd, args in _CMD.findall(d):
        a = [float(v) for v in NUM.findall(args)]
        rel = cmd.islower()
        c = cmd.upper()
        if c == "Z":
            cx, cy = sx, sy
            last_c = None
            continue
        if c == "M":
            for i in range(0, len(a), 2):
                x, y = (cx + a[i], cy + a[i + 1]) if rel else (a[i], a[i + 1])
                if i == 0:
                    cur = [("M", (x, y))]
                    subs.append(cur)
                    sx, sy = x, y
                else:
                    cur.append(("L", (x, y)))
                cx, cy = x, y
            last_c = None
            continue
        if c == "H":
            for v in a:
                cx = cx + v if rel else v
                cur.append(("L", (cx, cy)))
            last_c = None
            continue
        if c == "V":
            for v in a:
                cy = cy + v if rel else v
                cur.append(("L", (cx, cy)))
            last_c = None
            continue
        n = {"L": 2, "C": 6, "S": 4, "Q": 4, "T": 2}[c]
        for i in range(0, len(a), n):
            seg = a[i:i + n]
            if rel:
                pts = [(cx + seg[j], cy + seg[j + 1]) for j in range(0, n, 2)]
            else:
                pts = [(seg[j], seg[j + 1]) for j in range(0, n, 2)]
            if c == "L":
                cur.append(("L", pts[0]))
                last_c = None
            elif c == "C":
                cur.append(("C", (*pts[0], *pts[1], *pts[2])))
                last_c = ("C", pts[1])
            elif c == "S":
                c1 = (2 * cx - last_c[1][0], 2 * cy - last_c[1][1]) if last_c and last_c[0] == "C" else (cx, cy)
                cur.append(("C", (*c1, *pts[0], *pts[1])))
                last_c = ("C", pts[0])
            elif c == "Q":
                cur.append(("Q", (*pts[0], *pts[1])))
                last_c = ("Q", pts[0])
            elif c == "T":
                c1 = (2 * cx - last_c[1][0], 2 * cy - last_c[1][1]) if last_c and last_c[0] == "Q" else (cx, cy)
                cur.append(("Q", (*c1, *pts[0])))
                last_c = ("Q", c1)
            cx, cy = pts[-1]
    return subs


def flatten(d, steps=12):
    """Closed polylines (one per subpath), curves sampled with `steps` points."""
    polys = []
    for sub in parse_d(d):
        pts = []
        for kind, v in sub:
            if kind == "M":
                pts.append(v)
            elif kind == "L":
                pts.append(v)
            elif kind == "Q":
                x0, y0 = pts[-1]
                for k in range(1, steps + 1):
                    t = k / steps
                    u = 1 - t
                    pts.append((u * u * x0 + 2 * u * t * v[0] + t * t * v[2],
                                u * u * y0 + 2 * u * t * v[1] + t * t * v[3]))
            elif kind == "C":
                x0, y0 = pts[-1]
                for k in range(1, steps + 1):
                    t = k / steps
                    u = 1 - t
                    pts.append((u ** 3 * x0 + 3 * u * u * t * v[0] + 3 * u * t * t * v[2] + t ** 3 * v[4],
                                u ** 3 * y0 + 3 * u * u * t * v[1] + 3 * u * t * t * v[3] + t ** 3 * v[5]))
        if len(pts) >= 3:
            if pts[0] == pts[-1]:
                pts.pop()
            polys.append(pts)
    return polys


def bbox(polys):
    xs = [p[0] for poly in polys for p in poly]
    ys = [p[1] for poly in polys for p in poly]
    return min(xs), min(ys), max(xs), max(ys)


def to_path(d):
    p = pathops.Path()
    pen = p.getPen()
    for sub in parse_d(d):
        for kind, v in sub:
            if kind == "M":
                pen.moveTo(v)
            elif kind == "L":
                pen.lineTo(v)
            elif kind == "Q":
                pen.qCurveTo((v[0], v[1]), (v[2], v[3]))
            elif kind == "C":
                pen.curveTo((v[0], v[1]), (v[2], v[3]), (v[4], v[5]))
        pen.closePath()
    p.fillType = pathops.FillType.EVEN_ODD
    return p


def _f(v, prec):
    s = ("%." + str(prec) + "f") % v
    s = s.rstrip("0").rstrip(".") if "." in s else s
    return "0" if s in ("-0", "") else s


def path_d(p, prec=3):
    """SVG `d` for a pathops path. Segments come pen-style: moveTo/lineTo/qCurveTo/
    curveTo/closePath; a qCurveTo may carry several off-curve points (TrueType style),
    whose implied on-curve midpoints are made explicit here."""
    out = []
    cur = None
    for verb, pts in p.segments:
        if verb == "moveTo":
            out.append("M%s %s" % (_f(pts[0][0], prec), _f(pts[0][1], prec)))
            cur = pts[0]
        elif verb == "lineTo":
            out.append("L%s %s" % (_f(pts[0][0], prec), _f(pts[0][1], prec)))
            cur = pts[0]
        elif verb == "curveTo":
            out.append("C" + " ".join(_f(c, prec) for q in pts for c in q))
            cur = pts[-1]
        elif verb == "qCurveTo":
            offs, end = list(pts[:-1]), pts[-1]
            if end is None:                      # closed all-off-curve contour: not produced by skia
                continue
            for i, off in enumerate(offs):
                if i < len(offs) - 1:
                    nxt = offs[i + 1]
                    on = ((off[0] + nxt[0]) / 2, (off[1] + nxt[1]) / 2)
                else:
                    on = end
                out.append("Q%s %s %s %s" % (_f(off[0], prec), _f(off[1], prec), _f(on[0], prec), _f(on[1], prec)))
            cur = end
        elif verb == "closePath":
            out.append("Z")
        else:
            raise ValueError("unexpected path verb %r" % verb)
    return "".join(out)


def area(polys_or_d):
    """Evenodd area. Accepts a `d` string or flattened polylines."""
    if isinstance(polys_or_d, str):
        p = to_path(polys_or_d)
    else:
        p = pathops.Path()
        pen = p.getPen()
        for poly in polys_or_d:
            pen.moveTo(poly[0])
            for q in poly[1:]:
                pen.lineTo(q)
            pen.closePath()
        p.fillType = pathops.FillType.EVEN_ODD
    p.simplify()
    return abs(p.area)


def raster(polys, x0, y0, w, h, z):
    """Evenodd mask, rows = (y - y0) * z, cols = (x - x0) * z. XOR of ring fills."""
    W, H = max(1, int(math.ceil(w * z))), max(1, int(math.ceil(h * z)))
    acc = np.zeros((H, W), dtype=bool)
    for poly in polys:
        im = Image.new("1", (W, H), 0)
        ImageDraw.Draw(im).polygon([((x - x0) * z, (y - y0) * z) for x, y in poly], fill=1)
        acc ^= np.array(im, dtype=bool)
    return acc


def centroid(polys):
    m = raster(polys, *bbox(polys)[:2],
               bbox(polys)[2] - bbox(polys)[0] + 0.1, bbox(polys)[3] - bbox(polys)[1] + 0.1, 8)
    ys, xs = np.nonzero(m)
    if not len(xs):
        x0, y0, x1, y1 = bbox(polys)
        return (x0 + x1) / 2, (y0 + y1) / 2
    x0, y0 = bbox(polys)[:2]
    return x0 + xs.mean() / 8, y0 + ys.mean() / 8


def point_poly_dist(pt, polys):
    """Distance from a point to the nearest polyline edge."""
    px, py = pt
    best = float("inf")
    for poly in polys:
        n = len(poly)
        for i in range(n):
            ax, ay = poly[i]
            bx, by = poly[(i + 1) % n]
            dx, dy = bx - ax, by - ay
            L2 = dx * dx + dy * dy
            t = 0 if L2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
            qx, qy = ax + t * dx, ay + t * dy
            d = math.hypot(px - qx, py - qy)
            if d < best:
                best = d
    return best


# ----------------------------------------------------------------------------
# cutting
# ----------------------------------------------------------------------------
def _simplify(pts, eps):
    """Douglas–Peucker."""
    if len(pts) < 3:
        return pts
    (ax, ay), (bx, by) = pts[0], pts[-1]
    dx, dy = bx - ax, by - ay
    L = math.hypot(dx, dy) or 1e-9
    dmax, idx = 0, 0
    for i in range(1, len(pts) - 1):
        d = abs(dy * pts[i][0] - dx * pts[i][1] + bx * ay - by * ax) / L
        if d > dmax:
            dmax, idx = d, i
    if dmax > eps:
        return _simplify(pts[:idx + 1], eps)[:-1] + _simplify(pts[idx:], eps)
    return [pts[0], pts[-1]]


# Cutting. A cut is a polyline crossing the stroke once, ends on the run contour. It
# is LOCAL: painted one pixel wide over the run's raster it splits the ink into
# connected components, and the letter is the component holding its reference point.
# The exact vector piece is the run intersected with that component's one-pixel
# envelope (never reaching the other side's pixels) intersected with the half-plane
# of the cut — so every boundary curve of the piece is the run's own except the
# chord itself. A half-plane alone is wrong whenever the chord lies along a
# baseline (the infinite line slices every stroke at that height); the envelope is
# what keeps the cut local. Stacked joints and tails need no special case.
def _pip(pt, poly):
    """Ray-casting point in polygon."""
    x, y = pt
    inside = False
    n = len(poly)
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        if (y0 > y) != (y1 > y):
            xi = x0 + (y - y0) * (x1 - x0) / (y1 - y0)
            if xi > x:
                inside = not inside
    return inside


def _poly_path(poly):
    reg = pathops.Path()
    pen = reg.getPen()
    pen.moveTo(poly[0])
    for q in poly[1:]:
        pen.lineTo(q)
    pen.closePath()
    reg.fillType = pathops.FillType.WINDING
    return reg


def _shoelace(poly):
    a = 0.0
    n = len(poly)
    for i in range(n):
        x0, y0 = poly[i]
        x1, y1 = poly[(i + 1) % n]
        a += x0 * y1 - x1 * y0
    return a / 2


def half_plane(cut, ref, box, sign=None):
    """Side polygon of a cut: the polyline extended along its end tangents, closed far
    away on the side of `ref` (or of `sign` × the left normal when ref is None)."""
    x0, y0, x1, y1 = box
    D = 3 * math.hypot(x1 - x0, y1 - y0) + 10
    A, B = cut[0], cut[-1]
    ua = (A[0] - cut[1][0], A[1] - cut[1][1])
    ub = (B[0] - cut[-2][0], B[1] - cut[-2][1])
    na, nb = math.hypot(*ua) or 1e-9, math.hypot(*ub) or 1e-9
    A_ext = (A[0] + ua[0] / na * D, A[1] + ua[1] / na * D)
    B_ext = (B[0] + ub[0] / nb * D, B[1] + ub[1] / nb * D)
    dx, dy = B[0] - A[0], B[1] - A[1]
    nn = math.hypot(dx, dy) or 1e-9
    n = (-dy / nn, dx / nn)                      # left normal of A→B
    mid = ((A[0] + B[0]) / 2, (A[1] + B[1]) / 2)
    if ref is not None:
        sgn = 1 if (ref[0] - mid[0]) * n[0] + (ref[1] - mid[1]) * n[1] > 0 else -1
    else:
        sgn = sign if sign is not None else (1 if n[0] > 0 else -1)      # the right side
    n = (n[0] * sgn, n[1] * sgn)
    return [A_ext] + list(cut) + [B_ext, (B_ext[0] + n[0] * D, B_ext[1] + n[1] * D),
                                  (A_ext[0] + n[0] * D, A_ext[1] + n[1] * D)]


def _mask_path(mask, x0, y0, z):
    """Exact polygon of a pixel mask (union of its pixel squares) as a pathops path."""
    p = pathops.Path()
    pen = p.getPen()
    for r in range(mask.shape[0]):
        row = mask[r]
        c = 0
        W = len(row)
        while c < W:
            if row[c]:
                c1 = c
                while c1 < W and row[c1]:
                    c1 += 1
                xa, xb = x0 + c / z, x0 + c1 / z
                ya, yb = y0 + r / z, y0 + (r + 1) / z
                pen.moveTo((xa, ya))
                pen.lineTo((xb, ya))
                pen.lineTo((xb, yb))
                pen.lineTo((xa, yb))
                pen.closePath()
                c = c1
            else:
                c += 1
    p.fillType = pathops.FillType.WINDING
    p.simplify()
    return p


def _nearest_true(mask, rc, max_px):
    H, W = mask.shape
    r0, c0 = rc
    best = None
    for r in range(max(0, r0 - max_px), min(H, r0 + max_px + 1)):
        for c in range(max(0, c0 - max_px), min(W, c0 + max_px + 1)):
            if mask[r, c]:
                d = (r - r0) ** 2 + (c - c0) ** 2
                if best is None or d < best[0]:
                    best = (d, (r, c))
    return best[1] if best else None


# connectivity for the painted-strip components: 8-connected, like the ink itself (a
# one-pixel diagonal bridge in a thin stroke is still the same stroke)
_FOUR = np.ones((3, 3), dtype=bool)

def _paint(cut, x0, y0, z, W, H):
    ext = 2.5 / z
    A, B = cut[0], cut[-1]
    ua = (A[0] - cut[1][0], A[1] - cut[1][1])
    ub = (B[0] - cut[-2][0], B[1] - cut[-2][1])
    na, nb = math.hypot(*ua) or 1e-9, math.hypot(*ub) or 1e-9
    painted = [(A[0] + ua[0] / na * ext, A[1] + ua[1] / na * ext)] + list(cut) + \
              [(B[0] + ub[0] / nb * ext, B[1] + ub[1] / nb * ext)]
    # three pixels wide: the exact chord must lie INSIDE the painted strip everywhere
    # (a one-pixel diagonal line is a staircase the chord slips out of between steps)
    im = Image.new("1", (W, H), 0)
    ImageDraw.Draw(im).line([((x - x0) * z, (y - y0) * z) for x, y in painted], fill=1, width=3)
    return np.array(im, dtype=bool)


def split_by_cut(ink, cut, x0, y0, z):
    """Paint `cut` (page units) one pixel wide over `ink` (raster in the frame x0, y0,
    z), extended a few pixels past both ends, and 4-label the rest. Returns
    (labels, line_mask, (id_a, id_b)) — the two components flanking the chord — or
    None when the chord does not separate the ink it crosses."""
    from scipy import ndimage
    H, W = ink.shape
    A, B = cut[0], cut[-1]
    line = _paint(cut, x0, y0, z, W, H)
    free = ink & ~line
    lab, n = ndimage.label(free, structure=_FOUR)
    dx, dy = B[0] - A[0], B[1] - A[1]
    nn = math.hypot(dx, dy) or 1e-9
    nrm = (-dy / nn, dx / nn)

    def rc(p):
        return (min(H - 1, max(0, int((p[1] - y0) * z))), min(W - 1, max(0, int((p[0] - x0) * z))))

    sizes = np.bincount(lab.ravel())
    min_px = max(20, int(0.02 * ink.sum()))
    for mid in _along(cut, [0.5, 0.4, 0.6, 0.3, 0.7, 0.2, 0.8, 0.1, 0.9]):
        got = []
        for sgn in (1, -1):
            q = rc((mid[0] + nrm[0] * sgn * 3.0 / z, mid[1] + nrm[1] * sgn * 3.0 / z))
            q = _nearest_true(free, q, 3)
            got.append(int(lab[q]) if q else 0)
        if got[0] and got[1] and got[0] != got[1] and sizes[got[0]] >= min_px and sizes[got[1]] >= min_px:
            return lab, line, (got[0], got[1])
    return None




def cut_run(d, cuts, refs=None, z=8, tol=0.005, labels=None, lab_frame=None):
    """Split the run `d` (one evenodd path) by `cuts` in READING ORDER (cut k lies
    between letter k and k+1) into len(cuts)+1 pieces. A cut is a polyline or a list
    of polylines (a medial kaf meets its neighbour at two places).

    All cuts are painted three pixels wide over the run's raster at once; the ink then
    falls into components. `refs[k]` is letter k's anchor point or list of anchor
    points (one per ink region of the letter); every component holding one of them
    is letter k's, and a component holding none goes to the nearest claimed one. The
    exact piece is the run intersected with the letter's one-pixel envelope, where
    inside the painted strips the envelope is replaced by each chord's half-plane —
    so every boundary curve is the run's own except the chords, which act nowhere
    else. Without refs, letter k is the right flank of cut k.

    Raises CutError when a chord does not separate letters k and k+1, two letters'
    anchors share a component, a piece is empty, or the area balance breaks."""
    from scipy import ndimage
    run = to_path(d)
    run.simplify()
    total = abs(run.area)
    if not cuts:
        return [path_d(run)]
    n = len(cuts) + 1
    cuts = [c if (c and not isinstance(c[0][0], (int, float))) else [c] for c in cuts]
    polys = flatten(d)
    bx0, by0, bx1, by1 = bbox(polys)
    pad = 1.0
    x0, y0 = bx0 - pad, by0 - pad
    w, h = bx1 - bx0 + 2 * pad, by1 - by0 + 2 * pad
    ink = raster(polys, x0, y0, w, h, z)
    H, W = ink.shape
    box = (bx0, by0, bx1, by1)

    def rc(p):
        return (min(H - 1, max(0, int((p[1] - y0) * z))), min(W - 1, max(0, int((p[0] - x0) * z))))

    def xy(q):
        return (x0 + (q[1] + 0.5) / z, y0 + (q[0] + 0.5) / z)

    for k, cut in enumerate(cuts):
        for pl in cut:
            if len(pl) < 2:
                raise CutError("degenerate cut", piece=k)
    strips = [[_paint(pl, x0, y0, z, W, H) for pl in cut] for cut in cuts]
    lines = [np.any(st, axis=0) for st in strips]
    LR = np.any(lines, axis=0)
    free = ink & ~LR
    lab, ncomp = ndimage.label(free, structure=_FOUR)
    sizes = np.bincount(lab.ravel())
    min_px = max(20, int(0.02 * ink.sum()))
    # the two flanks of every chord polyline
    flanks = []          # per cut: list per polyline of ((cid, pt), (cid, pt))
    for k, cut in enumerate(cuts):
        fl = []
        for pl in cut:
            A, B = pl[0], pl[-1]
            dx, dy = B[0] - A[0], B[1] - A[1]
            nn = math.hypot(dx, dy) or 1e-9
            nrm = (-dy / nn, dx / nn)
            got = None
            for mid in _along(pl, [0.5, 0.4, 0.6, 0.3, 0.7, 0.2, 0.8, 0.1, 0.9]):
                pair = []
                for sgn in (1, -1):
                    q = rc((mid[0] + nrm[0] * sgn * 3.0 / z, mid[1] + nrm[1] * sgn * 3.0 / z))
                    q = _nearest_true(free, q, 3)
                    pair.append((int(lab[q]), xy(q)) if q else (0, None))
                if pair[0][0] and pair[1][0] and pair[0][0] != pair[1][0] \
                        and sizes[pair[0][0]] >= min_px and sizes[pair[1][0]] >= min_px:
                    got = pair
                    break
            if got is None:
                raise CutError("cut does not separate", piece=k)
            fl.append(got)
        flanks.append(fl)
    # component → letter, from the anchors
    owner = {}
    refs = list(refs or []) + [None] * n
    for k in range(n):
        pts = refs[k]
        if pts is None:
            continue
        if pts and isinstance(pts[0], (int, float)):
            pts = [pts]
        for p in pts:
            q = _nearest_true(free, rc(p), int(0.8 * z) + 1)
            cid = int(lab[q]) if q else 0
            if not cid:
                continue
            if cid in owner and owner[cid] != k:
                raise CutError("references share a component", piece=k)
            owner[cid] = k
        if not any(v == k for v in owner.values()):
            raise CutError("reference off the ink", piece=k)
    for k in range(n - 1):
        if refs[k] is None or not refs[k]:
            (ca, pa), (cb, pb) = flanks[k][0]
            right = ca if pa[0] >= pb[0] else cb
            other = cb if right == ca else ca
            owner.setdefault(right if right not in owner else other, k)
    if refs[n - 1] is None or not refs[n - 1]:
        (ca, pa), (cb, pb) = flanks[-1][0]
        left = ca if pa[0] < pb[0] else cb
        other = cb if left == ca else ca
        owner.setdefault(left if left not in owner else other, n - 1)
    # Unclaimed components: ink no letter's anchor sits in. Distance is the wrong
    # question here -- it was the wrong question for marks too ("nearest-word for ink in
    # a gap ... direction beats distance") -- and it is what put a whole detached stroke
    # under the letter that happened to be closest: 86% of letters emitted with the wrong
    # number of pieces are clean in the labeller's own output and broken right here
    # (measured on 143 off-norm letters, 2026-09-08). So ask the labels, which already
    # own every ink pixel, and fall back to distance only when they cannot say.
    claimed = dict(owner)
    for cid in range(1, ncomp + 1):
        if cid in owner:
            continue
        ys, xs = np.nonzero(lab == cid)
        k = None
        if labels is not None and lab_frame is not None:
            lx0, ly0, lz = lab_frame
            lr = np.clip(((y0 + (ys + 0.5) / z - ly0) * lz).astype(int), 0, labels.shape[0] - 1)
            lc = np.clip(((x0 + (xs + 0.5) / z - lx0) * lz).astype(int), 0, labels.shape[1] - 1)
            vals = labels[lr, lc]
            vals = vals[(vals >= 0) & (vals < n)]
            if len(vals) and np.bincount(vals).max() >= 0.5 * len(vals):
                cand = int(np.bincount(vals).argmax())
                if cand in claimed.values():
                    k = cand
        if k is None:
            best = None
            for oc, j in claimed.items():
                oys, oxs = np.nonzero(lab == oc)
                step = max(1, len(oxs) // 400)
                dd = np.min(np.hypot(xs[:, None] - oxs[None, ::step], ys[:, None] - oys[None, ::step]))
                if best is None or dd < best[0]:
                    best = (dd, j)
            k = best[1] if best else 0
        owner[cid] = k
    # every chord must separate letters k and k+1
    for k, fl in enumerate(flanks):
        for j, ((ca, pa), (cb, pb)) in enumerate(fl):
            la, lb = owner.get(ca), owner.get(cb)
            if la is None or lb is None:
                raise CutError("cut does not separate its letters", piece=k, letters=(la, lb))
            if len(fl) == 1:
                ok = {la, lb} == {k, k + 1}
            else:            # a chord set: each chord parts a letter ≤ k from a letter > k
                ok = min(la, lb) <= k < max(la, lb)
            if not ok:
                raise CutError("cut does not separate its letters", piece=k, letters=(la, lb))
    letter_mask = [np.zeros(ink.shape, dtype=bool) for _ in range(n)]
    for cid, k in owner.items():
        letter_mask[k] |= lab == cid
    pieces = []
    for k in range(n):
        env = ndimage.binary_dilation(letter_mask[k], iterations=1)
        for j in range(n):
            if j != k:
                env &= ~letter_mask[j]
        adjacent = np.zeros(ink.shape, dtype=bool)
        for j in (k - 1, k):
            if 0 <= j < len(cuts):
                adjacent |= lines[j]
        region = _mask_path((env & ~LR) | (env & LR & ~adjacent), x0, y0, z)
        # skia can refuse a boolean op ("operation did not succeed"). Raised as-is it escaped
        # as a non-CutError and no fallback ran; `cut_run_masks` already wraps it (audit 2026-10-07).
        try:
            for j in (k - 1, k):
                if 0 <= j < len(cuts):
                    for pl, strip, ((ca, pa), (cb, pb)) in zip(cuts[j], strips[j], flanks[j]):
                        side_pt = pa if owner.get(ca) == k else pb
                        hp = _poly_path(half_plane(pl, side_pt, box))
                        region = pathops.op(region, pathops.op(_mask_path(strip, x0, y0, z), hp, pathops.PathOp.INTERSECTION),
                                            pathops.PathOp.UNION)
            piece = pathops.op(run, region, pathops.PathOp.INTERSECTION)
            piece.simplify()
        except pathops.PathOpsError as e:
            raise CutError("boolean op failed", piece=k, detail=str(e))
        if abs(piece.area) < 0.05:
            raise CutError("empty piece", piece=k)
        pieces.append(piece)
    # QSVG_COV: where skia's boolean op leaves pieces that overlap or lose ink, the exact
    # curve cutter is tried with the SAME ownership before the refusal is final (see the
    # reproduce check below for the account). It uses no boolean op; its own checks apply.
    def _exact():
        if not COV:
            return None
        try:
            return cut_run_masks_exact(d, letter_mask, cuts, (x0, y0, z), anchors=refs)
        except CutError:
            return None

    s = sum(abs(p.area) for p in pieces)
    if abs(s - total) > max(tol * total, 0.02):
        # 2026-10-13, Abdullah: "تعذّر القص" on تطعهما p397 29:8:15 with five lines at the five
        # joints; the pieces summed 91.33 u² against 90.65 (+0.75%), overlapping slivers from
        # the boolean op, and this check fired before the exact cutter was ever tried.
        exact = _exact()
        if exact is not None:
            return exact
        raise CutError("area not conserved", total=total, pieces=s)
    # the boolean op re-fits curves (sub-pixel) and, rarely, clips a hole (measured on
    # p70: a filled corner of a ه counter, ~0.3 u²). Raster the union of the pieces
    # against the run at 12 px/u: beyond the refit noise it is a wrong split — refuse.
    zz = 12
    fr = (bx0 - 1, by0 - 1, bx1 - bx0 + 2, by1 - by0 + 2)
    ref_m = raster(polys, *fr, zz)
    from scipy import ndimage as _ndi

    def _blob(pcs):
        uni = np.zeros(ref_m.shape, dtype=bool)
        for p in pcs:
            m = raster(flatten(path_d(p, prec=6)), *fr, zz)
            h_, w_ = min(m.shape[0], uni.shape[0]), min(m.shape[1], uni.shape[1])
            uni[:h_, :w_] |= m[:h_, :w_]
        # refit noise is a one-pixel sliver along the contour; a clipped hole is a blob.
        # A morphological opening keeps only blobs.
        # (a 2×2 opening: refit noise is a one-pixel chain, a clipped hole a strip ≥ 2 px)
        k2 = np.ones((2, 2), dtype=bool)
        b = _ndi.binary_opening(uni & ~ref_m, structure=k2) | _ndi.binary_opening(ref_m & ~uni, structure=k2)
        return int(b.sum())

    blob = _blob(pieces)
    if blob >= 6:
        # QSVG_COV, in two steps (2026-10-12, Abdullah: "why تعذّر القص" on خلفهم p429 34:9:8,
        # four correct lines refused eight times). First the finer re-measure the mask cutter
        # got on 2026-10-05 and this chord path (the cut page's) never did: a staircase
        # artefact loses its area at 24 px/u, a real defect keeps it. Then, if it keeps it,
        # the exact curve cutter is tried with the SAME ownership (the letter masks the chords
        # just produced): it divides the run's own curves at the chord crossings and uses no
        # boolean op at all. On p429 skia's INTERSECTION fills a corner of the م's eye with
        # every chord (0.2 u²), and every further op on that path -- re-intersecting,
        # subtracting the counters -- comes back worse by thousands of pixels; the exact
        # cutter is the only path that reproduces the run there. Its own checks still apply.
        fm = _fine_check(polys, pieces, fr) if COV else None
        if fm is None or fm[0] >= _fine_px(None):
            exact = _exact()
            if exact is not None:
                return exact
            raise CutError("pieces do not reproduce the run", blob=blob,
                           **({"fine": fm} if fm else {}))
    return [path_d(p) for p in pieces]


def _along(poly, ts):
    """Points at fractions `ts` of a polyline's length."""
    segs = [(poly[i], poly[i + 1], math.hypot(poly[i + 1][0] - poly[i][0], poly[i + 1][1] - poly[i][1]))
            for i in range(len(poly) - 1)]
    total = sum(s[2] for s in segs) or 1e-9
    out = []
    for t in ts:
        target = t * total
        acc = 0.0
        for j, (a, b, ln) in enumerate(segs):
            if acc + ln >= target or j == len(segs) - 1:
                u = 0 if ln == 0 else max(0.0, min(1.0, (target - acc) / ln))
                out.append((a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u))
                break
            acc += ln
    return out


# ----------------------------------------------------------------------------
# the word-level SVG as data
# ----------------------------------------------------------------------------
# Digits belong in an attribute NAME: x1, y2, data-x0. Without them this parser silently
# dropped every such attribute -- a <line>'s endpoints, and the page coordinates an exported
# run carries so a hand cut can be read back (2026-09-14). All 38 call sites read by key, so
# seeing more attributes cannot change what any of them does.
_ATTR = re.compile(r'([a-zA-Z][a-zA-Z0-9:_-]*)="([^"]*)"')
_LIG = re.compile(r'<g class="ligature" data-text="([^"]*)">(.*?)</g>', re.S)
_PATH = re.compile(r'<path ([^>]*?)/>', re.S)
_TAG = re.compile(r'<g\b[^>]*>|</g>')


def parse_attrs(s):
    return dict(_ATTR.findall(s))


def _group_spans(s, marker='<g class="word"'):
    """(start, end) of every group opened by `marker`, matching nested <g>/</g>."""
    spans = []
    pos = 0
    while True:
        i = s.find(marker, pos)
        if i < 0:
            break
        depth = 0
        for m in _TAG.finditer(s, i):
            if m.group(0).startswith("</"):
                depth -= 1
                if depth == 0:
                    spans.append((i, m.end()))
                    pos = m.end()
                    break
            else:
                depth += 1
        else:
            break
    return spans


def read_words(page, svg_dir=WORDS_SVG):
    """Words of a page in reading order:
    {'wid','uthmani','attrs','span':(start,end),'open':the open tag,'inner':text between
     the open tag and the closing </g>, 'ligatures':[{'text','paths':[…]}],
     'paths':[{'kind','mark','eid','d','attrs','raw','loose'}…] (document order)}."""
    s = open(os.path.join(svg_dir, "%03d.svg" % page), encoding="utf-8").read()
    words = []
    for a, b in _group_spans(s):
        open_end = s.index(">", a) + 1
        open_tag = s[a:open_end]
        inner = s[open_end:b - len("</g>")]
        attrs = parse_attrs(open_tag[len("<g"):])
        ligs, paths = [], []
        for lm in _LIG.finditer(inner):
            lp = []
            for pm in _PATH.finditer(lm.group(2)):
                at = parse_attrs(pm.group(1))
                rec = {"kind": at.get("data-kind"), "mark": at.get("data-mark"),
                       "eid": at.get("data-eid"), "d": at.get("d"), "attrs": at,
                       "raw": pm.group(0), "loose": False}
                lp.append(rec)
                paths.append(rec)
            ligs.append({"text": lm.group(1), "paths": lp})
        rest = _LIG.sub("", inner)
        for pm in _PATH.finditer(rest):
            at = parse_attrs(pm.group(1))
            paths.append({"kind": at.get("data-kind"), "mark": at.get("data-mark"),
                          "eid": at.get("data-eid"), "d": at.get("d"), "attrs": at,
                          "raw": pm.group(0), "loose": True})
        words.append({"wid": attrs.get("data-wid"), "uthmani": attrs.get("data-uthmani", ""),
                      "attrs": attrs, "span": (a, b), "open": open_tag, "ligatures": ligs,
                      "paths": paths, "inner": inner})
    key = lambda w: tuple(int(v) for v in w["wid"].split(":"))
    words.sort(key=key)
    return words, s


def word_polys(word, kinds=("body",)):
    return [poly for p in word["paths"] if p["kind"] in kinds and p["d"]
            for poly in flatten(p["d"])]


def render_mask(svg_text, x0, y0, w, h, z):
    """Rasterise an SVG snippet (paths in page-path coords) with rsvg — used only by
    tests and audits, the pipeline paths go through `raster()`."""
    hdr = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="%f %f %f %f" width="%d" '
           'height="%d">' % (x0, y0, w, h, int(w * z), int(h * z)))
    png = subprocess.run(["rsvg-convert"], input=(hdr + svg_text + "</svg>").encode(),
                         capture_output=True, check=True).stdout
    return np.array(Image.open(io.BytesIO(png)).convert("RGBA"))[..., 3] > 128


# ----------------------------------------------------------------------------
# outline sampling helpers (registration, cut lifting)
# ----------------------------------------------------------------------------
def resample(polys, step):
    """Points along closed polylines at most `step` apart (each vertex kept)."""
    out = []
    for poly in polys:
        n = len(poly)
        for i in range(n):
            ax, ay = poly[i]
            bx, by = poly[(i + 1) % n]
            L = math.hypot(bx - ax, by - ay)
            k = max(1, int(math.ceil(L / step)))
            for j in range(k):
                t = j / k
                out.append((ax + (bx - ax) * t, ay + (by - ay) * t))
    return out


def outline_tree(polys, step=0.05):
    from scipy.spatial import cKDTree
    pts = np.array(resample(polys, step), dtype=float)
    return cKDTree(pts), pts


def transform_polys(polys, s, tx, ty):
    return [[(x * s + tx, y * s + ty) for x, y in poly] for poly in polys]


def cut_run_masks_exact(d, masks, chords, frame, anchors=None, tol=1e-4, nearest=False):
    """Split the run on its own curves, with no raster in the geometry.

    Same contract as `cut_run_masks`. Each joint carries a chord -- a short segment drawn
    across the stroke -- and the run's outline is divided exactly where that SEGMENT
    crosses it, by solving the segment against the line or cubic it meets and dividing
    there with de Casteljau. Each side closes along the chord. Every boundary of a piece
    is then the run's own curve, bit for bit, or a straight run on a chord: nothing is
    refitted, and there is no pixel staircase to shear a sliver off a thin stroke.

    Two ways of doing this were measured and rejected first, both because a chord is
    LOCAL and a line is not. Taking everything on one side of the extended line hands a
    detached stroke at the far end of the run to whichever letter shares its side; and
    even cutting only the contour the line meets still divides it wherever the line
    reaches. Over 120 pages each raised letters emitted with the wrong number of pieces
    from 791 to 7,171 and 8,533. Only the crossings inside the chord's own segment count.

    Holes travel with the piece that contains them. Fragments are given to the letter
    whose mask covers most of them -- the same ownership rule the raster path uses.

    Refuses (CutError) when a joint has no chord or a chord SET (the medial kaf), when a
    chord does not cross its outline exactly twice, when a letter is left without ink, or
    when the areas do not add up.
    """
    from tools import path_split as PS
    n = len(masks)
    x0, y0, z = frame
    if n < 2:
        raise CutError("nothing to split")
    # A joint may need more than one chord: a medial kaf is an arm and a bowl, and the
    # boundary crosses the outline in two places, not one. Refusing a chord SET sent every
    # one of those to the boolean library, which reproduces the run only to within its own
    # curve refitting -- p173 7:171:5 كا missed by 12 px at 12 px/u through all three raster
    # attempts while the exact split had never been tried. Each chord divides the contour it
    # crosses, and the fragments are handed to the letter whose mask covers most of them, so
    # cutting twice needs no new rule: it is the same rule applied twice.
    lines = []
    for j in range(n - 1):
        pls = [pl for pl in (chords[j] if j < len(chords) else []) if len(pl) >= 2]
        if not pls:
            raise CutError("exact split needs a chord per joint", piece=j)
        for pl in pls:
            lines.append((j, tuple(pl[0]), tuple(pl[-1])))

    subs = parse_d(d)
    polys = [PS.sample_contour(sub) for sub in subs]
    depth = [sum(1 for k, other in enumerate(polys) if k != i and PS.point_in(other, polys[i][0]))
             for i in range(len(subs))]
    regions = []            # each: [outer, hole, hole, …]
    for i, sub in enumerate(subs):
        if depth[i] % 2 == 0:
            regions.append([sub])
    for i, sub in enumerate(subs):
        if depth[i] % 2 == 0:
            continue
        for reg in regions:                       # the innermost outer contour holding it
            if PS.point_in(PS.sample_contour(reg[0]), polys[i][0]):
                reg.append(sub)
                break

    # Which joints a chord actually cut. A chord SET can carry one that crosses nothing --
    # it was fitted to a boundary component that turned out to lie inside a single contour --
    # and refusing the whole split for it wastes the chord that does work. So a chord that
    # cuts nothing is skipped, and the joint is refused only if NONE of its chords cut.
    cut_any = {}
    for (j, A, B) in lines:
        cut_at = None
        for ri, reg in enumerate(regions):
            got = PS.split_contour_by_chord(reg[0], A, B, nearest=nearest)
            if got:
                cut_at = (ri, got)
                break
        if cut_at is None:
            cut_any.setdefault(j, False)
            continue
        ri, (p1, p2) = cut_at
        holes = regions[ri][1:]
        # A chord through a counter has to cut the counter too; giving the hole whole to
        # one side leaves a hole in one piece and fills it in the other, which moves ink
        # and shows up as a pixel failure (three new ones over 120 pages). Refuse and let
        # the raster path have it.
        for h in holes:
            if PS.chord_hits(h, A, B):
                raise CutError("chord passes through a counter")
        cut_any[j] = True
        r1, r2 = [p1], [p2]
        s1 = PS.sample_contour(p1)
        for h in holes:
            (r1 if PS.point_in(s1, PS.sample_contour(h)[0]) else r2).append(h)
        regions[ri:ri + 1] = [r1, r2]

    for j, ok in cut_any.items():
        if not ok:
            raise CutError("chord does not cross its outline twice", piece=j)
    H_, W_ = masks[0].shape
    owned = [[] for _ in range(n)]
    for reg in regions:
        m = raster(flatten(PS.to_d(reg)), x0, y0, W_ / z, H_ / z, z)
        rr = np.zeros((H_, W_), dtype=bool)
        h2, w2 = min(H_, m.shape[0]), min(W_, m.shape[1])
        rr[:h2, :w2] = m[:h2, :w2]
        share = [int((mk & rr).sum()) for mk in masks]
        if max(share) == 0:
            raise CutError("fragment belongs to no letter")
        owned[int(np.argmax(share))] += reg

    total = PS.path_area(subs)
    got = 0.0
    out = []
    for k in range(n):
        if not owned[k]:
            raise CutError("letter without ink", piece=k)
        ar = PS.path_area(owned[k])
        if ar < 0.05:
            raise CutError("empty piece", piece=k)
        got += ar
        out.append(PS.to_d(owned[k]))
    if abs(got - total) > max(tol * total, 1e-6):
        raise CutError("area not conserved", total=total, pieces=got)
    return out


EXACT_CUT = os.environ.get("QSVG_EXACT_CUT", "1") != "0"
_EXACT_LOG = os.environ.get("QSVG_EXACT_LOG")   # diagnostics: one JSON line per refused exact split
# The last-resort attempts below, for an A/B against the build that had neither.
CUT_RETRY = os.environ.get("QSVG_CUT_RETRY", "1") != "0"


# QSVG_STRAIGHT (default off, 2026-10-23): when the exact split refuses, straighten the chords and try it again
# before falling back to the raster split. Abdullah asked why cuts are not straight (p460 39:15:19 لمبين, ب|ي):
# the raster fallback traces the model's mask along pixel edges, a staircase of 0.125-0.5u steps, and it is the
# boundary on 9,641 of 89,851 runs of adopt13 (10.7%). Measured on 30 random pages, 925 of 969 exact refusals
# (95%) were "chord does not cross its outline twice": the saved chord stops inside the ink or grazes the edge.
# So (1) every chord is extended along its own line from its middle until it clears the ink on both sides, and
# (2) a joint that still refuses gets a chord refitted to the boundary between its two letters' masks (the
# boundary pixels' principal axis through their centroid, extended the same way). The result is kept only if
# every letter keeps its mask: at most STRAIGHT_TOL of a letter's mask pixels drawn in another piece, and at
# most STRAIGHT_TOL of a piece's pixels from another mask; else the raster split runs as before.
STRAIGHT = os.environ.get("QSVG_STRAIGHT", "0") == "1"
STRAIGHT_TOL = float(os.environ.get("QSVG_STRAIGHT_TOL", "0.10"))
STRAIGHT_EDGE = float(os.environ.get("QSVG_STRAIGHT_EDGE", "0.3"))


def _straight_extend(ink, frame, A, B):
    """The chord A-B extended along its own line, from its middle, to one pixel past where it leaves the ink
    on each side; None when the middle is not on ink or the line never leaves it within 8u."""
    x0, y0, z = frame
    H, W = ink.shape
    ax, ay = A
    bx, by = B
    L_ = math.hypot(bx - ax, by - ay)
    if L_ < 1e-9:
        return None
    ux, uy = (bx - ax) / L_, (by - ay) / L_
    mx, my = (ax + bx) / 2, (ay + by) / 2

    def on(x, y):
        c, r = int((x - x0) * z), int((y - y0) * z)
        return 0 <= r < H and 0 <= c < W and bool(ink[r, c])

    if not on(mx, my):
        return None
    ends = []
    step = 0.5 / z
    for s in (-1, 1):
        t, out = 0.0, None
        while t < 8.0:
            t += step
            if not on(mx + s * t * ux, my + s * t * uy):
                out = t + 1.0 / z
                break
        if out is None:
            return None
        ends.append((mx + s * out * ux, my + s * out * uy))
    return [ends[0], ends[1]]


def _square_across(ink, frame, A, B, ratio=1.4, spread=60):
    """The chord A-B turned to the shortest crossing of the stroke through its middle, when the chord as given runs
    more than `ratio` times longer through the ink than that crossing (a shallow cut along a thin stroke, his p373
    تقو, 2026-10-24); A-B extended otherwise. Turned at most `spread` degrees. None when the middle is off the ink."""
    seg = _straight_extend(ink, frame, A, B)
    if seg is None:
        return None
    L0 = math.hypot(seg[1][0] - seg[0][0], seg[1][1] - seg[0][1])
    mx, my = (A[0] + B[0]) / 2, (A[1] + B[1]) / 2
    a0 = math.atan2(B[1] - A[1], B[0] - A[0])
    best = (L0, seg)
    for deg in range(-spread, spread + 1, 5):
        a = a0 + math.radians(deg)
        s2 = _straight_extend(ink, frame, (mx - math.cos(a), my - math.sin(a)), (mx + math.cos(a), my + math.sin(a)))
        if s2 is None:
            continue
        l2 = math.hypot(s2[1][0] - s2[0][0], s2[1][1] - s2[0][1])
        if l2 < best[0]:
            best = (l2, s2)
    return best[1] if L0 > ratio * best[0] else seg


STRAIGHT_ANGLES = (0, 15, -15, 30, -30, 45, -45)     # degrees a refitted chord is turned to, in this order


def _straight_refit(masks, ink, frame, j):
    """Chords fitted to the boundary between letters j and j+1: the boundary pixels' principal axis through their
    centroid, turned by each of STRAIGHT_ANGLES and extended across the ink; [] when the two masks share no
    boundary of 3+ pixels."""
    from scipy import ndimage
    x0, y0, z = frame
    a, b = masks[j] & ink, masks[j + 1] & ink
    st = np.ones((3, 3), dtype=bool)
    bd = (a & ndimage.binary_dilation(b, st)) | (b & ndimage.binary_dilation(a, st))
    lab, n = ndimage.label(bd, structure=st)
    if n == 0:
        return []
    sizes = ndimage.sum(bd, lab, range(1, n + 1))
    k = int(np.argmax(sizes)) + 1
    if sizes[k - 1] < 3:
        return []
    rr, cc = np.nonzero(lab == k)
    xs, ys = x0 + (cc + 0.5) / z, y0 + (rr + 0.5) / z
    mx, my = float(xs.mean()), float(ys.mean())
    w, v = np.linalg.eigh(np.cov(np.vstack([xs - mx, ys - my])))
    base = math.atan2(float(v[1, -1]), float(v[0, -1]))
    out = []
    for deg in STRAIGHT_ANGLES:
        th = base + math.radians(deg)
        ux, uy = math.cos(th), math.sin(th)
        e = _straight_extend(ink, frame, (mx - ux / z, my - uy / z), (mx + ux / z, my + uy / z))
        if e:
            out.append(e)
    return out


def _straight_bad(pieces, masks, ink, frame):
    """(letters whose piece does not keep its mask within QSVG_STRAIGHT_TOL either way, pixels in disagreement)."""
    x0, y0, z = frame
    H, W = ink.shape
    bad, off = [], 0
    for k, (d, m) in enumerate(zip(pieces, masks)):
        r = raster(flatten(d), x0, y0, W / z, H / z, z)[:H, :W]
        rr = np.zeros((H, W), dtype=bool)
        rr[:r.shape[0], :r.shape[1]] = r
        rr &= ink
        mk = m & ink
        lost, gained = int((mk & ~rr).sum()), int((rr & ~mk).sum())
        off += lost + gained
        if (mk.sum() and lost > STRAIGHT_TOL * mk.sum()) or (rr.sum() and gained > STRAIGHT_TOL * rr.sum()):
            bad.append(k)
            continue
        # A letter's top and bottom are what its marks are judged against (dot-side: p467 40:2:5 لعزيز, a straight
        # chord handed the top of the ي's stroke to the ز and its own two dots then stood "above" it), so a
        # straightened piece may not move either by more than one pixel.
        # The edge allowance was 1 px; the p467 case that prompted it turned out to be the size table, not the
        # straightening (2026-10-23), and 1 px at z = 8 blocked good straight cuts (p460 39:15:19 لمبين: the ب
        # 3% off its mask, bottom 2 px). QSVG_STRAIGHT_EDGE, in units.
        if mk.any() and rr.any():
            ym, yr = np.nonzero(mk.any(axis=1))[0], np.nonzero(rr.any(axis=1))[0]
            lim = max(1, int(round(STRAIGHT_EDGE * z)))
            if abs(int(ym[0]) - int(yr[0])) > lim or abs(int(ym[-1]) - int(yr[-1])) > lim:
                bad.append(k)
    return bad, off


def _straight_log(**kw):
    if _EXACT_LOG:
        with open(_EXACT_LOG, "a") as f:
            f.write(json.dumps(dict(kw, stage="straight")) + "\n")


def _exact_straightened(d, masks, chords, frame, anchors, budget=40, polish=30):
    """The exact split on straightened chords (QSVG_STRAIGHT), or None. Per joint the candidates are the saved
    chords extended, then the boundary refit at each of STRAIGHT_ANGLES; a joint the split refuses, or beside a
    letter that loses its mask, moves to its next candidate, within `budget` tries."""
    x0, y0, z = frame
    H, W = masks[0].shape
    ink0 = raster(flatten(d), x0, y0, W / z, H / z, z)
    ink = np.zeros((H, W), dtype=bool)
    ink[:min(H, ink0.shape[0]), :min(W, ink0.shape[1])] = ink0[:H, :W]
    n = len(masks)
    cand = []
    for j in range(n - 1):
        pls = [pl for pl in (chords[j] if j < len(chords) else []) if len(pl) >= 2]
        ext = [e for e in (_straight_extend(ink, frame, tuple(pl[0]), tuple(pl[-1])) for pl in pls) if e]
        cj = ([ext] if ext else []) + [[r] for r in _straight_refit(masks, ink, frame, j)]
        if not cj:
            _straight_log(why="no candidate", piece=j, n=n)
            return None
        cand.append(cj)
    idx = [0] * (n - 1)

    def advance(js):
        for j in sorted(js, key=lambda j: idx[j]):
            if idx[j] + 1 < len(cand[j]):
                idx[j] += 1
                return True
        return False

    why = None
    tries, budget = budget, polish
    for _ in range(tries):
        cur = [cand[j][idx[j]] for j in range(n - 1)]
        try:
            pieces = cut_run_masks_exact(d, masks, cur, frame, anchors=anchors, nearest=True)
        except CutError as e:
            why = e.why
            j = e.info.get("piece")
            if not isinstance(j, int):
                js = list(range(n - 1))                       # area, counter: any joint may be the cause
            elif e.why in ("letter without ink", "empty piece"):
                js = [k for k in (j - 1, j) if 0 <= k < n - 1]   # `piece` is a LETTER: its two joints
            else:
                js = [j] if 0 <= j < n - 1 else []
            if not advance(js):
                break
            continue
        bad, off = _straight_bad(pieces, masks, ink, frame)
        if not bad:
            # The first passing set is not the closest one (p467 40:2:5 لعزيز: a chord turned 30 degrees passed and
            # moved the ي's dots nearer the ز, a dot-side flag). One pass over the joints: each joint's other
            # candidates are tried with the rest held, and kept when they pass with less disagreement.
            for j in range(n - 1):
                for c in range(len(cand[j])):
                    if c == idx[j] or budget <= 0:
                        continue
                    budget -= 1
                    trial = [cand[i][c if i == j else idx[i]] for i in range(n - 1)]
                    try:
                        p2 = cut_run_masks_exact(d, masks, trial, frame, anchors=anchors, nearest=True)
                    except CutError:
                        continue
                    b2, o2 = _straight_bad(p2, masks, ink, frame)
                    if not b2 and o2 < off:
                        pieces, off, idx[j] = p2, o2, c
            _straight_log(why="ok", idx=idx, n=n)
            return pieces
        why = "mask check"
        if not advance({j for k in bad for j in (k - 1, k) if 0 <= j < n - 1}):
            break
    _straight_log(why=why or "budget", idx=idx, n=n)
    return None


# QSVG_SETPICK (default off, 2026-10-23): a joint cut by a chord SET is also cut with each extra chord left out,
# and the split that disagrees least with the masks is kept. Abdullah, p450 37:103:4 للجبين: the ل|ج joint carried a
# second chord 5.84u long lying ALONG the ج's base (it hugs the outline over 71% of its length; a crossing chord
# ~12%), so the exact split peeled a strip off the ج and the fragment went to the ل: 87 px of his ج drawn in the ل's
# colour. 7,447 chords sit in 3,676 sets; length and outline-hugging overlap with good chords (no empty band), so
# the outcome decides: the masks (his record, a copy, or the model) say who owns the ink.
SETPICK = os.environ.get("QSVG_SETPICK", "0") == "1"
SETPICK_MARGIN = int(os.environ.get("QSVG_SETPICK_MARGIN", "20"))


def _setpick(d, masks, chords, frame, anchors, got):
    sets = [j for j in range(len(chords)) if len([pl for pl in chords[j] if len(pl) >= 2]) > 1]
    if not sets:
        return got
    x0, y0, z = frame
    H, W = masks[0].shape
    ink0 = raster(flatten(d), x0, y0, W / z, H / z, z)
    ink = np.zeros((H, W), dtype=bool)
    ink[:min(H, ink0.shape[0]), :min(W, ink0.shape[1])] = ink0[:H, :W]
    best, cur = _straight_bad(got, masks, ink, frame)[1], [list(c) for c in chords]
    for j in sets:
        for drop in range(len(cur[j])):
            if len(cur[j]) < 2:
                break
            trial = [list(c) for c in cur]
            del trial[j][drop]
            try:
                p2 = cut_run_masks_exact(d, masks, trial, frame, anchors=anchors)
            except CutError:
                continue
            off = _straight_bad(p2, masks, ink, frame)[1]
            if off < best:
                best, got, cur = off, p2, trial
                break
    return got


# QSVG_CORNER (default off, 2026-10-23): snap a joint's chord to the artwork's own corners. Abdullah: "these are
# small but they all have clean cuts; the model should stick to clean cuts when they exist" (ت, ص, هم, نفس,
# فاسقين). The outline of a run is the union of the font's letter shapes, so where one letter meets the next it
# has a sharp INWARD corner on each bank; a chord from corner to corner is the cut the print itself draws. A
# chord end within CORNER_R of such a corner moves onto it (just inside the ink); the split is kept only if
# every letter still keeps its mask (the same test as QSVG_STRAIGHT).
CORNER = os.environ.get("QSVG_CORNER", "0") == "1"
CORNER_R = float(os.environ.get("QSVG_CORNER_R", "0.6"))
CORNER_DEG = float(os.environ.get("QSVG_CORNER_DEG", "35"))


def outline_corners(d, ink, frame):
    """[(x, y, ux, uy)] the outline's sharp concave corners, with the unit direction into the ink."""
    from tools import path_split as PS
    x0, y0, z = frame
    H, W = ink.shape

    def on(x, y):
        c, r = int((x - x0) * z), int((y - y0) * z)
        return 0 <= r < H and 0 <= c < W and bool(ink[r, c])

    out = []
    for sub in parse_d(d):
        start, segs = PS.contour_segments(sub)
        if len(segs) < 2:
            continue
        pts = [start]
        for sg in segs:
            pts.append(PS._seg_end(sg))
        n = len(segs)
        for i in range(n):
            a, b = segs[i], segs[(i + 1) % n]
            p_in, node = pts[i], pts[i + 1]
            t1 = PS._seg_deriv(a, p_in, 1.0)
            t2 = PS._seg_deriv(b, node, 0.0)
            l1, l2 = math.hypot(*t1), math.hypot(*t2)
            if l1 < 1e-9 or l2 < 1e-9:
                continue
            cosang = (t1[0] * t2[0] + t1[1] * t2[1]) / (l1 * l2)
            if cosang > math.cos(math.radians(CORNER_DEG)):
                continue
            r = 0.25
            dirs = [(math.cos(k * math.pi / 8), math.sin(k * math.pi / 8)) for k in range(16)]
            inside = [(ux, uy) for ux, uy in dirs if on(node[0] + r * ux, node[1] + r * uy)]
            if len(inside) < 10:                     # a notch: most of the disk around it is ink
                continue
            mx, my = sum(u for u, _ in inside), sum(v for _, v in inside)
            m = math.hypot(mx, my) or 1.0
            out.append((node[0], node[1], mx / m, my / m))
    return out


def _corner_chords(chords, corners):
    """chords with each end moved onto a corner within CORNER_R (just inside the ink); None if nothing moved."""
    if not corners:
        return None
    moved = False
    new = []
    for pls in chords:
        out = []
        for pl in pls:
            if len(pl) < 2:
                out.append(pl); continue
            A, B = tuple(pl[0]), tuple(pl[-1])
            ends = []
            used = set()
            for E in (A, B):
                best = None
                for i, (cx, cy, ux, uy) in enumerate(corners):
                    if i in used:
                        continue
                    dd = math.hypot(cx - E[0], cy - E[1])
                    if dd <= CORNER_R and (best is None or dd < best[0]):
                        best = (dd, i, (cx + 0.04 * ux, cy + 0.04 * uy))
                if best:
                    used.add(best[1]); ends.append(best[2]); moved = True
                else:
                    ends.append(E)
            out.append([ends[0], ends[1]])
        new.append(out)
    return new if moved else None


def corner_snapped(d, masks, chords, frame, anchors=None, ok=None):
    """The exact split on corner-snapped chords if it keeps the masks (`ok(pieces)` overrides the test), else None."""
    x0, y0, z = frame
    H, W = masks[0].shape
    ink0 = raster(flatten(d), x0, y0, W / z, H / z, z)
    ink = np.zeros((H, W), dtype=bool)
    ink[:min(H, ink0.shape[0]), :min(W, ink0.shape[1])] = ink0[:H, :W]
    cc = _corner_chords(chords, outline_corners(d, ink, frame))
    if cc is None:
        return None
    try:
        pieces = cut_run_masks_exact(d, masks, cc, frame, anchors=anchors, nearest=True)
    except CutError:
        return None
    if ok is not None:
        return pieces if ok(pieces) else None
    return pieces if not _straight_bad(pieces, masks, ink, frame)[0] else None


# QSVG_TRANSVERSE (default off, 2026-10-24): his sliver family read from the ink alone. A sliver is a strip along the
# EDGE of a stroke; the joint between two letters is where their ownership changes along the stroke's CENTRE. So
# each joint is located on the stroke's core -- ink at least half the local stroke radius from both banks (distance
# transform), where an edge strip cannot reach -- and cut straight across the stroke there: the core's principal
# axis near the joint is the stroke direction, the chord is its normal through the joint, bank to bank. A joint
# whose core is not a clear single stroke there (elongation < TRANSVERSE_ELONG: a junction, a stacked letter, a
# blob) keeps its own chord. The split is kept only if every letter keeps its mask (QSVG_STRAIGHT's test).
TRANSVERSE = os.environ.get("QSVG_TRANSVERSE", "0") == "1"
TRANSVERSE_ELONG = float(os.environ.get("QSVG_TRANSVERSE_ELONG", "2.5"))


def transverse_chords(d, masks, chords, frame, ink=None):
    """Per joint, a chord across the stroke at the joint's position on the stroke core; None if no joint changed."""
    from scipy import ndimage
    x0, y0, z = frame
    H, W = masks[0].shape
    if ink is None:
        ink0 = raster(flatten(d), x0, y0, W / z, H / z, z)
        ink = np.zeros((H, W), dtype=bool)
        ink[:min(H, ink0.shape[0]), :min(W, ink0.shape[1])] = ink0[:H, :W]
    D = ndimage.distance_transform_edt(ink)
    win = max(3, int(round(1.0 * z)) * 2 + 1)
    core = ink & (D >= 0.5 * ndimage.maximum_filter(D, size=win)) & (D >= 1.5)
    st = np.ones((3, 3), dtype=bool)
    out, changed = [], False
    for j in range(len(masks) - 1):
        keep = list(chords[j]) if j < len(chords) else []
        a, b = masks[j] & core, masks[j + 1] & core
        bd = (a & ndimage.binary_dilation(b, st)) | (b & ndimage.binary_dilation(a, st))
        lab, n = ndimage.label(bd, structure=st)
        if not n:
            out.append(keep); continue
        sizes = ndimage.sum(bd, lab, range(1, n + 1))
        k = int(np.argmax(sizes)) + 1
        if sizes[k - 1] < 2:
            out.append(keep); continue
        rr, cc = np.nonzero(lab == k)
        pr, pc = rr.mean(), cc.mean()
        R = max(4, int(round(1.0 * z)))
        r0, r1, c0, c1 = max(0, int(pr) - R), min(H, int(pr) + R + 1), max(0, int(pc) - R), min(W, int(pc) + R + 1)
        wr, wc = np.nonzero(core[r0:r1, c0:c1])
        if len(wr) < 10:
            out.append(keep); continue
        ys, xs = wr + r0 - pr, wc + c0 - pc
        m = (ys * ys + xs * xs) <= R * R
        if m.sum() < 10:
            out.append(keep); continue
        w, v = np.linalg.eigh(np.cov(np.vstack([xs[m], ys[m]])))
        if w[0] <= 0 or w[1] / w[0] < TRANSVERSE_ELONG:
            out.append(keep); continue
        tx, ty = float(v[0, -1]), float(v[1, -1])          # stroke direction (raster x, y)
        nx, ny = -ty, tx                                    # across the stroke
        Px, Py = x0 + (pc + 0.5) / z, y0 + (pr + 0.5) / z
        e = _straight_extend(ink, frame, (Px - nx / z, Py - ny / z), (Px + nx / z, Py + ny / z))
        if e is None:
            out.append(keep); continue
        out.append([e]); changed = True
    return out if changed else None


def transverse_split(d, masks, chords, frame, anchors=None, ok=None, tol=None):
    """The exact split on transverse chords, if it keeps the masks (`ok(pieces)` overrides the test); else None."""
    x0, y0, z = frame
    H, W = masks[0].shape
    ink0 = raster(flatten(d), x0, y0, W / z, H / z, z)
    ink = np.zeros((H, W), dtype=bool)
    ink[:min(H, ink0.shape[0]), :min(W, ink0.shape[1])] = ink0[:H, :W]
    tc = transverse_chords(d, masks, chords, frame, ink)
    if tc is None:
        return None
    try:
        pieces = cut_run_masks_exact(d, masks, tc, frame, anchors=anchors, nearest=True)
    except CutError:
        return None
    if ok is not None:
        return pieces if ok(pieces) else None
    if tol is not None:
        global STRAIGHT_TOL
        keep, STRAIGHT_TOL = STRAIGHT_TOL, tol
        try:
            return pieces if not _straight_bad(pieces, masks, ink, frame)[0] else None
        finally:
            STRAIGHT_TOL = keep
    return pieces if not _straight_bad(pieces, masks, ink, frame)[0] else None


# QSVG_TRANSVERSE_FALLBACK (default off, 2026-10-24): his p460 لمبين and the ه|ي image -- where straightening finds
# no straight cut within STRAIGHT_TOL because the boundary itself runs ALONG the stroke, the cut across the stroke
# at its core's ownership change replaces the staircase, within TRANSVERSE_FALLBACK_TOL of the mask.
TRANSVERSE_FALLBACK = os.environ.get("QSVG_TRANSVERSE_FALLBACK", "0") == "1"
TRANSVERSE_FALLBACK_TOL = float(os.environ.get("QSVG_TRANSVERSE_FALLBACK_TOL", "0.25"))


def cut_run_masks(d, masks, chords, frame, tol=0.005, anchors=None):
    """Split the run `d` by a trusted per-pixel ownership.

    Tries the exact split on the curves first (`cut_run_masks_exact`) and falls back to
    the raster method below when it refuses -- a joint with no chord or a chord set, or
    a chord whose infinite line does not separate the letters it is meant to. Set
    QSVG_EXACT_CUT=0 to take the raster path always, for an A/B.

    `masks[k]` is letter k's pixel mask in the raster `frame` = (x0, y0, z); `chords[j]`
    is a list of polylines (may be empty) straightening the boundary between letters
    j and j+1. Every ink pixel belongs to the letter whose mask holds it (unowned ink
    pixels go to the nearest owned one); the piece is the run intersected with the
    letter's one-pixel envelope, and inside each painted chord strip with the chord's
    half-plane on the letter's side. Where no chord exists the boundary is the pixel
    staircase itself. Checks: no empty piece, areas conserve, pieces reproduce the run."""
    if EXACT_CUT:
        try:
            got = cut_run_masks_exact(d, masks, chords, frame, anchors=anchors)
            if TRANSVERSE:
                ts = transverse_split(d, masks, chords, frame, anchors)
                if ts is not None:
                    return ts
            if CORNER:
                cs = corner_snapped(d, masks, chords, frame, anchors)
                if cs is not None:
                    return cs
            return _setpick(d, masks, chords, frame, anchors, got) if SETPICK else got
        except CutError as e:
            if STRAIGHT:
                # Straighten what would SHIP, not the bare mask: the raster split below follows the saved
                # chords as well as the masks, and that is the cut the build draws (p467 40:2:5 لعزيز: a
                # straight cut fitted to the mask alone moved the ي's top and its dots read as above it). So
                # the raster pieces are made first and their ownership is the target the straight chords
                # are fitted to and checked against; failing that, the raster pieces are returned as before.
                try:
                    ref = _raster_masks_fallback(d, masks, chords, frame, tol, anchors)
                except CutError:
                    ref = None
                if ref is not None:
                    x0, y0, z = frame
                    H, W = masks[0].shape
                    rm = []
                    for pd in ref:
                        r = raster(flatten(pd), x0, y0, W / z, H / z, z)[:H, :W]
                        m = np.zeros((H, W), dtype=bool)
                        m[:r.shape[0], :r.shape[1]] = r
                        rm.append(m)
                    if TRANSVERSE:
                        ts = transverse_split(d, rm, chords, frame, anchors)
                        if ts is not None:
                            return ts
                    got = _exact_straightened(d, rm, chords, frame, anchors)
                    if got is None and TRANSVERSE_FALLBACK:
                        got = transverse_split(d, rm, chords, frame, anchors, tol=TRANSVERSE_FALLBACK_TOL)
                    if CORNER:
                        cs = corner_snapped(d, rm, chords, frame, anchors)
                        if cs is not None:
                            return cs
                    return got if got is not None else ref
            if _EXACT_LOG:
                with open(_EXACT_LOG, "a") as f:
                    f.write(json.dumps({"why": e.why, "info": {k: v for k, v in e.info.items()
                                                                if isinstance(v, (int, float, str))}}) + "\n")
    return _raster_masks_fallback(d, masks, chords, frame, tol, anchors)


def _raster_masks_fallback(d, masks, chords, frame, tol=0.005, anchors=None):
    """cut_run_masks's raster path: the raster split on the chords, then without them, then (QSVG_COV) finer."""
    if SETPICK and any(chords):
        # QSVG_SETPICK: a chord strip hands its ink by half-plane, so a chord lying ALONG a stroke hands a strip of
        # one letter to its neighbour (p450 37:103:4 للجبين: 173 px off his record on the chords, 102 without; the
        # 102 are the mask's own pixel rounding). Make the split with and without the chords and keep the closer.
        x0, y0, z = frame
        H, W = masks[0].shape
        ink0 = raster(flatten(d), x0, y0, W / z, H / z, z)
        ink = np.zeros((H, W), dtype=bool)
        ink[:min(H, ink0.shape[0]), :min(W, ink0.shape[1])] = ink0[:H, :W]
        got = []
        nochord = [[] for _ in chords]
        for ch, kw in ((chords, {}), (nochord, {}), (nochord, {"voronoi": True})):
            try:
                p = _cut_run_raster(d, masks, ch, frame, tol, anchors, **kw)
            except CutError:
                continue
            got.append((_straight_bad(p, masks, ink, frame)[1], ch is chords, p))
        if got:
            on = [g for g in got if g[1]]
            off = min((g for g in got if not g[1]), key=lambda g: g[0], default=None)
            # The chords are left out only when that is CLEARLY closer (QSVG_SETPICK_MARGIN px and 20%): an even
            # trade swaps the chords' straight runs for the mask's staircase (adopt13t: 3,814 -> 5,799 staircase runs).
            if on and (off is None or on[0][0] - off[0] < max(SETPICK_MARGIN, 0.2 * on[0][0])):
                return on[0][2]
            return (off or on[0])[2]
    try:
        return _cut_run_raster(d, masks, chords, frame, tol, anchors)
    except CutError as first:
        # A chord that cannot separate its letters makes the split WORSE than no chord at
        # all: the strip is carved out of every letter's envelope and handed back by
        # half-plane, so where the line does not separate, part of the run is covered by
        # nobody. On 2026-09-13 that was 17 of the 26 runs the cutter could not realise --
        # every one a `لا` or `كا`, where the alef and the lam/kaf interleave and no
        # straight line parts them -- and 9 more with a ك or ل joint. The mask staircase
        # always tiles the run, so retry without the chords: a rougher boundary, in the
        # place where the smooth one is a fiction, beats dropping the run.
        if not CUT_RETRY:
            raise
        nochord = [[] for _ in chords]
        for kw in ({}, {"voronoi": True}) if any(chords) else ({"voronoi": True},):
            try:
                return _cut_run_raster(d, masks, nochord, frame, tol, anchors, **kw)
            except CutError:
                continue
        # QSVG_COV, last resort only: the same three attempts again, with the reproduce and
        # overlap refusals re-measured at twice the zoom (`_fine_check`). Only a run every
        # attempt above refused reaches here, so no run that is split today changes.
        if COV:
            for ch, kw in ((chords, {}), (nochord, {}), (nochord, {"voronoi": True})):
                try:
                    return _cut_run_raster(d, masks, ch, frame, tol, anchors, fine=True, **kw)
                except CutError:
                    continue
        # QSVG_LABELREAL, after everything above refused: realise the label raster itself (the
        # nearest-ink partition of `_realise_copy`'s last attempt), with the seam test taken one
        # zoom further, and keep it only if every letter is its labels (IoU >= 0.9).
        if LABELREAL:
            got = _realise_labels(d, masks, frame, tol, anchors)
            if got is not None:
                return got
        raise first


# QSVG_LABELREAL (default off). p308 19:41:6 كا, the last run the chords cannot part (2026-10-07):
# every raster attempt refuses on "reproduce", and the refusal is a HAIRLINE -- the boolean
# library refits the counter's curve where the ownership crosses it, and the refit sits a hair
# inside the counter. Opened blob: 6 px at 12 px/u, 38 at 24, 10 at 48 (0.07 -> 0.004 u^2). A
# real gap has area, so it keeps it as the zoom rises; this one loses it. The test at 48 px/u
# keeps the cutter's own limit as an AREA (6/144 u^2 = 96 px), so nothing with area gets through.
# Then the pieces must BE the labels: each letter at IoU >= 0.9 with its mask, the same bar
# `_realise_copy` and copy_check hold a copy to.
# Default ON (=0 off): adopted 2026-10-07 on adopt3.
LABELREAL = os.environ.get("QSVG_LABELREAL", "1") != "0"
LABELREAL_IOU = 0.9
_FINER_Z = 48


def _realise_labels(d, masks, frame, tol, anchors):
    nochord = [[] for _ in range(len(masks) - 1)]
    for kw in ({"voronoi": True}, {}):
        try:
            pieces = _cut_run_raster(d, masks, nochord, frame, tol, anchors, fine=True,
                                     fine_z=_FINER_Z, **kw)
        except CutError:
            continue
        if min(owned_iou(d, pieces, masks, frame)) >= LABELREAL_IOU:
            return pieces
    return None


def _coverage(d_or_polys, frame, shape, s=4):
    """Pixels of the label grid at least half covered by the outline (s x s supersampling).
    `raster` fills a polygon's OUTLINE pixels too, so at the label zoom two abutting pieces both
    claim every staircase pixel and a thin letter loses a tenth of its IoU to its own edge
    (p308 كا: the alef 0.888 against its labels by `raster`, 0.981 by coverage)."""
    x0, y0, z = frame
    H, W = shape
    polys = flatten(d_or_polys) if isinstance(d_or_polys, str) else d_or_polys
    r = raster(polys, x0, y0, W / z, H / z, z * s)
    a = np.zeros((H * s, W * s), dtype=bool)
    a[:min(H * s, r.shape[0]), :min(W * s, r.shape[1])] = r[:H * s, :W * s]
    return a.reshape(H, s, W, s).mean(axis=(1, 3)) >= 0.5


def owned_iou(d, pieces, masks, frame):
    """Per letter, IoU of its piece with its labels, both read on the pixels the run's ink covers."""
    ink = _coverage(d, frame, masks[0].shape)
    out = []
    for m, p in zip(masks, pieces):
        c = _coverage(p, frame, masks[0].shape)
        out.append(float((c & m & ink).sum()) / max(1, int(((c | m) & ink).sum())))
    return out


def _cut_run_raster(d, masks, chords, frame, tol=0.005, anchors=None, voronoi=False, fine=False,
                    fine_z=None):
    """`voronoi`: give every pixel of the frame to the letter whose ink is nearest, instead
    of growing each letter's ink by one pixel. The envelope is a hair narrower than the
    outline wherever the stroke tapers below a pixel, so a sliver of the run belongs to
    nobody and the reproduce check refuses -- the ك arm's hairline tip, 12 of the 15 runs
    left on 2026-09-13. A nearest-ink partition tiles the plane, so the pieces tile the
    run by construction and the only question left is which letter a hair belongs to.
    """
    from scipy import ndimage
    x0, y0, z = frame
    run = to_path(d)
    run.simplify()
    total = abs(run.area)
    n = len(masks)
    polys = flatten(d)
    bx0, by0, bx1, by1 = bbox(polys)
    box = (bx0, by0, bx1, by1)
    H, W = masks[0].shape
    ink = raster(polys, x0, y0, W / z, H / z, z)
    ink_ = np.zeros((H, W), dtype=bool)
    h_, w_ = min(H, ink.shape[0]), min(W, ink.shape[1])
    ink_[:h_, :w_] = ink[:h_, :w_]
    ink = ink_
    own = np.full((H, W), -1, dtype=np.int64)
    for k, m in enumerate(masks):
        own[m & ink] = k
    unowned = ink & (own < 0)
    if unowned.any():
        have = own >= 0
        if not have.any():
            raise CutError("no ownership")
        _, (ir, ic) = ndimage.distance_transform_edt(~have, return_indices=True)
        own[unowned] = own[ir[unowned], ic[unowned]]
    letter_mask = [own == k for k in range(n)]
    for k in range(n):
        if not letter_mask[k].any():
            raise CutError("letter without ink", piece=k)
    own_full = None
    if voronoi:
        have = own >= 0
        _, (ir, ic) = ndimage.distance_transform_edt(~have, return_indices=True)
        own_full = own[ir, ic]
    strips = [[_paint(pl, x0, y0, z, W, H) for pl in (chords[j] if j < len(chords) else [])] for j in range(n - 1)]
    lines = [np.any(st, axis=0) if st else np.zeros((H, W), dtype=bool) for st in strips]
    LR = np.any(lines, axis=0) if lines else np.zeros((H, W), dtype=bool)

    def xy(q):
        return (x0 + (q[1] + 0.5) / z, y0 + (q[0] + 0.5) / z)

    def rc(p):
        return (min(H - 1, max(0, int((p[1] - y0) * z))), min(W - 1, max(0, int((p[0] - x0) * z))))

    # every strip's ink pixels are split by the chord's line; each side goes wholly to
    # the letter owning most of it, so no strip pixel is lost or counted twice
    rr, cc = np.mgrid[0:H, 0:W]
    PX = x0 + (cc + 0.5) / z
    PY = y0 + (rr + 0.5) / z
    strip_parts = []           # (owner letter, strip mask, chord, side point)
    for j in range(n - 1):
        for pl, strip in zip(chords[j] if j < len(chords) else [], strips[j]):
            A, B = pl[0], pl[-1]
            dx, dy = B[0] - A[0], B[1] - A[1]
            sign = (PX - A[0]) * dy - (PY - A[1]) * dx
            for sgn in (1, -1):
                part = strip & ink & ((sign * sgn) > 0)
                if not part.any():
                    continue
                owners = own[part]
                owners = owners[owners >= 0]
                if not len(owners):
                    continue
                k = int(np.bincount(owners).argmax())
                ys_, xs_ = np.nonzero(part)
                side_pt = (x0 + (xs_.mean() + 0.5) / z, y0 + (ys_.mean() + 0.5) / z)
                strip_parts.append((k, strip, pl, side_pt))
    pieces = []
    for k in range(n):
        if voronoi:
            env = own_full == k
        else:
            env = ndimage.binary_dilation(letter_mask[k], structure=_FOUR, iterations=1)
            for j in range(n):
                if j != k:
                    env &= ~letter_mask[j]
        region = _mask_path(env & ~LR, x0, y0, z)
        for owner, strip, pl, side_pt in strip_parts:
            if owner != k:
                continue
            hp = _poly_path(half_plane(pl, side_pt, box))
            region = pathops.op(region, pathops.op(_mask_path(strip, x0, y0, z), hp, pathops.PathOp.INTERSECTION),
                                pathops.PathOp.UNION)
        # skia's boolean op can simply refuse ("operation did not succeed") on a path it
        # cannot resolve -- p218 10:81:14 لا, one run in 158,182. Raised as-is it escaped
        # cut_run_masks entirely, so the run was flagged "error" with no pieces and none of
        # the fallbacks below ever ran. As a CutError it is just another refusal, and the
        # no-chord and nearest-ink retries get their turn.
        try:
            piece = pathops.op(run, region, pathops.PathOp.INTERSECTION)
            for earlier in pieces:                 # overlapping strips: no double cover
                piece = pathops.op(piece, earlier, pathops.PathOp.DIFFERENCE)
            piece.simplify()
        except pathops.PathOpsError as e:
            raise CutError("boolean op failed", piece=k, detail=str(e))
        if abs(piece.area) < 0.05:
            raise CutError("empty piece", piece=k)
        pieces.append(piece)
    s = sum(abs(p.area) for p in pieces)
    if abs(s - total) > max(tol * total, 0.02):
        raise CutError("area not conserved", total=total, pieces=s)
    zz = 12
    fr = (bx0 - 1, by0 - 1, bx1 - bx0 + 2, by1 - by0 + 2)
    ref_m = raster(polys, *fr, zz)
    uni = np.zeros(ref_m.shape, dtype=bool)
    cover = np.zeros(ref_m.shape, dtype=np.uint8)
    for p in pieces:
        m = raster(flatten(path_d(p, prec=6)), *fr, zz)
        hh, ww = min(m.shape[0], uni.shape[0]), min(m.shape[1], uni.shape[1])
        uni[:hh, :ww] |= m[:hh, :ww]
        cover[:hh, :ww] += m[:hh, :ww]
    k2 = np.ones((2, 2), dtype=bool)
    blob = ndimage.binary_opening(uni & ~ref_m, structure=k2) | ndimage.binary_opening(ref_m & ~uni, structure=k2)
    if int(blob.sum()) >= 6:
        fm = _fine_check(polys, pieces, fr, fine_z) if fine else None
        if fm is None or fm[0] >= _fine_px(fine_z):
            raise CutError("pieces do not reproduce the run", blob=int(blob.sum()),
                           **({"fine": fm} if fm else {}))
    # Two pieces covering the same ink is the other half of "reproduce": the union test
    # cannot see it, and neither can the area test below a half percent. The pieces are
    # differenced against each other above, so an overlap means the boolean library left a
    # sliver on a coincident edge -- which it does exactly where the regions abut along a
    # pixel staircase. Same opening as above, so refit noise does not count: p591 86:11:1
    # was one 42 px overlap, and it is a proof failure in `audit_letters`, so the cutter
    # has to refuse it here rather than ship it.
    dbl = ndimage.binary_opening(cover >= 2, structure=k2)
    if int(dbl.sum()) >= 6:
        fm = _fine_check(polys, pieces, fr, fine_z) if fine else None
        if fm is None or fm[1] >= _fine_px(fine_z):
            raise CutError("pieces overlap", px=int(dbl.sum()), **({"fine": fm} if fm else {}))
    return [path_d(p) for p in pieces]


# QSVG_COV: the two refusals above re-measured at twice the zoom before they are final.
# A real gap or overlap has AREA, so it holds its area at any zoom: 6 px at 12 px/u is 24 px
# at 24 px/u. A shared boundary has none -- at 12 px/u the two pieces' rasters both claim the
# pixels a staircase edge passes through, and where the staircase turns a corner that makes a
# 2x2 block the opening cannot eat. `audit_letters` already settles its own overlap row this
# way (p211 10:23:22: 44 px at 12 px/u, 0 at 24). The cutter's limit is kept as an AREA, the
# same 6/144 u², so nothing it would have refused as a real defect gets through.
_FINE_Z, _FINE_PX = 24, 24


def _fine_px(fz):
    """The refusal limit at zoom `fz`: the same AREA, 6/144 u^2 (24 px at the default 24 px/u)."""
    return _FINE_PX if not fz else int(round(_FINE_PX * (fz / _FINE_Z) ** 2))


def _fine_check(polys, pieces, fr, fz=None):
    """(reproduce blob px, overlap px) at _FINE_Z (or `fz`), both after the same 2x2 opening."""
    from scipy import ndimage
    zf = fz or _FINE_Z
    ref = raster(polys, *fr, zf)
    uni = np.zeros(ref.shape, dtype=bool)
    cover = np.zeros(ref.shape, dtype=np.uint8)
    for p in pieces:
        m = raster(flatten(path_d(p, prec=6)), *fr, zf)
        hh, ww = min(m.shape[0], uni.shape[0]), min(m.shape[1], uni.shape[1])
        uni[:hh, :ww] |= m[:hh, :ww]
        cover[:hh, :ww] += m[:hh, :ww]
    k2 = np.ones((2, 2), dtype=bool)
    blob = ndimage.binary_opening(uni & ~ref, structure=k2) | ndimage.binary_opening(ref & ~uni, structure=k2)
    dbl = ndimage.binary_opening(cover >= 2, structure=k2)
    return int(blob.sum()), int(dbl.sum())
