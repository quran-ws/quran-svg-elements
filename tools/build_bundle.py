#!/usr/bin/env python3
"""Build the shippable bundle: pages, indexes, schemas, checksums, archive.

One command produces the whole distributable. It replaces the three proofs of
concept that used to live in docs/shipping/ (index_poc.py, profile_poc.py,
wordbox_poc.py) — there is exactly one way to produce each shipped file.

    python3 tools/build_bundle.py                     # full build into dist/
    python3 tools/build_bundle.py --out /tmp/b        # elsewhere
    python3 tools/build_bundle.py --no-archive --no-gzip
    python3 tools/build_bundle.py --letters .cache/letters-svg/hafs-kfqc   # v1.2.0: with letters

THE LETTER LAYER (release 2.0.0, OFF by default). `--letters DIR` (or QSVG_BUNDLE_LETTERS=DIR, and
QSVG_BUNDLE_LETTERS=1 for the shipped letter build in .cache/letters-svg/hafs-kfqc) takes
the pages from a letter build instead of the word emitter. Those pages are dev-profile
(emit_letters writes over the dev word pages), so each one is put through
`bundle_letters.to_production` -- the word emitter's production branch done as a text
transform, proven byte-identical to it -- and then PROVEN against the production word page
staged from the current word build: same words, everything outside the words byte-identical,
every uncut path verbatim, every cut piece covering its source contour to within 1/8 unit
(2 px at 16 px/unit). A letter build that no longer matches the word build stops the bundle. The index
gains per-page and per-word letter counts, and schema_version becomes 2.0.0. With the switch
off, nothing in this file behaves differently (schema_version stays 1.0.0).

DETERMINISM. Running this twice over the same inputs gives byte-identical
output, and `tools/verify_bundle.py --compare A B` proves it. The rules:

  * no timestamp, hostname or path appears in any data file — the build date
    lives in VERSION.json alone, and is a DATE (UTC), not a clock reading;
  * every JSON object is written with sorted keys and a fixed separator;
  * floats are rounded to a fixed number of decimal places and formatted by
    repr, which is shortest-round-trip and stable across CPython versions;
  * gzip is written with mtime=0, and the tar with a fixed member mtime, uid,
    gid and name, in sorted path order;
  * CHECKSUMS.txt is sorted by path and generated last.

NOTHING here touches the pipeline, the emitter or the artwork. The page SVGs
come from tools/emit_pages.py, which only calls assign_page().
"""
import argparse
import datetime
import gzip
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import textwrap

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bundle_extract                                          # noqa: E402
import bundle_letters                                          # noqa: E402
import emit_pages                                              # noqa: E402

try:
    import brotli
except ImportError:                                            # pragma: no cover
    brotli = None

ROOT = os.environ.get("QSVG_ROOT") or os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))
# the docs live in the pipeline repo, which is not necessarily QSVG_ROOT
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# LICENSE, NOTICE.md and FORMAT.md are read from the checkout this file really lives in.
# Where `tools` is a symlink inside the data root (QSVG_ROOT/tools -> the pipeline
# checkout), REPO above is the data root, and the data root is a clone of the ARTWORK
# repository with its own NOTICE.md and LICENSE: the 2026-11-22 trial bundles shipped
# those two files, the artwork repository's, in place of this project's.
DOCS = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))

EDITION = "hafs/kfqc"
EDITION_ID = "hafs-kfgqpc"
# The bundle is named after the repository it comes from. It used to be
# "quran-svg-" + EDITION_ID, which named a DIFFERENT repository:
# quran-ws/quran-svg publishes whole muṣḥafs addressable at ayah level and
# has a v1.0.0 of its own, so a reader sent to "the quran-svg bundle" could
# download an archive that unpacks cleanly and contains no g.word at all.
# The name decides the tarball, its .sha256 line, and the root directory
# inside the archive, so all three say quran-svg-elements together.
BUNDLE_NAME = "quran-svg-elements-" + EDITION_ID
# One release carries two archives, one per level, so the level is in the archive's file name.
# The directory inside is BUNDLE_NAME in both: the two are the same pages at two depths, and a
# reader's paths should not change with the level they chose.
ARCHIVE_WORDS = BUNDLE_NAME + "-words"
ARCHIVE_LETTERS = BUNDLE_NAME + "-letters"
SCHEMA_VERSION_WORDS = "1.0.0"     # the word-level bundle
SCHEMA_VERSION_LETTERS = "2.0.0"   # the bundle with the letter layer (FORMAT.md §6.9), release 2.0.0
SCHEMA_VERSION = SCHEMA_VERSION_WORDS   # set per build in build()
# the shipped letter build lives in the pipeline repo, not under QSVG_ROOT (the artwork)
DEFAULT_LETTERS = os.path.join(REPO, ".cache", "letters-svg", "hafs-kfqc")

# Every JSON file carries these two so a consumer can tell what it is holding
# without inspecting the shape.  `schema` is the file's kind; `schema_version`
# is the bundle-wide version, bumped together for every file.
_BOX_DP = 2          # decimal places on word boxes; see README "Coordinates"


# ------------------------------------------------------------------ helpers

def jdump(obj, path):
    """Write JSON deterministically: sorted keys, compact, UTF-8, no newline."""
    text = json.dumps(obj, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    return len(text.encode())


# The Quran.ws licensing policy has exactly two rules a tool can check: every
# dataset carries a `license` field in its manifest, and every top-level folder
# is named in LICENSE. This is the first. The value is the SPDX id of OUR
# contribution — the decomposition, the labels, the indexes. It is NOT a claim
# over the drawn ink: the page artwork and the Quranic text belong to the King
# Fahd Glorious Quran Printing Complex and stay under their terms, which is why
# `rights` points at the file rather than pretending one id covers both.
LICENSE_SPDX = "CC-BY-4.0"
LICENSE_NOTE = ("CC BY 4.0 covers this project's decomposition, labels and "
                "indexes, with attribution waived for use inside a product. "
                "The page artwork and the Quranic text are the King Fahd "
                "Glorious Quran Printing Complex's and are NOT licensed by it. "
                "See LICENSE.")


def envelope(kind, payload):
    d = {"schema": kind, "schema_version": SCHEMA_VERSION,
         "edition": EDITION_ID, "license": LICENSE_SPDX,
         "rights": LICENSE_NOTE}
    d.update(payload)
    return d


def rbox(b):
    return [round(v, _BOX_DP) for v in b]


def git_commit(repo):
    """(commit, dirty) for `repo`, or (None, None) if it is not a git repo.

    `dirty` matters: the artwork worktree carries add_line_structure.py's
    in-place rewrite of every page, so it is dirty by design and the commit
    alone does not identify what was built from.
    """
    def run(*args):
        return subprocess.run(["git", "-C", repo, *args], capture_output=True,
                              text=True, check=True).stdout
    try:
        return run("rev-parse", "HEAD").strip(), bool(run("status",
                                                          "--porcelain").strip())
    except Exception:                                          # noqa: BLE001
        return None, None


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def write_gzip(src, dest):
    """gzip with mtime=0 and no stored filename: byte-identical every run."""
    raw = open(src, "rb").read()
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=9, mtime=0) as g:
        g.write(raw)
    with open(dest, "wb") as fh:
        fh.write(buf.getvalue())


def write_brotli(src, dest, quality=11):
    raw = open(src, "rb").read()
    with open(dest, "wb") as fh:
        fh.write(brotli.compress(raw, quality=quality))


def _compress_one(job):
    path, do_gz, do_br, quality = job
    if do_gz:
        write_gzip(path, path + ".gz")
    if do_br:
        write_brotli(path, path + ".br", quality)
    return path


