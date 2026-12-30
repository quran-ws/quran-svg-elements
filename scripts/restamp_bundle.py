#!/usr/bin/env python3
"""Give a bundle its name and version, and prove that nothing else changed.

    python3 scripts/restamp_bundle.py quran-svg-elements-hafs-kfqc-1441-words.tar.gz \\
        --mushaf hafs-kfgqpc-1441 --version v4.0.0 [--out dist]

Reads the archive of a bundle and writes quran-svg-elements-<mushaf>-<level>.tar.gz with its
.sha256. In the new archive:

- the mushaf's name is the given one everywhere: the top folder, data-mushaf, `edition`, dc:identifier;
- every identifier names the given version;
- mushaf.json (from mushafs/<mushaf>.json) says which mushaf it is, and VERSION.json has the
  same names, publisher and year;
- NOTICE.md, LICENSE and schema/FORMAT.md are the ones of this checkout;
- CHECKSUMS.txt is written again.

It stops if a page or an index differs in anything but the name and the version. The same input
gives the same bytes.
"""
import argparse, gzip, hashlib, io, json, re, sys, tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FROM_REPO = {"NOTICE.md": "NOTICE.md", "LICENSE": "LICENSE", "schema/FORMAT.md": "docs/shipping/FORMAT.md"}
NAMES = ("name_en", "name_ar", "riwayah", "qiraah", "publisher", "publisher_name_en", "publisher_name_ar",
         "year_hijri", "calligrapher")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("archive", type=Path)
    ap.add_argument("--mushaf", required=True)
    ap.add_argument("--version", required=True)
    ap.add_argument("--out", type=Path, default=ROOT / "dist")
    args = ap.parse_args()
    if not re.fullmatch(r"v\d+\.\d+\.\d+", args.version):
        sys.exit(f"{args.version!r} is not a version such as v4.0.0")
    record = json.loads((ROOT / "mushafs" / f"{args.mushaf}.json").read_text(encoding="utf-8"))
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
    for path, source in FROM_REPO.items():
        new[path] = (ROOT / source).read_bytes()
    version = json.loads(new["VERSION.json"])
    version.update({k: record[k] for k in NAMES}, version=args.version)
    new["VERSION.json"] = json.dumps(version, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    if (version["counts"]["pages"], version["counts"]["ayahs"]) != (record["page_count"], record["ayah_count"]):
        sys.exit("the counts of the bundle are not those of mushafs/")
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
    print(f"{target.name}: {len(new)} files, {target.stat().st_size / 1e6:.0f} MB, pages and indexes unchanged but for name and version")


if __name__ == "__main__":
    main()
