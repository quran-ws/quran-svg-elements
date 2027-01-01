#!/usr/bin/env python3
"""Give a bundle its name and version, and prove that nothing else changed.

    python3 scripts/restamp_bundle.py quran-svg-elements-hafs-kfqc-1441-words.tar.gz \\
        --mushaf hafs-kfgqpc-1441 --version v4.0.0 [--out dist]

Reads the archive of a bundle and writes quran-svg-elements-<mushaf>-<level>.tar.gz with its
.sha256. In the new archive:

- the mushaf's name is the given one everywhere: the top folder, data-mushaf, `edition`, dc:identifier;
- every identifier names the given version;
- mushaf.json (from tools/bundles/<mushaf>.json) says which mushaf it is, and VERSION.json has the
  same names, publisher and year;
- NOTICE.md and schema/FORMAT.md are the ones of this checkout, and ABOUT.txt is written again;
- LICENSE, README.md and schema/version.schema.json name the new file and the new fields. LICENSE is
  otherwise the one of the bundle: it describes the bundle, and the one of this repository does not;
- the words listed in tools/bundles/<mushaf>.corrections.tsv, if there is one, have the text it
  asks for;
- in a letter bundle, the cuts listed in tools/bundles/<mushaf>.recut.tsv.gz, if there is one, are
  moved (scripts/recut_letters.py);
- the elements listed in tools/bundles/<mushaf>.redraw.tsv.gz, if there is one, are drawn again
  (scripts/redraw.py);
- each sajdah line names the words of tools/bundles/<mushaf>.sajdah_line.tsv (scripts/sajdah_line.py);
- the `box` of every word is that of its drawing. Where the drawing changed it is measured again
  (scripts/word_boxes.py);
- with --text, the text of each word is separated from its signs (scripts/split_signs.py). This is
  the step from the format of 4.0.0 to that of 5.0.0;
- CHECKSUMS.txt is written again.

An archive of 5.0.0 or later has its signs separated and its words corrected already: run it without
--text. Each correction is then compared with the archive, and a difference stops the run.

It stops if a page or an index differs in anything but the name, the version,
those corrections, those cuts, those drawings, the words of a sajdah line and the boxes. The same
input gives the same bytes.
"""
import argparse, gzip, hashlib, io, json, re, sys, tarfile
from pathlib import Path

import recut_letters
import redraw
import sajdah_line
import split_signs
import word_boxes

ROOT = Path(__file__).resolve().parents[1]
BUNDLES = ROOT / "tools" / "bundles"
FROM_REPO = {"NOTICE.md": "NOTICE.md", "schema/FORMAT.md": "docs/shipping/FORMAT.md"}
NAMES = ("name_en", "name_ar", "riwayah", "qiraah", "publisher", "publisher_name_en", "publisher_name_ar",
         "year_hijri", "calligrapher")


ABOUT = """{name_en}
{name_ar}

Author of this digital edition: Quran.ws (https://quran.ws)
Publisher of the mushaf: {publisher_name_en}
Calligraphy: {calligrapher}
Source: {source}
Pages: {page_count}. Ayahs: {ayah_count}.
File: {file}.tar.gz
Identifier: quran.ws:{file}:{version}

This file is part of an edition by Quran.ws. The newest version is at https://quran.ws
"""


def put(files, path, anchor, line):
    """Add a line before the anchor, which must be there once. A line already there stays."""
    text = files[path].decode()
    if line in text:
        return
    if text.count(anchor) != 1:
        sys.exit(f"{path}: {anchor!r} occurs {text.count(anchor)} times, not once")
    files[path] = text.replace(anchor, line + anchor).encode()