# -------------------------------------------------------------- the indexes

def build_indexes(out, recs, manifest, letters=False):
    """Write index/ from the extracted page records. Returns count summary.

    `letters`: the pages carry the letter layer; pages.json and the per-page sidecars then
    say how many letter groups each page and each word holds (written ONLY then, so a
    word-level bundle is byte-identical to what it was)."""
    idx = os.path.join(out, "index")
    by_page = os.path.join(idx, "by-page")
    os.makedirs(by_page, exist_ok=True)

    # ---- index/pages.json: one summary record per page ----------------
    pages = []
    for r in recs:
        aids = r["ayat"]
        pages.append({
            "page": r["page"],
            "view_box": r["view_box"],
            "lines": len(r["lines"]),
            "words": len(r["words"]),
            "marks": r["marks"],
            "surahs": r["surahs"],
            "banners": r["banners"],
            "first_ayah": aids[0] if aids else None,
            "last_ayah": aids[-1] if aids else None,
            "ayahs": len(aids),
            "divisions": r["divisions"],
        })
        if letters:
            pages[-1]["letters"] = sum(w["letters"] for w in r["words"])
            pages[-1]["letters_unsplit"] = sum(w["unsplit"] for w in r["words"])
    jdump(envelope("quran-svg-elements/pages", {
        "count": len(pages),
        "description": "one record per printed page; boxes and word text are "
                       "in index/by-page/NNN.json",
        "pages": pages}), os.path.join(idx, "pages.json"))

    # ---- index/surahs.json: the 114 surah records ---------------------
    surahs = []
    for s in sorted(manifest["surahs"], key=lambda s: s["number"]):
        surahs.append({
            "number": s["number"],
            "name_arabic": s["name_arabic"],
            "name_latin": s["name_complex"],
            "name_english": s["name_english"],
            "revelation_place": s["revelation_place"],
            "revelation_order": s["revelation_order"],
            "ayah_count": s["ayah_count"],
            "pages": s["pages"],
            "has_basmalah": bool(s.get("bismillah_pre")),
        })
    jdump(envelope("quran-svg-elements/surahs",
                   {"count": len(surahs), "surahs": surahs}),
          os.path.join(idx, "surahs.json"))

    # ---- index/divisions.json: juz / hizb / nisf / rubʿ ----------------
    # Taken from the SVGs (data-*-start), so the file cannot drift from the
    # pages; the manifest supplies only the page each division starts on.
    page_of = {}
    for r in recs:
        for aid in r["ayat"]:
            page_of.setdefault(aid, r["page"])
    # Each of the four attributes is present only on the ayah that STARTS that
    # division, so an ayah's record carries whichever subset applies to it.
    starts = []
    for r in recs:
        for aid, d in sorted(r["divisions"].items()):
            starts.append((aid, page_of.get(aid, r["page"]), d))
    # Each division kind gets its own list: the boundaries of that kind, in
    # order, each with the ayah it begins at and that ayah's page.  The SVG
    # carries an attribute only on the ayah that BEGINS a division (30 juz,
    # 60 hizb, 60 nisf, 240 rubʿ — measured), so the lists come straight from
    # it.  `hizb` and `rub_in_hizb` on a rubʿ record are arithmetic (a rubʿ is
    # a quarter of a hizb) and are ASSERTED against the 60 ayahs that state
    # their hizb, rather than assumed.
    #
    # `data-nisf-start` is NOT 1/2: it is emitted on the 60 ayahs whose
    # rub_in_hizb is 3 — the start of each hizb's second half — and its value
    # is that boundary's ordinal, 1..60.  It is listed as its own series here
    # for that reason; the 1-or-2 half a rubʿ falls in is `half`.
    rubs = []
    for aid, pg, d in starts:
        if "rub" not in d:
            continue
        n = d["rub"]
        hz, rih = (n + 3) // 4, (n - 1) % 4 + 1
        if d.get("hizb") not in (None, hz):
            raise AssertionError(
                "rub %d: page says hizb=%s, arithmetic says %d"
                % (n, d.get("hizb"), hz))
        rubs.append({"rub": n, "hizb": hz, "rub_in_hizb": rih,
                     "half": 1 if rih <= 2 else 2,
                     "juz": d.get("juz"), "ayah": aid, "page": pg})
    rubs.sort(key=lambda x: x["rub"])
    juz = sorted(
        [{"juz": d["juz"], "ayah": aid, "page": pg}
         for aid, pg, d in starts if "juz" in d], key=lambda x: x["juz"])
    hizb = sorted(
        [{"hizb": d["hizb"], "ayah": aid, "page": pg}
         for aid, pg, d in starts if "hizb" in d], key=lambda x: x["hizb"])
    nisf = sorted(
        [{"nisf": d["nisf"], "ayah": aid, "page": pg}
         for aid, pg, d in starts if "nisf" in d], key=lambda x: x["nisf"])
    # The drawn rosettes, as v1.0.0–v1.1.2 publish them (bundle_extract.division_marks).
    division_marks = sorted(
        [dict(m, page=r["page"]) for r in recs for m in r["division_marks"]],
        key=lambda x: (x["rub"] is None, x["rub"]))
    jdump(envelope("quran-svg-elements/divisions", {
        "description": "every juz, hizb, half-hizb and rubʿ boundary, with "
                       "the ayah it begins at and that ayah's page. A rubʿ "
                       "record's `half` is which half of its hizb it is in; "
                       "the `nisf` series lists the 60 second-half starts. "
                       "`division_marks` is a DIFFERENT layer: the 199 places a "
                       "rosette is actually drawn. The 41 rubu boundaries with "
                       "no rosette all begin an ayah 1, where the surah header "
                       "stands in its place. On a mark, `half` is 1 or 2 — the "
                       "half of its hizb it sits in, not the `nisf` ordinal.",
        "juz": juz, "hizb": hizb, "nisf": nisf, "rub": rubs,
        "division_marks": division_marks}),
        os.path.join(idx, "divisions.json"))

    # ---- index/words.json: the corpus-wide SEARCH index ----------------
    # Columnar, because at 77,432 rows the repeated object keys cost 4.1 MiB
    # raw (measured: 7.5 MiB columnar vs 11.6 MiB object form) and this is the
    # one file a consumer parses in full.  Per-page sidecars are objects; the
    # saving there was 0.6 KiB brotli against a 121 KiB page, so readability
    # won.  Always read `fields` rather than assuming the column order.
    fields = ["wid", "w", "page", "line", "uthmani", "search"]
    rows = [[w["wid"], w["w"], r["page"], w["line"], w["uthmani"], w["search"]]
            for r in recs for w in r["words"]]
    jdump(envelope("quran-svg-elements/words", {
        "description": "every word in the corpus, in mushaf order. `w` is "
                       "the global word id shared with the word-by-word "
                       "source (the same number for this word in every "
                       "mushaf that has it; the two pieces of 15:7 لَّوْ مَا "
                       "share one). `search` is the fold-ready key; "
                       "`uthmani` is the text of record. Full text forms "
                       "and boxes: index/by-page/.",
        "count": len(rows), "fields": fields, "rows": rows}),
        os.path.join(idx, "words.json"))

    # ---- index/by-page/NNN.json: everything about one page -------------
    for r in recs:
        words = []
        for w in r["words"]:
            words.append({
                "wid": w["wid"], "w": w["w"], "ayah": w["aid"], "line": w["line"],
                "uthmani": w["uthmani"], "rasm": w["rasm"],
                "imlaei": w["imlaei"], "search": w["search"], "qpc": w["qpc"],
                "box": rbox(w["box"]) if w["box"] else None,
            })
            if letters:
                words[-1]["letters"] = w["letters"]
        side = {"page": r["page"], "view_box": r["view_box"],
                "box_space": "viewBox units of pages/%03d.svg" % r["page"],
                "count": len(words), "words": words}
        if letters:
            side["letters"] = sum(w["letters"] for w in r["words"])
            side["letters_unsplit"] = sum(w["unsplit"] for w in r["words"])
        jdump(envelope("quran-svg-elements/page-words", side),
              os.path.join(by_page, "%03d.json" % r["page"]))

    out = {"pages": len(pages), "surahs": len(surahs), "words": len(rows),
           "rub": len(rubs), "division_marks": len(division_marks)}
    if letters:
        out["letters"] = sum(p["letters"] for p in pages)
        out["letters_unsplit"] = sum(p["letters_unsplit"] for p in pages)
    return out


