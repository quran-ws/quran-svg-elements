#!/usr/bin/env python3
"""Rename the emitted vocabulary to the one v1.1.2 ships (the Quran.ws terminology standard).

The public `main` renamed the page vocabulary in `tools/assign_words.py` on 2026-09-08
(063dd858) and v1.1.2's pages carry those names; this branch's emitter still writes the
older ones. The ink is the same (measured 2026-10-21 over all 604 pages: every body, mark,
numeral and banner path's `d` is byte-identical between v1.1.2 and this branch's word build,
apart from 126 welded tanwin strokes and the medallion ring, which is the ARTWORK pin's and
not a name -- .cache/reports/vocab_gap_2026-10-21.md). So the gap is closed at bundle time by
a text transform, table-driven, idempotent, that touches names and never a coordinate.

    rename_svg(text)        -> the page in the public vocabulary (idempotent)
    rename_json(obj)        -> an index / schema / taxonomy / VERSION object, keys and
                               enumerated values renamed (idempotent)
    rename_text(text)       -> README prose: attribute and field names only
    apply_bundle(dir)       -> every page, sidecar, index, schema and the taxonomy in place
    sniff(text)             -> "public" | "branch" | "none": which vocabulary a page carries

Every table below is OURS -> THEIRS. Keys that are NOT renamed are listed too, so the
decision is on the page: `data-w` (the global word id; v1.1.2 withdrew it, FORMAT §6.1 here
keeps it and audit_export/verify_bundle require it) and the whole letter layer (`g.letter`,
`data-text`, `data-index`, `data-at`, `data-unsplit`, `data-cut`; FORMAT §6.9) are additive
over v1.1.2 and keep their names.

Usage:
    python3 tools/vocab_rename.py PAGE.svg [...]        # rewrite in place
    python3 tools/vocab_rename.py --bundle DIR           # whole bundle in place
    python3 tools/vocab_rename.py --check A.svg B.svg    # vocabulary diff of two pages
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------- the tables

# attribute NAMES, anywhere (matched as ` name="`, so `data-rub` never eats `data-rub-start`)
ATTRS = {
    # the root <svg>
    "data-qiraa": "data-qiraah",
    "data-riwaya": "data-riwayah",
    "data-riwaya-name-ar": "data-riwayah-name-ar",
    "data-riwaya-name-en": "data-riwayah-name-en",
    # <g class="word">
    "data-wid": "data-word-key",
    "data-uthmani": "data-rasm-uthmani",
    "data-imlaei": "data-rasm-imlai",            # dev profile only
    # <g class="ayah"> -> ayah-fragment
    "data-aid": "data-ayah-key",
    "data-ayah-parts": "data-ayah-fragments",
    "data-part": "data-fragment",
    "data-marker": "data-ayah-mark",
    "data-rub-start": "data-rubu-al-hizb-start",
    # <g class="hizb-mark"> -> division-mark
    "data-rub": "data-rubu-al-hizb",
    "data-rub-in-hizb": "data-rubu-al-hizb-in-hizb",
    # dev profile only
    "data-eid": "data-element-id",
}
KEEP_ATTRS = ("data-w", "data-text", "data-index", "data-at", "data-unsplit", "data-cut",
              "data-duplicate", "data-mark-part")

# whole `class` values (the token lists on these groups are single tokens)
CLASSES = {
    "ayah": "ayah-fragment",
    "ayah-marker": "ayah-mark",
    "hizb-mark": "division-mark",
    "page-number": "page_number",
    "running-head": "running_head",
}
KEEP_CLASSES = ("word", "line", "letter", "surah-name", "basmalah", "sajdah-mark",
                "ayah_markers", "ligature")

KINDS = {                                   # data-kind values
    "ayah-marker-ornament": "ayah_mark_ornament",
    "ayah-number": "ayah_number",
    "header-ink": "header_ink",
    "page-number": "page_number",
    "running-head": "running_head",
}

MARKS = {                                   # data-mark values; the registry's codes
    "damma": "dammah", "fatha": "fathah", "kasra": "kasrah", "shadda": "shaddah",
    "hamza": "hamzah", "wasla": "hamzat_al_wasl",
    "fathatan": "tanwin_al_fath", "dammatan": "tanwin_al_damm", "kasratan": "tanwin_al_kasr",
    "small-alef": "omitted_alif", "small-waw": "small_waw", "small-ya": "small_yaa",
    "small-noon": "small_noon", "meem-iqlab": "small_meem",
    "sifr-mustadir": "rounded_zero", "sifr-mustatil": "rectangular_zero",
    "two-dots": "two_dots", "three-dots": "three_dots",
    "sajdah-sign": "sajdah_mark", "sajdah-line": "sajdah_line",
    "seen-reading": "seen_al_qiraah",
    "muanaqah": "waqf_al_muanaqah", "waqf-jaiz": "waqf_jaiz_mustawi_al_tarafayn",
    "waqf-awla": "waqf_jaiz_waqf_awla", "wasl-awla": "waqf_jaiz_wasl_awla",
    "waqf-lazim": "waqf_lazim",
    # taxonomy only (0 on the pages)
    "pause": "waqf", "waqf-mamnu": "waqf_mamnu",
}
# unchanged: dot, sukun, maddah, hizb, sajdah, saktah, imalah, ishmam, tashil

FAMILIES = {                                # data-mark-family values and taxonomy words
    "diacritic tanween": "diacritic tanwin",
    "reading-sign": "reading_sign",
    "tanween": "tanwin",
    "haraka": "harakah",
    "letter-dot": "letter_dot",
}

# index / schema / VERSION keys (dict keys, `fields` and `required` entries)
JSON_KEYS = {
    "wid": "word_key",
    "uthmani": "rasm_uthmani",
    "imlaei": "rasm_imlai",
    "ayah": "ayah_key",                     # on word and division records
    "rub": "rubu_al_hizb",
    "rub_in_hizb": "rubu_al_hizb_in_hizb",
    "rub_boundaries": "rubu_al_hizb_boundaries",
}
# JSON keys that must NOT be renamed although they contain a renamed word
JSON_KEEP = ("ayahs", "ayah_count", "first_ayah", "last_ayah", "w", "letters",
             "letters_unsplit", "ayat")

# data-mushaf values. The emitter names the mushaf after the artwork's directory (hafs/kfqc);
# every other part of the bundle -- VERSION.json, the indexes, the taxonomy, the directory
# and archive names -- says hafs-kfgqpc, so a page's own attribute joined against them
# matched nothing (#12). The cache paths keep the directory's spelling; only the shipped
# value is renamed.
MUSHAF = {"hafs-kfqc": "hafs-kfgqpc"}

_SURAH_TSV = os.path.join(HERE, "data", "surah_names.tsv")
_SURAH = {}


def surah_display():
    """{sid: display} from the terminology standard's own table (tools/data/surah_names.tsv,
    the public main's; v1.1.2 writes this on data-surah-name-latin where this branch writes
    quran.com's name_simple)."""
    if not _SURAH and os.path.exists(_SURAH_TSV):
        with open(_SURAH_TSV, encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("#") or not line.strip():
                    continue
                num, _code, _ar, display = line.rstrip("\n").split("\t")
                _SURAH[int(num)] = display
    return _SURAH


# ------------------------------------------------------------- the transform

def _attr_re(table):
    return re.compile(r' (%s)="' % "|".join(re.escape(k) for k in sorted(table, key=len,
                                                                        reverse=True)))


def _value_re(attr, table):
    return re.compile(r' %s="(%s)"' % (attr, "|".join(re.escape(k) for k in table)))


_ATTR = _attr_re(ATTRS)
_CLASS = _value_re("class", CLASSES)
_KIND = _value_re("data-kind", KINDS)
_MARK = _value_re("data-mark", MARKS)
_FAM = _value_re("data-mark-family", FAMILIES)
_MUSH = _value_re("data-mushaf", MUSHAF)
_ORN = re.compile(r'(<g class="ayah-mark"[^>]*>)<g transform=')
# Both header groups carry the surah's card. v1.1.2 writes the display name on both; renaming
# only the surah-name group left 98 surahs with two different Latin names on one page (found
# 2026-11-22 by the library's test of surah 78).
_BANNER = re.compile(r'(<g class="(?:surah-name|basmalah)" data-sid="(\d+)"[^>]*? data-surah-name-latin=")'
                     r'([^"]*)"')


def rename_svg(svg):
    """The page in the public vocabulary. Names only: no `d`, transform, id or number is
    touched. Idempotent: no public name is a key of any table."""
    s = _ATTR.sub(lambda m: ' %s="' % ATTRS[m.group(1)], svg)
    s = _CLASS.sub(lambda m: ' class="%s"' % CLASSES[m.group(1)], s)
    s = _KIND.sub(lambda m: ' data-kind="%s"' % KINDS[m.group(1)], s)
    s = _MARK.sub(lambda m: ' data-mark="%s"' % MARKS[m.group(1)], s)
    s = _FAM.sub(lambda m: ' data-mark-family="%s"' % FAMILIES[m.group(1)], s)
    s = _MUSH.sub(lambda m: ' data-mushaf="%s"' % MUSHAF[m.group(1)], s)
    # v1.1.2's artwork names the ornament's own group; ours is the same group, unnamed
    s = _ORN.sub(r'\1<g class="ayah-mark-ornament" transform=', s)
    disp = surah_display()
    if disp:
        s = _BANNER.sub(lambda m: '%s%s"' % (m.group(1), disp.get(int(m.group(2)),
                                                               m.group(3))), s)
    return s


def sniff(svg):
    head = svg[:4000]
    if 'data-word-key="' in svg or 'data-qiraah="' in head:
        return "public"
    if 'data-wid="' in svg or 'data-qiraa="' in head:
        return "branch"
    return "none"


def rename_json(obj):
    """Keys and enumerated values of an index, schema, taxonomy or VERSION object."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            nk = k
            if k in JSON_KEYS and k not in JSON_KEEP:
                nk = JSON_KEYS[k]
            elif k in MARKS:                        # taxonomy marks / mark counts
                nk = MARKS[k]
            elif k in KINDS:                        # taxonomy kinds
                nk = KINDS[k]
            out[nk] = rename_json(v)
        return out
    if isinstance(obj, list):
        return [rename_json(x) for x in obj]
    if isinstance(obj, str):
        if obj in JSON_KEYS:                        # `fields` / `required` entries
            return JSON_KEYS[obj]
        if obj in MARKS:
            return MARKS[obj]
        if obj in FAMILIES:
            return FAMILIES[obj]
        if obj in KINDS:
            return KINDS[obj]
        return obj
    return obj


_TEXT_TOKENS = [(re.compile(r"(?<![\w-])%s(?![\w-])" % re.escape(a)), b)
                for a, b in list(ATTRS.items()) + [("g.ayah-marker", "g.ayah-mark"),
                                                   ("g.ayah", "g.ayah-fragment"),
                                                   ("g.hizb-mark", "g.division-mark"),
                                                   ("`wid`", "`word_key`"),
                                                   ("`uthmani`", "`rasm_uthmani`"),
                                                   ("`imlaei`", "`rasm_imlai`")]]


def rename_text(text):
    """README prose: attribute and field names only, as whole tokens."""
    for rx, b in _TEXT_TOKENS:
        text = rx.sub(b, text)
    # the README's example record and its prose list of text forms: index keys written bare
    for a, b in (('{ wid:"', '{ word_key:"'), (', uthmani:"', ', rasm_uthmani:"'),
                 ("rasm, imlaei, search", "rasm, rasm_imlai, search")):
        text = text.replace(a, b)
    return text


def apply_bundle(bundle, pages=True, index=True, meta=True, say=print):
    """Rename a built bundle in place. `pages` = pages/*.svg; `index` = index/**.json and
    schema/*.json (the taxonomy included); `meta` = VERSION.json and README.md. Run it
    before compression and CHECKSUMS (build_bundle does), or re-run both after."""
    n = 0
    if pages:
        d = os.path.join(bundle, "pages")
        for f in sorted(os.listdir(d)):
            if f.endswith(".svg"):
                p = os.path.join(d, f)
                with open(p, encoding="utf-8") as fh:
                    s = fh.read()
                t = rename_svg(s)
                if t != s:
                    with open(p, "w", encoding="utf-8") as fh:
                        fh.write(t)
                    n += 1
        say("    vocabulary: %d pages renamed" % n)
    if index:
        m = 0
        for sub in ("index", "schema"):
            for dirpath, _dn, fns in os.walk(os.path.join(bundle, sub)):
                for f in sorted(fns):
                    if f.endswith(".json"):
                        p = os.path.join(dirpath, f)
                        with open(p, encoding="utf-8") as fh:
                            raw = fh.read()
                        obj = json.loads(raw)
                        new = rename_json(obj)
                        if new != obj:
                            _jdump(new, p, raw)
                            m += 1
        say("    vocabulary: %d index/schema files renamed" % m)
    if meta:
        p = os.path.join(bundle, "VERSION.json")
        if os.path.exists(p):
            with open(p, encoding="utf-8") as fh:
                raw = fh.read()
            _jdump(rename_json(json.loads(raw)), p, raw)
        p = os.path.join(bundle, "README.md")
        if os.path.exists(p):
            with open(p, encoding="utf-8") as fh:
                s = fh.read()
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(rename_text(s))
    return n


def _jdump(obj, path, raw):
    """Write back in the style the file had: build_bundle's indexes are compact and
    sorted; the schemas are indented."""
    compact = "\n" not in raw.strip()
    with open(path, "w", encoding="utf-8") as fh:
        if compact:
            json.dump(obj, fh, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        else:
            json.dump(obj, fh, ensure_ascii=False, indent=1, sort_keys=True)
            fh.write("\n")


# ----------------------------------------------------------------- the check

_TAG = re.compile(r"<(svg|g|path)\b([^>]*)>")
_AT = re.compile(r'([\w:-]+)="([^"]*)"')
ENUM = ("class", "data-kind", "data-mark", "data-mark-family", "data-decomposition")


def vocabulary(svg):
    """{(tag, attr) | (tag, attr, value) for enumerated attrs}: the names a page uses."""
    out = set()
    for m in _TAG.finditer(svg):
        tag = m.group(1)
        for a, v in _AT.findall(m.group(2)):
            out.add((tag, a))
            if a in ENUM:
                for tok in (v.split() if a == "class" else [v]):
                    out.add((tag, a, tok))
    return out


def ink(svg):
    """The multiset of every path's `d`, as a sorted list."""
    return sorted(re.findall(r' d="([^"]*)"', svg))


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("files", nargs="*")
    ap.add_argument("--bundle", metavar="DIR")
    ap.add_argument("--check", nargs=2, metavar=("A", "B"),
                    help="print the vocabulary of A not in B and of B not in A")
    ap.add_argument("--stdout", action="store_true", help="print instead of rewriting")
    a = ap.parse_args(argv)
    if a.check:
        va, vb = (vocabulary(open(p, encoding="utf-8").read()) for p in a.check)
        for k in sorted(va - vb, key=str):
            print("only A:", *k)
        for k in sorted(vb - va, key=str):
            print("only B:", *k)
        return 0 if va == vb else 1
    if a.bundle:
        apply_bundle(a.bundle)
        return 0
    for p in a.files:
        with open(p, encoding="utf-8") as fh:
            s = fh.read()
        t = rename_svg(s) if p.endswith(".svg") else None
        if t is None:
            with open(p, encoding="utf-8") as fh:
                raw = fh.read()
            obj = rename_json(json.loads(raw))
            if a.stdout:
                print(json.dumps(obj, ensure_ascii=False))
            else:
                _jdump(obj, p, raw)
            continue
        if a.stdout:
            sys.stdout.write(t)
        elif t != s:
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(t)
    return 0


if __name__ == "__main__":
    sys.exit(main())
