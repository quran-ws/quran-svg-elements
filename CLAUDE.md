# Working on this repo

Semantic decomposition of the KFGQPC Madani mushaf: every page SVG broken into
ayah → word → ligature → element → labelled mark, pixel-identical to the
original artwork. **The artwork is the KFGQPC V4 1441H print.** NOT the V2
1421H print, and NOT the edition DigitalKhatt's layout DB models — those are a
different printing, and reading them as the same cost 118 pages of silent line
drift — measured 2026-08-31, see `docs/EDITION-1441-FINDING.md`. When a text source
or reference disagrees with the ink, the 1441H print is what the ink IS; judge
sources against it, not it against sources (the waqf and iqlab notation
differences in this file all trace to that edition).

**Start here:** `docs/PROCESS.md` is the working loop. This file is the state
of play and the things that will waste your time if you do not know them.

---

## Where the work stands

### Letter splitting, 2026-10-05/07: the target, the build, the gate

**The target is Abdullah's** (2026-10-05): 100% coverage, and accuracy means **wrong ink only** — no
letter holds another letter's ink; exact joint position is not judged. The judge is **the audit
rules**; hand and eye verification come later. Spec: `docs/superpowers/specs/2026-10-05-letter-split-100-design.md`.

**The shipped letter build is `adopt11` since 2026-10-17** (adopt9 2026-10-16, adopt8 2026-10-14, adopt5 2026-10-13, adopt4 2026-10-08, adopt3 2026-10-07, adopt1 2026-10-06 before it):
model **`model_ft17f.pt`**, `QSVG_MISFILED` (adopt4), `QSVG_KAFSTROKE`, `QSVG_TOOTHJOINT`, `QSVG_LABELREAL`,
`QSVG_PIECECHAIN`, `QSVG_FUSEDHAMZA`, `QSVG_BODYREAL` default ON (with adopt1's `QSVG_COV`/`FAMCOPY`/`SKELCOPY`/
`JOINTCOPY`; `=0` turns each off), and a rotation plan built from the build's OWN cuts. Reproduced by
**`tools/build_letters_pipeline.sh --tag <t> --sources .cache/family_copy/sources-adopt11.json`** (GPU, `--jobs 1`;
today's script also wants `--handcuts .cache/letters/merge-adopt11/handcuts.jsonl`, md5 4a251201, 1,069 records, or it
snapshots the LIVE file of 1,562, and `--device cuda`),
NOT by a plain `build_letter_cuts.py` + `emit_letters.py`: the hand-cut snapshot and copy-source freeze, the loose-joint
merge and revert, and the rotation plan are pipeline steps. Numbers: `.cache/reports/adopt11.md`. Backup and rollback:
`.cache/reports/adopt11_swap_done.md`. State: `docs/LETTERS-STATE.md`. **adopt11 = adopt9's code, model, switches and
quarantine map (adopt6's 7 pairs) on 1,069 hand cuts** (1,051 before): 16 new records (the cut-v4 head, p131 كذ | بت, p121
5:83:5-7, p90 لمستضعفين), 2 nine-letter cuts the ingest had skipped (p94, p175) and 6 renames from his check list. adopt10
(the same on the 1,067 before the renames) was built and superseded, not swapped. The quarantine rule re-measured on adopt9
names 2 more pairs (p68 ثو text, p521 عيو skeleton); NOT applied, an arm of its own.