def dump(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def is_split(files):
    """True if the signs of this bundle are separate from its text, as they are from 5.0.0 on."""
    return json.loads(files["index/by-page/001.json"])["schema_version"].split(".")[0] == "3"


def whole(word):
    """The text of a word with its signs, as `qpc` had it before 5.0.0."""
    signs = word.get("signs", ())
    return ("".join(g["sign"] + "\u00a0" for g in signs if g["side"] == "before") + word["text"]
            + "".join(g["sign"] for g in signs if g["side"] == "after"))


def correct(files, path):
    """Apply a list of corrections to the page indexes. A word that has neither text stops the build.

    If the signs are separate, the corrections are there already: a word without its own stops the build.
    """
    done = is_split(files)
    todo = {}
    for line in path.read_text(encoding="utf-8").splitlines()[1:]:
        key, field, now, wanted = line.split("\t")
        todo.setdefault(key, []).append((field, now, wanted))
    changed = 0
    for name in sorted(n for n in files if n.startswith("index/by-page/")):
        page = json.loads(files[name])
        end = files[name][len(files[name].rstrip()):]
        if dump(page) + end != files[name]:
            sys.exit(f"{name}: writing it again does not give the same bytes")
        for word in page["words"]:
            for field, now, wanted in todo.pop(word["word_key"], ()):
                if done:
                    if field != "qpc" or whole(word) != wanted:
                        sys.exit(f"{word['word_key']}: the correction of {field} is not in the archive")
                    continue
                if word[field] not in (now, wanted):
                    sys.exit(f"{word['word_key']}: {field} is {word[field]!r}, not {now!r}")
                changed += word[field] != wanted
                word[field] = wanted
        files[name] = dump(page) + end
    if todo:
        sys.exit(f"not in the bundle: {sorted(todo)[:5]}")
    return changed


WORD_SCHEMA = {
    "additionalProperties": False,
    "properties": {
        "box": {"items": {"type": "number"}, "maxItems": 4, "minItems": 4, "type": ["array", "null"]},
        "line": {"type": "integer"},
        "search": {"type": "string"},
        "signs": {
            "description": "the signs written with the word, in the order they are read (FORMAT.md 6.1)",
            "items": {
                "additionalProperties": False,
                "properties": {"kind": {"enum": ["division", "waqf", "sajdah_line", "sajdah"]},
                               "side": {"enum": ["before", "after"]}, "sign": {"type": "string"}},
                "required": ["kind", "side", "sign"], "type": "object"},
            "minItems": 1, "type": "array"},
        "text": {"description": "the word as quran-text writes it, without signs", "type": "string"},
        "text_standard": {"description": "the word for ordinary fonts, without signs", "type": "string"},
        "word_key": {"pattern": r"^\d+:\d+:\d+$", "type": "string"}},
    "required": ["word_key", "line", "box", "text", "text_standard", "search"],
    "type": "object"}


def split(files, letters, text):
    """Separate the text of every word from its signs, in the pages, the indexes and their schemas."""
    words = split_signs.quran_text(text)
    decode = lambda d: {n: v.decode() for n, v in d.items() if n.startswith(("pages/", "index/by-page/"))}
    old, old_letters = decode(files), decode(letters)
    seen = {}
    for page in range(1, 1 + sum(n.startswith("pages/") for n in files)):
        index, svg = split_signs.convert(old, old_letters, words, page)
        data = json.loads(index)
        seen.update((w["word_key"], w) for w in data["words"])
        data["schema_version"] = "3.0.0"
        files[f"index/by-page/{page:03}.json"] = dump(data) + index[len(index.rstrip()):].encode()
        files[f"pages/{page:03}.svg"] = svg.encode()
    if list(seen) != list(words):
        sys.exit("the words are not those of quran-text, in its order")
    index = json.loads(files["index/words.json"])
    end = files["index/words.json"][len(files["index/words.json"].rstrip()):]
    at = {f: i for i, f in enumerate(index["fields"])}
    index.update(schema_version="2.0.0", fields=["word_key", "page", "line", "text", "search"], description=(
        "every word in the corpus, in mushaf order. `text` is the word as quran-text writes it, without signs. "
        "`search` is the fold-ready key. The signs, the standard text and the boxes: index/by-page/."),
        rows=[[r[at["word_key"]], r[at["page"]], r[at["line"]], seen[r[at["word_key"]]]["text"], r[at["search"]]]
              for r in index["rows"]])
    files["index/words.json"] = dump(index) + end
    schema = json.loads(files["schema/page-words.schema.json"])
    schema["properties"]["words"]["items"] = WORD_SCHEMA
    files["schema/page-words.schema.json"] = dump(schema)
    schema = json.loads(files["schema/words.schema.json"])
    rows = schema["properties"]["rows"]["items"]
    rows.update(minItems=5, maxItems=5, prefixItems=[rows["prefixItems"][i] for i in (0, 2, 3, 4, 5)])
    files["schema/words.schema.json"] = dump(schema)
    for was, now in (
            ("{ word_key, w, line, rasm_uthmani, box: [x0, y0, x1, y1], … }",
             "{ word_key, line, box: [x0, y0, x1, y1], text, text_standard, search, signs? }"),
            ("one page's words: all text forms, line, and bounding box. **The page itself carries `data-rasm-uthmani` only**",
             "one page's words: text, signs, line, and bounding box. **The text has no signs: `schema/FORMAT.md` 6.1 shows how to add them**")):
        readme = files["README.md"].decode()
        if readme.count(was) != 1:
            sys.exit(f"README.md: {was!r} is not there once")
        files["README.md"] = readme.replace(was, now).encode()


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("archive", type=Path)
    ap.add_argument("--mushaf", required=True)
    ap.add_argument("--version", required=True)
    ap.add_argument("--text", help="the quran-text file of the mushaf: separate the signs from the text")
    ap.add_argument("--letters", help="with --text, the letters archive when ARCHIVE is the words one")
    ap.add_argument("--out", type=Path, default=ROOT / "dist")
    args = ap.parse_args()
    if not re.fullmatch(r"v\d+\.\d+\.\d+", args.version):
        sys.exit(f"{args.version!r} is not a version such as v4.0.0")
    record = json.loads((BUNDLES / f"{args.mushaf}.json").read_text(encoding="utf-8"))
    record["version"] = args.version

    files, top = {}, None
    with tarfile.open(args.archive) as tar:
        for member in tar:
            if member.isfile():
                top, _, path = member.name.partition("/")
                files[path] = tar.extractfile(member).read()
    version = json.loads(files["VERSION.json"])
    old = version["edition"]
    level = "letters" if "letters" in version else "words"
    if top != f"quran-svg-elements-{old}":
        sys.exit(f"the folder is {top}, but VERSION.json says {old}")
    if old.rsplit("-", 1)[1] != args.mushaf.rsplit("-", 1)[1]:
        sys.exit(f"{old} and {args.mushaf} are not prints of one year")

    if args.text and is_split(files):
        sys.exit("the signs of this archive are separate already: run it without --text")

    was, now = old.encode(), args.mushaf.encode()
    stamp = re.compile(rb"(quran\.ws:quran-svg-elements-" + re.escape(now) + rb"-(?:words|letters)):v[0-9.]+[0-9]")
    name = f"quran-svg-elements-{args.mushaf}-{level}"
    new = {}
    for path, data in files.items():
        out = stamp.sub(rb"\1:" + args.version.encode(), data.replace(was, now))
        if path.startswith("pages/"):
            if out.count(now) != 2:
                sys.exit(f"{path}: the name occurs {out.count(now)} times, not 2")
        # Take the two values out of both sides: what is left must be equal.
        bare = re.compile(re.escape(now) + rb"|" + re.escape(was) + rb"|(?<=-words:)v[0-9.]+[0-9]|(?<=-letters:)v[0-9.]+[0-9]")
        if bare.sub(b"", out) != bare.sub(b"", data):
            sys.exit(f"{path}: more than the name and the version changed")
        new[path] = out
    corrections = BUNDLES / f"{args.mushaf}.corrections.tsv"
    changed = correct(new, corrections) if corrections.exists() else 0
    if args.text:
        if args.letters:
            with tarfile.open(args.letters) as tar:
                letters = {m.name.partition("/")[2]: tar.extractfile(m).read() for m in tar if m.isfile()}
            if corrections.exists():
                correct(letters, corrections)
        else:
            letters = dict(new)
        split(new, letters, args.text)
    cuts = BUNDLES / f"{args.mushaf}.recut.tsv.gz"
    moved, moved_pages = (recut_letters.recut(new, cuts)
                          if level == "letters" and cuts.exists() else (0, 0))
    drawings = BUNDLES / f"{args.mushaf}.redraw.tsv.gz"
    drawn, drawn_pages = redraw.redraw(new, drawings, level) if drawings.exists() else (0, 0)
    record_of_lines = sajdah_line.read(BUNDLES / f"{args.mushaf}.sajdah_line.tsv")
    named = sajdah_line.name_words(new, record_of_lines)
    wrong = sajdah_line.problems(new, record_of_lines)
    if wrong:
        sys.exit("\n".join(wrong[:20]))
    boxed = word_boxes.rebox(new) if moved or drawn else 0
    wrong = word_boxes.problems(new)
    if wrong:
        sys.exit(f"{len(wrong)} boxes are not those of the drawing: {wrong[:5]}")
    for path, source in FROM_REPO.items():
        new[path] = (ROOT / source).read_bytes()
    put(new, "LICENSE", "  CHECKSUMS.txt  CC BY 4.0\n", "  ABOUT.txt      CC BY 4.0\n")
    put(new, "LICENSE", "  pages/         CC BY 4.0 for the decomposition", "  mushaf.json    CC BY 4.0\n")
    put(new, "README.md", "| `VERSION.json` |", "| `mushaf.json` | which mushaf this is: names, riwayah, publisher, year, counts, source |\n")
    new["ABOUT.txt"] = ABOUT.format(**record, file=name).encode()
    schema = json.loads(new["schema/version.schema.json"])
    schema["properties"].update({k: {"type": "integer" if k == "year_hijri" else "string"} for k in (*NAMES, "version")})
    new["schema/version.schema.json"] = json.dumps(schema, sort_keys=True, separators=(",", ":")).encode()
    version = json.loads(new["VERSION.json"])
    version.update({k: record[k] for k in NAMES}, version=args.version)
    new["VERSION.json"] = json.dumps(version, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    if (version["counts"]["pages"], version["counts"]["ayahs"]) != (record["page_count"], record["ayah_count"]):
        sys.exit("the counts of the bundle are not those of tools/bundles/")
    new["mushaf.json"] = (json.dumps(record, ensure_ascii=False, indent=2) + "\n").encode()
    del new["CHECKSUMS.txt"]
    left = [p for p, data in new.items() if b"kfqc" in data]
    if left:
        sys.exit(f"the old name is still in {left[:5]}")
    new["CHECKSUMS.txt"] = "".join(f"{hashlib.sha256(new[p]).hexdigest()}  {p}\n" for p in sorted(new)).encode()

    args.out.mkdir(parents=True, exist_ok=True)
    target = args.out / f"{name}.tar.gz"
    with open(target, "wb") as raw, gzip.GzipFile("", "wb", 9, raw, 0) as gz, tarfile.open(fileobj=gz, mode="w") as tar:
        for path in sorted(new):
            info = tarfile.TarInfo(f"quran-svg-elements-{args.mushaf}/{path}")
            info.size, info.mode = len(new[path]), 0o644
            tar.addfile(info, io.BytesIO(new[path]))
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    Path(f"{target}.sha256").write_text(f"{digest}  {target.name}\n")
    print(f"{target.name}: {len(new)} files, {target.stat().st_size / 1e6:.0f} MB, "
          f"{changed} words corrected, {moved} letters recut on {moved_pages} pages, "
          f"{drawn} elements drawn again on {drawn_pages} pages, "
          f"{named} words named under a sajdah line, {boxed} boxes measured again"
          f"{', signs separated' if args.text else ''}")


if __name__ == "__main__":
    main()