# --------------------------------------------------------------- JSON Schema

def _divisions_schema(base, env_props, env_req, aid):
    """One series per division kind; a rubʿ record carries its rollups."""
    def series(key, extra=None):
        props = {key: {"type": "integer"}, "ayah": aid,
                 "page": {"type": "integer"}}
        props.update(extra or {})
        return {"type": "array", "items": {
            "type": "object", "required": [key, "ayah", "page"],
            "properties": props}}

    return dict(base, title="quran-svg-elements/divisions", type="object",
                required=env_req + ["juz", "hizb", "nisf", "rub"],
                properties=dict(
                    env_props, description={"type": "string"},
                    juz=series("juz"), hizb=series("hizb"),
                    nisf=series("nisf"),
                    rub=series("rub", {
                        "hizb": {"type": "integer"},
                        "rub_in_hizb": {"type": "integer", "minimum": 1,
                                        "maximum": 4},
                        "half": {"type": "integer", "minimum": 1,
                                 "maximum": 2},
                        "juz": {"type": ["integer", "null"]}})))


def build_schemas(out, letters=False):
    """Emit JSON Schema (2020-12) for each shipped data file.

    `letters` adds the letter-count properties (and requires them) where build_indexes
    writes them; off, the schemas are exactly the word-level bundle's."""
    sd = os.path.join(out, "schema")
    os.makedirs(sd, exist_ok=True)
    base = {"$schema": "https://json-schema.org/draft/2020-12/schema"}
    env_props = {
        "schema": {"type": "string"},
        "schema_version": {"type": "string"},
        "edition": {"type": "string"},
        # required, not optional: the licensing policy's one machine-checkable
        # rule about datasets is that the manifest carries a `license` field
        "license": {"type": "string"},
        "rights": {"type": "string"},
    }
    env_req = ["schema", "schema_version", "edition", "license"]
    aid = {"type": "string", "pattern": r"^\d+:\d+$"}
    wid = {"type": "string", "pattern": r"^\d+:\d+:\d+$"}

    schemas = {
        "pages.schema.json": dict(base, title="quran-svg-elements/pages", type="object",
            required=env_req + ["count", "pages"], properties=dict(env_props,
                count={"type": "integer"},
                description={"type": "string"},
                pages={"type": "array", "items": {
                    "type": "object",
                    "required": ["page", "view_box", "lines", "words", "marks",
                                 "surahs", "ayahs"],
                    "properties": {
                        "page": {"type": "integer", "minimum": 1,
                                 "maximum": 604},
                        "view_box": {"type": "string"},
                        "lines": {"type": "integer"},
                        "words": {"type": "integer"},
                        "marks": {"type": "integer"},
                        "ayahs": {"type": "integer"},
                        "surahs": {"type": "array",
                                   "items": {"type": "integer"}},
                        "banners": {"type": "array",
                                    "items": {"type": "integer"}},
                        "first_ayah": {"type": ["string", "null"]},
                        "last_ayah": {"type": ["string", "null"]},
                        "divisions": {"type": "object"}}}})),

        "surahs.schema.json": dict(base, title="quran-svg-elements/surahs",
            type="object", required=env_req + ["count", "surahs"],
            properties=dict(env_props, count={"type": "integer"},
                surahs={"type": "array", "minItems": 114, "maxItems": 114,
                    "items": {"type": "object",
                        "required": ["number", "name_arabic", "name_latin",
                                     "name_english", "revelation_place",
                                     "ayah_count", "pages", "has_basmalah"],
                        "properties": {
                            "number": {"type": "integer", "minimum": 1,
                                       "maximum": 114},
                            "name_arabic": {"type": "string"},
                            "name_latin": {"type": "string"},
                            "name_english": {"type": "string"},
                            "revelation_place": {"enum": ["makkah",
                                                          "madinah"]},
                            "revelation_order": {"type": "integer"},
                            "ayah_count": {"type": "integer"},
                            "pages": {"type": "array",
                                      "items": {"type": "integer"},
                                      "minItems": 2, "maxItems": 2},
                            "has_basmalah": {"type": "boolean"}}}})),

        "divisions.schema.json": _divisions_schema(base, env_props, env_req,
                                                   aid),

        "words.schema.json": dict(base, title="quran-svg-elements/words", type="object",
            required=env_req + ["count", "fields", "rows"],
            properties=dict(env_props, count={"type": "integer"},
                description={"type": "string"},
                fields={"type": "array", "items": {"type": "string"}},
                rows={"type": "array", "items": {
                    "type": "array", "minItems": 6, "maxItems": 6,
                    "prefixItems": [wid, {"type": "integer", "minimum": 1},
                                    {"type": "integer"}, {"type": "integer"},
                                    {"type": "string"}, {"type": "string"}]}})),

        "page-words.schema.json": dict(base, title="quran-svg-elements/page-words",
            type="object",
            required=env_req + ["page", "view_box", "count", "words"],
            properties=dict(env_props,
                page={"type": "integer", "minimum": 1, "maximum": 604},
                view_box={"type": "string"},
                box_space={"type": "string"},
                count={"type": "integer"},
                words={"type": "array", "items": {"type": "object",
                    "required": ["wid", "w", "ayah", "line", "uthmani", "rasm",
                                 "imlaei", "search", "qpc", "box"],
                    "properties": {
                        "wid": wid, "ayah": aid,
                        "w": {"type": "integer", "minimum": 1,
                              "description": "global word id, shared with the "
                                             "word-by-word source"},
                        "line": {"type": "integer"},
                        "uthmani": {"type": "string"},
                        "rasm": {"type": "string"},
                        "imlaei": {"type": "string"},
                        "search": {"type": "string"},
                        "qpc": {"type": "string"},
                        "box": {"type": ["array", "null"], "minItems": 4,
                                "maxItems": 4,
                                "items": {"type": "number"}}}}})),

        "version.schema.json": dict(base, title="quran-svg-elements/version",
            type="object",
            required=["schema", "schema_version", "edition", "profile",
                      "build_date", "counts"],
            properties={"schema": {"type": "string"},
                        "schema_version": {"type": "string"},
                        "edition": {"type": "string"},
                        "print": {"type": "string"},
                        "profile": {"enum": ["production", "dev"]},
                        "build_date": {"type": "string",
                                       "pattern": r"^\d{4}-\d{2}-\d{2}$"},
                        "artwork_commit": {"type": ["string", "null"]},
                        "artwork_dirty": {"type": ["boolean", "null"]},
                        "artwork_note": {"type": "string"},
                        "pipeline_commit": {"type": ["string", "null"]},
                        "pipeline_dirty": {"type": ["boolean", "null"]},
                        "inputs": {"type": "object", "description": (
                            "sha256 of the inputs in the data root: the artwork pages with "
                            "their lines and ayah polygons, the page caches of the words, and "
                            "the data files; null where absent. The inputs are not shipped; "
                            "these make a rebuild checkable against them")},
                        "counts": {"type": "object"},
                        "compression": {"type": "object"}}),
    }
    if letters:
        cnt = {"type": "integer", "minimum": 0}
        pg = schemas["pages.schema.json"]["properties"]["pages"]["items"]
        pg["properties"].update(letters=cnt, letters_unsplit=cnt)
        pg["required"] = pg["required"] + ["letters", "letters_unsplit"]
        pw = schemas["page-words.schema.json"]
        pw["properties"].update(letters=cnt, letters_unsplit=cnt)
        pw["required"] = pw["required"] + ["letters", "letters_unsplit"]
        wi = pw["properties"]["words"]["items"]
        wi["properties"]["letters"] = dict(cnt, description=(
            "how many <g class=\"letter\"> the word group holds (FORMAT.md §6.9)"))
        wi["required"] = wi["required"] + ["letters"]
        vs = schemas["version.schema.json"]
        vs["properties"]["letters"] = {"type": "object"}
        vs["required"] = vs["required"] + ["letters"]
    for name, doc in schemas.items():
        jdump(doc, os.path.join(sd, name))
    return sorted(schemas)