**Word partition fix under the letter build, `QSVG_V4LOCK` (default ON 2026-10-15; `=0` turns it off; reported.json
item 60).** p121 5:83:4-7 each held a neighbour's ink: the width hill-climb in `assign_page`
(`_hillclimb(mode="width")`) moved 5:83:6 ٱلرَّسُولِ from line 14 up to line 13, against the V4 line table, so line 13's
last ink was cut three ways and تَرَىٰٓ took all of ٱلرَّسُولِ. p121 is a QCF-drift page (quran.com stops at 5:82), so
its word lists come from a width guess and the climb scored scrambled advances. Started at `dfa112b3` (2026-08-31,
strip ۞); the v1.1.2 release is right. The switch skips any climb move that puts a word off its V4 line, only when
the line table in use is `v4_lines.json`. Census: emitted line ≠ V4 on **1 of 77,433** words before, 0 after; by ink
area against MushafDatabase, **9 words on 3 pages** are ours: p121 ×4 (this cause, fixed), p526 ×3 (the ۞ guard,
`QSVG_HIZBW`, off in the code, on in `tools/build_release.sh`), p232 ×2 (a waqf sign filed as letter ink; fixed 2026-11-21 by `QSVG_SIGNPIECE`, default on). Word build: 601 of 604 pages byte-identical, 121/131/543
change (ink moves on p121 only; 131/543 regroup ligatures). Letter build re-cut on those 3 pages with adopt8's inputs:
judge v3 182 → **179**, 10-rule 5,459 → **5,456**, dot-side 15, hand regression 0 of 653. Report:
`.cache/reports/wordfix_p121.md`; backup `~/Documents/quran-svg-backups/2026-10-15-v4lock/`. `tools/audit_width.py`
parses again on this branch (main's `21f66000` repair came in with the 2026-10-21 reconcile merge).

**Built and NOT adopted:** **adopt7** (2026-10-14) = adopt8 with ft18f as the model. ft18f confounded it: 12 pages
worse under v3 by more than +1, and 27 of the 28 new v3 flags on them are real wrong ink. Same hand cuts, same
freeze, same code: the model is the whole difference, v3 275 → 182. **arb1** (2026-10-13) picks an arm per word
by v3 (ft18 on 73,533 words): v3 145, but in-sample by construction, 45 pages worse than adopt6 under the 10-rule
set, and **not reproducible**: `build_letters_pipeline.sh` cannot rebuild it, because it splices the arms'
emitted SVGs (`.cache/reports/arb1.md`).

**The gate is `python3 tools/scoreboard.py`.** It quotes two judges. The fixed 10-rule judge (`JUDGE_RULES`:
dot-side, mark-orphan, swallowed, reversal, size, nodes, letters:size, pieces, chain, starved), each
admitted at ≤ 3 false alarms on his 344 correct cuts and recall ≥ 1 (`.cache/reports/p5_judge.md`).
**Judge v3** (2026-10-08): dot-side, size, letters:size, chain, starved — the rules kept at ≥ 0.5
precision on his 70 eye verdicts (`cut_verdicts.jsonl`); 0 false alarms on 409 correct cuts.
| adopt11, 2026-10-17 (adopt9 in brackets) | |
|---|---|
| runs split | **89,851 of 89,851** (89,851) |
| owned: his cut / copy / model | **1,493 / 76,127 / 12,231** (1,475 / 75,936 / 12,440) |
| judge flags, 10-rule | **4,978 runs** = 94.46% pass (4,999); fa 46/645 on the 653 snapshot (47/646) |
| judge flags, v3 | **120 runs** = 99.87% pass (142); fa 6/645 on the 653 snapshot (7/646), 35/1,053 on the live 1,069 (in-sample) |
| v3 by provenance | his 38, **model 26**, text 30, joint 14, skeleton 10, partial 2 (his 42, model 41) |
| tier A / tier A+B | **1,185 / 2,242** (1,198 / 2,255) |
| dot-side (proof) | **5** (15): 10 cleared, 0 new; the renamed records' copies fixed swapped ب/ع and ي/ح pairs |
| chain / starved | **8 / 8** (10 / 12) |
| size / letters:size / reversal | **73 / 74 / 308** (95 / 88 / 297): reversal is the row that rises |
| letters proof count / ink / pixels | **0 / 0 / 0** (0 / 0 / 0) |
| hand regression | 653: 1, **p505 يح**, the snapshot predates his rename (an artefact); live: **p219 ننجيك**, **p413 يحزنك** (the extras filing in `align_runs`), + p303 تبع on the [chain] truth only (below); 1 no-run, p131 كذبت |
| pages under v3 | 25 better, **0 worse by more than +1** |
| pages under the 10-rule set | 105 better, **6 worse by more than +1**; all 13 new flags eye-checked, **0 real**. New real wrong ink, both v3-flagged ft17f model fallbacks after the joint vote moved: **p197 9:67:11 يقبضو** and **p301 18:70:5 تسلنى**, at the head of the cut list (`cut-v4/order.json`) |

**p303 18:85:1 تبع: his answer is the record, the chain rule disagrees.** He renamed it (2d798f98): ت = tooth, ع = body.
The chain rule names it the other way, so the freeze calls it `chain-relabelled` (no longer a copy source) and v3 fires
`chain` on his own cut. Its old names had made p297 تبع wrong; p297 now copies p259 بيع and is right. Either the record
or the rule is wrong; not decided.
**A record saved as one run is silently skipped once the word build splits that run** (p131 كذبت: now cut again as كذ |
بت, the old record stays `no-run`). Open fix, not built: the cut step and the freeze should say so out loud.

**Two findings that reverse earlier text:**
- **The cut page named pieces rightmost-first.** In a ل or tooth over a ح-body the first two names
  came out swapped. Abdullah confirmed 2026-10-05: "the tall stroke is ل". The "374 لح + 143 لج
  transposed pairs", `fix_stacked`'s refutation and "the rules misfire on his correct stacked cuts"
  all measured that artefact (`docs/defects/stacked_pairs_2026-09-23.md` is marked). The page now names
  along the chain of shared cut edges; 27 runs renamed (`.cache/reports/rename.md`).
- **The earlier `famcopy` arm never applied copies to the ink**: the emitter re-derived labels from
  the model, so 97 of 131 disagreeing copies shipped the model's ownership. Fixed in phase 2
  (`.cache/reports/p2_copy.md` §0); every figure from that arm is void.

### 2026-10-20: the first random-sample accuracy figure, and a reviewed program

**Accuracy is now measured, not inferred from the judge.** A blind eye audit (`.cache/reports/eye_audit_adopt11.md`,
data `.cache/eye_audit/`, sheets `~/Documents/quran-svg-backups/2026-10-20-eye-audit/`): 624 runs drawn at random,
stratified by the ink that was DRAWN, three Opus judges per sheet, majority verdict, calibrated on 120 nohand348 runs
with IoU truth (sensitivity **63% [51, 73]**, specificity **98%**; every "wrong" count is a floor).

| stratum | sampled | wrong | population |
|---|---|---|---|
| his cuts | 50 | 0 | 1,493 |
| copies text / joint / skeleton | 150 / 120 / 80 | 0 / 0 / 0 | 75,425 |
| **model fallback** | 150 | **4** (2.7%) | 12,231 |
| unrealised copy = model ink | 60 | 1 | 688 |
| joint-partial | 14 | 1 | 14 |

The agents' own figure was 0.4-0.6% of runs. **Then Abdullah judged 159 of the same sheets blind the same afternoon
(`.cache/reports/eye_calibration_2026-10-20.md`, verdicts `docs/defects/volunteers/eye_calibration.jsonl`) and the
agents turned out lenient: 95% precise when they say wrong (37 of 39), but on 48 random runs they called right he found
wrong ink on 2 by the protocol's standard (a sliver at a joint does not count), 4 counting slivers, 6 counting the small
ۥ/ۦ/alif drawn in the ه's colour (not a cut defect, reported.json 61). Re-estimated with his verdicts: wrong ink on about
5% of runs [1.5%, 13%] on the protocol standard, 9% counting slivers**, and the misses are in the COPIES (p449 لصلحين text,
p580 ثقيلا model, p505 شى text, p171 ثنتا skeleton), where the agents' 0 of 350 said nothing. The agents are a
pre-screen, not an estimator; his eye on a random judge-free sample is the only estimator. **Unsettled, his call: does a
sliver taken across a joint count as wrong ink?** The target says joint position is not judged; his verdicts count it.
**Judge v3 by eye: 28% precise overall, 85% on model ink (22 of 26), 2 of 31 on copies, 3 of 38 on his cuts; dot-side
"proof" 2 of 5 real.** "99.87% pass" is a judge pass rate and must not be quoted as accuracy. The audit named **39 wrong
runs**; 5 were on the cut list, the **34 new ones went to the head of `docs/defects/cut-v4/order.json` (393 -> 427,
commit 6927dacb) and he cut them the same day**.

**The six-lens review** (`.cache/reports/letters_review_2026-10-20.md`, 49 of 57 findings survived three refuters each)
ranks the program: (1) provenance rows must read the DRAWN ink (the 688 unrealised copies are model ink: model-ink v3
is 49, not 26; scoreboard.py:219); (2) he cuts the 36 open runs; (3) a standing estimator with his calibration of the
judges and a bigger copy sample; (4) an emit arm that realises the copy on the 688 unrealised runs instead of the
silent model fallback (`copy_realise_probe.md`: the best attempt beats the model on 583 of 688; `COPY_DRAWN=0.9` is the
bar); (5) `_realise_by_body` for two letters on a detached body (p219, p413); (6) the 191 adopt11 reach picks
(`cover_picks_adopt11.json`: 29 / 191 / 748 cuts for 90 / 95 / 99%, all model runs, لك first); (7) adopt12; then
leave-one-out with the joint template cap lifted, a cold-copy model gate before ft19, judge v4 admitted on the sample,
and a reproducibility manifest before any 7-hour build. His decisions are listed at the end of that report.

**Two sessions died running this** (2026-10-19 crash, 2026-10-20 OOM kill at 14:00 with two 16-agent workflows and four
emitter probes running). Workflow journals resume across sessions when the `subagents/workflows/<run>` directory is
copied into the new session; run one workflow at a time on this machine.

### 2026-10-20 16:40: his cuts are the single standard; the 24-hour ship push

Abdullah: **"use mine and not tajweed at all"** — his cuts are the one convention. The tajweed (QUL V4)
layers are never truth and never a training label again; they may only flag a disagreement for a second
look. Wrong ink = ink across HIS joint beyond a per-letter tolerance derived from his 159 blind verdicts
(a sliver counts when it is not "too little"). The push to production is planned in
`docs/superpowers/plans/2026-10-20-ship-letters-24h.md` (team, timeline, acceptance); the push to the public
repo waits for his eye on the final random sample. Reach cuts: he cut 31 of the 191 picks (`cut-v5`), 20 more
offered (`cut-v6`); hand records 1,557.

### 2026-10-22: adopt12 rejected by his eye; adopt13 = adopt12 + three copy-step fixes, under test

**His eye on the 37 runs that blocked adopt12** (`docs/defects/volunteers/adopt12_failures_eye.jsonl`, LEFT adopt11 /
RIGHT adopt12): adopt12 wrong **31**, both 2, adopt11 wrong 2, neither 2 (the agents had named 13). adopt11 stays
shipped. It also settles ـعر/ـغر/ـقر: **the ر keeps its head**; a copy giving it to ع/ق is wrong ink. The faults are in
the COPY step, not his records (`.cache/reports/dropped-copies_2026-10-21.md`, `jaal-source_2026-10-21.md`,
`ain-ra-slivers_2026-10-21.md`, `net-effect-judges_2026-10-22.md`): the joint template cap (`JOINT_TPL = 12`) dropped
159 joint copies once 70 new records crowded the span list; text copies squeezed below sx ~0.87 run a strip of one
letter up its neighbour (جعل, سخر, نجعل); p498 لعز (kashida ع) and p574 لقر copies take the ر's head. adopt13 =
adopt12's inputs + `QSVG_JOINTCOPY_TPL2=48 QSVG_JOINTCOPY_TPL2_PASS=p` + `.cache/family_copy/sources-adopt13.json`
(5 more quarantine entries). Proof: `.cache/letters/adopt13-proof.sh` on 68 pages, c13p vs a13p. Not adopted:
`QSVG_COPY_SXMIN` (re-decides 42% of copies), `QSVG_COPY_WHOLE` (no census yet), `QSVG_REVERT_RULES=v3` (own arm).
Backlog and plan: `docs/superpowers/plans/2026-10-22-backlog.md`.

### 2026-10-21: phase B decided adopt12, which is building (launched 16:38:16, transient unit `adopt12-build`)

`MODEL=ft17f COPYBEST=0 BODYREAL2=1 QUAR=rederive DROP_P596=1`, hand records **1,562**; detail and the ADOPT12 PENDING
table: `docs/LETTERS-STATE.md` 2026-10-21. ft19f.cand rejected (v3 5 → 25 of 1,849 model-ink runs); COPYBEST=0 refuted
(10-rule +135, v3 +14; higher bars INFERRED to fail, emit-arms §A.4); duplicate records: the latest wins (cut, emit,
freeze took the FIRST, the snapshot the LAST). Wrong ink by HIS eye on 48 random judged-right sheets: 2/48 → 5.2% [1.5%,
13.3%] of 89,851 runs, 4/48 → 9.3% with slivers; his six finds the agents passed: no hand record, no live cut list
(cut-v4/v5/v6; p449 sat uncut on cut-v3), reported.json 62. **Heavy jobs in a `systemd-run --user --scope -p
MemoryMax=…` scope, one at a time; long jobs in transient units** (a subagent's background job dies with it).

> **The convention, 2026-10-20 (Abdullah): his hand cuts are the single standard, and "wrong ink" has a number.** The
> tajweed (QUL V4) layers are never truth and never training labels; they put no cut into adopt11 (0 of 165,759 cuts,
> every run `mode: model`, `cut_run_record` returns before the branch) and reach the ink only through `model_ft17f`'s
> training, which ft19 replaces [ft19f.cand was rejected 2026-10-21; ft17f stays]. A letter holds wrong ink when more
> than **0.15 of its ink, by his record, is drawn in another letter's colour** (one exchange, two faces: the neighbour
> took > 0.15 of it; per-letter IoU < 0.78 says the same on his 159 blind verdicts). Measured on 95 his-record runs: 57
> of 57 of his "wrong", 33 of 38 of his "right", and the band 0.092-0.190 is empty; a tolerance in page units across the
> joint does not reproduce him, a share does. The five misses are five whole runs (خلقتنى, يبنى, منين, مستقيم, لمسلمين)
> whose drawing disagrees with his record at several joints at once, up to 0.63, that his eye passed (two he has marked
> "both-fine"); all five are controls selected by that very disagreement, and on the 41 unselected pool runs the rule is
> 34 of 34 and 7 of 7. Those runs' joints and whether a sliver under 0.15 counts are his to settle on the 26-run pick
> sheet (`convention_his_only_2026-10-20.md` §B.6), not to argue; no family exception is applied. His own repeatability
> is the floor: two of his cuts of the same ink disagree by a median 0.07 and by over 0.15 on about one pair in four
> (§B.7), so 0.15 sits above his median self-disagreement and near its p75-p80. Marks are not in this number (dots are
> the dot-side proof row); the small ۥ/ۦ/alif in the last letter's colour is reported.json 61, not wrong ink. The
> threshold and the floor live in `.cache/letters/wrong_ink_threshold.json`. (§C of that report, quoted.)
### The rest of this section

**Two checkouts, and it matters which one is meant.** This one is the PRIVATE working set —
everything hand-written, including the 695 paths that must never be published. Its `origin` is
`quran-ws/quran-svg-elements`, which is **public**: the remote branches are the stripped,
published versions and this clone's branches are ahead of them with the private material. Never
push (see "Public and private" below). The page artwork is a separate clone of `quran-ws/quran-svg` pinned at
`f8ea2002`, living in a sibling worktree that `QSVG_ROOT` points at; its ~722 modified
SVGs are the per-line structure, which is derived output regenerated by one command and
is never committed anywhere.

| | pinned baseline | now |
|---|---|---|
| Flagged words (mark audit) | 559 | **61** |
| Interval-audit flags | 172 | **45** |
| Pages clean (marks+intervals) | 276 | **536** of 604 |
| Pages clean incl. mark-TYPE audit | — | **461** of 604 (119 marktype flags) |
| Words emitted as two `<g class="word">` | 1158 | **0** |
| Bench | SCORE 77, no failures, pixelfail 0 | SCORE 148 over 21 pages (p600 juz-30 noise joins the aggregate), no failures, pixelfail 0 |

**"Clean" is always relative to the audits that exist** (Abdullah, 2026-08-26,
after budget-neutral thefts and the R7 family were found living on "clean"
pages). Most marktype flags are the R7 family, whose CORRECT fix (letter
restoration through the label table — the proposed rename was REFUTED, see
reported.json item 24) is partly applied; re-measure the 108 figure after the
family settles. Quote BOTH clean numbers, always say which criterion, and when
a new audit dimension lands, re-state the table under it rather than letting
the old figure stand as truth.

Baseline numbers are re-measured with the current audits (`.cache/sweeps/base2`); the
old figures in this table were taken with a pause budget that has since been corrected,
so they are not comparable to today's. Current sweep: `.cache/sweeps/jaa-full`
(2026-08-28 overnight: taxonomy phases 1+2 complete + audit_taxonomy gate;
items 36-38 fixed at cause — dot-family marks emit as ONE path, the كُلࣱّ
stack yields its damma back, and the shape table outranks position at a late
reconciliation pass. marks 84, intervals 62, clean 520, bench 104/19 pages,
all 604 pixel-identical, taxonomy audit green.) Previous: `.cache/sweeps/slashx2`
(marks 101, intervals 62, clean 510, bench 99 over 17 pages. The evening's
passes: QSVG_HDRGUARD header-ink eviction, QSVG_PAUSEDOTS, and the
QSVG_SLASHX exchange completion inside the orphan pass — a floating leg is
geometric proof, the reciprocal is budget-forced, and the exchange is
accepted only when EVERY touched word snaps to exact budget; a true mutual
exchange is count-neutral, so counts can only veto, never approve. p586
هو/بقول is the founding case and a bench case; 29 crossings remain for the
vertical-discriminator iteration).

**Pixel identity became a proven, gated invariant 2026-08-27** after Abdullah
caught displaced/duplicated marks by eye on p17 (a قلى drawn twice, once
displaced). Four emitter defects, all pre-dating the session: cross-path
emission without frame compensation, fully-drained source paths re-emitted
verbatim, wordless header lines appended twice, and `_cl`'s memo key
colliding on identical basmalah lines (p604 lines 6/11 got line 2's cached
atoms). All fixed at cause in `rewrite()`/`_cl`; `tools/audit_pixels.py` now
proves every page two ways — contour-multiset conservation (nothing added or
removed, catches pixel-invisible same-position duplicates) and raster diff
vs the artwork (nothing moved; tol 24/255, seam allowance 10 px inside a
measured empty band: touching-contour AA seams are 1-3 px, the smallest real
defect was 100+). The emitted SVG also wraps header ink in
`<g class="surah-name"|"basmalah" data-surah="N">` driven by the DK layout
DB's line_type (QSVG_HDR).

Two figures need context. **Bench** now covers 12 pages (143 and 222 were added as
iqlab cases); on the previous 10-page set the score is still 76, and the +3 is one
pre-existing budget flag on the added pages. **Intervals rose 106 → 138 while mark
flags FELL** because the iqlab fix names previously-anonymous tanween+م ink: the
interval audit only examines named marks, so tightly-kerned word-final iqlab pairs it
had always ignored became visible (mark budgets on every affected page are clean —
p414, p63, p490 — the ownership did not change, its visibility did). Verify a few by
eye before treating them as regressions.

### Against MushafDatabase, on evidence outside both decompositions

`tools/score_both.py` scores BOTH sides against QCF advance widths, the Arabic joining
rules and the text. Re-measured 2026-08-28 over 77,422 words (DK keying): width>1.5x
ours 1211 vs theirs 1210, width>2x ours 150 vs theirs 147, dots EQUAL, piece surplus
ours 1 — statistically even on every axis (docs/defects/score_both.json). The table
below is the older 77,331-word run kept for history:

| | ours | theirs | |
|---|---|---|---|
| more pieces than the spelling allows | **0** | 0 | EQUAL |
| dot count disagrees with the text | **0** | 0 | EQUAL |
| width off by more than 2x | **140** | 141 | ours better |
| width off by more than 1.5x | 1196 | 1193 | 3 words behind |

Equal or better on three of the four. Do not quote the adjudicator's OURS/THEIRS counts
as an accuracy comparison — it only examines disagreements, so it cannot say anything
about the 88% of words where the two agree.

**The last three width words are not worth chasing.** `score_both.py --out` now dumps
every word where only one side is past 1.5x: nineteen of them, eleven ours and eight
theirs. Eight sit within 0.002 of log(1.5) — a knife edge, not a defect. The six real
ones (`وَمَآ` p546, `يَدَهُۥ` p164, `فَوْقَ` p129, `قَالُوا۟` p549, `بَعْدِهِۦ` p71,
`يَحْزُنكَ` p413) are all the same thing: a word-BOUNDARY placed a dozen units off, so
the word draws half its share and its neighbour draws more. All six are adjudicated OURS
on WIDTH ALONE, and 108 of the 159 OURS verdicts are. Acting on that is the move this
project already measured and rejected — see `QSVG_WDECIDE`, off by default because the
width prior carrying a body move "buys nothing, breaks words visibly".

Line placement agrees with an independent decomposition
(MushafDatabase) on **67,761 of 67,765** comparable words — 99.994%.

---

## The GPU is the build (2026-09-17)

`QSVG_DEVICE` now defaults to **cuda**; `QSVG_DEVICE=cpu` forces it off. The whole mushaf
emits in **135.6s against 523.4s on CPU (3.86x, 20 workers)**, and two GPU runs are
byte-identical.

The GPU build is NOT the CPU build: **230 of 604 pages differ, 730 elements of ~1.7M
(0.04%)** — near-tied argmax flips, exactly what `pick_device` predicted. It was adopted on
measurement, not on speed: `audit_pixels` 0 failures, `audit_export` all zero, `audit_glyph_link`
identical to the unit on all seven rows, bench SCORE 137 / no failures / pixelfail 0 under both,
and `audit_letter_geometry` (per-arm norms) **better or equal on every row** — dot-side, the
proof row, 154 vs 156; mark-orphan 6,719 vs 6,727; reversal 1,014 vs 1,020; size 1,617 vs 1,618;
nodes 3,735 vs 3,739.

On a CPU-only machine the emitter still works and produces the OTHER build. Run
`tools/gpu_check.py` there rather than assuming the two agree.

## Run these before believing anything

```bash
export QSVG_ROOT=$HOME/Dev/github.com/quran-ws/quran-svg-work   # bench, audit_export and audit_pixels
                                            # crash without it (measured 2026-10-07)
python3 scratchpad/bench.py                 # ~2 min. Any FAILURE or pixelfail > 0 blocks.
python3 tools/scoreboard.py                 # the LETTER gate: coverage, the fixed 10-rule judge,
                                            # hand regression. Unset QSVG_ROOT for letter tools.
python3 scratchpad/cmp_pages.py 350 418     # the pages a change was aimed at
python3 scratchpad/full_sweep.py 1 604      # ~25 min, writes one JSON per page
python3 scratchpad/cmp_full.py <sweep-dir>  # against the pinned baseline
python3 tools/audit_export.py 1 604         # ~1 min. Export shape; every count must be 0.
python3 tools/audit_glyph_link.py 1 604 --jobs 32   # ~2 min. Every KFGQPC character linked to its ink.
python3 tools/audit_letter_geometry.py 1 604 --jobs 32  # ~3 min. dot-side must be 0; the rest is a queue.
python3 tools/audit_pixels.py 1 604 32      # ~10 min. FAILURES must be 0 after anything touching rewrite().
                                            # needs QSVG_ROOT=<artwork clone>; do NOT set it for
                                            # emit_letters, which reads its caches from this root.
python3 tools/partition_sheet.py --report   # what he judged about WHERE the cuts go
python3 tools/assign_sheet.py --report      # what he judged about WHICH PIECE is which letter
```

An A/B that touches what a letter IS must isolate each arm with `QSVG_LETTERS_TAG`, or it scores
one build against the other's family norms and invents a regression (measured 2026-09-16: a size
prior read 148 → 229 that way and 179 → 181 honestly).

