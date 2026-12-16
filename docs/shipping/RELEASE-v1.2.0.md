# quran-svg-elements v1.2.0 — the letter layer

> **Never published, and superseded.** No v1.2.0 was released. The letter layer that shipped
> is a different build with a different source: see `RELEASE-v2.0.0.md`. This file is kept as
> the record of the adopt13y candidate.

> **Released 2026-10-23.** Every figure is from the shipped letter build **adopt13y** and from the
> bundle built from it. The reviewer checked the final random sample by eye on 2026-10-23 (below). Paths under `.cache/reports/` and
> `docs/shipping/SHIPPED-ARTIFACT-…` name notes in the private working set, not files of
> this repository.

## What is new

Until v1.1.2 the smallest addressable unit of a page was the **word**. From v1.2.0 every
word is also divided into its **letters**:

```xml
<g class="word" data-wid="2:6:2" data-w="67" data-uthmani="ٱلَّذِينَ">
 <g class="letter" data-text="ٱ" data-index="0" data-at="0"> … </g>
 <g class="letter" data-text="ل" data-index="1" data-at="1"> … </g>
 <g class="letter" data-text="ذ" data-index="2" data-at="4"> … </g>
 <g class="letter" data-text="ي" data-index="3" data-at="6"> … </g>
 <g class="letter" data-text="ن" data-index="4" data-at="7"> … </g>
</g>
```

- One `<g class="letter">` per letter, in reading order (`data-index`), holding that
  letter's body ink and its own marks. Word-level marks (waqf signs) stay on the word.
- `data-at` links each letter, and each mark, to the character it draws in the word's
  KFGQPC text (the `qpc` field of `index/by-page/NNN.json`).
- Where letters are joined in the artwork, the joined outline is **cut**; each piece is a
  `<path data-cut="1">`.
- `index/pages.json` and `index/by-page/NNN.json` give letter counts per page and per
  word; `VERSION.json` gives the totals and names the letter build.
- `schema_version` is **1.2.0** (it was 1.0.0 through release v1.1.2).

The full specification is `schema/FORMAT.md` §6.9; the limits are §10.10.

## The format, in brief

Settled; the letter build changes counts, not shape.