# ------------------------------------------------------------------- README

README = """\
# Quran page SVGs — {edition}

604 pages of the **{print_name}**, as vector outlines with the ink semantically
decomposed: every word is one `<g class="word">` with a stable `data-wid`, and
every diacritic is its own `<path data-mark="…">`. The pages are pixel-identical
to the print artwork.

The full specification is **[`schema/FORMAT.md`](schema/FORMAT.md)**. This file
covers only what the bundle contains and how to serve it.

## Quick start

```html
<!-- show a page -->
<object data="pages/042.svg" type="image/svg+xml"></object>
```

```js
// the words of page 42, with their boxes — no SVG parsing needed
const page = await (await fetch('index/by-page/042.json')).json();
page.words[0];   // {{ wid:"2:245:1", line:1, uthmani:"…", box:[x0,y0,x1,y1] }}
```

```js
// search the whole corpus
const idx = await (await fetch('index/words.json')).json();
const col = Object.fromEntries(idx.fields.map((f, i) => [f, i]));   // never assume order
const fold = s => s.replace(/[أإآٱ]/g,'ا').replace(/ى/g,'ي').replace(/ة/g,'ه');
const hits = idx.rows.filter(r => fold(r[col.search]).includes(fold('الرحمن')));
```

## What is in here

| path | what it answers |
|---|---|
| `pages/NNN.svg` | the page itself, 001–604 |
| `pages/NNN.svg.br`, `.svg.gz` | the same bytes, pre-compressed for static serving |
| `index/pages.json` | page → surahs, first/last ayah, word/mark/line counts, divisions starting there |
| `index/surahs.json` | the 114 surah records: names, revelation place, ayah count, page range |
| `index/divisions.json` | every juz, hizb, half-hizb and rubʿ boundary, with its ayah and page |
| `index/words.json` | every word in the corpus with its page and search key — the search index |
| `index/by-page/NNN.json` | one page's words: all five text forms, line, and bounding box. **The page itself carries `data-uthmani` only** — rasm, imlaei, search and qpc live here |
| `schema/FORMAT.md` | the format specification: structure, attributes, mark taxonomy, known limits |
| `schema/mark-taxonomy.json` | the closed vocabulary of mark names, with category and family |
| `schema/*.schema.json` | JSON Schema (2020-12) for every data file above |
| `VERSION.json` | schema version, build date, source commits, corpus counts |
| `CHECKSUMS.txt` | sha256 of every other file — `sha256sum -c CHECKSUMS.txt` |
| `LICENSE` | CC BY 4.0 for this project's own contribution; the publishers' terms for the ink |
| `NOTICE.md` | source editions, attribution and the publishers' grants |
{lib_row}
## Naming rules

So that nothing has to be guessed:

- **kebab-case** for multi-word file names (`by-page`, `page-words.schema.json`);
- **no file is named after its own directory** — the per-page sidecars are
  `index/by-page/042.json`, not `index/index.json`;
- **plural names for collections** (`pages.json`, `surahs.json`, `words.json`);
- `.json` for data, `.md` for prose, `.txt` only where a standard tool expects
  it (`CHECKSUMS.txt`, for `sha256sum -c`);
- **every JSON file carries `schema` and `schema_version`** at its top level, so
  a consumer can tell what it is holding without inspecting the shape;
- **columnar files always carry a `fields` array** — read the column order from
  it, never assume it.

## Two granularities, on purpose

`index/by-page/NNN.json` and `index/words.json` deliberately overlap. They serve
different consumers, and the sizes are the reason:

| to do this | fetch | over the wire |
|---|---|---|
| show page 42 and highlight its words | `pages/042.svg` + `index/by-page/042.json` | {show_page} |
| search the whole corpus | `index/words.json` | {search_all} |

(Both figures are the brotli copies, which is what a host with content
negotiation sends — see the next section.)

A reader that had to take the corpus index to draw one page would download
{search_all} of index to obtain 147 words. That is what the split avoids.

## Serving the pre-compressed pages

`pages/042.svg.br` and `pages/042.svg.gz` are the same bytes as `pages/042.svg`
after decompression — nothing is dropped and nothing is added. They exist so a
static host can serve {br_page} instead of {raw_page} for a page. Both nginx and
Caddy find them by name, with no build step:

```nginx
# nginx, with ngx_brotli built in
brotli_static on;
gzip_static   on;
location /pages/ {{ types {{ image/svg+xml svg; }} }}
```

```caddyfile
# Caddy 2
file_server {{ precompressed br gzip }}
```

If your host cannot do content negotiation, serve `pages/NNN.svg` and let the
CDN compress; the `.br`/`.gz` copies are then unused and can be deleted.

{archive_section}## Verifying what you downloaded

```sh
sha256sum -c CHECKSUMS.txt        # from the bundle root
```

`CHECKSUMS.txt` covers every file in the bundle except itself.

## Coordinates

Word boxes in `index/by-page/NNN.json` are **viewBox units of that page's SVG**
— the page frame and the line frame are already applied, so a box can be drawn
straight onto the rendered page as an overlay. They are exact outline extents
(Bezier extrema solved for, not control-point hulls), rounded to {box_dp}
decimal places. `view_box` in the same file is the page's own `viewBox`
attribute, which differs on pages 1–2 (FORMAT.md §5.1).

In a browser the boxes are redundant — `getBBox()` gives the same answer. They
are here for the cases where there is no browser: server-side cropping and
thumbnailing, hit-testing before the SVG has loaded, and building a text layer
over a raster render.

## Rebuilding this bundle

```sh
python3 tools/build_bundle.py --out dist
```

Deterministic: two builds of the same inputs produce byte-identical files, which
`python3 tools/verify_bundle.py --compare dist/{bundle} other/{bundle}` checks.
`python3 tools/verify_bundle.py dist/{bundle}` validates a bundle on its own —
every advertised file present, every checksum correct, every JSON parsing,
pages 1–604 covered, and every `data-wid` in the index resolving to a word group
in the page it names.
"""

ARCHIVE_SECTION = """\
## Taking the whole corpus at once

`{archive}.tar.gz` sits **beside** this directory, with its own `.sha256`. It
holds the raw bundle — every file you see here except the `.br` and `.gz`
copies, which a bulk downloader does not need. One request instead of
{file_count}.

```sh
tar xzf {archive}.tar.gz
cd {bundle} && sha256sum -c CHECKSUMS.txt
```

The archive lives outside the bundle on purpose: it contains `CHECKSUMS.txt`,
so it cannot also be listed in it.

"""