**Two things that LOOK pixel-free and are not** (measured 2026-09-04): collapsing
an exact in-place duplicate contour (p1/p2's doubled ornaments darken their
anti-aliased rim by up to 57/255 — keep both, tag the copy `data-duplicate`), and
trusting a "same ink" argument without the raster. The frame normalisation of
p1/p2 (viewBox offset folded into the page matrix) IS pixel-free; the raster diff
said so, not the argument.

Accept only if the total falls, **no page worsens by more than +1**, pixelfail
is 0, and no bench case fails. The pinned "before" build is
`tools/_pipeline_baseline.py` — keep it, every comparison is against it.

After anything touching the artwork or the line cut, also run
`tools/audit_split.py` (must stay 0), `tools/audit_lines.py`, and
`tools/verify_render.py` (largest single-pixel alpha change must not grow).

---

## The audits, and what each one can and cannot see

| tool | sees | blind to |
|---|---|---|
| `scratchpad/audit_marks.py` | mark counts vs the text, dots, ligature surplus, reading order | anything that leaves counts balanced |
| `tools/audit_intervals.py` | a mark sitting in another word's exclusive territory | defects where the body partition is wrong |
| `tools/audit_width.py` | a word the wrong SIZE for its share of the line | a word that swaps one letter for another |
| `tools/audit_crossline.py` | ink held by a word but drawn in another line's territory | — |
| `tools/audit_reference.py` | disagreement with an outside decomposition | words the two sources split differently (~12%) |
| `tools/audit_lines.py` | a contour tagged to a line it is not drawn in | — |
| `tools/audit_marksize.py` | a mark the wrong SIZE for what it is called, both tails | a mark of the right size in the wrong place |
| `tools/audit_strayink.py` | a mark a line's width from its own word, horizontally | anything within 40u |
| `tools/audit_crossband.py` | a mark drawn in another line's band | anything within 10u of the band |
| `tools/audit_bodyless.py` | a word holding no letter ink at all | a word holding SOME of its letters |
| `tools/audit_ligatures.py` | whether each `<g class="ligature">` holds the ink its `data-text` names | whether the CUT itself is right |
| `tools/score_both.py` | how we compare to MushafDatabase on outside evidence | anything both get wrong |
| `tools/score_confidence.py` | ALL of the above in one pass, combined into a per-mark/word/page P(defect): proof-class violations (empty bands, arithmetic) ⇒ CERTAIN, soft priors noisy-OR'd ⇒ HIGH/REVIEW. Ranked output `docs/defects/confidence.html`, per-page JSON `.cache/confidence/pages/` | anything every input metric is blind to; line placement only via `--ref` |
| `tools/text_source.py` | which published text this print was set from | — |
| `tools/audit_pixels.py` | ink added/removed (contour conservation) or moved (raster vs artwork), all 604 pages | AA seams under 10 px; semantic mis-labels |
| `tools/audit_export.py` | the export SHAPE a consumer's converter measured (2026-09-04): one marker per ayah with id, viewBox `0 0 345 550` everywhere, `data-kind` on every path, no `<path transform>`, three-decimal movetos, production word groups carrying `data-wid` + `data-uthmani` only. Six properties, every page, production profile | anything about the ink itself |
| `tools/audit_glyph_link.py` | whether every KFGQPC character has ink and every piece of ink has a character — the project's stated goal, made testable. Five checks, both directions (see `docs/GLYPH-LINK.md`) | whether a link is RIGHT; it reads the offsets the emitter wrote |
| `tools/partition_sheet.py` | asks Abdullah WHERE a run's letters part: real chords, clickable, turnable. `--report` gives candidate recall and how far his cuts sit from ours, split by whether the audits flag the run | whether a cut is owed at all — that is the assign sheet's question |
| `tools/assign_sheet.py` | asks WHICH PIECE belongs to which letter, or whether a piece must be cut because it serves two. `--report` gives the share of runs parted by assignment alone | where a cut should fall once one is owed |
| `tools/valleys.py` | joint candidates as minima of the ink's mass profile, counted by the text. `--recall` reports the LIFT over a sham joint, `--oracle` the best compatible assignment | it over-generates 6.7x; the count constrains, it does not choose |
| `tools/audit_letter_geometry.py` | the six defects Abdullah can see in a letter at a glance, made countable: dots on the side their letter forbids (PROOF), a mark whose own letter is not the nearest one in its word (COMPARATIVE), and three family-relative priors — reading order reversed for a letter pair, a letter too small for what it is, a path whose node count is unlike its family. `--agree N` ranks by how many checks fire on one word | whether a prior is a defect; only the dot side is decided rather than ranked |

