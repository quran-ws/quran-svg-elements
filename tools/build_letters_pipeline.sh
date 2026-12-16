#!/bin/bash
# The letter build, end to end -- the exact sequence that produced the adopted build adopt3 (2026-10-07).
#
#   tools/build_letters_pipeline.sh --tag adopt4                     # all 604 pages, GPU, ~4.5 h
#   tools/build_letters_pipeline.sh --tag check3 --pages 84,424,460 \
#       --revert-from .cache/letters/merge-adopt3/reverted.json --rot-from .cache/letters/merge-adopt3/rotation_fix.json \
#       --rot-sizes .cache/letters/merge-adopt3/letter_sizes.norot.json --sources .cache/family_copy/sources-copy.json
#
# 0. snapshot the hand cuts and his name answers into the arm folder; derive by rule which cuts may
#    be copied (family_copy --freeze); every later step reads only the snapshot (QSVG_HANDCUTS)
# 0b. quarantine: the freeze of the next build is derived from the previous build's judge
#    (`quarantine_sources.py --arm <prev> --out <tag>` -> .cache/family_copy/sources-<tag>.json: the
#    previous freeze plus a per-(source, level) `quarantine` map that family_copy._index honours).
#    It is applied with --sources; there is no switch (adopt6: from adopt5)
# 1. cut records twice, joint-copy gate 0.25 (strict, <tag>q) and 0.5 (loose, <tag>p)  -- GPU, --jobs 1
#    The two passes run AT ONCE (two processes, two CUDA contexts, separate logs) since 2026-10-20;
#    they share no file but their read-only inputs. --serial-cuts runs them one after the other.
# 2. merge: the loose build's joint copy on runs the strict one left to the model     -- merge_loose_joints init
# 3. emit (rotation fix OFF), then (full run only) the arm's own norms + size table + audit + scoreboard
# 4. revert every loose run tier A+B fires on, re-emit those pages
# 4b. (--carry-from P, default off, 2026-10-22) keep build P's copy on every run this build draws with model
#    ink where P drew copy ink and P's sources still pass this freeze (merge_loose_joints.py carry); those
#    pages join the re-emit (.cache/reports/dropped-copies_2026-10-21.md)
# 5. the rotation plan, built from THIS build's own cuts (audit_rotation + fix_rotation.plan(2.0)),
#    applied by re-emitting its pages with QSVG_ROTFIX_PLAN -- a plan from another build's cuts is the
#    trap that cost +400 rotation in adopt2
#    The per-page re-emits of 4 and 5 run 3 pages at a time (--emit-par N), each page the same
#    single-page command as before, its log kept per page and joined in page order.
# 6. (full run) score again, copy_check
# A page subset cannot score itself (the norms are mushaf-wide), so it takes its revert list and its
# rotation plan from a full run (--revert-from, --rot-from). --sources FILE uses a given freeze instead
# of deriving one (adopt3 itself: .cache/family_copy/sources-copy.json). Logs go to .cache/letters/merge-<tag>/.
#
# Written into the arm folder W since 2026-10-20 (none of it changes what is built):
#   manifest.json  every input hashed at the start and again at the end (model, hand-cut snapshot,
#                  sources, names/picks, the size/height tables the emit reads, the word build,
#                  tools/*.py, git HEAD + dirty files, every QSVG_*), device, --jobs, each step's
#                  start/end, and the outputs' digests (tools/pipeline_manifest.py). Since 2026-10-21 it
#                  also carries an `md5` block (and W/MD5SUMS, the same as text): md5 of the model, the
#                  hand-cut snapshot, sources, names, picks, every pinned table, the word build (604
#                  SVGs, one digest), git HEAD and the md5 of `git diff HEAD` (the uncommitted tracked
#                  changes the build ran with).
#   skipped.json   every hand record the freeze or the cut step does not apply, with the reason;
#                  the count and the first 20 are printed at the end
#   handcuts.jsonl the snapshot holds ONE record per run (page, wid, text) since 2026-10-20: the LAST
#                  (newest) wins, exact ownership over drawn lines (family_copy.snapshot); the records it
#                  drops are rows `snapshot:superseded` in skipped.json. No duplicate: a byte-for-byte copy
#   workers.log    one line per worker process (2026-10-21): pass, pages, memory cap, rc, seconds, peak RSS
#   FAILED         written when the build stops on an error (rc, step, time); DONE when it finished
# And it REFUSES to start when an earlier run under the same tag left tables or outputs behind: a
# measured size table letter_sizes-<tag>.json is read by the emit before the pinned one
# (letter_model._sizes), so a rebuild under an old tag would silently be a different build.
# --force moves the leftover tables into W/leftover-<time>/ and goes on. A tagged *.pinned.json is an
# INPUT (pin_calibration.py writes it on purpose and letter_model._sizes reads it first): it is never a
# leftover, never moved and never deleted; the build names it and the manifest records it.
#
# Memory (2026-10-21, after the 2026-10-20 machine kills). Every cut and emit worker, and every other
# python step, runs in its own `systemd-run --user --scope -p MemoryMax=<cap> -p MemorySwapMax=1G`, so a
# blow-up kills THAT process and nothing else: the cut workers under --cut-mem (6 GB), the emit workers
# under --emit-mem (4 GB), the audits/merge/freeze under --aux-mem (12 GB: a bound, not a measurement; a
# scoreboard.py --arm process was seen at 4.5 GB RSS on 2026-10-20, ramwatch.log). A cut or emit worker grows
# about 40 MB a page (family_copy's _WORDS and _LOADED caches), so a worker is handed at most --chunk
# (60) pages and then restarted; q and p still run at once, so there are never more than 2 cut workers,
# and never more than --emit-par (3) emit workers. A page counts as done only when its completion
# line (`pNNN runs` / `pNNN unsplit-runs`) is in the log AND its output file exists; every page that
# is not is re-cut / re-emitted one page per worker, up to --retries (3) rounds, each round said on
# stderr (RECUT: / REEMIT:), and the build FAILS, naming the pages, if any page is still missing. A
# killed worker therefore costs its chunk's unfinished pages a second run, never the build. A worker
# at the cap ends with rc 137 (its main process SIGKILLed) or 143 (the kernel killed its pool child and
# systemd stopped the scope, OOMPolicy=stop); the page check does not depend on the code.
# --no-scope runs everything uncapped (a machine without a systemd user session); --preflight runs the
# leftover trap, the scope probe and the device check, prints the plan and exits 0 (nothing is built).
# QSVG_PIPE_TEST_KILL=cut_q:219,emit:200 starves the named worker (150 MB) ONCE each so the re-cut path
# can be proved on a subset; it is recorded in the manifest's env like any QSVG_* and must be unset
# for a real build.
set -e
# bash reads a script as it runs, so editing this file during a 7-hour build would make the running
# build execute a shifted mix of old and new lines (it happened to a test run on 2026-10-20). The build
# therefore runs from a private copy, kept in the arm folder as pipeline.sh.
if [ -z "$_LP_SELF" ]; then
  _LP_ROOT="$(cd "$(dirname "$0")/.." && pwd)"; _LP_SELF=$(mktemp --suffix=.build_letters_pipeline.sh)
  cp "$0" "$_LP_SELF"
  _LP_SELF=$_LP_SELF _LP_ROOT=$_LP_ROOT exec bash "$_LP_SELF" "$@"