# ------------------------------------------------------------------- licence

# What the bundle's own LICENSE says about each top-level entry it ships.
#
# The repository root LICENSE is the ONE source of truth for the terms — the
# waqf dedication, CC BY 4.0, the attribution waiver, the King Fahd Complex's
# grant, the warranty disclaimer, the full texts. None of that is restated
# here and none of it is rewritten.
#
# What IS rewritten is the coverage table, because the root table describes a
# repository and the bundle is not one. The root table names `.cache/`,
# `.github/`, `conformance/`, `docs/` and `tools/` — not one of which is in
# the bundle — and names none of `pages/`, `index/` or `schema/`, which is all
# the bundle contains. Copying it verbatim ships a licence whose own table
# describes an artifact the reader does not have. That is the same defect as
# the placeholder v1.0.0 shipped, only quieter: a licence file that does not
# describe what it sits next to.
#
# NOTICE.md is already written bundle-side ("Every top-level entry in the
# bundle is named above") and ships verbatim.
BUNDLE_COVERAGE = {
    "pages/":        "CC BY 4.0 for the decomposition; the printed ink is the "
                     "King Fahd Complex's — see NOTICE.md",
    "index/":        "CC BY 4.0",
    "schema/":       "CC BY 4.0",
    "lib/":          "MIT",
    "VERSION.json":  "CC BY 4.0",
    "CHECKSUMS.txt": "CC BY 4.0",
    "README.md":     "CC BY 4.0",
    "NOTICE.md":     "CC BY 4.0  — what the licence covers, and what it cannot",
    "LICENSE":       "this file",
}

# The coverage block in the root LICENSE, delimited by its heading rule and by
# the sentence that closes it. Both are matched exactly: if either moves, the
# build stops rather than shipping the repository's table in the bundle.
_COVER_HEAD = "WHAT IS COVERED BY WHAT\n" + "\u2550" * 79 + "\n"
_COVER_TAIL = "Where a directory or file carries its own LICENSE or NOTICE"


def bundle_licence(bundle, licence_text):
    """The root licence with a coverage table describing THIS bundle.

    Raises if the block cannot be found, or if the bundle ships a top-level
    entry `BUNDLE_COVERAGE` does not classify — the org policy is that every
    top-level entry is named in the licensing files, and a new directory
    appearing in the bundle must fail the build, not go out unnamed.
    """
    head = licence_text.find(_COVER_HEAD)
    tail = licence_text.find(_COVER_TAIL)
    if head < 0 or tail < 0 or tail < head:
        raise SystemExit(
            "LICENSE: the 'WHAT IS COVERED BY WHAT' block was not found where "
            "expected. The bundle's coverage table is generated from it; "
            "refusing to ship the repository's table inside the bundle.")

    present = []
    for name in sorted(os.listdir(bundle)):
        if name.startswith("."):
            continue
        present.append(name + "/" if os.path.isdir(os.path.join(bundle, name))
                       else name)
    # written after this function runs, so it is never on disk yet
    if "CHECKSUMS.txt" not in present:
        present.append("CHECKSUMS.txt")
    present.sort()

    unknown = [n for n in present if n not in BUNDLE_COVERAGE]
    if unknown:
        raise SystemExit(
            "these bundle entries are not named in BUNDLE_COVERAGE: %s. Every "
            "top-level entry must be classified in the licence before it "
            "ships." % ", ".join(unknown))

    # the rest of the licence is hard-wrapped at 79; the table follows suit,
    # continuation lines hanging under the description rather than the name
    width = max(len(n) for n in present) + 2
    rows = ""
    for n in present:
        wrapped = textwrap.wrap(BUNDLE_COVERAGE[n], 77 - width) or [""]
        rows += "  %-*s%s\n" % (width, n, wrapped[0])
        for cont in wrapped[1:]:
            rows += "  %s%s\n" % (" " * width, cont)
    return licence_text[:head] + _COVER_HEAD + "\n" + rows + "\n" \
        + licence_text[tail:]


def write_licence(bundle):
    """LICENSE + NOTICE.md into the bundle. A missing one stops the build.

    v1.0.0 shipped a placeholder reading "no licence has been chosen ... treat
    the contents as all rights reserved", because the bundle was built before
    the root LICENSE existed and released fifty minutes after it landed. The
    builder substituted rather than stopped. Publishing 108 MB that grants
    nothing is strictly worse than failing, so there is no fallback now.

    Both files come from DOCS (the checkout this file really lives in), not
    ROOT: ROOT is the artwork/data root and is overridable with QSVG_ROOT,
    which made the bundle's licence depend on where the artwork happened to be
    checked out. They are version-controlled here, in the pipeline repo.

    They ship together. LICENSE alone would appear to cover the printed
    artwork; NOTICE.md alone would state an exclusion from nothing.
    """
    for name, why in (
            ("LICENSE", "it is the terms the bundle is published under"),
            ("NOTICE.md", "it states what the licence does NOT cover"),
    ):
        src = os.path.join(DOCS, name)
        if not os.path.exists(src):
            raise SystemExit("%s is missing from %s: %s, and the two must ship "
                             "together." % (name, DOCS, why))

    notice = io.open(os.path.join(DOCS, "NOTICE.md"), encoding="utf-8").read()
    io.open(os.path.join(bundle, "NOTICE.md"), "w",
            encoding="utf-8").write(notice)

    lic = io.open(os.path.join(DOCS, "LICENSE"), encoding="utf-8").read()
    # the KFGQPC block speaks of "this repository"; in the bundle it is not one
    lic = lic.replace("fonts in this repository", "fonts in this bundle")
    io.open(os.path.join(bundle, "LICENSE"), "w",
            encoding="utf-8").write(bundle_licence(bundle, lic))


# --------------------------------------------------------------------- build

def human(n):
    for unit in ("B", "KiB", "MiB", "GiB"):
        if n < 1024 or unit == "GiB":
            return "%.1f %s" % (n, unit) if unit != "B" else "%d B" % n
        n /= 1024.0


# The inputs the build reads from the data root, by path relative to it (#9). The bundle
# cannot ship these -- the per-line artwork is regenerated in place by
# add_line_structure.py and never committed, three of the files are derived from a font
# that is not redistributed, and the page cache is quran.com's -- but it can name them.
# With these digests a rebuild is CHECKABLE: regenerate or obtain an input, hash it,
# compare. A missing file is recorded as null, never skipped, so the record says so.
# The list was checked by tracing the files that assign_words.py opens (pages 3, 121 and
# 526). Not here: .cache/qt_fuses.json, which the build writes itself from these inputs.
INPUT_FILES = (".cache/wbw/quran-text-hafs.json", ".cache/wbw/quran-text-font-glyphs-hafs.json",
               ".cache/glyph_map.json", ".cache/glyph_widths.json",
               ".cache/qpc_mark_labels.json", ".cache/review/overrides.json",
               ".cache/review/kinds.json", ".cache/review/marks.json",
               ".cache/marks/labels.json", ".cache/marks/rare_places.json",
               ".cache/marks/waqf_places.json", ".cache/marks/waqf_types.json",
               ".cache/v4_lines.json", ".cache/dk_lines.json",
               ".cache/letter-widths.json", ".cache/qcf_widths.json",
               ".cache/qcf_drift_pages.json", ".cache/mdb_runs.json",
               ".cache/meta/chapters.json", ".cache/meta/rub_starts.json",
               "docs/defects/proposals.json",
               ".cache/digitalkhatt/digital-khatt-v2.db",
               ".cache/digitalkhatt/digital-khatt-15-lines.db")