`tools/audit_split.py` is named above in older notes but **does not exist in the repo**.
`audit_lines.py` and `verify_render.py` do.

**The trap that cost the most:** for most of the session every gate counted
marks per word. A word can lose a letter, or shrink to 19% of its width, with
perfectly correct mark counts. `أَن` on p555 and `وَٱلزَّانِيَةُ` on p350 were
both visibly broken while the score was clean. `audit_width.py` exists because
of that and must be part of the gate.

---

## What worked

- **Text-driven recovery of glyphs the classifier reads as letters.** A waqf
  sign, an iqlab meem ۢ, the small waw ۥ and small ya ۦ are letter shapes drawn
  small and clear of the line. Nothing in the ink says "mark"; the spelling
  does. Take the COUNT from the text and the POSITION from the ink. Biggest
  single win of the session: pause 457 → 200, dots 255 → 148.
- **Two signals agreeing.** A transfer between neighbouring words is made only
  where the text budget says a transfer is owed AND the ink says which mark and
  confirms direction. Neither alone is safe.
- **Fixing the layer that is actually wrong.** Words landing in the wrong line
  looked like a line-cutting bug; the cut was fine and the emitter was wrong.
  Sending every element of a word to the wrapper holding most of its ink took
  split words from 1158 to 0 with pixelfail 0.
- **An outside opinion.** MushafDatabase found real defects nothing internal
  could see, and confirmed 99.994% agreement on line placement.
- **Measuring a quantity mushaf-wide before writing any rule about it.** Where the
  distribution has an EMPTY BAND, the outlier is a proof and needs no second signal —
  the same standing as `segment_word()`'s piece count. Three paid off in one session:

  | quantity | the empty band | what it caught |
  |---|---|---|
  | mark to its own word's letters, horizontally | nothing at all between 40u and 150u | 17 marks a full line width from their word |
  | mark outside its word's line band, vertically | 4,203 within 10u, then 26 in 10-15u | the p591 exchange, once the guard tested position instead of the `line` tag |
  | drawn AREA per mark family | for most families p99 EQUALS the median | 9 letters read as marks, 11 degenerate contours counted as dots |

  Write the histogram into the code comment: it is what justifies the threshold, and the
  first thing to recheck when the corrector misbehaves. Put the threshold inside the
  band, not at its edge.
- **Reading the emitted SVG, not just the audit.** Abdullah found the p591 exchange by
  reading `data-eid`/`data-kind` in the output. Three audits called that line clean.

## What did not work — do not retry these

- **Driving repairs from the interval audit.** It finds defects counting cannot
  see, but using it to move marks moved the audit 36 → 40. It is a detector,
  not a corrector: the intervals come from the very partition being corrected.
- **Letting the width prior carry a body move.** Now OFF by default
  (`QSVG_WDECIDE=0`). Over 604 pages it changes wrong-sized words by five —
  noise — while fixing `أَوْ` on p350 by taking 16u from `وَٱلزَّانِيَةُ`, and
  fixing `إِلَىٰ` on p574 by robbing `أَرْسَلْنَآ`. Buys nothing, breaks words
  visibly.
- **Moving fatha/kasra between words.** They are one stroke named later from
  position and budget, so carrying one across a boundary re-opens that decision
  for both words. Both the neighbour transfer and the cross-line repair now
  skip the slash families. Ignoring this cost +2 on p508, p526, p446, p576.
- **Reading a bare recall or coverage figure as evidence.** Two collapsed in one day. A
  candidate set that over-generates 6.7x has ~97% "recall" at 1u by density alone — quote the
  lift over a sham target. And piece COUNTS say nothing about which letter owns which piece, so
  "n pieces for n letters" proves nothing about whether a cut is owed; the pigeonhole argument
  built on it was refuted by ten of Abdullah's answers in twenty minutes.
- **Widening a rule he confirmed on a narrow class.** He validated reading-order piece→letter on
  33 interlocked runs; applying it wherever pieces ≥ letters made the gate's size row uniformly
  worse. His answer covers the runs he saw, not the ones that resemble them.
- **Nearest-word for ink in a gap.** The small waw of ـهُۥ always sits nearer
  the NEXT word. Direction beats distance, or ~2000 suffixes lose their ۥ.

---

## Shape labels: three things that cannot be chosen from a drawing

`.cache/marks/labels.json` maps a shape signature to one label applied
mushaf-wide, so a wrong entry costs hundreds of flags at once.

1. **Composites** (`fatha+hamza`, `damma+shadda`). NOT mistakes — one outline
   carries two marks and the audit splits the label on `+`. Collapsing
   `fatha+hamza` to `hamza` deleted a fatha everywhere: 991 → 1601 flags,
   hamza +763. `apply_labels.py` now refuses without `--force`.
2. **Derived families.** fatha/kasra/fathatan/kasratan are ONE stroke; the name
   comes from position (`_POS_SWAP`) and proximity (two side by side = tanween).
   Same for damma/dammatan. Asking a reviewer to choose is a question with no
   answer — 161 of the first sheet's 187 words were this artefact.
3. **hamza vs letter-hamza.** Identical ink. `letter-hamza` is grouped with
   `letter`/`letter-part` everywhere and is never counted; `hamza` is a
   diacritic that is. One entry changed from `letter-hamza` to `hamza` cost
   ~+527 flags mushaf-wide.
4. **Iqlab is ONE haraka + small meem in this print, not tanween + meem.**
   uthmani writes `ٌ`+`ۢ`; the KFGQPC text and the INK have a single stroke plus
   a small م (the high `ۢ` a separate glyph, the low `ۭ` often fused). Every
   pass that assumes a tanween is a stroke PAIR, and every budget read from
   uthmani, is exposed at iqlab positions — full site survey in
   `docs/defects/iqlab_notation.md`. The 12 CERTAIN ligature-surplus words are
   `assign_words.py:4917` exiting early ("already named") before rescuing the
   meem, which stays counted as a letter piece.

**Always measure a label change.** `scratchpad/label_bisect.py` applies
confirmed labels one at a time against an 11-page sample and keeps only those
that do not make things worse — it found the one bad entry out of 18.

---

## Traps in `tools/assign_words.py`

- **The fatha/kasra slash-renaming pass exists TWICE**, hundreds of lines
  apart. Fixing one has no observable effect. Patch both.
- **`ROOT` comes from `__file__`.** A pipeline snapshot copied outside `tools/`
  silently resolves to the wrong data root and produces plausible-but-wrong
  output (p350 reported 1 flag instead of 18). Keep snapshots in `tools/`.
- **`QSVG_TRACE=<x1>[,<x1>…]`** prints every `_omove` hand-off of the ink
  starting at that x, with the calling line number. `_omove` is the single
  choke point for ~20 movers — this traces any wrongly-owned piece to the pass
  that took it.
- **Many passes move speculatively then undo.** `A -> B` immediately followed
  by `B -> A` is a trial, not a bug. Read the line numbers.
- **Body-less words never enter `wrec`** (`if not bods: continue`) — and that
  is exactly the word whose letter has gone missing. Build cross-word checks
  from `assignment`, not `wrec`.
- **Never name a script `bisect.py`** — it shadows the stdlib module `urllib`
  imports.
- **Moving a mark between words is not enough — it must land in the right LIGATURE.**
  A word is emitted as one `<g class="ligature">` per piece the joining rules allow, and
  appending to `at[0]` puts the mark in the word's FIRST group whatever it is drawn over.
  Every older mover goes through `_omove`, which picks the nearest atom; four passes
  added in one session did not, and p591's kasra landed in `data-text="وا"` at the far
  end of the word from the hamza it sits under. Use `put_in_ligature()`.
- **`segment_word()`'s cut and the emitted groups can disagree** — 2,455 words emit a
  different number of groups than the rules allow. Anything that pairs group *i* with
  segment *i* is meaningless for those words; check the counts match first, or you
  manufacture defects (343 of them, in the first run of `audit_ligatures.py`).

Env switches for A/B: `QSVG_WDECIDE` (width carries a body move, default off),
`QSVG_NB` (neighbour transfer), `QSVG_SUP` (superscript recovery),
`QSVG_HZA`/`QSVG_HZB` (hamza demote/promote), `QSVG_PIPE` (which build an audit
loads), `QSVG_OUT` (sweep output dir).

Newer passes, all on by default, all late in `assign_page` and all measured:

