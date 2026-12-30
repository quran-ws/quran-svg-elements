#!/usr/bin/env bash
# Publish one release of the element SVG to cdn.quran.ws/svg/elements/.
#
#   scripts/publish-cdn.sh v2.0.0               # download the release, verify, upload
#   scripts/publish-cdn.sh v2.0.0 --stage-only  # build the tree and the manifests, upload nothing
#
# ASSET_DIR=<folder> takes the release assets from a local folder instead of GitHub, so the
# staging can be tried before a release exists. It only works with --stage-only.
#
# The GitHub release is the canonical artefact and the CDN is a mirror of it, so the files
# come from the release tarballs and never from a working tree. Each tarball's own sha256 is
# checked before anything is read out of it.
#
# A release holds one or more mushafs, named <riwayah>-kfgqpc-<year>, each at two levels, one
# archive each: quran-svg-elements-<mushaf>-{words,letters}.tar.gz, each with its .sha256.
# Every mushaf has a folder of its own in the version folder, with one folder per level:
#
#   svg/elements/v4.0.0/manifest.json                            names the mushafs
#   svg/elements/v4.0.0/hafs-kfgqpc-1441/words/manifest.json       every file of the word pages
#   svg/elements/v4.0.0/hafs-kfgqpc-1441/words/pages/001.svg
#   svg/elements/v4.0.0/hafs-kfgqpc-1441/letters/pages/001.svg     every word divided into letters
#   svg/elements/v4.0.0/hafs-kfgqpc-1405/words/pages/001.svg
#
# The version's manifest names every mushaf under `editions`.
#
# Older versions, which stay as they are: up to v1.1.2 word pages only, directly under the
# version folder; v2.0.0 to v2.1.0 the 1441H mushaf under <v>/words/ and <v>/letters/.
# Two Redirect Rules on the quran.ws zone in Cloudflare (not in this repository) send
# /svg/elements/<v>/{pages,index}/* to <v>/words/ for v2 and later. From v3.0.0 there is no
# such folder, so those addresses answer "not found" there.
#
# Pages go up one object each, because a reader wants page 42 and not 108 MB. They are stored
# raw: a Compression Rule on cdn.quran.ws negotiates zstd, brotli or gzip per client, which
# beats one fixed encoding and still lets a client verify the bytes against the manifest.
#
# Needs: curl (>= 7.75, for --aws-sigv4), tar, sha256sum/shasum, jq, gh.
# Credentials: see scripts/cdn-put.sh.
set -euo pipefail
cd "$(dirname "$0")/.."
. scripts/cdn-put.sh

VERSION="${1:?usage: publish-cdn.sh <tag> [--stage-only]}"; shift
STAGE_ONLY=0
for arg in "$@"; do
  case "$arg" in
    --stage-only) STAGE_ONLY=1 ;;
    *) echo "unknown flag: $arg" >&2; exit 2 ;;
  esac
done

FAMILY=svg/elements
PREFIX="$FAMILY/$(cdn_version "$VERSION")"
LEVELS="words letters"
STAGE="dist/cdn/$VERSION"
ASSET_DIR="${ASSET_DIR:-}"
[ -z "$ASSET_DIR" ] || [ "$STAGE_ONLY" = 1 ] || { echo "ASSET_DIR needs --stage-only: only a release is published" >&2; exit 2; }
rm -rf "$STAGE" && mkdir -p "$STAGE"

# The two places a release's files can come from.
list_assets() {
  if [ -n "$ASSET_DIR" ]; then ls "$ASSET_DIR"
  else gh release view "$VERSION" --repo quran-ws/quran-svg-elements --json assets --jq '.assets[].name'
  fi
}
fetch() {  # fetch <asset>: the archive and its .sha256, into $STAGE
  if [ -n "$ASSET_DIR" ]; then cp "$ASSET_DIR/$1" "$ASSET_DIR/$1.sha256" "$STAGE/"
  else gh release download "$VERSION" --repo quran-ws/quran-svg-elements --clobber -D "$STAGE" -p "$1" -p "$1.sha256"
  fi
}

# Every mushaf the release carries. Its name says riwayah and year; anything else is refused.
ASSETS=$(list_assets)
ARCHIVES=$(printf '%s\n' "$ASSETS" | grep -E '^quran-svg-elements-.*\.tar\.gz$' || true)
NAMED='^quran-svg-elements-([a-z]+-kfgqpc-[0-9]{4})-(words|letters)\.tar\.gz$'
if printf '%s\n' "$ARCHIVES" | grep -vqE "$NAMED"; then
  echo "an archive is missing or is not named quran-svg-elements-<riwayah>-kfgqpc-<year>-<level>.tar.gz:" >&2
  printf '%s\n' "$ARCHIVES" >&2; exit 1
fi
EDITIONS=$(printf '%s\n' "$ARCHIVES" | sed -E "s/$NAMED/\1/" | sort -u | tr '\n' ' ')
EDITIONS="${EDITIONS% }"
echo "== $VERSION: mushafs $EDITIONS"

