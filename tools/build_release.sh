#!/bin/bash
# Build both releases from one word build: the word-level bundle and the letter-level bundle.
#
#   QSVG_ROOT=<data root>  tools/build_release.sh <analyzer letters dir> <out dir>
#
# <analyzer letters dir> holds the 604 per-letter SVGs written by DigitalKhatt's
# medinamushafanalyzer (MIT; the release was built from its commit 056191f): NNN.svg.
# The directory is not in this repository. Its content is named by one checksum over the 604
# files (printed into <out dir>/INPUTS.txt); pass QSVG_DK_SHA256 to make the build refuse any
# other content.
# <out dir> receives words/, letters/, the dev letter pages and every log. DONE is written only
# when every step and every gate has passed.
#
# Inputs the data root must already hold (checked before anything is removed):
#   mushafs/hafs/kfqc/svg/       the artwork with its per-line structure (tools/add_line_structure.py)
#   .cache/wbw/quran-text-hafs.json, quran-text-font-glyphs-hafs.json   the word source (in this repo)
#   .cache/digitalkhatt/*.db     DigitalKhatt's layout DBs (in this repo)
#   .cache/words/page-NNN.json   604 files, NOT in this repo: the quran.com page cache the build
#                                still takes `uthmani`, `imlaei` and page membership from. It is
#                                fetched on first use; a release is built from a cache that is full.
# Python needs shapely, fontTools, numpy and pycairo.
#
# The switches below ARE the release. Each is off by default in the code, so that the
# switch-off path stays the comparison build; a release is what this script makes.
#   QSVG_QTEXT=1      quran-text is the word source (assign_words.py, tools/qt_norm.py)
#   QSVG_QT_QPCOUT=1  the shipped `qpc` string is quran-text's own, unnormalised
#   QSVG_HIZBW=1      a hizb-quarter word is measured without its rosette (p526 53:25)
#   QSVG_DK_FILL      Abdullah's picks and corrections on the letter layer (tools/data/dk_fills.json)
#
# QSVG_JOBS (default 28) is the worker count of the word build, the bundles and the join.
# QSVG_INK_JOBS (default 4) is that of the two ink gates: they hold a page of polygons or bitmaps
# per worker, and more than 8 has run a 31 GB machine out of memory.
set -euo pipefail
DK=$(realpath "${1:?the analyzer letters dir}"); OUT=$(realpath -m "${2:?an output dir}")
: "${QSVG_ROOT:?QSVG_ROOT must name the data root}"
QSVG_ROOT=$(realpath "$QSVG_ROOT"); export QSVG_ROOT
JOBS=${QSVG_JOBS:-28}
HERE=$(cd "$(dirname "$0")" && pwd)
cd "$QSVG_ROOT"
export QSVG_QTEXT=1 QSVG_QT_QPCOUT=1 QSVG_HIZBW=1 PYTHONDONTWRITEBYTECODE=1
export QSVG_DK_FILL="$HERE/data/dk_fills.json"
EXTRA=${QSVG_BUNDLE_ARGS:-}            # e.g. "--no-gzip --no-brotli --no-archive" for a trial build
die() { echo "build_release: $*" >&2; exit 1; }

# 0. every input, before anything is removed
python3 -c "import shapely, fontTools, numpy, cairo" || die "python needs shapely, fontTools, numpy and pycairo"
for f in "$QSVG_DK_FILL" .cache/wbw/quran-text-hafs.json .cache/wbw/quran-text-font-glyphs-hafs.json \
         .cache/glyph_map.json .cache/glyph_widths.json .cache/qpc_mark_labels.json; do
    [ -s "$f" ] || die "missing input: $f"
done
for f in .cache/digitalkhatt/digital-khatt-v2.db .cache/digitalkhatt/digital-khatt-15-lines.db; do
    [ -s "$f" ] || die "missing input: $f (without it a page still builds, differently)"
done
[ "$(ls mushafs/hafs/kfqc/svg 2>/dev/null | grep -c '^[0-9][0-9][0-9]\.svg$')" = 604 ] || die "mushafs/hafs/kfqc/svg does not hold the 604 artwork pages"
[ "$(ls "$DK" | grep -c '^[0-9][0-9][0-9]\.svg$')" = 604 ] || die "$DK does not hold 604 analyzer pages"
[ "$(ls .cache/words | grep -c '^page-[0-9]*\.json$')" = 604 ] || die ".cache/words does not hold 604 page files (see the header)"
# The mark registry and the edition manifest are DERIVED files under .cache/schema, and the bundle
# ships them (schema/mark-taxonomy.json, VERSION.json `print`). A copy left from August shipped a
# taxonomy without two kinds the pages carry and the wrong print name, so they are rebuilt here.
python3 "$HERE/build_schema_registry.py" >/dev/null || die "build_schema_registry.py failed"
python3 "$HERE/build_schema_registry.py" --check || die "the schema registry is not reproducible"
mkdir -p "$OUT"; rm -f "$OUT/DONE"
DKSUM=$(cd "$DK" && cat $(seq -f '%03g.svg' 1 604) | sha256sum | cut -d' ' -f1)
{ echo "analyzer pages sha256 (001.svg..604.svg, concatenated): $DKSUM"
  sha256sum "$QSVG_DK_FILL" .cache/wbw/quran-text-hafs.json .cache/wbw/quran-text-font-glyphs-hafs.json .cache/review/overrides.json
  echo "quran.com page cache sha256 (page-001..604, concatenated): $(cat $(seq -f '.cache/words/page-%03g.json' 1 604) | sha256sum | cut -d' ' -f1)"
} > "$OUT/INPUTS.txt"
[ -z "${QSVG_DK_SHA256:-}" ] || [ "$QSVG_DK_SHA256" = "$DKSUM" ] || die "the analyzer pages are not the ones named by QSVG_DK_SHA256 ($DKSUM)"