| switch | what it does | scope |
|---|---|---|
| `QSVG_ORPHAN` | a mark sitting on no letter of its own word goes to the neighbour it sits over, a line at a time | 178 marks |
| `QSVG_STRAY` | a mark 60u+ clear of its word's ink goes to the word on its own line that it is drawn on | 17 marks |
| `QSVG_SUFFIX` | the `ۥ`/`ۦ` of a pronominal suffix left as a LETTER becomes a mark | 10 elements |
| `QSVG_NULLMARK` | a degenerate contour (area < 0.5, draws nothing) stops being counted as a mark | 11 elements |
| `QSVG_RENAME` | re-derive every slash name before planning — **off, measured worse** | — |
| `QSVG_ODBG` | print every orphan-pass proposal and the accept/reject decision | debug |
| `QSVG_ASSIGN` | where a run's ink is already in as many pieces as it has letters, hand each piece to a letter instead of cutting — **off, see below** | ~half of runs |

`QSVG_ASSIGN` is built, pixel-identical by construction (it moves contour text between `<path>`
elements and never cuts a curve; pages 1-12, 0 failures) and **not adopted**. Measured cleanly
with per-arm norms over pages 1-60: every prior within ±6 except the gate's `size` row, which
rises 215 → 267, uniformly, +2 to +4 on page after page with not one page improving. A per-arm
size table moves its medians with the build, so a uniform rise means the SPREAD widened — a
letter handed a whole piece the cutter would have divided grows while its neighbour shrinks. The
reading-order 1:1 mapping holds on the 33 interlocked runs he checked but not as widely as the
emitter applies it. The open question is which runs it is safe on; his 96 answers are the only
evidence, so check the firing condition against them one at a time rather than widening it by
argument.

---

## `data-line` serves two layers — do not conflate them

- **The artwork** holds ONE compound `<path>` per line. Contours that overlap
  must stay in the same path or `evenodd` cancellation breaks.
  `add_line_structure.assign()` protects this.
- **The decomposed output** writes each element as its own `<path>`, and every
  path in the whole mushaf is `fill="#231f20"`. Same-colour coverage
  composites order-independently, so elements can be regrouped there with zero
  pixel change.

Fix word/line grouping in `rewrite()`, never in the artwork cut.

---

## The KFGQPC link — the goal, and how close it is

Abdullah restated the goal 2026-09-14: **"our goal is simply to map the KFGQPC Word text to
the SVG, so every glyph or text element is linked to its exact visual shape"**, with the
criterion **"each non zero width in the word should has in ink"** and **"you need to match
KFGQPC character-for-character"**.

That is not the same as finishing the cutter. The decomposition is cut on the **uthmani**
spelling and the goal is stated on the **KFGQPC** one, and they are different strings — one
word in six decomposes to a different letter sequence, and `ٱلۡأٓخِرِ` is 9 code points where
`ٱلْـَٔاخِرِ` is 11. Nothing in the output could say which character a piece of ink drew.

It can now: **`data-at`**, the offset in the word's `data-qpc`, on every `<g class="letter">`
and every `<path data-kind="mark">` that can be placed without guessing. Measured over all
604 pages with `tools/audit_glyph_link.py`:

| | count | |
|---|---|---|
| KFGQPC glyphs (characters that stand on the line) | 328,183 | |
| — with no ink at all | **2,547** | 0.78% — almost all words the letter pipeline skips whole |
| — linked, but drawn as a mark object | 2,178 | 0.66% — the small waw/ya and the hamza seat |
| — linked, but sharing a group with neighbours | **51** | 0.02% (was 57,108 before the 2026-09-15 full cut) |
| marks the text writes | 299,578 | |
| — unlinked | **2,054** | 0.69% |
| ink objects with no character | **3,128** | of ~1,000,000 |

**The change is provably additive**: the emitted SVG is byte-identical to the previous build
once `data-at` is stripped (checked on p3, p200, p500).

Three things are now ASKED rather than tabulated, and each caught a real error in the table it
replaced — full account in **`docs/GLYPH-LINK.md`**:

- **What is a glyph** — the text shaped with the Printing Complex's own Hafs font
  (`tools/build_glyph_map.py`). Of the 78 code points that ever appear alone in a cluster,
  **not one is ever both** advancing and combining. Do NOT use the raw `hmtx` advance for
  this: it is the isolated glyph's width, and the sukun circle measures 1,442 units there and
  0 once shaped.
- **What joins what** — the same font, probed. A bare `ء` is non-joining (the old table never
  said so, and reading it straight predicts two runs for `ءَامَنَ` where the ink draws three,
  241 words); `ى` is dual-joining. A join needs BOTH sides, and only the left was ever asked.
- **What each mark is called** — `tools/build_mark_label_map.py`. KFGQPC writes U+06E1 for a
  sukun and U+0652 for the silent circle where uthmani writes U+0652 and U+06DF, so the
  uthmani table calls 3,841 circles `sukun`. The text gives the FAMILY (pair the two spellings
  of the same word), the ink SPLITS it (co-occurrence, read only where it is clean).

**Never stamp an offset on a guess.** A wrong offset claims a link to the wrong shape, which is
the one thing this mapping exists to be right about; an unstamped object is an honest gap the
audit counts.

---

## Where to pick up

### The evening of 2026-09-16 — a human adjudicated the cutter, and two of my claims died

**The n−1 assumption in this file is wrong.** A run is NOT always parted by n−1 chords. Abdullah
answered 174 cuts and 96 piece-assignments by hand and the rule that came out is sharp:

> **A cut is owed if and only if the run's connected pieces are FEWER than its letters.**
> 34 of 34 runs with pieces ≥ letters owed none; 8 of 8 with pieces < letters owed one.

**The class shares below were WITHDRAWN 2026-09-19 and the corrected census is
`tools/piece_census.py` → `docs/defects/piece_census.json`.** His rule above is untouched;
what failed is the piece count the class frequencies were composed from.

| | runs | share |
|---|---|---|
| **contours ≥ letters** — assignment alone can part it | 7,772 | **8.7%** |
| **solids ≥ letters** — no ink has to be crossed | 1,177 | 1.3% |
| **solids < letters** — a cut across ink IS owed | 88,166 | **98.7%** |

Measured from the artwork's own compound paths over all 604 pages, 89,343 multi-letter runs —
the same universe as the 89,340 below, so the denominators agree. The withdrawn table read
20.2% plain / 25.9% interlocked / 30.4% counts differ / 23.5% single, giving **49.5% parted by
assignment alone**; on the same runs it is **8.7%**, and the claim that **58,144 cuts split
letters the artwork had already drawn whole** does not survive with it.

**Why it moved.** Two different things were both called a piece, and the raster that counted
them was wrong. `letters_lib.raster` XORs its polygons — it is an evenodd mask for ONE path's
rings — so a union built across several letters punches a hole wherever two overlap and invents
separations. That measurement read anywhere from 10.3% to 66.2% depending on the raster
resolution and the structuring element; the recorded 49.5% sits in the middle of that span. Built
as an OR of per-letter masks it is identical at z = 4, 8, 16 and 32 under both structuring
elements. **Any run-piece measurement must publish that stability check** — `piece_census.stability()`
is it.

*A CONTOUR is a closed subpath: two letters drawn as separate contours that merely OVERLAP can be
parted by handing one contour to each, cutting no curve (this is what `QSVG_ASSIGN` does). A SOLID
is a connected region of filled ink: parting one means cutting across ink. A cut is owed only when
solids < letters; assignment suffices whenever contours ≥ letters.*

Stated uncertainty: contours are attributed to a run by bounding-box containment, and 1.4% of runs
come out with fewer contours than solids, which is impossible and means they lose a contour at the
edge. That biases the contour share DOWN, so 8.7% is a floor. It does not reach 49.5% doubled.

**What this changes.** Almost every cut is owed, so accuracy is now entirely about WHERE a cut
lands, not whether it should exist. `QSVG_ASSIGN` was built for a case believed to be half the
mushaf and is valid on 8.7% of it — which is the likeliest reason adopting it broadly made the
gate's size row uniformly worse. And the remaining error is cut SELECTION, not candidate
generation — see the lifted gate below.

**Interlocking is not ambiguity.** Overlapping x-ranges are how the script is written. He
corrected the presumed reading-order assignment **0 times out of 33**.

**The standing ground truth, and it outranks every prior in this file:**

| | |
|---|---|
| `docs/defects/partition_verdicts.jsonl` | 174 cuts he chose, with the angle he turned each to |
| `docs/defects/assign_verdicts.jsonl` | 96 runs, every piece painted with the letter that owns it |
| `docs/defects/letters_hand_cuts.jsonl` | 312 older records; the 15 for كا/لا/كلا/حكا use `assign`/`regions`, not `cuts`, and that was the clue |

**Where his cuts and ours differ:** within 1u on **86.5% of audit-clean runs** against 71.0% of
flagged ones. The build is right where nothing flags it and wrong where the audits point.

**The gate that stopped the next phase was misread, and is LIFTED (2026-09-19).** It said an
acceptable cut was in the candidate set for every joint on only **65.7%** of runs, so
generation had to be fixed before any scorer. The line computes `len(picked) == joints` —
whether he picked as many cuts as the BUILD says the run has joints — so a run where he marked
fewer joints than we wanted reads as a generation failure. All 26 of the "some but not all" runs
are exactly that (−1 on 22 of them), on runs offering 14 candidates each.

**What those 26 mean is NOT known**, and an earlier version of this note asserted one reading.
Three are possible and the sheet could not tell them apart: fewer cuts are owed; he was unsure
about the rest; or **our cut at that joint is already right**. The `complete` flag that would
have separated the first two is `None` on all 91 pick runs — it was never recorded. The third
had no button at all until 2026-09-19, when Abdullah asked "WHAT IF CURRENT SPLIT IS CORRECT AND
ALL NUMBERS ARE WRONG" and then "WHAT IF SOME OF HOURS ARE CORRECT AND SOME ARE NOT". The sheet
now offers our own cut as a choice **per joint**, so both are sayable; until those answers come
back, the 26 are unusable as evidence for anything.

Measured geometrically over the 174 cuts he did mark, against a sham joint drawn from the
candidates' own span and held 2u clear of every real joint (20 shams per cut — at 0.1u a
one-for-one draw read 29x and 144x on two seeds of the same data):

| tol | his cuts | sham | lift |
|---|---|---|---|
| 0.1u | 82.8% | 1.8% | ~46x |
| 0.25u | 89.1% | 7.1% | ~13x |
| 0.5u | 98.3% | 20.2% | ~4.8x |
| 1.0u | **100.0%** | 50.6% | 2.0x |

For every joint he judged, the answer was in the candidate set. Genuine generation failure is
the **8.1%** he marked `none-at-all`. **So the segment scorer IS the next phase.**