def _input_digests(root):
    def chain(paths):
        h = hashlib.sha256()
        for rel in paths:
            h.update((rel + "\n").encode())
            with open(os.path.join(root, rel), "rb") as fh:
                h.update(hashlib.sha256(fh.read()).digest())
        return h.hexdigest()
    pages = lambda path: [path % p for p in range(1, 605)]
    art = pages("mushafs/hafs/kfqc/svg/%03d.svg")
    lines = pages("mushafs/hafs/kfqc/lines/%03d.json")      # add_line_structure.py's, in no commit
    polygons = pages("mushafs/hafs/kfqc/json/%03d.json")
    words = pages(".cache/words/page-%03d.json")
    qpc = pages(".cache/words-qpc/page-%03d.json")
    have = lambda ps: all(os.path.exists(os.path.join(root, q)) for q in ps)
    return {
        "method": "sha256; a set is the sha256 over each member's path and sha256, in order",
        "artwork_pages": chain(art) if have(art) else None,
        "artwork_lines": chain(lines) if have(lines) else None,
        "artwork_ayah_polygons": chain(polygons) if have(polygons) else None,
        "quran_com_page_cache": chain(words) if have(words) else None,
        "kfgqpc_text_page_cache": chain(qpc) if have(qpc) else None,
        "files": {rel: (sha256_file(os.path.join(root, rel))
                        if os.path.exists(os.path.join(root, rel)) else None)
                  for rel in INPUT_FILES},
    }


def _letters_input_digest(letters_dir):
    """sha256 over the 604 letter pages as read (in page order): names the letter build the
    bundle was made from without a path or a clock in any shipped file."""
    h = hashlib.sha256()
    for p in range(1, 605):
        h.update(("%03d\n" % p).encode())
        with open(os.path.join(letters_dir, "%03d.svg" % p), "rb") as fh:
            h.update(hashlib.sha256(fh.read()).digest())
    return h.hexdigest()


_TL = __import__("collections").Counter()


def stage_letter_pages(letters_dir, word_stage, bundle_pages, profile, jobs, say):
    """Put the letter build's pages into the bundle and prove them against the word build.

    Each page goes through bundle_letters.to_production (production) or is copied as built
    (dev), then is proven against the word page staged from the current word build. Any
    page that fails stops the build: a letter build cut over a different word build would
    otherwise ship silently. Returns the total letter count."""
    from concurrent.futures import ProcessPoolExecutor
    missing = [p for p in range(1, 605)
               if not os.path.exists(os.path.join(letters_dir, "%03d.svg" % p))]
    if missing:
        raise SystemExit("letter build %s lacks %d pages, e.g. %s"
                         % (letters_dir, len(missing), missing[:5]))
    for p in range(1, 605):
        with open(os.path.join(letters_dir, "%03d.svg" % p), encoding="utf-8") as fh:
            svg = fh.read()
        if 'data-decomposition="letter"' not in svg[:2000]:
            raise SystemExit("%s/%03d.svg is not a letter page" % (letters_dir, p))
        if os.environ.get("QSVG_BUNDLE_TEXTLINK", "1") != "0":
            # one KFGQPC character, one element (bundle_letters.text_link; Abdullah 2026-10-23)
            svg = bundle_letters.text_link(svg, _TL)
        if bundle_letters.hizb_on():
            # the hizb sign ۞ is text, its rosette that text's ink (bundle_letters.hizb_link;
            # Abdullah 2026-10-31). QSVG_BUNDLE_HIZB=0 restores the earlier bundle.
            svg = bundle_letters.hizb_link(svg, _TL)
        if profile == "production":
            svg = bundle_letters.to_production(svg)
        with open(os.path.join(bundle_pages, "%03d.svg" % p), "w", encoding="utf-8") as fh:
            fh.write(svg)
    if _TL:
        say("    text link: %s" % ", ".join("%s %d" % kv for kv in sorted(_TL.items())))
    if profile != "production":
        say("    (dev profile: letter pages copied as built; the proof runs on production)")
        return None
    say("    proving the letter pages against the word build…")
    bad, n, relabel = {}, 0, []
    with ProcessPoolExecutor(jobs) as ex:
        for page, probs, nl in ex.map(bundle_letters.prove_page_files, [
                (p, os.path.join(bundle_pages, "%03d.svg" % p),
                 os.path.join(word_stage, "%03d.svg" % p)) for p in range(1, 605)]):
            n += nl
            relabel += ["p%03d %s" % (page, x) for x in probs.pop("relabel", [])]
            if probs:
                bad[page] = probs
    # a path drawn exactly as the word page draws it under another label (the fused-hamza
    # sites): not an ink change, so not a failure -- but never silent
    for x in relabel:
        say("    relabelled (same ink, other label): %s" % x)
    if bad:
        for page in sorted(bad)[:20]:
            say("    p%03d %s" % (page, {k: v[:3] for k, v in bad[page].items()}))
        raise SystemExit("letter pages fail the proof against the word build on %d pages"
                         % len(bad))
    say("    604 of 604 pages proven; %d letter groups" % n)
    return n


# Inputs the pipeline reads from $QSVG_ROOT/.cache and cannot correctly do
# without. Each is read behind an `os.path.exists(...) else {}` in
# assign_words.py, so when one is absent the build does not fail — it produces a
# plausible, quietly wrong bundle.
#
# That is not hypothetical. On 2026-09-12 the two digitalkhatt databases were
# absent (a history rewrite had removed them from the repository and nothing
# declared them as inputs), and the build emitted 604 pages with **no surah
# headers at all**, a valid CHECKSUMS.txt and a correct LICENSE, exit code 0.
# The loss was found only by diffing the result against the published release.
#
# Checking here rather than at each reader is deliberate: the readers are lazy
# and per-page, so a missing file surfaces (if at all) deep inside a parallel
# map over 604 pages, while this runs once, before any work, and names
# everything that is missing at once.
REQUIRED_CACHE_INPUTS = [
    ("digitalkhatt/digital-khatt-15-lines.db",
     "surah-name and basmalah banners (QUL Mushaf layouts id 21)"),
    ("digitalkhatt/digital-khatt-v2.db",
     "banner surah attribution and DK word text (QUL Digital Khatt V2, word by word)"),
    # this branch's names for the word-by-word inputs (public main renamed the
    # directory to word_by_word_translation/ with the word build; see
    # docs/shipping/RELEASE-v1.2.0.md on the word-build gap)
    ("wbw/hafs.json", "per-word script forms (KFGQPC word-by-word release)"),
    ("wbw/wid_to_w.json", "word id -> cross-mushaf number (data-w); the emitter refuses a word it lacks"),
    ("marks/labels.json", "shape labels shipped as data-mark values"),
    ("letter-widths.json", "letter width calibration"),
    ("qcf_widths.json", "QCF width table"),
]


def check_cache_inputs(root):
    """Fail before building if a required .cache input is absent.

    A missing input here costs a 25-minute build and a wrong 108 MB artefact;
    this costs one stat() each.
    """
    missing = [(rel, why) for rel, why in REQUIRED_CACHE_INPUTS
               if not os.path.exists(os.path.join(root, ".cache", rel))]
    if missing:
        raise SystemExit(
            "required build inputs are missing from %s/.cache:\n%s\n\n"
            "These are read behind existence checks that fall back to empty, so "
            "building without them yields a bundle that looks complete and is "
            "not. Restore them (the digitalkhatt databases are a QUL export) "
            "before building."
            % (root, "\n".join("  %-46s %s" % (rel, why)
                               for rel, why in missing)))