fi
cd "$_LP_ROOT"
CALLER_ENV=$(mktemp); env | grep '^QSVG_' > $CALLER_ENV || true    # the caller's QSVG_*, before the exports below
ARGV=("$@")
TAG=; PAGES=; REVERT_FROM=; ROT_FROM=; ROT_SIZES=; SOURCES=
HANDCUTS=   # --handcuts FILE: snapshot this file instead of the live one (ft18: adopt5's snapshot)
CARRY_FROM=   # --carry-from TAG: after the revert, keep TAG's copy where this build draws model ink (merge_loose_joints carry; default off)
SUPERSEDED_FROM=   # --superseded-from FILE: the records an earlier snapshot of FILE dropped (adopt12.cmd's)
FORCE=; SERIAL_CUTS=; EMIT_PAR=3
DEVICE=cuda       # --device cuda|cpu: the model's device; the GPU is the build (CLAUDE.md), cpu is for tests
CHUNK=60          # --chunk N: pages per cut/emit worker before it is restarted
EMIT_CHUNK=       # --emit-chunk N: pages per emit worker (default --chunk). An emit process grows ~100-150 MB a
                  # page (adopt20: 2 GB at its first page, 7.1 GB at its 40th) and more with the 2026-11-02/03 fix
                  # switches, so an emit can be restarted more often than a cut; a page's output does not depend on it
CHECK_JOBS=       # --check-jobs N: copy_check's pool (default --aux-jobs); adopt20's copy_check was killed at 20G with 3
CUT_MEM=6G; EMIT_MEM=4G; AUX_MEM=12G   # --cut-mem/--emit-mem/--aux-mem G: MemoryMax of each worker kind
RETRIES=3         # --retries N: rounds of one-page-per-worker re-cuts / re-emits for pages left incomplete
SCOPE=1           # --no-scope: run without systemd-run (uncapped)
ROT_JOBS=4        # --rot-jobs N: audit_rotation's pool (adopt11 ran 6; ex.map keeps page order, so the plan does not depend on it)
AUX_JOBS=3        # --aux-jobs N: the audits' pools (as adopt11)
PREFLIGHT=
TEST_KILL=${QSVG_PIPE_TEST_KILL:-}
while [ $# -gt 0 ]; do
  case $1 in --tag) TAG=$2; shift 2;; --pages) PAGES=$2; shift 2;; --revert-from) REVERT_FROM=$2; shift 2;;
    --rot-from) ROT_FROM=$2; shift 2;; --rot-sizes) ROT_SIZES=$2; shift 2;; --sources) SOURCES=$2; shift 2;;
    --handcuts) HANDCUTS=$2; shift 2;; --superseded-from) SUPERSEDED_FROM=$2; shift 2;;
    --carry-from) CARRY_FROM=$2; shift 2;;
    --force) FORCE=1; shift;; --serial-cuts) SERIAL_CUTS=1; shift;; --emit-par) EMIT_PAR=$2; shift 2;;
    --device) DEVICE=$2; shift 2;; --chunk) CHUNK=$2; shift 2;; --emit-chunk) EMIT_CHUNK=$2; shift 2;;
    --check-jobs) CHECK_JOBS=$2; shift 2;;
    --cut-mem) CUT_MEM=${2%G}G; shift 2;; --emit-mem) EMIT_MEM=${2%G}G; shift 2;; --aux-mem) AUX_MEM=${2%G}G; shift 2;;
    --retries) RETRIES=$2; shift 2;; --no-scope) SCOPE=; shift;; --rot-jobs) ROT_JOBS=$2; shift 2;;
    --aux-jobs) AUX_JOBS=$2; shift 2;; --preflight) PREFLIGHT=1; shift;;
    *) echo "unknown $1"; exit 2;; esac
done
[ -n "$TAG" ] || { echo "--tag is required"; exit 2; }
[ -z "$CARRY_FROM" ] || { [ -d .cache/letters/cuts-$CARRY_FROM ] && [ -d .cache/letters-svg-$CARRY_FROM/hafs-kfqc ]; } || { echo "--carry-from $CARRY_FROM: no .cache/letters/cuts-$CARRY_FROM or .cache/letters-svg-$CARRY_FROM/hafs-kfqc"; exit 2; }
[ -z "$PAGES" ] || { [ -n "$REVERT_FROM" ] && [ -n "$ROT_FROM" ] && [ -n "$ROT_SIZES" ]; } || { echo "--pages needs --revert-from, --rot-from and --rot-sizes"; exit 2; }
case $DEVICE in cuda|cpu) ;; *) echo "--device must be cuda or cpu, not '$DEVICE'"; exit 2;; esac
[ "$CHUNK" -ge 1 ] 2>/dev/null || { echo "--chunk must be a positive integer"; exit 2; }
[ "$EMIT_PAR" -ge 1 ] 2>/dev/null || { echo "--emit-par must be a positive integer"; exit 2; }
EMIT_CHUNK=${EMIT_CHUNK:-$CHUNK}; CHECK_JOBS=${CHECK_JOBS:-$AUX_JOBS}
[ "$EMIT_CHUNK" -ge 1 ] 2>/dev/null || { echo "--emit-chunk must be a positive integer"; exit 2; }
W=.cache/letters/merge-$TAG
# --- the leftover-table trap: refuse before anything is written
LEFT_FILES=(); LEFT_DIRS=(); PINNED=()
for t in $TAG ${TAG}q ${TAG}p; do
  # exact tag names only: a glob letter_sizes-$TAG* would also match adopt11's tables for --tag adopt1
  for f in .cache/letters/letter_sizes-$t.json .cache/letters/letter_sizes-$t.*.json \
           .cache/letters/geometry_norms-$t.json .cache/letters/geometry_norms-$t.*.json \
           .cache/letters/letter_heights-$t.json .cache/letters/letter_heights-$t.*.json; do
    [ -e "$f" ] || continue
    # a pinned table is an input, not a leftover: moving it would silently switch the emit to the
    # untagged pinned table (letter_model._sizes: tagged pinned, tagged measured, untagged pinned)
    case $f in *.pinned.json) PINNED+=("$f");; *) LEFT_FILES+=("$f");; esac
  done
  # an EMPTY folder (or a symlink to one, as the /mnt/data arm folders are made) is not a leftover
  for d in .cache/letters-svg-$t .cache/letters/cuts-$t; do
    if [ -e "$d" ] && [ -n "$(find -L "$d" -type f -print -quit 2>/dev/null)" ]; then LEFT_DIRS+=("$d"); fi
  done