**And the answer is now in: OUR OWN CUT IS THE BEST DEFAULT THERE IS.** Asked on 64 runs /
130 joints drawn to be maximally unfavourable to it — every run where the build agrees with no
candidate at all — he **kept our cut on 99 joints (76.2%)**, chose a generated candidate on 22
(16.9%) and placed a cut of his own on 9 (6.9%). Per run: 37 all ours, **21 MIXED** (some of
ours right, some not), 2 none.

Measured against those answers: our cut as it is **77.7% within 0.5u, median 0.00u**; snapped
to the nearest candidate **23.8%** and 1.43u. **Three times worse. `QSVG_SNAP` stays off.**

An earlier reading of 37.5% → 69.9% in favour of snapping was **the instrument**: it used the
91 runs on which the sheet could not offer our own cut, so he was obliged to pick a candidate.
Conditioning on "he picked a candidate" and concluding "candidates beat ours" is circular —
the fourth retraction of that shape here, after the density recall, the pigeonhole proof and
the missing size table. **Before believing a comparison, check the losing option was on the
ballot.**

So a scorer's job is to **beat the build** and fire only on the ~23% where ours is wrong; one
that chose among necks everywhere would lose. And 6.9% of joints needed a cut no generator
produced — those nine now carry his own placed geometry, the first evidence of where
`all_necks` cannot reach. The angle claim recorded here fails too — candidates come out at
a median **20.0°** off vertical against his 19.6°, not 33°, and he rotated 56 of 176 cuts (32%),
not 92%. It is the BUILD's choice that is skewed: median **13.0°**, with **13.5%** past 45°
where only 4.0% of his are. `tools/partition_sheet.py --report` now prints the geometric recall
with its sham baseline underneath the old line.

### Two retractions from the same day — read these before trusting a big number here

Both were arithmetic over ~89,000 runs, both looked like proofs, both were measuring the
instrument rather than the artwork. Full account in `docs/LETTER-CUTTING-BRIEF.md` §13.

1. **"97% of joints have a candidate within 1u."** Nearly chance. The candidate set
   over-generates 6.7× and its members sit ~1.3u apart. **Quote the LIFT against a sham joint**
   — a random x in the same run, 2u clear of any real joint: 75% vs 31% at 0.25u, 97% vs 72% at
   1u. `valleys.py --recall` now computes the sham baseline itself so the bare number cannot be
   quoted alone.
2. **"20,198 cuts are provably unowed."** Withdrawn. The criterion was n letters, n pieces,
   disjoint x-ranges, then pigeonhole — but two components with disjoint x-ranges need not be one
   letter each: one can carry ink from both letters while the other is a detached part of one.
   Ten of his runs meet the criterion and he cut through the ink on all ten. **Piece counts say
   nothing about the piece-to-letter mapping.** `tools/audit_pieces.py` is kept unused carrying
   the retraction.

**And the measurement trap that produced a third false result:** an A/B scored against
`geometry_norms.json` / `letter_sizes.json` built from the *other* arm read 148 → 229 on the size
prior; rebuilt per arm with `QSVG_LETTERS_TAG` it reads 179 → 181. **Always isolate an arm with
`QSVG_LETTERS_TAG` so it gets its own norms** — it tags `CUTS_DIR`, `LETTERS_SVG`, `letter_sizes`
and `geometry_norms` together (symlink `cuts-<tag>` → `cuts`, which no arm changes).

**And the trap on the other side of the same switch (2026-09-19).** Tagging an arm that has no
pinned size table of its own USED to give it no calibration at all: `_sizes()` tried
`letter_sizes-<tag>.pinned.json` then `letter_sizes-<tag>.json` and then set the table to `{}`,
with no fallback to the untagged one. `expected_areas` then falls back to equal shares and
`repair_starved` divides every shared region differently — so the arm is not isolated, it is a
different build. Measured: an arm with no table of its own differs from the same code untagged
on 6 of 230 letters on p200, and over 604 pages reads **+844 geometry flags** (size +141, nodes
+331, mark-orphan +367) purely from losing the calibration. Copy the pinned table in and the
same code reproduces the shipped build exactly, **0 of 230**.

`_sizes()` now falls back to the untagged pinned table and names the arm on stderr, the way
`_heights()` always has. **The signature to watch for is a uniform rise in the `size` row, page
after page, with none improving** — which is word for word how `QSVG_ASSIGN`'s rejection is
recorded above (215 → 267). Every arm on disk has a size table today, so the fault is not
visibly present in any of them, but whether each existed at emit time cannot be established
now. **Re-measure `QSVG_ASSIGN` before treating its rejection as settled.**


### Marks were matched through the air, not along the line (2026-09-19)

Abdullah found it by eye on p199 **يَتَوَلَّوۡاْ**: four fathas, each drawn over the letter
beside its own — a clean three-way rotation. `audit_letter_geometry` had already named it
(*"fatha sits 6.1u from ت but 0.0u from و"*) and nothing had ever acted on it.

**The cause was the scoring.** `assign_marks` gave a mark to the letter nearest in TWO
dimensions. A haraka is drawn above its letter or below it, so the vertical gap is set by the
mark's own stacking and says nothing about whose it is — and it actively misleads, because a
mark sitting high above its own letter can measure nearer to a neighbour whose body reaches
further up.

Four rules, all his, each measured on its own against a control emitted from the same code
with the switches off:

| rule | worth |
|---|---|
| match on the **x axis**, not 2D (`QSVG_MARKX`) | **−1,558** |
| break ties by distance to the letter's **middle** | **−1,007** |
| assign **right-to-left**, HARAKAT ONLY (`QSVG_MARKORDER`) | **−587** |
| order by each mark's **right edge** | 0 today — 0 disagreements in 84,675 families; kept because it is right by construction, not by the coincidence that same-family marks share a width |

The tiebreak matters more than it looks: the x gap alone SATURATES. Arabic letters overlap in
x constantly, so one mark scores 0 against three of them at once and the sort fell through to
the letter index.

**Applying the right-to-left rule to DOTS is wrong and the proof row says so** — dot-side
95 → 137. A ت *is* the letter with two dots above: its dots are identity, not position, so
re-pairing them along the line is the very defect `dot-side` exists to catch. Harakat are the
opposite — a fatha has no owner except by position.

| | control | after |
|---|---|---|
| dot-side — PROOF | 139 | **95** |
| mark-orphan | 6,417 | **3,309** |
| reversal / size / nodes / ragged | 711 / 1,666 / 3,861 / 2,402 | **unchanged to the unit** |
| **total** | **15,196** | **12,044 (−3,152)** |

590 pages better, 1 worse by exactly +1, and the multiset of every path's `d` is **identical
on all 604 pages** — provably label-only.

**And it closed a blind spot.** p199 خَيۡرٗا scored ZERO flags in both builds while Abdullah
could see its cut was wrong; after the fix it flags `ragged`. The missing detector was never
missing — the mis-assignment was hiding it.

**`mark-orphan` changed meaning, and this is the part to build on.** Before, an orphan meant
the matcher slipped: only 12% of those words carried a cut-shaped flag. Now that the
assignment is forced by x and reading order, **62% do** — so a surviving orphan accuses the
LETTER, which is Abdullah's own rule (*"if the letter body disagrees the issue is with the
letter"*). The **812 words accused by the mark alone**, with letters clean to every other
check, are a queue no other detector produces. It is a ranked queue and not a proof: the gap
distribution is smooth, and 1,481 of the 3,309 rows are dots, where "another letter is nearer"
is weaker evidence than for a haraka.

**One trap this exposed, which invalidates any A/B run against the shipped cache:** the
emitter runs the model, so the worker count changes batching and flips near-tied argmax
decisions. Re-emitting the control with NO change at all differs from the shipped cache on
**39 pages**. Both arms must be emitted now, with the same `--jobs`.

### The rotation fix was a no-op for three days (2026-09-18)

`QSVG_ROTFIX` is default-on and this file said "426 runs fixed". It was applying to **none** of
them: `rotation-fixed` appeared **0 times across all 604 pages**.

The plan in `.cache/letters/rotation_fix.json` was POSITIONAL -- a permutation over "the inked
letters of this run" -- so the emitter could only apply it by checking the run still held the
same NUMBER of inked letters. That is a real staleness guard and it was right to have. But the
count stopped matching: letters like the dagger alef of طُغۡيَٰنِهِمۡ now emit as their own
group, so a 6-entry plan met a 7-group run and was skipped. Silently, every time.

**A plan that names what it moves cannot go stale in silence.** Each plan now carries `li`, the
`data-index` of every group it permutes, carried out of `audit_rotation`. A named index that has
gone is a visible mismatch; a count that no longer matches was an invisible no-op.

Measured on all 604 pages, with per-arm norms: **426 of 426 rotations apply**, geometry flags
**13,252 → 12,812 (-440)**, dot-side (the PROOF row) **154 → 139**, reversal -314, mark-orphan
-276, and **exactly 0 change outside the 426 runs it touches**. `nodes` +117 and `size` +48 are
the cutting defect underneath, which reordering cannot fix and never could. glyph-link is
identical on every row, bench SCORE 137 with no failures and pixelfail 0, and the change is
proved label-only: the multiset of every path's `d` is **identical on all 604 pages**.

The lesson generalises past this tool: **a correction that can be skipped must say so out loud.**
Nothing in the build reported that 426 planned corrections had been dropped, and the number in
this file was quoted for three days as though it had been applied.

### 0. The full cut — done 2026-09-15, and what it left behind

Every cut record was rebuilt with **`model_ft14`** and every page re-emitted. Joined glyphs
went **57,108 → 51**, unsplit runs **16,429 → 403** (389 of them whole words the pipeline
skips), letters emitted **274,208 → 331,599**.

**Why ft14.** The gate's three internal measures are a tie across ft5/ft11/ft14 (held-out
pixel accuracy 0.9282/0.9256/0.9254, hand-cut joints within 1u 77.1/77.9/76.7%). The measure
that is GROUND TRUTH — Abdullah's Inkscape cuts, `tools/score_against_hand.py` — is not close:
ft14 median IoU **0.923** worst 0.858, ft5 0.881/0.405, ft11 **0.428**/0.391. ft14 and ft11
have zero hard cut failures over pages 1-60, ft5 has one. Note `.cache/letters/model.pt` was
ft11, the worst of the three, and the cuts cache had been built with **no model at all**.