for edition in $EDITIONS; do
for level in $LEVELS; do
  ASSET="quran-svg-elements-$edition-$level.tar.gz"
  dir="$edition/$level"
  SRC="$STAGE/$dir"; mkdir -p "$SRC"

  # 1. The release tarball, verified against the checksum published beside it.
  echo "== fetching $VERSION $edition $level"
  fetch "$ASSET"
  want=$(cut -d' ' -f1 < "$STAGE/$ASSET.sha256"); got=$(sha256 "$STAGE/$ASSET")
  [ "$want" = "$got" ] || { echo "sha256 mismatch on $ASSET: want $want got $got" >&2; exit 1; }

  # `--strip-components=1` drops the single directory the tarball wraps everything in. BSD tar
  # takes --include, GNU tar takes --wildcards, so try one and fall back to the other.
  tar -xzf "$STAGE/$ASSET" -C "$SRC" --strip-components=1 --include='*/pages/*' --include='*/index/*' --include='*/VERSION.json' --include='*/mushaf.json' 2>/dev/null \
    || tar -xzf "$STAGE/$ASSET" -C "$SRC" --strip-components=1 --wildcards '*/pages/*' '*/index/*' '*/VERSION.json' '*/mushaf.json'
  [ -f "$SRC/pages/001.svg" ] || { echo "$ASSET did not contain pages/001.svg" >&2; exit 1; }

  # The archive's name is a claim; the bundle itself says what it is. Only a letter bundle's
  # VERSION.json has a `letters` record, and a swapped pair must not go out under the wrong folder.
  is=$(jq -r 'if has("letters") then "letters" else "words" end' "$SRC/VERSION.json")
  [ "$is" = "$level" ] || { echo "$ASSET is a $is bundle, not $level" >&2; exit 1; }
  is=$(jq -r '.edition // empty' "$SRC/VERSION.json")
  [ "$is" = "$edition" ] || { echo "$ASSET holds the mushaf '$is', not $edition" >&2; exit 1; }
  is=$(jq -r '"\(.id) \(.version)"' "$SRC/mushaf.json")
  [ "$is" = "$edition $VERSION" ] || { echo "$ASSET describes $is, not $edition $VERSION" >&2; exit 1; }
  rm "$SRC/VERSION.json" "$STAGE/$ASSET"

  # 2. The manifest, so a client can prefetch a range of pages and check what it got without
  #    one HEAD request per file. Paths are relative to the level's folder.
  echo "== staging $PREFIX/$dir"
  ( cd "$SRC" && find mushaf.json pages index -type f ! -name '.*' | sort ) > "$STAGE/.files.$edition.$level"
  : > "$STAGE/.files.$edition.$level.tsv"
  while IFS= read -r f; do
    printf '%s\t%s\t%s\n' "$f" "$(wc -c < "$SRC/$f" | tr -d ' ')" "$(sha256 "$SRC/$f")" >> "$STAGE/.files.$edition.$level.tsv"
  done < "$STAGE/.files.$edition.$level"

  jq -n --arg version "$(cdn_version "$VERSION")" --arg base "https://$CDN_HOST/$PREFIX/$dir/" \
        --arg release "$VERSION" --arg edition "$edition" --arg level "$level" \
        --rawfile tsv "$STAGE/.files.$edition.$level.tsv" '
    {version: $version, release: $release, edition: $edition, level: $level, base: $base,
     encoding: "identity",
     files: ($tsv | rtrimstr("\n") | split("\n") | map(split("\t") |
       {name: .[0], bytes: (.[1]|tonumber), sha256: .[2]}))}
  ' > "$SRC/manifest.json"
  echo "   $(wc -l < "$STAGE/.files.$edition.$level" | tr -d ' ') objects + manifest, $(du -sh "$SRC" | cut -f1) raw"
done
done

# The version's own manifest names the mushafs, their levels and where each manifest is.
jq -n --arg version "$(cdn_version "$VERSION")" --arg base "https://$CDN_HOST/$PREFIX/" \
      --arg release "$VERSION" --arg editions "$EDITIONS" --arg levels "$LEVELS" \
      --slurpfile mushafs <(for e in $EDITIONS; do cat "$STAGE/$e/words/mushaf.json"; done) '
  def levels_of($at): $levels | split(" ")
    | map({key: ., value: {base: ($at + . + "/"), manifest: ($at + . + "/manifest.json")}})
    | from_entries;
  {version: $version, release: $release, base: $base,
   editions: ($editions | split(" ") | map(. as $e | ($base + $e + "/") as $at
     | {key: $e, value: {base: $at, mushaf: ($mushafs[] | select(.id == $e)), levels: levels_of($at)}}) | from_entries)}
' > "$STAGE/manifest.json"

[ "$STAGE_ONLY" = 1 ] && { echo "== staged only: $STAGE"; exit 0; }

# 3. Upload. Nothing is rewritten, so what is published is byte for byte what the release
#    signed, and a version that already exists is never overwritten. The version's manifest
#    goes up last: it is what marks the folder as published.
cdn_init
cdn_guard "$PREFIX" || exit 1

for edition in $EDITIONS; do
for level in $LEVELS; do
  dir="$edition/$level"
  echo "== uploading to r2://$BUCKET/$PREFIX/$dir"
  DEST="$PREFIX/$dir" SRC="$STAGE/$dir"
  export DEST SRC
  xargs -P 16 -I{} bash -c 'cdn_put "$DEST/{}" "$SRC/{}"' < "$STAGE/.files.$edition.$level"
  cdn_put "$DEST/manifest.json" "$SRC/manifest.json" "public, max-age=300"
done
done
cdn_put "$PREFIX/manifest.json" "$STAGE/manifest.json" "public, max-age=300"
cdn_latest "$FAMILY" "$(cdn_version "$VERSION")"

echo "== published https://$CDN_HOST/$PREFIX/manifest.json"