done
if [ -e $W/manifest.json ] || [ -e $W/DONE ] || [ -e $W/FAILED ]; then LEFT_DIRS+=("$W"); fi
for f in "${PINNED[@]}"; do echo "NOTE: $f is a pinned table for this tag; the build reads it (kept, never moved)" >&2; done
if [ ${#LEFT_FILES[@]} -gt 0 ] || [ ${#LEFT_DIRS[@]} -gt 0 ]; then
  if [ -z "$FORCE" ]; then
    echo "REFUSED: an earlier run under tag '$TAG' left these behind. The emit reads a measured tagged size table" >&2
    echo "before the untagged pinned one, so this build would not be the build it says it is. Pick a new tag, delete them, or pass --force" >&2
    echo "(which moves the tables aside into $W/leftover-<time>/ and keeps the folders):" >&2
    for x in "${LEFT_FILES[@]}" "${LEFT_DIRS[@]}"; do echo "  rm -rf $x" >&2; done
    rm -f $CALLER_ENV "$_LP_SELF"; exit 3
  fi
  mkdir -p $W
  if [ ${#LEFT_FILES[@]} -gt 0 ]; then
    LO=$W/leftover-$(date +%Y%m%d-%H%M%S); mkdir -p $LO
    for f in "${LEFT_FILES[@]}"; do mv "$f" $LO/; echo "--force: moved $f -> $LO/" >&2; done
  fi
  for d in "${LEFT_DIRS[@]}"; do echo "--force: keeping $d (its pages are overwritten as they are rebuilt)" >&2; done
  for f in "${PINNED[@]}"; do [ -e "$f" ] || { echo "BUG: --force lost the pinned table $f" >&2; exit 1; }; done
fi
mkdir -p $W
rm -f $W/DONE $W/FAILED    # a --force rerun under an old tag starts with neither marker
cp "$_LP_SELF" $W/pipeline.sh; rm -f "$_LP_SELF"    # the exact script this build ran
# --- the manifest's bookkeeping never stops a build; a failure to record is said, not fatal
step() { python3 tools/pipeline_manifest.py step $W "$@" > /dev/null 2>> $W/manifest.err || echo "WARN: manifest step '$*' not recorded (see $W/manifest.err)" >&2; }
# --- a build that stops says so in a file, not only in a log nobody is reading at 3 am
CUR_STEP=
on_exit() {
  local rc=$?
  rm -f $CALLER_ENV 2>/dev/null
  if [ $rc != 0 ] && [ -n "$W" ] && [ -d "$W" ] && [ -z "$PREFLIGHT" ]; then
    echo "FAILED rc=$rc step=${CUR_STEP:-start} $(date -Is)" > $W/FAILED
    [ -z "$CUR_STEP" ] || [ ! -e $W/manifest.json ] || step $CUR_STEP end --rc $rc
    echo "FAIL: the build stopped with rc=$rc in step '${CUR_STEP:-start}' -> $W/FAILED (logs in $W/)" >&2
  fi
}
trap on_exit EXIT
# --- memory scopes: every python step runs under its own cap, so a blow-up kills that process only
scoped() {   # scoped <MemoryMax, e.g. 6G|150M> <cmd...>
  local cap=$1; shift
  if [ -n "$SCOPE" ]; then systemd-run --user --scope -q -p MemoryMax=$cap -p MemorySwapMax=1G -- "$@"; else "$@"; fi
}
if [ -n "$SCOPE" ]; then
  if ! systemd-run --user --scope -q -p MemoryMax=1G -- true 2> $W/scope.err; then
    echo "FAIL: 'systemd-run --user --scope' does not work here ($(tr '\n' ' ' < $W/scope.err)). Every worker must run" >&2
    echo "under a memory cap; fix the user session (XDG_RUNTIME_DIR, DBUS_SESSION_BUS_ADDRESS) or pass --no-scope to run uncapped." >&2
    exit 4
  fi
  rm -f $W/scope.err
else
  echo "NOTE: --no-scope: workers run UNCAPPED; a blow-up can take the machine down (2026-10-20)" >&2
fi
TIMECMD=; [ -x /usr/bin/time ] && TIMECMD=/usr/bin/time
# the device must be what was asked: letter_model.pick_device falls back to the CPU when there is no
# GPU, and the CPU build is a different build (CLAUDE.md, 2026-09-17)
if [ "$DEVICE" = cuda ]; then
  scoped 2G python3 -c "import torch, sys; sys.exit(0 if torch.cuda.is_available() else 1)" 2>/dev/null \
    || { echo "FAIL: --device cuda but torch sees no GPU; the build would silently be the CPU build. Pass --device cpu to mean that." >&2; exit 4; }
fi
# --- the worker plan: contiguous chunks of <= CHUNK pages, or one worker per page of a subset
ALL_PAGES=; CHUNKS=(); ECHUNKS=()
if [ -z "$PAGES" ]; then
  ALL_PAGES=$(seq 1 604 | tr '\n' ' ')
  for ((a = 1; a <= 604; a += CHUNK)); do b=$((a + CHUNK - 1)); [ $b -le 604 ] || b=604; CHUNKS+=("$a $b"); done
  for ((a = 1; a <= 604; a += EMIT_CHUNK)); do b=$((a + EMIT_CHUNK - 1)); [ $b -le 604 ] || b=604; ECHUNKS+=("$a $b"); done
else
  ALL_PAGES=${PAGES//,/ }
  for p in $ALL_PAGES; do CHUNKS+=("$p $p"); ECHUNKS+=("$p $p"); done
fi
NPAGES=$(echo $ALL_PAGES | wc -w)
echo "PLAN: tag $TAG, device $DEVICE, $NPAGES pages, cut workers ${#CHUNKS[@]} per pass (<= $CHUNK pages each), emit workers ${#ECHUNKS[@]} (<= $EMIT_CHUNK pages each)$([ -n "$SERIAL_CUTS" ] && echo ', q then p' || echo ', q and p at once'), emit $EMIT_PAR at a time; caps cut $CUT_MEM emit $EMIT_MEM aux $AUX_MEM (+1G swap each)$([ -n "$SCOPE" ] || echo ' NOT APPLIED (--no-scope)'); retries $RETRIES${TEST_KILL:+; TEST KILL $TEST_KILL}" | tee $W/PLAN >&2
if [ -n "$PREFLIGHT" ]; then echo "preflight OK: nothing built (tag '$TAG' is clean, scopes work, device $DEVICE present)" >&2; exit 0; fi
LIVE=docs/defects/letters_hand_cuts.jsonl
# ONE record per run (page, wid, text): the last (newest) wins, exact ownership over drawn lines. With no
# duplicate this is a byte-for-byte copy, so a freeze made from the same file still matches its md5.
# The dropped records -> superseded.json -> rows `snapshot:superseded` in skipped.json.
CUR_STEP=snapshot
scoped $AUX_MEM env -u QSVG_ROOT -u QSVG_COPY_SOURCES -u QSVG_LETTERS_TAG QSVG_DEVICE=cpu python3 -m tools.family_copy \
  --snapshot ${HANDCUTS:-$LIVE} $W/handcuts.jsonl --superseded $W/superseded.json \
  ${SUPERSEDED_FROM:+--superseded-from $SUPERSEDED_FROM} > $W/snapshot.log 2>&1 \
  || { cat $W/snapshot.log >&2; echo "FAIL: the hand-cut snapshot could not be written" >&2; exit 1; }
head -1 $W/snapshot.log >&2
cp docs/defects/volunteers/names.jsonl $W/names.jsonl
cp docs/defects/volunteers/name_picks.jsonl $W/name_picks.jsonl
md5sum $W/handcuts.jsonl | cut -d' ' -f1 > $W/handcuts.md5
LIVE_MD5=$(md5sum $LIVE | cut -d' ' -f1)
export QSVG_DEVICE=$DEVICE QSVG_COV=1 QSVG_FAMCOPY=1 QSVG_SKELCOPY=1 QSVG_JOINTCOPY=1
export QSVG_HANDCUTS=$PWD/$W/handcuts.jsonl
export QSVG_COPY_NAMES=$PWD/$W/names.jsonl QSVG_COPY_PICKS=$PWD/$W/name_picks.jsonl
unset QSVG_ROOT QSVG_COPY_SOURCES QSVG_ROTFIX_PLAN
# QSVG_MISFILED regroups bodies filed under the wrong run. align_runs reads it, and every stage below
# calls align_runs (family_copy --freeze, the cut, the emit, the audits, copy_check), so it is exported
# once here, before the freeze. The caller's value is kept (adopt4: =1); unset means the code default (ON, adopted 2026-10-08 on adopt4).
[ -z "${QSVG_MISFILED+x}" ] || export QSVG_MISFILED
if [ -n "$SOURCES" ]; then cp $SOURCES $W/sources.json
  # a freeze holds only for the bytes it was frozen from; family_copy._check_frozen_handcuts refuses any
  # other file, but only mid-cut. Say it here, before any cut runs (e.g. a snapshot that dropped records).
  FZ_MD5=$(python3 -c "import json,sys; print(json.load(open(sys.argv[1], encoding='utf-8')).get('hand_cuts_md5') or '')" $W/sources.json)
  [ -z "$FZ_MD5" ] || [ "$FZ_MD5" = "$(cat $W/handcuts.md5)" ] || { echo "FAIL: $SOURCES was frozen from hand cuts md5 $FZ_MD5, this build's snapshot $W/handcuts.jsonl is $(cat $W/handcuts.md5): re-freeze from the snapshot (see $W/snapshot.log)" >&2; exit 1; }
else CUR_STEP=freeze; step freeze start; QSVG_DEVICE=cpu scoped $AUX_MEM python3 -m tools.family_copy --freeze $W/sources.json > $W/freeze.log 2>&1; step freeze end --rc 0; fi
export QSVG_COPY_SOURCES=$PWD/$W/sources.json
# The adopt3 switches are code defaults now; stated here so an exported =0 cannot leak in.
export QSVG_KAFSTROKE=1 QSVG_TOOTHJOINT=1 QSVG_LABELREAL=1 QSVG_PIECECHAIN=1 QSVG_FUSEDHAMZA=1 QSVG_BODYREAL=1
export QSVG_STARVEFIX=0 QSVG_TOOTH=0
M=${QSVG_PIPE_MODEL:-.cache/letters/model_ft17f.pt}   # the model for runs no copy or hand cut owns
[ -f "$M" ] || { echo "FAIL: no model at $M" >&2; exit 1; }
if [ -n "$ROT_FROM" ]; then cp $ROT_FROM $W/rotation_fix.json; cp $ROT_SIZES $W/letter_sizes.norot.json; fi   # hashed into the manifest (copied again below, as before)
CUR_STEP=manifest
python3 tools/pipeline_manifest.py init $W --tag $TAG ${PAGES:+--pages $PAGES} --jobs 1 --model $M \
  --sources-from "${SOURCES:-derived: family_copy --freeze}" --handcuts-from "${HANDCUTS:-$LIVE}" \
  --caller-env $CALLER_ENV --argv "${ARGV[@]}" > /dev/null 2>> $W/manifest.err \
  || echo "WARN: manifest init failed (see $W/manifest.err); the build goes on without one" >&2
rm -f $CALLER_ENV
# md5 of every input a rebuild must match, plus git HEAD and the md5 of the uncommitted tracked diff:
# W/MD5SUMS as text (md5sum -c can check the files) and the same under manifest.json["md5"]
python3 - $W $TAG $M "$DEVICE" > $W/md5.log 2>&1 <<'PY' || echo "WARN: the md5 block could not be written (see $W/md5.log)" >&2
import glob, hashlib, json, os, subprocess, sys
sys.path.insert(0, ".")
W, tag, model, device = sys.argv[1:5]
def md5(p):
    h = hashlib.md5()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()
files = {"model": model, "handcuts_snapshot": W + "/handcuts.jsonl", "sources": W + "/sources.json",
         "names": W + "/names.jsonl", "name_picks": W + "/name_picks.jsonl"}
for t in ("", "-" + tag, "-" + tag + "q", "-" + tag + "p"):
    for n in ("letter_sizes", "letter_heights"):
        p = ".cache/letters/%s%s.pinned.json" % (n, t)
        if os.path.exists(p):
            files["pinned:" + os.path.basename(p)] = p
for n in ("geometry_norms.json", "rotation_fix.json"):
    if os.path.exists(".cache/letters/" + n):
        files["default:" + n] = ".cache/letters/" + n
out = {k: {"path": p, "md5": md5(p)} for k, p in files.items()}
words = os.environ.get("QSVG_WORDS_SVG") or ".cache/words-svg/hafs-kfqc"
svgs = sorted(glob.glob(os.path.join(words, "*.svg")))
h = hashlib.md5()
for f in svgs:
    h.update(("%s %s\n" % (os.path.basename(f), md5(f))).encode())
out["word_build"] = {"dir": words, "files": len(svgs), "md5_of_md5s": h.hexdigest()}
def git(*a):
    return subprocess.run(["git"] + list(a), capture_output=True, text=True, timeout=120).stdout
diff = subprocess.run(["git", "diff", "HEAD", "--no-color", "--no-ext-diff"], capture_output=True, timeout=120).stdout
out["git"] = {"head": git("rev-parse", "HEAD").strip(), "branch": git("rev-parse", "--abbrev-ref", "HEAD").strip(),
              "diff_head_md5": hashlib.md5(diff).hexdigest(), "diff_head_bytes": len(diff),
              "diff_head_stat": (git("diff", "HEAD", "--shortstat").strip() or "clean"),
              "untracked_tools": [l[3:] for l in git("status", "--porcelain", "--untracked-files=all", "--", "tools").splitlines() if l.startswith("??")]}
out["device"] = device
with open(W + "/MD5SUMS", "w", encoding="utf-8") as f:
    for k, v in out.items():
        if isinstance(v, dict) and "md5" in v:
            f.write("%s  %s\n" % (v["md5"], v["path"]))
    f.write("# word build: %d files in %s, md5 of their 'name md5' lines %s\n" % (len(svgs), words, out["word_build"]["md5_of_md5s"]))
    f.write("# git HEAD %s (%s), git diff HEAD md5 %s (%d bytes: %s)\n" % (out["git"]["head"], out["git"]["branch"],
            out["git"]["diff_head_md5"], out["git"]["diff_head_bytes"], out["git"]["diff_head_stat"]))
from tools.pipeline_manifest import Locked
with Locked(W) as m:
    m["md5"] = out
print("md5 block: %d files, word build %d SVGs, HEAD %s, diff md5 %s" % (len(files), len(svgs), out["git"]["head"][:12], out["git"]["diff_head_md5"][:12]))
PY
head -1 $W/md5.log >&2
# freeze skips: every record the copy step withholds, with the reason (reads the frozen sources.json)
QSVG_DEVICE=cpu scoped $AUX_MEM python3 -m tools.family_copy --skips $W/skipped.freeze.json ${PAGES:+--pages $PAGES} \
  --superseded $W/superseded.json > $W/skips.freeze.log 2>&1 \
  || echo "WARN: the freeze skip report failed (see $W/skips.freeze.log); its skips are UNKNOWN" >&2
rm_tables() {   # the arm's MEASURED tables; a *.pinned.json is an input and is never deleted
  local f
  for f in .cache/letters/letter_sizes-$TAG.json .cache/letters/letter_sizes-$TAG.*.json \
           .cache/letters/geometry_norms-$TAG.json .cache/letters/geometry_norms-$TAG.*.json; do
    case $f in *.pinned.json) ;; *) rm -f -- "$f";; esac
  done
}
md5sum tools/*.py $W/handcuts.jsonl > $W/md5.before
# --- workers: one capped process each, its rc and peak RSS logged; a failed worker is found by the pages it left
: > $W/workers.log
cap_for() {   # cap_for <worker name> <first> <last>: the MemoryMax for this worker; the test hook starves one worker once
  local name=$1 a=$2 b=$3 cap=$CUT_MEM kind=${1%%:*} k
  case $kind in emit|reemit|rotemit) cap=$EMIT_MEM;; esac
  if [ -n "$TEST_KILL" ]; then
    for k in ${TEST_KILL//,/ }; do
      if [ "${k%%:*}" = "$kind" ] && [ "${k#*:}" -ge $a ] && [ "${k#*:}" -le $b ] && [ ! -e $W/test_kill.$kind.done ]; then
        touch $W/test_kill.$kind.done; echo "TEST: starving worker $name at 150M (QSVG_PIPE_TEST_KILL=$k) to prove the re-run path" >&2; cap=150M
      fi
    done
  fi
  echo $cap
}
worker() {   # worker <name> <cap> <log> <err> <cmd...>: run cmd capped, append its output, log rc + peak RSS; returns its rc
  local name=$1 cap=$2 log=$3 err=$4 rc=0 t0=$(date +%s) tf rss= secs
  shift 4
  if [ -n "$TIMECMD" ]; then
    tf=$(mktemp)
    scoped $cap $TIMECMD -f "%e %M" -o $tf "$@" >> $log 2>> $err || rc=$?
    rss=$(tail -1 $tf 2>/dev/null | awk '{printf "%d", $2/1024}'); rm -f $tf
  else
    scoped $cap "$@" >> $log 2>> $err || rc=$?
  fi
  secs=$(( $(date +%s) - t0 ))
  printf '%s %-16s cap %-5s rc %3d %6ss peak-rss %s MB\n' "$(date +%T)" "$name" "$cap" $rc $secs "${rss:-?}" >> $W/workers.log
  # 137 = the main process was SIGKILLed (the cap); 143 = the kernel killed its pool child at the cap and
  # systemd then stopped the whole scope with SIGTERM (OOMPolicy=stop; measured 2026-10-21, hp1 cut_q:219)
  [ $rc = 0 ] || echo "WARN: worker $name rc=$rc$([ $rc = 137 ] || [ $rc = 143 ] && echo ' (killed: the memory cap, or a signal)') after ${secs}s; its unfinished pages are re-run" >&2
  return $rc
}
cut_missing() {   # cut_missing <q|p>: every page without a completion line in build_<s>.log or without its record
  local s=$1 p n
  for p in $ALL_PAGES; do
    n=$(printf %03d $p)
    grep -q "^p$n runs" $W/build_$s.log 2>/dev/null && [ -s .cache/letters/cuts-${TAG}$s/$n.json ] || echo $p
  done
}
cut_pass() {   # cut_pass <q|p> <joint-copy gate>: one cut build into cuts-<tag><q|p>, logs build_<q|p>.{log,err}
  local s=$1 gate=$2 c a b round miss p
  # QSVG_JOINTCOPY_TPL2 (family_copy): a second, cap-lifted joint search for a run the capped search leaves
  # without a copy. QSVG_JOINTCOPY_TPL2_PASS=p (default) runs it in the LOOSE pass only, so every run the
  # strict pass copies under the cap keeps its record byte for byte and every copy the second search adds
  # is a loose one, under the revert step; =qp runs it in both passes (dropped-copies, 2026-10-21).
  local tpl2=${QSVG_JOINTCOPY_TPL2:-0}
  case "${QSVG_JOINTCOPY_TPL2_PASS:-p}" in qp|both) ;; *) [ "$s" = p ] || tpl2=0;; esac
  QSVG_LETTERS_TAG=${TAG}$s QSVG_JOINTCOPY_SYM=$gate QSVG_JOINTCOPY_TPL2=$tpl2 step cut_$s start   # the step records the env it runs under
  : > $W/build_$s.log; : > $W/build_$s.err
  for c in "${CHUNKS[@]}"; do
    a=${c% *}; b=${c#* }
    QSVG_LETTERS_TAG=${TAG}$s QSVG_JOINTCOPY_SYM=$gate QSVG_JOINTCOPY_TPL2=$tpl2 worker cut_$s:$a-$b $(cap_for cut_$s:$a-$b $a $b) $W/build_$s.log $W/build_$s.err \
      python3 tools/build_letter_cuts.py $a $b --jobs 1 --model $M || true   # its pages are checked below
  done
  for round in $(seq 1 $RETRIES); do
    miss=$(cut_missing $s | tr '\n' ' ')
    [ -n "$miss" ] || break
    echo "RECUT: cut $s round $round: no completion line or no record for pages: ${miss}-- re-cutting one page per worker" >&2
    echo "RECUT round $round pages $miss" >> $W/build_$s.log
    for p in $miss; do
      QSVG_LETTERS_TAG=${TAG}$s QSVG_JOINTCOPY_SYM=$gate QSVG_JOINTCOPY_TPL2=$tpl2 worker cut_$s:$p $(cap_for cut_$s:$p $p $p) $W/build_$s.log $W/build_$s.err \
        python3 tools/build_letter_cuts.py $p $p --jobs 1 --model $M || true
    done
  done
  miss=$(cut_missing $s | tr '\n' ' ')
  if [ -n "$miss" ]; then echo "FAIL: cut $s: pages still not cut after $RETRIES re-cut rounds: $miss (logs $W/build_$s.*, $W/workers.log)" >&2; step cut_$s end --rc 1; return 1; fi
  step cut_$s end --rc 0
}
CUR_STEP=cut
if [ -n "$SERIAL_CUTS" ]; then
  cut_pass q 0.25
  cut_pass p 0.5
else
  cut_pass q 0.25 & PQ=$!
  cut_pass p 0.5 & PP=$!
  RQ=0; wait $PQ || RQ=$?
  RP=0; wait $PP || RP=$?
  [ $RQ = 0 ] && [ $RP = 0 ] || { echo "FAIL: cut pass q rc=$RQ, p rc=$RP (logs $W/build_q.*, $W/build_p.*)" >&2; exit 1; }
fi
CUR_STEP=merge
step merge start
for p in ${PAGES//,/ }; do  # a subset: merge page by page
  scoped $AUX_MEM python3 tools/merge_loose_joints.py init --strict ${TAG}q --loose ${TAG}p --out $TAG --pages $p > /dev/null
  cat $W/loose.json >> $W/loose.parts; echo >> $W/loose.parts
done
if [ -n "$PAGES" ]; then
  python3 -c "import json,sys; print(json.dumps([x for l in open('$W/loose.parts') if l.strip() for x in json.loads(l)], ensure_ascii=False))" > $W/loose.json
  rm $W/loose.parts
else
  scoped $AUX_MEM python3 tools/merge_loose_joints.py init --strict ${TAG}q --loose ${TAG}p --out $TAG > $W/merge.log 2>&1
fi
step merge end --rc 0
export QSVG_JOINTCOPY_SYM=0.25
score() {
  CUR_STEP=score$1
  step score$1 start
  rm_tables
  export QSVG_LETTERS_TAG=$TAG
  QSVG_DEVICE=cpu scoped $AUX_MEM python3 tools/audit_letter_geometry.py --norms 1 604 --jobs $AUX_JOBS > $W/norms$1.log 2>&1
  QSVG_DEVICE=cpu scoped $AUX_MEM python3 tools/audit_letters.py 1 604 --size-table --jobs $AUX_JOBS > $W/sizes$1.log 2>&1
  QSVG_DEVICE=cpu scoped $AUX_MEM python3 tools/audit_letters.py 1 604 --jobs $AUX_JOBS > $W/audit$1.log 2>&1
  unset QSVG_LETTERS_TAG
  scoped $AUX_MEM python3 tools/scoreboard.py --arm $TAG --jobs $AUX_JOBS > $W/score$1.log 2> $W/score$1.err
  step score$1 end --rc 0
}
emit_missing() {   # emit_missing <log> <page...>: every page without a completion line in <log> or without its svg + notes
  # emit_letters.py writes %03d.svg / %03d.notes.json (as the cut writes %03d.json): the padded name, or every
  # page under 100 reads as missing against a complete build (99 of 604 on adopt11; refuted 2026-10-21, B1)
  local log=$1 p n; shift
  for p in "$@"; do
    n=$(printf %03d $p)
    grep -q "^p$n unsplit-runs" $log 2>/dev/null && [ -s .cache/letters-svg-$TAG/hafs-kfqc/$n.svg ] \
      && [ -s .cache/letters-svg-$TAG/hafs-kfqc/$n.notes.json ] || echo $p
  done
}
emit_one() {   # emit_one <name> <dir> <first> <last>: one capped emit worker over a page range (its own log in <dir>)
  local name=$1 d=$2 a=$3 b=$4
  QSVG_LETTERS_TAG=$TAG worker $name:$a-$b $(cap_for $name:$a-$b $a $b) $d/$a-$b.log $d/$a-$b.err \
    python3 tools/emit_letters.py $a $b --jobs 1 || true
}
emit_ranges() {   # emit_ranges <name> <"a b"...>: the workers, EMIT_PAR at a time; then re-emit every page left incomplete
  local name=$1 d=$W/$1.d r a b running=0 round miss p pages= rs; shift
  [ $# -gt 0 ] || return 0
  rs=("$@")
  rm -rf $d; mkdir -p $d; : > $W/$name.log; : > $W/$name.err
  for r in "${rs[@]}"; do pages="$pages $(seq ${r% *} ${r#* } | tr '\n' ' ')"; done
  for r in "${rs[@]}"; do
    emit_one $name $d ${r% *} ${r#* } &
    running=$((running + 1))
    if [ $running -ge $EMIT_PAR ]; then wait -n || true; running=$((running - 1)); fi
  done
  wait || true
  cat $d/*.log > $W/$name.joined.tmp 2>/dev/null || true
  for round in $(seq 1 $RETRIES); do
    miss=$(emit_missing $W/$name.joined.tmp $pages | tr '\n' ' ')
    [ -n "$miss" ] || break
    echo "REEMIT: $name round $round: no completion line or no output for pages: ${miss}-- re-emitting one page per worker" >&2
    echo "REEMIT round $round pages $miss" >> $d/00-rounds.log
    running=0
    for p in $miss; do
      emit_one $name $d $p $p &
      running=$((running + 1))
      if [ $running -ge $EMIT_PAR ]; then wait -n || true; running=$((running - 1)); fi
    done
    wait || true
    cat $d/*.log > $W/$name.joined.tmp 2>/dev/null || true
  done
  # the logs joined in range order, then the single-page re-emits that were not ranges of their own,
  # then one summary over every worker's TOTAL / COPIES lines (a re-emitted page appends to its own file)
  for r in "${rs[@]}"; do a=${r% *}; b=${r#* }; cat $d/$a-$b.log >> $W/$name.log; cat $d/$a-$b.err >> $W/$name.err; done
  for p in $pages; do
    [ -e $d/$p-$p.log ] || continue
    printf '%s\n' "${rs[@]}" | grep -qx "$p $p" && continue
    cat $d/$p-$p.log >> $W/$name.log; cat $d/$p-$p.err >> $W/$name.err
  done
  [ ! -e $d/00-rounds.log ] || cat $d/00-rounds.log >> $W/$name.log
  awk '/^TOTAL unsplit-runs/ {u += $3; m += $5; n++}
       /^COPIES not drawn as recorded:/ {sub(/^COPIES not drawn as recorded: /, ""); k = split($0, a, ", ");
         for (i = 1; i <= k; i++) {split(a[i], b, " "); c[b[1]] += b[2]; gsub(/[()]/, "", b[3]); cp[b[1]] += b[3]}}
       END {if (n) {printf "JOINED over %d workers: TOTAL unsplit-runs %d mark-notes %d\n", n, u, m;
         printf "JOINED COPIES not drawn as recorded: copy-stale %d (%d pages), copy-unapplied %d (%d pages), copy-unrealised %d (%d pages)\n",
           c["copy-stale"], cp["copy-stale"], c["copy-unapplied"], cp["copy-unapplied"], c["copy-unrealised"], cp["copy-unrealised"]}}' \
       $W/$name.log >> $W/$name.log || true
  rm -f $W/$name.joined.tmp
  miss=$(emit_missing $W/$name.log $pages | tr '\n' ' ')
  if [ -n "$miss" ]; then echo "FAIL: $name: pages still not emitted after $RETRIES re-emit rounds: $miss (logs $d/, $W/workers.log)" >&2; return 1; fi
  rm -rf $d
}
emit_pages() {  # emit_pages <name> <page...>: the single-page emit of each page, EMIT_PAR at a time
  local name=$1 p rs=(); shift
  for p in "$@"; do rs+=("$p $p"); done
  emit_ranges $name "${rs[@]}"
}
export QSVG_ROTFIX=0
CUR_STEP=emit
QSVG_LETTERS_TAG=$TAG step emit start
emit_ranges emit "${ECHUNKS[@]}"
step emit end --rc 0
if [ -n "$REVERT_FROM" ]; then
  CUR_STEP=revert
  scoped $AUX_MEM python3 tools/merge_loose_joints.py revert --strict ${TAG}q --out $TAG --from-list $REVERT_FROM > $W/revert.log 2>&1
else
  score 1
  CUR_STEP=revert
  scoped $AUX_MEM python3 tools/merge_loose_joints.py revert --strict ${TAG}q --out $TAG --scoreboard docs/defects/scoreboard-$TAG.json > $W/revert.log 2>&1
  # Every emit reads the PINNED size table. A measured arm table left on disk would be read first
  # (letter_model._sizes) and make the re-emitted pages a different build from the rest.
  rm_tables
fi
if [ -n "$CARRY_FROM" ]; then
  # 4b. the previous shipped build's copy where this build draws model ink (merge_loose_joints.py `carry`):
  # its pages join pages.txt, so the re-emit below draws them. Default off: without --carry-from nothing runs.
  CUR_STEP=carry
  step carry start
  scoped $AUX_MEM python3 tools/merge_loose_joints.py carry --prev $CARRY_FROM --out $TAG ${PAGES:+--page-list $PAGES} > $W/carry.log 2>&1 \
    || { cat $W/carry.log >&2; echo "FAIL: the carry from $CARRY_FROM failed" >&2; exit 1; }
  head -1 $W/carry.log >&2
  step carry end --rc 0
fi
CUR_STEP=reemit
QSVG_LETTERS_TAG=$TAG step reemit start
emit_pages reemit $(cat $W/pages.txt)
step reemit end --rc 0
# cut skips: every hand record the cut records of this build do not apply (read-only, after the merge and revert)
QSVG_LETTERS_TAG=$TAG QSVG_DEVICE=cpu scoped $AUX_MEM python3 tools/build_letter_cuts.py 1 604 --skips $W/skipped.cut.json ${PAGES:+--skip-pages $PAGES} > $W/skips.cut.log 2>&1 \
  || echo "WARN: the cut skip report failed (see $W/skips.cut.log); its skips are UNKNOWN" >&2
# 5. the rotation plan from this build's own cuts.
# adopt3 re-emitted its rotation pages AFTER scoring the un-rotated build, so those emits read the
# arm's own MEASURED size table (letter_model._sizes reads letter_sizes-<tag>.json before the pinned
# one), not the pinned table every other page used. Measured 2026-10-07: with the pinned table p84,
# p424, p460 differ from adopt3 in mark assignment; with that table they are byte-identical. Kept so
# the build reproduces adopt3; dropping it is a build change to be measured, not a cleanup.
CUR_STEP=rotation_plan
step rotation_plan start
if [ -n "$ROT_FROM" ]; then
  cp $ROT_FROM $W/rotation_fix.json
  cp $ROT_SIZES $W/letter_sizes.norot.json
else
  rm_tables
  QSVG_LETTERS_TAG=$TAG QSVG_DEVICE=cpu scoped $AUX_MEM python3 tools/audit_letters.py 1 604 --size-table --jobs $AUX_JOBS > $W/sizes.norot.log 2>&1
  cp .cache/letters/letter_sizes-$TAG.json $W/letter_sizes.norot.json
  QSVG_LETTERS_TAG=$TAG QSVG_DEVICE=cpu scoped $AUX_MEM python3 tools/audit_rotation.py 1 604 --jobs $ROT_JOBS --json $W/rotation.norot.json > $W/rot.log 2>&1
  python3 - $W >> $W/rot.log 2>&1 <<'PY'
import json, sys
sys.path.insert(0, '.')
import tools.fix_rotation as F
W = sys.argv[1]
F.ROT = W + '/rotation.norot.json'
p = F.plan(2.0)
json.dump({"min_u": 2.0, "runs": p}, open(W + '/rotation_fix.json', 'w'), ensure_ascii=False)
print('plan', len(p), 'pages', len({x['page'] for x in p}), 'hand-adjudicated touched', len(F.check_against_hand(p)[1]))
PY
fi
python3 -c "import json,sys; print(' '.join(str(p) for p in sorted({x['page'] for x in json.load(open('$W/rotation_fix.json'))['runs']})))" > $W/rot_pages.txt
step rotation_plan end --rc 0
export QSVG_ROTFIX=1 QSVG_ROTFIX_PLAN=$PWD/$W/rotation_fix.json
cp $W/letter_sizes.norot.json .cache/letters/letter_sizes-$TAG.json
ROT_RUN=()
for p in $(cat $W/rot_pages.txt); do
  case ",${PAGES}," in ,,|*,$p,*) ROT_RUN+=($p);; esac
done
CUR_STEP=rotemit
QSVG_LETTERS_TAG=$TAG step rotemit start
emit_pages rotemit "${ROT_RUN[@]}"
step rotemit end --rc 0
rm -f .cache/letters/letter_sizes-$TAG.json
if [ -z "$PAGES" ]; then
  score 2
  CUR_STEP=copy_check
  QSVG_LETTERS_TAG=$TAG QSVG_DEVICE=cpu step copy_check start
  QSVG_LETTERS_TAG=$TAG QSVG_DEVICE=cpu scoped $AUX_MEM python3 -W ignore tools/copy_check.py 1 604 --jobs $CHECK_JOBS > $W/check.log 2>&1
  step copy_check end --rc 0
fi
CUR_STEP=finish
md5sum tools/*.py $W/handcuts.jsonl > $W/md5.post
# The build read only the snapshot. It must not have moved; the live file may, and that is said.
[ "$(md5sum $W/handcuts.jsonl | cut -d' ' -f1)" = "$(cat $W/handcuts.md5)" ] || { echo "FAIL: the hand-cut snapshot changed during the run" >&2; exit 1; }
[ "$(md5sum $LIVE | cut -d' ' -f1)" = "$LIVE_MD5" ] || echo "NOTE: $LIVE changed during the run; this build used the snapshot $W/handcuts.jsonl" >&2
python3 tools/pipeline_manifest.py skips $W || echo "WARN: the skip list could not be joined" >&2
python3 tools/pipeline_manifest.py finish $W 2>&1 || echo "WARN: the manifest could not be completed (see $W/manifest.err)" >&2
# the workers, in one line: how many ran, how many were killed or failed, which pages had to be re-run
NW=$(grep -c . $W/workers.log || true); NFAIL=$(grep -vc ' rc   0 ' $W/workers.log || true); NKILL=$(grep -c ' rc 137 \| rc 143 ' $W/workers.log || true)
RERUN=$(grep -h '^RECUT round\|^REEMIT round' $W/build_q.log $W/build_p.log $W/emit.log $W/reemit.log $W/rotemit.log 2>/dev/null | tr '\n' ';' || true)
PEAK=$(awk '{for (i = 1; i <= NF; i++) if ($i == "peak-rss" && $(i+1) + 0 > m) m = $(i+1) + 0} END {print m + 0}' $W/workers.log)
echo "WORKERS: $NW ran, $NFAIL failed ($NKILL killed at the cap), peak RSS $PEAK MB; re-runs: ${RERUN:-none} ($W/workers.log)" | tee -a $W/workers.log >&2
CUR_STEP=
echo done > $W/DONE