**The cuts cache had been stale since 2026-09-13.** It is keyed by letter INDEX, and the
hamza-seat and dagger-alef promotion changed the numbering, so 8,720 runs no longer matched
their record and were emitted joined for a reason that read as "no-record". The letter gate
had been failing 54 proof rows because of it. Rebuild after anything that changes
`letters_of`; the index is the join key.

*Superseded 2026-10-06 for the letter build: adopt1 is the build, see "Letter splitting, 2026-10-05/07" at the top. The numbers below are the 09-15 build's.*

What remains:
- **2,547 glyphs with no ink in 962 words.** The explanation recorded here — "almost entirely
  words the letter pipeline skips whole (`word-unsplit`, 389 of them), concentrated on p1, p2,
  p365, p585" — was **measured false 2026-09-19**: there are **20 unsplit words left in the whole
  mushaf** and **none** of the 962 is one (the full cut fixed that and the note was never
  updated), and they are spread over **415 pages**, the top six holding 22%. 573 of the 962 words
  are missing exactly ONE glyph: a neighbour holds the whole letter.
- **2,178 glyphs drawn as a mark object**: the small waw `ۥ`, the small ya `ۦ` and the tatweel
  that seats a hamza. Their shape IS linked; they are `data-kind="mark"` because the cut is
  still keyed on uthmani, which calls them marks. `letters_of_qpc` already models them
  correctly — re-keying the CUT on KFGQPC is the phase that fixes it.
- **The priors rose with the letter count and are the next queue**: `marks` 5,343 → 11,098
  (1.9% → 3.3% of letters) and `shape` 2 → 509. Neither is a proof row. The marks row is
  known to be noise for mark-bodied letters; `shape` is ragged-cut detection and is new
  evidence about ft14's boundaries, not yet looked at.
- **`audit_letter_geometry` (2026-09-16) is the per-letter queue**, from six defects Abdullah
  named by eye. `dot-side` is a proof (155); the rest are a ranked queue — `mark-orphan` 6,733,
  `nodes` 3,739, `size` 1,610, `reversal` 995. Work it by AGREEMENT, not by count: `--agree 3`
  lists the **859 words where three or more independent checks fire**, and the commonest
  pairing (`size` + `mark-orphan`) is one defect wearing two faces — a letter loses ink to its
  neighbour, so it measures small AND its marks now sit over the neighbour.
  `tools/export_run_svgs.py --flagged docs/defects/letter_geometry.json --agree 4` writes that
  queue straight out as Inkscape files. **The failures cluster by letter sequence** — خير 28,
  خلق 25, ينظر 20, ينصر 24, لسميع 14, يبصر 10, every one a SHORT letter squeezed between two
  large ones — so a handful of hand cuts covers many instances.

### The two repairs that landed on 2026-09-16, and the one that did not

**`audit_letters`' own `size` row had been dead.** It reads
`.cache/letters/letter_sizes.json`, which no build had ever written, and a missing table makes
every letter pass — the row printed 0 on all 604 pages for as long as anyone has looked at it.
Built 2026-09-16 (`audit_letters.py 1 604 --size-table`); the row now reports **1,510**, within
7% of the 1,610 that `audit_letter_geometry`'s independently written size check finds, which is
the cross-check worth having. **Rebuild the table after any change to what counts as a letter.**

**The starve repair was asking the wrong question.** `repair_starved` takes a starved letter's
share back from the neighbour holding it, and the accounting behind it is good — but it only
fired at **2% of the RUN**, which is not the same as "almost none of THIS letter". Measured
over 255,046 letters, 2,726 hold under 35% of the share their family expects and **only 434
are under 2% of the run**: nine in ten were invisible while holding a third of a letter.
`QSVG_LETTERS_MINREL=0.35` adds the relative trigger (`=0` reverts). Mushaf-wide: size flags
3,038 → **1,630**, reversal 1,262 → **991**, mark-orphan 7,632 → **6,733**, words with 3+
agreeing checks 1,347 → **861**. The cost, stated plainly: moving ink makes 6 more runs
unrealisable (cut-failed 14 → 20, 16 letters), and the mark prior drifts +27. Proof rows
unchanged.

**The dot side is in the table and nothing read it.** Marks were matched to letters on
DISTANCE alone, which cannot tell a ت's dots from a ي's where the two are neighbours — the
nearer pair wins and the two swap. `assign_marks` now orders by (wrong-side, distance):
dot-side 548 → 167 with the mark prior byte-identical, because a mutual exchange is
count-neutral by construction. Refusing the wrong-side pair outright is WORSE and was measured:
the dot falls out of the slot system, lands on whichever letter is nearest and breaks that
letter's count — 124 pages worse, not one better. A preference, not a veto. `QSVG_DOT_SIDE=0`.

**Letterform upturns cannot locate a joint on their own** (`docs/defects/letterform_joint_probe.json`).
Abdullah's "the line goes sharply up from the horizontal" is a real feature and it is where the
joints are — the joint the build uses is within 1.5u of a baseline-bar end for 90.8% of clean
letters, within 3u for 99.4%. But it is not discriminating: every letter's own bowl makes the
same feature, so it over-generates 2-3x. Baseline bars come to 2n-1 for n letters (3 letters →
5 bars, 6 → 10); the steepest centre-rise threshold still gives 6 candidates where 2 joints are
wanted. **Do not retry a global threshold on any single upturn measure.** The usable form is as
a CANDIDATE SET — high recall, low precision — with the family norm choosing among them, which
is exactly how `detect_kashida` solved the identical over-generation in bar length. Not built.
- **Two proof failures of 604 pages**: p141 `فَلِنَفۡسِهِۦ` (3 px) and p544 `نَجۡوَىٰكُمۡ` (10 px),
  both hairline seams of zero true width. The test that separates them from lost ink: a seam's
  pixel count DOUBLES with the raster zoom (a perimeter), a real gap QUADRUPLES (an area).
  Recorded, not fixed — `docs/defects/letter_seams.json`.

### 1. Juz 30 — cause identified, fix not written
Defect rate is **7.0 per page in juz 30 vs 2.6 elsewhere**. Measured across all
604 pages, the driver is **ayahs per page**, not word density:

```
correlation with defects/page:  ayahs +0.294 | words +0.013 | gap +0.224
   0-8 ayahs  221 pages  2.3 defects/page
  18-30 ayahs  68 pages  4.2
  30+   ayahs   8 pages  5.4
```

Juz 30 has 24.5 ayahs/page vs 9.8, and gaps 62% WIDER (6.71 vs 4.13) — it is
**looser, not tighter**, so the obvious "the text is more cramped" explanation
is wrong.

Two candidate explanations were tested and both are dead:

- **Ayah medallions.** A word beside a medallion (first or last in its ayah) is
  broken 2.4% of the time against 2.1% for a mid-ayah word — **1.1x**, no
  effect. `scratchpad/medallion.py`.
- **A biased metric.** `audit_width` flags on a ratio, and the same six units
  of error reads as 1.60 on a ten-unit word and 1.13 on a forty-five-unit one,
  so short words are flagged more readily and juz 30 has narrower words. Real
  bias — an absolute-error floor (`MIN_OFF`) is now applied — but immaterial:
  1658 flagged words became 1643 and juz 30 stayed at **2.7x** (6.8 vs 2.6).

**MECHANISM FOUND 2026-08-26 (reported.json item 21): the word source lies
about page boundaries on 25 pages.** quran.com's mushaf-2 layout disagrees with
the print about WHICH WORDS ARE ON THE PAGE at p121-123, p145, p532-534, and
18 pages of juz 29-30 (565, 568, 570, 576, 584, 586, 588-600) — p599 is off by
two whole ayahs. Adjudicated three ways: DigitalKhatt's layout DB (an exact
model of this 1441H print, `.cache/digitalkhatt/digital-khatt-15-lines.db` +
`digital-khatt-v2.db`, word-id joined) and MushafDatabase agree EXACTLY on
every disputed page; quran.com stands alone. The pipeline has been cramming a
wrong word list into the right ink on those pages — hence defects tracking
ayahs/page, "gaps 62% wider", and p589/p590's width chaos (quran.com puts
84:25 on p589; the print draws it on p590, and 84:25's words are our worst
width defects). The DigitalKhatt DBs also carry the print's true segmentation
(بعد/ما as TWO words — the p254 wreck, item 20) and its orthography (open
tanween U+08F0-08F2). **Adoption, measured 2026-08-26:** wholesale word-source
replacement is WORSE (22→64 flags on the target pages) because the
polygon/ayah_stream layer already repairs page membership from the artwork's
own markers — a naive swap double-corrects. What works is the surgical form:
`.cache/dk_lines.json` (built by `tools/build_dk_words.py` + the DBs) now
replaces `qcf_lines.json` as the line table (`QSVG_DKLINES=0` reverts) —
target-page mark flags 22→17, zero regressions, bench clean, and the
misleading monotonic fallback retires. The juz-30 WIDTH clusters (p592-600)
are NOT fixed by this; they are the line-partition work in
`docs/superpowers/plans/2026-08-26-certain-defect-fixes.md`. The variable font
(`DigitalKhattV2.otf`, same dir) is stored for a future width-metric phase.

### 2. What is left between us and MushafDatabase — 25 words

`python3 scratchpad/gapwords.py 1 604 8 out.json` (in the scratchpad) lists them exactly.

- **1 piece surplus**: p157 `ٱلْعَـٰلَمِينَ` and p451 `إِلْ يَاسِينَ` draw one run more
  than the joining rules allow. Neither is the `ۥ`/`ۦ` family the suffix pass fixed.
- **24 dot words**, and they are NOT transfers — every one has neighbours at exactly
  their budget, so no adjacent word holds the missing or extra ink. They split into
  words missing a whole cluster (`تَتَّقُونَ` p4 holds 5 of 7 with every element the
  right size) and words holding none at all (`حَرْثِهِۦ` p485 holds 0 of 3).

Two families are diagnosed and NOT yet corrected, both found by making the mark-size
test two-sided:

- **9 letters read as marks** (area more than 3x the family median). Five are fathas of
  area ~80.4 against a median of 25.1, all near the left margin at a line end: p467,
  p529, p576, p588, p589. On p589 this is one defect wearing two faces — `مُدَّتْ` loses
  its `ت` and measures 63% of its width, while `يَـٰٓأَيُّهَا` counts 3 pieces where 2
  are allowed.
