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
- CHECKSUMS.txt is written again.

It stops if a page or an index differs in anything but the name, the version
and those corrections. The same input
gives the same bytes.
"""
import argparse, gzip, hashlib, io, json, re, sys, tarfile
from pathlib import Path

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


def correct(files, path):
    """Apply a list of corrections to the page indexes. A word that has neither text stops the build."""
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
                if word[field] not in (now, wanted):
                    sys.exit(f"{word['word_key']}: {field} is {word[field]!r}, not {now!r}")
                changed += word[field] != wanted
                word[field] = wanted
        files[name] = dump(page) + end
    if todo:
        sys.exit(f"not in the bundle: {sorted(todo)[:5]}")
    return changed


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("archive", type=Path)
    ap.add_argument("--mushaf", required=True)
    ap.add_argument("--version", required=True)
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
          f"pages and indexes unchanged but for name, version and {changed} corrected words")


if __name__ == "__main__":
    main()