def build(out_root, *, profile="production", jobs=32, gzip_pages=True,
          brotli_pages=True, archive=True, lib=None, reuse_pages=False,
          quiet=False, letters=None, letters_label=None, stage_cache=None,
          vocab="branch"):
    if brotli is None and brotli_pages:
        raise SystemExit("brotli module not installed; --no-brotli to skip")
    global SCHEMA_VERSION
    SCHEMA_VERSION = SCHEMA_VERSION_LETTERS if letters else SCHEMA_VERSION_WORDS

    check_cache_inputs(ROOT)

    bundle = os.path.join(out_root, BUNDLE_NAME)
    if os.path.isdir(bundle):
        shutil.rmtree(bundle)           # a bundle is built whole, never patched
    os.makedirs(os.path.join(bundle, "pages"), exist_ok=True)

    # ---- 1. pages -----------------------------------------------------
    say = (lambda *a: None) if quiet else print
    # Re-emit by default. The staging cache cannot tell that the emitter has
    # changed since it was filled, and a bundle built from half-old pages is
    # the worst possible failure — silent and plausible. Emission is a few
    # minutes; --reuse-pages is for iterating on the packaging alone.
    say("1/7 emitting %s-profile pages%s…"
        % (profile, "" if not reuse_pages else " (reusing the cache)"))
    # with letters the word pages are still emitted: they are what the letter pages are
    # proven against, always in the production profile
    stage = emit_pages.emit(EDITION, "production" if letters else profile, 1, 604,
                            jobs=jobs, cache=stage_cache, force=not reuse_pages,
                            quiet=quiet)
    if letters:
        say("    letter layer from %s" % letters)
        stage_letter_pages(letters, stage, os.path.join(bundle, "pages"), profile,
                           jobs, say)
    else:
        for p in range(1, 605):
            shutil.copyfile(os.path.join(stage, "%03d.svg" % p),
                            os.path.join(bundle, "pages", "%03d.svg" % p))

    # ---- 2. read the pages back (they are the authority) --------------
    say("2/7 reading %d pages for the index…" % 604)
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor(jobs) as ex:
        recs = list(ex.map(bundle_extract.read_page_n,
                           [(os.path.join(bundle, "pages"), p)
                            for p in range(1, 605)]))

    # ---- 3. indexes ---------------------------------------------------
    say("3/7 building indexes…")
    manifest = json.load(open(
        os.path.join(ROOT, ".cache", "schema",
                     "edition-hafs-kfgqpc.json"), encoding="utf-8"))
    counts = build_indexes(bundle, recs, manifest, letters=bool(letters))

    # ---- 4. schema + docs ---------------------------------------------
    say("4/7 schemas and docs…")
    build_schemas(bundle, letters=bool(letters))
    shutil.copyfile(os.path.join(DOCS, "docs", "shipping", "FORMAT.md"),
                    os.path.join(bundle, "schema", "FORMAT.md"))
    tax = json.load(open(os.path.join(ROOT, ".cache", "schema",
                                      "mark-taxonomy.v2.json"),
                         encoding="utf-8"))
    # the registry ships verbatim apart from the bundle envelope: its own
    # `version` (the taxonomy's) is kept, `schema_version` (the bundle's) added
    tax["schema_version"] = SCHEMA_VERSION
    tax["edition"] = EDITION_ID
    jdump(tax, os.path.join(bundle, "schema", "mark-taxonomy.json"))
    # The licence and the notice are emitted at step 7, once every top-level
    # entry the bundle will ship actually exists — see write_licence().

    # optional: the JS library, when there is one to ship (--lib DIR)
    if lib and os.path.isdir(lib):
        dest = os.path.join(bundle, "lib")
        os.makedirs(dest, exist_ok=True)
        for f in sorted(os.listdir(lib)):
            src = os.path.join(lib, f)
            if os.path.isfile(src) and not f.startswith("."):
                shutil.copyfile(src, os.path.join(dest, f))

    # ---- 4b. the vocabulary --------------------------------------------
    # --vocab public: the names v1.1.2 ships (the terminology standard, public main
    # 063dd858), applied to every page, sidecar, index, schema and the taxonomy as a
    # text transform -- names only, no coordinate (tools/vocab_rename.py; measured
    # .cache/reports/vocab_gap_2026-10-21.md). It runs AFTER the pages were read back
    # (step 2) and the letter pages proven (step 1), so the readers above see this
    # branch's names, and BEFORE compression and CHECKSUMS, so the .br/.gz twins and the
    # digests describe the renamed files. VERSION.json and README.md are renamed where
    # they are written (step 6).
    if vocab == "public":
        say("4b/7 vocabulary: the v1.1.2 names…")
        import vocab_rename
        vocab_rename.apply_bundle(bundle, pages=True, index=True, meta=False, say=say)

    # ---- 5. compression ------------------------------------------------
    targets = []
    if gzip_pages or brotli_pages:
        say("5/7 pre-compressing…")
        for p in range(1, 605):
            targets.append(os.path.join(bundle, "pages", "%03d.svg" % p))
        for name in ("pages.json", "surahs.json", "divisions.json",
                     "words.json"):
            targets.append(os.path.join(bundle, "index", name))
        for p in range(1, 605):
            targets.append(os.path.join(bundle, "index", "by-page",
                                        "%03d.json" % p))
        with ProcessPoolExecutor(jobs) as ex:
            list(ex.map(_compress_one,
                        [(t, gzip_pages, brotli_pages, 11) for t in targets]))
    else:
        say("5/7 pre-compression skipped")

    # ---- 6. VERSION.json + README --------------------------------------
    say("6/7 VERSION, README…")
    marks = sum(r["marks"] for r in recs)
    art_commit, art_dirty = git_commit(ROOT)
    # the tools' REAL place: under a data root `tools` is a link into the pipeline checkout, and
    # the path of the link names the artwork clone (2026-11-22: both commits read as the artwork's)
    pipe_commit, pipe_dirty = git_commit(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
    version = {
        "schema": "quran-svg-elements/version",
        "schema_version": SCHEMA_VERSION,
        "edition": EDITION_ID,
        "print": manifest.get("print"),
        "license": LICENSE_SPDX,
        "rights": LICENSE_NOTE,
        "profile": profile,
        # a DATE, not a clock reading: two builds on the same day are identical
        "build_date": datetime.datetime.now(datetime.timezone.utc)
                              .strftime("%Y-%m-%d"),
        "artwork_commit": art_commit,
        "artwork_dirty": art_dirty,
        "artwork_note": "the artwork worktree carries add_line_structure.py's "
                        "in-place per-line rewrite, so it is dirty by design",
        "pipeline_commit": pipe_commit,
        "pipeline_dirty": pipe_dirty,
        "inputs": _input_digests(ROOT),
        "counts": {
            "pages": counts["pages"],
            "surahs": counts["surahs"],
            "ayahs": len({a for r in recs for a in r["ayat"]}),
            "words": counts["words"],
            "marks": marks,
            "rub_boundaries": counts["rub"],
            "division_marks": counts["division_marks"],
        },
        "compression": {"brotli": bool(brotli_pages) and "quality 11",
                        "gzip": bool(gzip_pages) and "level 9, mtime 0"},
    }
    if letters:
        version["counts"]["letters"] = counts["letters"]
        version["counts"]["letters_unsplit"] = counts["letters_unsplit"]
        version["letters"] = {
            "build": letters_label or "unlabelled",
            "input_sha256": _letters_input_digest(letters),
            "proof": "every page proven against the production word page of the same "
                     "build: words, ink outside the words, uncut paths verbatim, cut "
                     "pieces within 1/8 unit of their source (tools/bundle_letters.py)",
        }
    jdump(version, os.path.join(bundle, "VERSION.json"))

    def sz(rel):
        return human(os.path.getsize(os.path.join(bundle, rel)))

    # The README states how many files the archive saves fetching, before the
    # last files are written. Count those by name, not with a constant: the
    # constant was 2 (README, CHECKSUMS) and stayed 2 when write_licence() moved
    # after this point and began writing LICENSE and NOTICE.md, so the README
    # said 1,223 for an archive of 1,225 (#14). The archive step checks it.
    _later = {"README.md", "CHECKSUMS.txt", "LICENSE", "NOTICE.md"}
    nfiles = sum(1 for _dp, _dn, fn in os.walk(bundle) for f in fn
                 if not f.endswith((".br", ".gz")) and not (_dp == bundle and f in _later))
    nfiles += len(_later)
    archive_section = "" if not archive else ARCHIVE_SECTION.format(
        bundle=BUNDLE_NAME, archive=ARCHIVE_LETTERS if letters else ARCHIVE_WORDS,
        file_count="{:,}".format(nfiles))
    lib_row = ("| `lib/` | the JavaScript helper library |\n"
               if os.path.isdir(os.path.join(bundle, "lib")) else "")
    if letters:
        lib_row += ("| *(letters)* | this is the **letter bundle**: every word group holds "
                    "one `<g class=\"letter\">` per letter, with `data-at`, its offset in "
                    "the word's `qpc` text. A word's ink is `g.word path`, no longer "
                    "`g.word > path` — `schema/FORMAT.md` §6.9. The division of joined "
                    "strokes into letters is the output of DigitalKhatt's "
                    "medinamushafanalyzer, MIT licence (letter build `%s`) — `NOTICE.md` |\n"
                    % (letters_label or "unlabelled"))
    readme = README.format(
        archive_section=archive_section, lib_row=lib_row,
        edition=EDITION_ID, print_name=manifest.get("print", ""),
        bundle=BUNDLE_NAME, box_dp=_BOX_DP,
        raw_page=sz("pages/042.svg"),
        br_page=sz("pages/042.svg.br") if brotli_pages else "the compressed page",
        show_page=human(os.path.getsize(os.path.join(bundle, "pages/042.svg.br"))
                        + os.path.getsize(os.path.join(
                            bundle, "index/by-page/042.json.br")))
        if brotli_pages else "—",
        search_all=sz("index/words.json.br") if brotli_pages else "—")
    with open(os.path.join(bundle, "README.md"), "w", encoding="utf-8") as fh:
        fh.write(readme)
    if vocab == "public":
        import vocab_rename
        vocab_rename.apply_bundle(bundle, pages=False, index=False, meta=True, say=say)

    # ---- 7. licence, checksums, then the archive -----------------------
    # last, so the coverage table it generates sees every top-level entry the
    # bundle actually ships — `lib/` included when --lib was passed
    write_licence(bundle)

    say("7/7 checksums…")
    rows = []
    for dirpath, dirnames, filenames in os.walk(bundle):
        dirnames.sort()
        for f in sorted(filenames):
            full = os.path.join(dirpath, f)
            rel = os.path.relpath(full, bundle)
            if rel == "CHECKSUMS.txt":
                continue
            rows.append((rel, sha256_file(full)))
    rows.sort()
    with open(os.path.join(bundle, "CHECKSUMS.txt"), "w",
              encoding="utf-8") as fh:
        for rel, h in rows:
            fh.write("%s  %s\n" % (h, rel))

    arc = None
    if archive:
        say("    archive…")
        arc = os.path.join(out_root, (ARCHIVE_LETTERS if letters else ARCHIVE_WORDS) + ".tar.gz")
        members = []
        for dirpath, dirnames, filenames in os.walk(bundle):
            dirnames.sort()
            for f in sorted(filenames):
                full = os.path.join(dirpath, f)
                # the archive carries the RAW bundle only; a bulk downloader
                # decompresses once and does not need per-file .br/.gz copies
                if full.endswith((".br", ".gz")):
                    continue
                members.append(full)
        members.sort()
        if len(members) != nfiles:
            raise SystemExit("build_bundle: the README says the archive holds %d files; "
                             "it holds %d" % (nfiles, len(members)))
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tf:
            for full in members:
                ti = tf.gettarinfo(full,
                                   arcname=os.path.join(
                                       BUNDLE_NAME,
                                       os.path.relpath(full, bundle)))
                ti.mtime = 0
                ti.uid = ti.gid = 0
                ti.uname = ti.gname = ""
                ti.mode = 0o644
                with open(full, "rb") as fh:
                    tf.addfile(ti, fh)
        gz = io.BytesIO()
        with gzip.GzipFile(fileobj=gz, mode="wb", compresslevel=9,
                           mtime=0) as g:
            g.write(buf.getvalue())
        with open(arc, "wb") as fh:
            fh.write(gz.getvalue())
        with open(arc + ".sha256", "w", encoding="utf-8") as fh:
            fh.write("%s  %s\n" % (sha256_file(arc), os.path.basename(arc)))

    say("\nbundle: %s" % bundle)
    if arc:
        say("archive: %s (%s)" % (arc, human(os.path.getsize(arc))))
    return bundle


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=os.path.join(REPO, "dist"),
                    help="directory the bundle is written into (default dist/)")
    ap.add_argument("--profile", default="production",
                    choices=("production", "dev"))
    ap.add_argument("--jobs", type=int, default=32)
    ap.add_argument("--no-gzip", dest="gzip", action="store_false")
    ap.add_argument("--no-brotli", dest="brotli", action="store_false")
    ap.add_argument("--no-archive", dest="archive", action="store_false")
    ap.add_argument("--reuse-pages", action="store_true",
                    help="trust the staged pages instead of re-emitting; only "
                         "safe when the pipeline has not changed since")
    ap.add_argument("--lib", default=None,
                    help="directory of JS library files to ship as lib/")
    ap.add_argument("--quiet", action="store_true")
    ap.add_argument("--letters", metavar="DIR", default=None,
                    help="ship the letter layer from this letter build (NNN.svg pages from "
                         "tools/emit_letters.py); also QSVG_BUNDLE_LETTERS=DIR, or =1 for "
                         ".cache/letters-svg/hafs-kfqc. Off by default")
    ap.add_argument("--stage", default=None, metavar="DIR",
                    help="staging cache for the emitted word pages (default "
                         "$QSVG_ROOT/.cache/bundle-pages)")
    ap.add_argument("--letters-label", default=None,
                    help="the letter build's name for VERSION.json (e.g. adopt12)")
    ap.add_argument("--vocab", choices=("branch", "public"), default="branch",
                    help="the vocabulary the bundle ships: 'branch' = this emitter's names "
                         "as written; 'public' = the names v1.1.2 ships (the terminology "
                         "standard), applied at bundle time by tools/vocab_rename.py")
    a = ap.parse_args(argv)
    letters = a.letters
    env = os.environ.get("QSVG_BUNDLE_LETTERS", "")
    if not letters and env and env != "0":
        letters = DEFAULT_LETTERS if env == "1" else env
    os.makedirs(a.out, exist_ok=True)
    build(a.out, profile=a.profile, jobs=a.jobs, gzip_pages=a.gzip,
          brotli_pages=a.brotli, archive=a.archive, lib=a.lib,
          reuse_pages=a.reuse_pages, quiet=a.quiet, letters=letters,
          letters_label=a.letters_label, stage_cache=a.stage, vocab=a.vocab)


if __name__ == "__main__":
    main()