- **4 marks too small to be one** (under a third of the family median), e.g. p590
  `ٱلصَّـٰلِحَـٰتِ` holding a 2.13x2.07 blob called a kasra, 38 units below its letters,
  where its two real kasras are 7.0 and 7.8 wide. Abdullah spotted this one by eye.

### 3. Four confirmed line errors
Reference and QCF layout both disagree with us; all four are words at a line
edge pulled to the neighbouring line, and the layout stage was given the
correct boundary in every case, so a later stage moves them.
`docs/defects/reference_confirmed.json` — p131 `رُسُلٌ`, p341 `لَهُۥ`,
p543 `بِمَا`, p599 `لَهَا`.

### 4. Open queue
`python3 tools/make_queue.py <sweep-dir> --sig-flags <sig_flags.json>` →
`docs/defects/queue.json`. Currently ~948 auto (mine), 9 label, 40 judge.
Largest families: pause 200, mark-steal 171, dots 148, fatha 134,
body-steal 85, ligatures 76.

### 5. Reviewer notes not yet acted on
`docs/defects/shape_notes.json` — 20 observations from Abdullah. Themes: ه/ة/و
stolen across lines, kasratan strokes not being paired (6 shapes), the sajdah
line needing to group with the word below, and signature `9514d0381190`
covering both 2 dots and 3 dots (an outline that does not discriminate).

### 6. Known open regressions
p368 `بِشَىْءٍۢ` (kasratan read as fatha) and p122 `مِّنْ` (ligature surplus).
Both +1 versus the session baseline; neither is explained.

---

## Reviewing with a human

- Review platform: `python3 tools/review_server.py` → `http://127.0.0.1:8777/?page=N&step=audit&user=NAME`.
  It serves a CACHED SVG per page, so after a pipeline change it keeps serving the
  previous build — which reads as the change having done nothing. The nav now carries
  **Rebuild this page** and **Rebuild all** (`GET /api/refresh[?page=N]`); use them, or
  clear `.cache/words-svg/hafs-kfqc`. It regenerates through a subprocess, so nothing in
  the server process needs reloading.
- **Everything Abdullah reports by eye goes in `docs/defects/reported.json`** with what
  it turned out to be and whether it is fixed — appended, never rewritten.
  `docs/defects/reported.html` renders it. Two of the twelve entries there opened defect
  families that reach across the whole mushaf.
- Shape decisions: `tools/label_sheet.py` builds a sheet showing each shape in
  place, several times, with a note box; `tools/apply_labels.py` folds answers
  into the global table (backs up first, refuses composite collapse).
- A move edit is a fact about one place: `tools/build_overrides.py` writes
  geometry-keyed overrides that survive pipeline changes.

---

## Public and private: how anything leaves this clone

`origin` is the **PUBLIC** repo, `quran-ws/quran-svg-elements` (renamed and transferred from
`AbdullahObaid/quran-svg-pipeline`; the old URL still redirects, so a stale remote works and
tells you nothing). This clone is the lab notebook, and 695 of its paths are deliberately not
public: `docs/defects/` (every drawing, verdict, reported defect and review note),
`scratchpad/`, the sweeps, the caches. The public history was rewritten to strip exactly this
material, and going from a local commit to the matching public one is 308,209 deletions and
zero insertions.

**Corrected 2026-09-16:** this used to say the two histories "share no ancestor and cannot be
merged". They do share one — `git merge-base main feat/letter-splitting` gives `16e3975` — and
every local branch tracks a remote counterpart it is both ahead of and behind (`main` 269/273,
`feat/letter-splitting` 437/292). So a push is not refused by the histories being unrelated; it
is refused by the hook, and by nothing else. Treat the hook as the only thing standing between
this clone and the public repo. That is not a problem to fix: one is how the work was done, the other is
what the work produced.

So **never `git push` this branch.** A pre-push hook refuses it
(`ln -sf ../../tools/hooks/pre-push .git/hooks/pre-push` to reinstall). Publish with:

```bash
python3 tools/publish.py                                  # dry run: says exactly what would go
python3 tools/publish.py -m "message"                     # commit it in .cache/publish
python3 tools/publish.py -m "message" --push              # and push
```

It copies an **allowlisted** subset onto the public branch. A path already tracked there may
be updated — that needs no list. A path that is not there yet is published only if
`publish.allow` names it, so a new directory in this clone is invisible to publishing until
someone writes it down; a denylist would have leaked the first time one appeared.
`publish.deny` overrides both, for what must never leave even when a sibling is public (the
fonts, the backups). Symlinks are published as symlinks — 604 of `tools/texts/qc/*.json`
point into the gitignored word cache, and following them would publish the cache itself.

## Ground rules

- Never hand-type Quranic text. Word text comes only from the verified cached
  sources. **Which source, measured 2026-08-26** against MushafDatabase's own labelling
  of the same artwork over 77,082 words: quran.com's `text_uthmani` is EXACTLY right on
  14 of 16 diacritic families and wrong only on 3 maddah, 3 hamza and **203 waqf**; the
  KFGQPC text (`qpc_uthmani_hafs`) gets waqf right (14 wrong) and is worse everywhere
  else. Uthmani alone scores 99.729%, KFGQPC alone 91.303%, quranpedia mushaf-2 86.545%,
  imlaei 65.100%, indopak 32.705% — and **uthmani + KFGQPC waqf 99.974%**, which is what
  the pipeline uses. Do not migrate the other families to QPC; it was measured and it is
  worse. Compare after normalising code points to families, or you measure encoding
  rather than content (KFGQPC writes sukun U+06E1 and the silent circle U+0652 where
  uthmani writes U+0652 and U+06DF). **The DigitalKhatt TEXT, measured 2026-08-27**
  (same contest, snapshot = `tools/texts/qc/` symlinks into `.cache/words`): 99.543%
  raw — but 335 of its 352 differs are the 339 iqlab sites where DK writes the print's
  single haraka + small م and the reference follows uthmani's tanween. Net of that
  convention (which the pipeline already expresses once, as the print-gated meem rule)
  DK is 17 differs vs the composite's 20 — a tie, from one source instead of two. Not
  adopted for budgets: swapping would re-key every tanween count for zero measured gain.
  DK is canonical for SEGMENTATION/LAYOUT/KEYS (QSVG_DKSEG, dk_lines). **Then
  adjudicated by eye 2026-08-27 (docs/defects/text_contest_eyes.json): of the 21
  sites where the finalists differ from MushafDatabase, 16 are shared referee
  errors; ALL FIVE genuine disagreements went DK's way (3 maddah, 1 hamza, 1
  small-waw — each a composite budget error). DK is strictly better on
  adjudicated ink; budget-source migration to DK text is approved in principle
  and pending as its own measured phase.** DONE and DEFAULT-ON 2026-08-27:
  `QSVG_DKTEXT=1` reads budgets from the DK DB (normalised in `_dk_norm`,
  proven exact over 77,432 words), the iqlab passes key on the print's real
  notation, all five adjudicated words budget natively, and the gate-OFF path
  is byte-identical for A/B (`QSVG_DKTEXT=0`).
- Human input is captured as DATA — shapes to `labels.json`, places to
  `overrides.json`, cuts and piece ownership to `docs/defects/*_verdicts.jsonl` — never as a code
  edit. **Ask by picking, never by drawing:** a mouse-drawn line carries a tremor that is not an
  opinion about where a letter ends. Where a continuous value is genuinely needed (the angle of a
  cut), let him set only that and re-derive the geometry from the ink — the endpoints walk out to
  the contour, they are never placed by hand.
- **Ask only what cannot be computed.** The first assign sheet was three-quarters runs whose
  answer was reading order; he said so immediately. Classify first, pre-fill what is forced, and
  spend his time on what is genuinely undecided.
- **The word-by-word source** (`.cache/wbw/hafs.json`, KFGQPC UthmanicHafs v3.0
  release, Abdullah's word-by-word product is built on it) gives every word group
  its `data-w` global id via `tools/build_wbw_map.py` → `.cache/wbw/wid_to_w.json`;
  the emitter refuses a word the map does not know, so rebuild the map after any
  segmentation change. Measured 2026-09-04 (`docs/HAFS-JSON-SOURCE.md`): page
  membership identical on all 604 pages, segmentation differs only at 15:7. Its `t`
  text is a candidate text of record but NOT adopted — it needs the measured contest
  first; its `e`/`ln` are not adopted either.
- Every hard-won fix should become a bench case, or it comes back.
- Backups live outside the repo in `~/Documents/quran-svg-backups/`.

---

## Setting this up on a new machine

This repository is the **working set** — pipeline, audits, docs, and the
human-confirmed caches. The page artwork is not here because it is 487 MB and
is reproduced exactly by one command.

```bash
# 1. the artwork, from the project repo
git clone https://github.com/quran-ws/quran-svg.git
cd quran-svg
git checkout main            # f8ea2002 "Rebuild every ayah polygon from the page markers (#7)"

# 2. this working set on top
git clone <this-private-repo> /tmp/ws
cp -R /tmp/ws/tools /tmp/ws/docs /tmp/ws/scratchpad /tmp/ws/CLAUDE.md .
mkdir -p .cache && cp -R /tmp/ws/.cache/* .cache/

# 3. add the per-line structure to the artwork (idempotent, ~3 min)
python3 tools/add_line_structure.py --mushaf hafs/kfqc --jobs 3
python3 tools/verify_render.py hafs/kfqc     # expect 145 byte-identical, max alpha change 17/255

# 4. the word cache comes from quran.com on first use and then persists
python3 scratchpad/bench.py                  # expect SCORE 77, FAILURES none, pixelfail 0
```

If bench does not report **SCORE 77, no failures, pixelfail 0**, stop and find
out why before changing anything — every measurement in this file is relative
to that build.

The external reference used by `tools/audit_reference.py`:

```bash
git clone --depth 1 https://github.com/mushafdatabase/MushafDatabase-Ligature-Based-SVG.git
python3 tools/audit_reference.py "MushafDatabase-Ligature-Based-SVG/SVG V1.01"
```

**The full-history branch** with the artwork committed is `feat/line-structure-on-main`
(commit `54e2d8ad`), in a third local clone that this working set was originally made
from. It has never been pushed and is not needed to reproduce anything here — step 3
above rebuilds the same line structure from a clean `f8ea2002`.