| element / attribute | where | meaning |
|---|---|---|
| `<g class="letter">` | inside every `<g class="word">` that holds letter ink | one letter: its body ink and its own marks |
| `data-index` | every letter group | position in the word's letter sequence, reading order; unique in the word |
| `data-text` | every letter group | the letter as the `uthmani` spelling writes it (the dagger alef `ٰ` included where the print draws it as a letter) |
| `data-at` | letter groups and mark paths | code-point offset in the word's `qpc` text (`index/by-page/NNN.json`); never stamped on a guess, so a few objects carry none |
| `data-cut="1"` | a body path | a piece the cutter produced from one of the artwork's contours; chord points at six decimals |
| `data-unsplit="1"` | a letter group, rarely | several letters the cutter could not divide, in one group; `data-text` holds all of them, `data-at` all their offsets |
| `data-mark` on a **body** path | two sites | the print draws a hamza and its alif as one outline (p324 `21:28:4`, p341 `22:76:4`): `data-kind="body" data-mark="hamza"` |
| `letters`, `letters_unsplit` | `index/pages.json`, `index/by-page/NNN.json` (page and word), `VERSION.json counts` | the counts |
| `letters` object | `VERSION.json` | `build` (the letter build's tag) and `input_sha256` (digest of the letter pages the bundle was built from) |
| `schema_version` | every JSON file, `VERSION.json` | `1.2.0` |

The production profile carries, on a letter group, `data-index`, `data-text`, `data-at` and
`data-unsplit` only. The dev-only build attributes (`data-run`, `data-src`, `data-conf`,
`data-fused`) are stripped by `tools/bundle_letters.py`; `tools/verify_bundle.py` fails a page
that still carries one. On a letter page there is no `<g class="ligature">`; the shipped
library's `page.profile` tells the profiles apart.

## The numbers

| | v1.1.2 (the GitHub asset) | v1.2.0 |
|---|---:|---:|
| words | 77,432 (its `VERSION.json`; the one-word difference is word-level, see "Also changed") | 77,433 |
| letter groups | — | 332,870 (one per character of the text, a tatweel joined to the letter before it) |
| letters left unsplit | — | 0 |
| multi-letter runs split | — | 89,851 of 89,851 |
| letter offsets (`data-at`) | — | 333,438 |
| cut pieces, `data-cut` | — | 255,629 |
| pages, raw, all 604 | 420.5 MiB (440,943,322 B, from the asset's `tar` listing) | 519.2 MiB (544,435,918 B) |
| pages, brotli / gzip, all 604 | — (the archive carries the raw files only) | 90.0 / 138.3 MiB |
| archive `.tar.gz` | 103.5 MiB (108,534,083 B) | 142.9 MiB (149,885,497 B) |

On adopt11 the letter pages measured +26% raw and +42% brotli against the word pages they
sit on (412.2 MiB raw; 63.2 MiB brotli and 99.0 MiB gzip on the local word bundle of
2026-09-04), and +24% raw against the v1.1.2 asset's pages. The growth is the cut pieces: a
cut piece is a new outline written with absolute coordinates at six decimals, and on 31
sampled letter pages the cut-piece paths were 37.2% of the bytes and the letter group tags
3.9% (`.cache/reports/ship_track_2026-10-20.md` (f)).

## How it was made

Every multi-letter run is cut one of three ways, in this order of preference:

1. **by the reviewer's own hand cut**, where he cut that run — 1,578 runs;
2. **by a copy of one of his cuts** transferred to another drawing of the same letter
   sequence elsewhere in the mushaf, exact on the ink where the drawing is the same and fitted
   where it differs — 75,450 runs by the ink drawn (669 more copies could not be drawn faithfully
   and fell back to the model);
3. **by a learned model** where neither applies — 12,823 runs by the ink drawn (12,154 by
   record, plus the 669 copies that fell back).

Only the hand cuts that were already copy sources in the previous build are copied; the 85 cut
since then draw their own runs only, because the reviewer's eye found their copies
misplacing a joint on runs of a different shape (2026-10-23). Where the exact split on a chord
is refused, the cut is straightened onto a single chord when that keeps every letter's ink,
instead of following the model's pixel staircase.

The model is **`model_ft17f.pt`** (settled: the ft19 candidate trained on his labels alone was
measured against it on 2026-10-21 and lost on every rule, `.cache/reports/model_ab_2026-10-21.md`).
It is a U-Net fine-tuned on 2026-10-06 from the earlier ft14 on four label sources at four
weights: his hand cuts at 10, exact copies of them at 2, labels resolved from the tajweed-font
layers at 1, and reading-order-only labels at 0.2 (`.cache/reports/p3_ft17.md` §1). It is the
last **adopted** model trained with any tajweed-derived label: ft18 and ft18f (2026-10-14)
were trained at the same four weights and not adopted (`.cache/reports/p6_ft18.md` §1), and
the ft19f candidate (2026-10-20), trained on his labels alone, was not admitted. From
2026-10-20 his cuts are the single standard and the tajweed layers are never truth and never
a training label.

The build froze the hand-cut file at 1,577 records (MD5 `91f83608…`; where one run holds several
records the latest wins). adopt11 had frozen 1,069. A build uses only what it froze.

The cuts are `tools/build_letters_pipeline.sh --tag adopt13y --sources
.cache/family_copy/sources-adopt13y.json --carry-from adopt11`, run on the GPU with the model
ft17f and `QSVG_COPYBEST=0 QSVG_BODYREAL2=1 QSVG_STRAIGHT=1 QSVG_SETPICK=1` (recorded in the
manifest's `env_build`); the emitter carries the copy-realisation guard (a geometry change never decides whether a copy is
drawn). It writes `manifest.json` into the arm directory with the SHA-256 of the model,
the hand-cut snapshot and the live file, the copy-source freeze, the name answers, the pinned
size and height tables, the geometry norms, the rotation plan, the word build it cuts
(`words_svg` digest) and the code (`HEAD`, dirty files), so the shipped build can be rebuilt
and compared.

The hand cuts are the standard the build is judged against: the tajweed-font layers and any
other segmentation are never used as truth. Every page is proven, before it can enter the
bundle, to draw exactly the ink of the word-level page: same words, every outline that was
not cut unchanged, every cut piece covering the outline it came from (`tools/bundle_letters.py`,
checked again by `tools/verify_bundle.py --words-ref`).

## How accuracy is measured — and what the number means

A letter is **wrong** when it holds ink of another letter: ink across the joint where the
reviewer's hand would cut. The tolerance is a measured convention: per letter,
`lost_share` > 0.15 of its body ink against his hand-cut record of the run, that is, more
than 0.15 of the ink his record gives the letter is drawn in another letter's colour
(`.cache/letters/wrong_ink_threshold.json`, in the private working set; his own
re-cuts of the same ink sit at a median 0.07, so the threshold is above his self-consistency
floor). It was derived from his 159 blind verdicts on 2026-10-20. Five whole runs he passed
above the line (p152 خلقتنى, p444 يبنى and مستقيم, p91 منين, p422 لمسلمين) are exceptions,
each a run of its own and not a joint family: in four of the five the ink is exchanged
across several joints of the run, so no single-joint tolerance reproduces them
(`.cache/reports/convention_his_only_2026-10-20.md` §B.2, corrected 2026-10-21). They are
still his to decide. Exactly where a joint falls inside the stroke is not judged.

The figure is measured **by the reviewer's eye on a random sample** of runs from the
shipped build — drawn at random, stratified by how the ink was made (his cut / copy / model),
with no automatic judge choosing what he sees (`tools/eye_sample.py`) — and reported with a
95% interval (`tools/eye_estimate.py`):

> **Wrong ink on 4 of 199 sampled runs: about 0.5% of all runs (point estimate 436 of 89,851),
> 95% interval 0.4%–3.8%** (`eye_estimate.py --sheet eye-adopt13v-2026-10-23`, design-weighted,
> Jeffreys). The sample was drawn from adopt13v; the shipped adopt13y adds the copy-realisation guard
> and his cuts of every run that sample and the before/after sheet found wrong (all 34 such checks
> pass, `.cache/reports/reported_cases_adopt13y.json`). Of the 195 he called right, 13 carry a small sliver at a
> م, و or ر joint (counted right at this standard).

For context, the previous build (adopt11) measured about **5% of runs [1.5%, 13%]** at
that standard, and 9% when a sliver at a joint is counted. Every run known to be wrong before
the build — the 39 the blind audit named, the 2 the judge named on adopt11 — was offered for a
hand cut; the build's hand regression is 0 of 1,138 owned runs scored.

**The automatic judges' pass rate is not an accuracy figure.** The build is gated by rule
checks (the "judge"), which pass about 99.9% of runs; measured against the reviewer's own
verdicts, the best judge is right only 28% of the times it says a run is wrong, and it
misses wrong runs it cannot see. Its pass rate says nothing about how many letters are
right, and it is not quoted as accuracy anywhere in this release.

## Known limits

- **Small slivers at some joints.** At joints where the stroke turns into the next letter (و, ر, م, ه,
  teeth), a cut can clip a thin strip of the next letter's start. They are below the wrong-ink line;
  three automatic fixes were measured and rejected (they broke more than they fixed), and the
  reviewer's source cuts are the route that works (as for لله).

- **Seams.** Where a joined outline is cut, the two pieces meet edge to edge. Rendered,
  the anti-aliased pixels on the cut can come out slightly lighter than on the uncut
  outline; the ink is the same (every page is proven against the word page). The letter
  build's own gate renders each letter page against its word page and fails a page whose
  difference is more than a seam (`tools/audit_letters.py`, `pixels` row); on adopt11 it
  failed 0 of 604 pages, and on adopt13y it fails 0 of 604 (`PROOF FAILURES: 0`). If you need a print-exact raster of a whole page, render the v1.1.x word pages.
  *(Decision pending: whether to also ship the word pages.)*
- **2,547 KFGQPC glyphs have no ink in their own word.** This is a word-level limit, not a
  letter one: a neighbouring word holds the letter, so no letter group of the right word
  can hold it. Unchanged by the letter build.
- **p232:** a waqf sign is filed as letter ink (2 words). Word level, open.
- **p526:** 3 words next to the hizb rosette ۞ hold a neighbour's ink; the guard that
  fixes them (`QSVG_HIZBW`) is off. Word level, open.
- **Unlinked objects:** 36 characters of the text have no ink of their own and 31 marks no linked ink; the
  hizb sign ۞ (not part of any word's text) and the sajdah sign stay separate by design. Where the two
  spellings of a word cannot be paired at a character without a guess, no link is stamped.
- **Rebuilding needs private inputs** — see "Reproducing the letters" below.

## Also changed since v1.1.2, at word level

233 of the 604 production word pages differ from v1.1.2's (the word build moved on since
2026-09-04: among others the V4 line lock on p121, `QSVG_V4LOCK`). The letter pages sit on
today's word build, not on v1.1.2's.

**Measured 2026-10-21 (`.cache/reports/reconcile_2026-10-21.md`): the word build of this
branch and the one v1.1.2 was cut from (public `main`, `cc71d7d6`) diverged on 2026-09-08 and
neither has the other's commits.** `tools/assign_words.py` differs by 2,304+/1,407−: 10 commits
on the public side (the Quran.ws terminology standard `063dd858`, `data-qpc` from quran-text
`83040d78`, the open-tanwin gate `993dd0f1`, the v1.1.1 artwork `66fd2c3c`, the welded-mark
extent `26d71e3b`, `audit_marktype` `cc71d7d6`, and 4 more), 5 on this branch (the alef segment
`9efe9fa8`, ى joining `9af24434`, `QSVG_HIZBW` `2a738141`, `QSVG_V4LOCK` `48e532ea`, and the
quran-ws move). The public side's terminology commit renamed the **page vocabulary itself**.
**The bundle carries v1.1.2's names:** `build_bundle.py --vocab public` renames 55 names at bundle
time over every page, index and schema (`tools/vocab_rename.py`, names only; every `d` and every
other value byte-identical), so the shipped files use v1.1.2's vocabulary plus nine names new in
1.2.0. The pipeline itself still writes this branch's names:

| v1.1.2 (`cc71d7d6`) | this branch | where |
|---|---|---|
| `g.ayah-fragment[data-ayah-key]` | `g.ayah[data-aid]` | every ayah run |
| `g.word[data-word-key]` only | `g.word[data-wid][data-w]` | every word (`data-w` was withdrawn publicly 2026-09-08) |
| `data-rasm-uthmani`, `data-rasm-imlai` | `data-uthmani`, `data-imlaei` | word text forms |
| `data-element-id` | `data-eid` | dev profile |
| `data-kind="ayah_mark_ornament" / "header_ink"` | `ayah-marker-ornament` / `header-ink` | page ink |
| `tanwin`, `reading_sign` | `tanween`, `reading-sign` | `data-mark-family` |
| `g.division-mark` + `divisions.json: rubu_al_hizb, division_marks (199)` | `g.hizb-mark` + `divisions.json: rub` | the ۞ layer |
| `index/words.json` fields `word_key, page, line, rasm_uthmani, search` | `wid, w, page, line, uthmani, search` | the search index |
| 15:7 `لَّوْمَا` one group, 77,432 words | two groups, 77,433 | segmentation |

The shipping tools on this branch (`build_bundle.py`, `verify_bundle.py`, `bundle_extract.py`,
`audit_export.py`, the library under `docs/shipping/lib/`) read the pages this branch emits, so
they keep this branch's names; public `main`'s archive name, schema names, licence files and
input check were brought over (2026-10-21), the vocabulary was not — it travels with
`assign_words.py`. **The artwork also differs:** v1.1.2 was built on `quran-svg` `3ff27b46`;
this branch builds on the checkout at `1b427fab7` (CLAUDE.md says `f8ea2002`, 5 commits
earlier; identical on `mushafs/hafs/kfqc`), and between `1b427fab7` and `3ff27b46` all 722
`mushafs/hafs/kfqc/svg` pages change by one line each (the ayah-marker group:
`1b84986f3`, `3ff27b46c`). `VERSION.json` records both commits.

## Compatibility

- **Additive in the index and the schemas relative to the word build this branch ships**
  (new fields only). **Not additive relative to v1.1.2's pages and indexes** until the word
  build is reconciled. The names are v1.1.2's (renamed at bundle time); what still differs is
  the word build and the artwork pin listed above (126 open-tanwin strokes, 6 banner paths, the
  15:7 split, the ayah-marker rings). Abdullah's decision (2026-10-22): ship on this word build and
  artwork, and catch up with v1.1.2's in v1.2.1.
- **In the page, the word's children moved one level down.** A word's paths are now inside
  its letter groups. Selectors that use descendant matching (`g.word path`,
  `g.word [data-mark]`) keep working; a selector that expects paths as **direct children**
  of the word (`g.word > path`) now finds only the word-level marks. *(Decision for
  Abdullah: by the semver contract in SHIPPED-ARTIFACT §5.5 this reads as minor — nothing
  removed or renamed — but it moves elements; 1.2.0 or 2.0.0.)*
- **More body paths.** A cut outline becomes two or more `<path data-cut="1">`, so a count
  of `data-kind="body"` paths per word goes up.
- **Two marks become body paths.** At the two sites where the print draws a hamza and its
  alif as one outline (p324 `21:28:4`, p341 `22:76:4`), the letter page files that path as
  the alif's body, `data-kind="body" data-mark="hamza"`, where the word page has
  `data-kind="mark" data-mark="hamza"`; same `d`. Count marks by `[data-mark]`, not by
  `[data-kind="mark"]`, if the two must agree (FORMAT §6.9).
- **Telling the profiles apart.** A letter page has no `<g class="ligature">` in either
  profile; test for `path[data-eid]` (dev only). The shipped library's `page.profile` does
  both tests.

## Verifying a download

The release assets are named as in v1.1.2: `quran-svg-elements-hafs-kfgqpc.tar.gz` and its
`.sha256`, unpacking to `quran-svg-elements-hafs-kfgqpc/` (renamed from `quran-svg-…` in
v1.0.1 because `quran-ws/quran-svg` is a different product).

```sh
tar xzf quran-svg-elements-hafs-kfgqpc.tar.gz
cd quran-svg-elements-hafs-kfgqpc && sha256sum -c CHECKSUMS.txt        # every file
python3 tools/verify_bundle.py quran-svg-elements-hafs-kfgqpc --full    # from the source repo:
   # advertised files present, checksums, JSON Schema, pre-compressed copies round-trip,
   # every page cross-referenced with its index, the letter layer (every word with letter ink
   # holds a letter group, no loose body path, production attribute set only, every data-at
   # inside its word's qpc and unique, counts agree across sidecars / pages.json / VERSION.json)
python3 tools/verify_bundle.py quran-svg-elements-hafs-kfgqpc --full --words-ref <production word pages>
   # also proves each letter page's ink against the word page of the same build
python3 tools/audit_export.py 1 604 --pages quran-svg-elements-hafs-kfgqpc/pages
   # the export shape: one marker per ayah, viewBox 0 0 345 550, data-kind on every path,
   # no <path transform>, three-decimal movetos, production attributes only, letter rows
```

The release carries the archive and its `.sha256` beside it; `VERSION.json` names the letter
build (`letters.build`) and the digest of the letter pages it was built from
(`letters.input_sha256`), `build_date`, and the artwork and pipeline commits.

## Reproducing the letters

**The code is public.** On the public branch, after this release's publish: the pipeline
`tools/build_letters_pipeline.sh` and the 54 modules in its import closure, measured by
walking every `import` from the modules the script runs plus the bundle tools
(`.cache/reports/publish-gap_2026-10-21.md` §2; every one imports cleanly from the public
tree alone):

- the cut and the emit: `build_letter_cuts`, `emit_letters`, `family_copy`, `letter_model`,
  `build_letter_labels`, `letters_lib`, `letter_chain`, `letter_skeleton`, `island_pass`,
  `path_split`, `tajweed_lib`, `dk_lib`, `cut_sheet`, `export_run_svgs`,
  `build_letter_variants_page`, `valleys`, `copy_check`, `merge_loose_joints`,
  `fix_rotation`, `audit_rotation`, `quarantine_sources`, `pipeline_manifest`;
- the gates: `scoreboard`, `scoreboard_drawn` (+ `tests/test_scoreboard_drawn`),
  `audit_letters`, `audit_letter_geometry`, `audit_letter_pieces`, `audit_letter_splits`,
  `audit_glyph_link`, `fix_stacked`, `exp_audit_vs_truth`, `exp_family_copy`,
  `exp_transfer`, `cand_bench`, `gpu_chords`, `partition_sheet`, `score_models_heldout`,
  `score_against_hand`;
- the word build the letters sit on: `assign_words`, `emit_pages`, `add_line_structure`,
  `page`, `svg_lines`, `split_line_elements`, `markshape`, `quran_meta`;
- the bundle: `build_bundle`, `bundle_extract`, `bundle_geom`, `bundle_letters`,
  `audit_export`, `verify_bundle`;
- the accuracy instrument: `eye_sample`, `eye_estimate`, and `judge_v4`.

**The inputs are not all public.** The reviewer's hand cuts
(`docs/defects/letters_hand_cuts.jsonl`), his name answers
(`docs/defects/volunteers/names.jsonl`, `name_picks.jsonl`), his verdicts, the trained model
(`.cache/letters/model_ft17f.pt`), the pinned size and height tables, the geometry norms, the
rotation plan and the copy-source freeze (`.cache/family_copy/sources-adopt13v.json`) live in the
private working set. Whether to publish them is an open decision; until then the letter layer
can be **checked** (every page's ink is proven against the word pages, every link checked
against the text) but not **rebuilt** from public sources alone, and the gate modules import
but cannot score without those files.