# 1. the word build, all 604 pages
rm -rf .cache/words-svg/hafs-kfqc .cache/bundle-pages/hafs-kfqc-production .cache/qt_fuses.json
seq 1 604 | xargs -P "$JOBS" -I{} python3 tools/assign_words.py hafs/kfqc {} > "$OUT/words.log" 2>&1 \
    || die "the word build failed on some page: see $OUT/words.log"
N=$(ls .cache/words-svg/hafs-kfqc | grep -c '\.svg$' || true)
[ "$N" = 604 ] || die "the word build wrote $N pages, not 604: see $OUT/words.log"

# 2. the word-level bundle
rm -rf "$OUT/words"; mkdir -p "$OUT/words"
python3 tools/build_bundle.py --out "$OUT/words" --vocab public --jobs "$JOBS" $EXTRA > "$OUT/words.bundle.log" 2>&1
W="$OUT/words/quran-svg-elements-hafs-kfgqpc"
python3 tools/verify_bundle.py "$W" --full --strict --jobs "$JOBS" > "$OUT/words.verify.log" 2>&1
python3 tools/audit_export.py 1 604 --pages "$W/pages" > "$OUT/words.export.log" 2>&1
# Each surah opening's two header groups hold only their own line's ink. v2.0.0 shipped without this gate
# and handed the basmalah 8 contours of the surah name on p77, p282 and p428 (quran-engine#219).
python3 tools/audit_headerbands.py 1 604 --dir "$W/pages" > "$OUT/words.headerbands.log" 2>&1 \
    || die "a header group holds the other header line's ink: see $OUT/words.headerbands.log"

# 3. the letter pages: the analyzer's split joined onto the word build
rm -rf "$OUT/letters-dev"
QSVG_DEVICE=cpu python3 tools/join_dk_letters.py 1 604 --jobs "$JOBS" --words .cache/words-svg/hafs-kfqc \
    --dk "$DK" --out "$OUT/letters-dev/hafs-kfqc" > "$OUT/join.log" 2>&1

# 4. the letter-level bundle; build_bundle proves every word's ink against the word build
rm -rf "$OUT/letters"; mkdir -p "$OUT/letters"
python3 tools/build_bundle.py --out "$OUT/letters" --vocab public --jobs "$JOBS" --letters "$OUT/letters-dev/hafs-kfqc" \
    --letters-label dk-analyzer-056191f $EXTRA > "$OUT/letters.bundle.log" 2>&1
L="$OUT/letters/quran-svg-elements-hafs-kfgqpc"
python3 tools/verify_bundle.py "$L" --full --strict --words-ref .cache/bundle-pages/hafs-kfqc-production --jobs "$JOBS" \
    > "$OUT/letters.verify.log" 2>&1
python3 tools/audit_export.py 1 604 --pages "$L/pages" > "$OUT/letters.export.log" 2>&1
python3 tools/audit_headerbands.py 1 604 --dir "$L/pages" > "$OUT/letters.headerbands.log" 2>&1 \
    || die "a header group holds the other header line's ink: see $OUT/letters.headerbands.log"

# 5. the word pages against the artwork, pixel for pixel; the two ink gates on the letter bundle;
#    and the commits the bundles name
python3 tools/audit_pixels.py 1 604 "${QSVG_PIX_JOBS:-8}" > "$OUT/words.pixels.log" 2>&1
python3 tools/audit_letter_ink.py "$W/pages" "$L/pages" --jobs "${QSVG_INK_JOBS:-4}" > "$OUT/letters.ink.log" 2>&1
python3 tools/audit_letter_raster.py "$W/pages" "$L/pages" --jobs "${QSVG_INK_JOBS:-4}" > "$OUT/letters.raster.log" 2>&1
python3 - "$W/VERSION.json" "$L/VERSION.json" <<'PY' || die "a bundle names no pipeline commit, or names the artwork's (VERSION.json)"
import json, sys
for f in sys.argv[1:]:
    v = json.load(open(f))
    assert v.get("pipeline_commit") and v["pipeline_commit"] != v.get("artwork_commit"), f
PY
echo done > "$OUT/DONE"
