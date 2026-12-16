# Cutting Arabic calligraphy into letters: what we tried, what held, what didn't

*A brief for someone who has not seen this project. Written 2026-09-16.*

We are looking for suggestions on one specific problem, stated in §3. Everything before it is
context; everything after it is what we have already measured, so you can skip what is known
and aim at what is not.

---

## 1. The artefact

The King Fahd Glorious Qur'an Printing Complex publishes the Madani mushaf: 604 pages of
Arabic calligraphy, drawn — not typeset — and distributed as SVG. Each page is a few hundred
compound `<path>` elements. There is no letter structure in it at all. A whole line of text may
be one path, because overlapping contours must share a path for `evenodd` fill to cancel
correctly.

We are decomposing it: page → line → word → **letter** → mark, with two hard requirements.

1. **Pixel identity.** The decomposition must render identically to the original artwork. This
   is gated two ways on every page: contour-multiset conservation (nothing added or removed,
   which catches even a pixel-invisible duplicate) and a raster diff against the artwork
   (nothing moved). Currently 2 pages of 604 fail, by 3 and 10 pixels, both hairline
   anti-aliasing seams of zero true width — a seam's pixel count doubles with raster zoom, a
   real gap quadruples.
2. **Every character linked to its ink.** The published text and the drawing must be tied
   together character by character. 99.2% of the 328,183 glyphs now have ink; 99.98% of them
   have ink of their own rather than shared with a neighbour.

A worked page is browsable — we can send a link, or you can run
`python3 tools/glyph_link_server.py` and open a page to see every letter, its ink, and every
audit flag on it.

## 2. Why letters are hard here

In Arabic script, letters within a word are **joined**: a "run" of connected letters is one
continuous stroke of ink. Cutting a run into letters means choosing, for each pair of adjacent
letters, where one ends and the next begins — inside a single connected region with no
separator.

Three things make it harder than it sounds.

- **Letters interlock in x.** A ل before a ج sweeps back over the top of it: measured over 240
  instances, the ج's ink extends a median of **+4.56 units to the right** of where the ل ends,
  i.e. the "later" letter is partly to the right of the "earlier" one in a right-to-left script.
  So no rule of the form "each letter is left of the previous one" survives contact.
- **The print stretches letters.** A kashida lengthens the connector between two letters to
  justify a line. The same letter is drawn at its normal width hundreds of times and at two or
  three times that a handful of times. Any statistic over letter instances must therefore use
  the **median and MAD**, never mean and standard deviation — a standard deviation is dragged
  twice as hard as a mean, which makes a z-score the wrong instrument for "is this letter the
  wrong size", the very question it looks built for.
- **The text and the drawing disagree about what a letter is.** There are two published texts
  of the same mushaf (an "uthmani" spelling and the Printing Complex's own), and they decompose
  one word in six into different letter sequences — `ٱلۡأٓخِرِ` is 9 code points where
  `ٱلْـَٔاخِرِ` is 11. The cut is currently keyed on the first and the goal is stated on the
  second, so the two have to be aligned (we do this with Needleman-Wunsch over the letter
  sequences, with a small cost for same-letter-different-codepoint pairs).

## 3. The problem we want suggestions on

**Given a connected run of ink and the sequence of letters it draws, place the n−1 boundaries.**

Current approach: a small U-Net predicts a per-pixel letter label for the run (input: the
rasterised run, the letter count, and per-position letter identity codes; output: a label map),
then an exact-geometry cutter turns the label map into real Bézier pieces by intersecting the
run's outline with per-letter regions, so the pieces are bounded by the run's own curves
everywhere except the cut line itself. That is what preserves pixel identity.

**It works for most runs and fails in a specific, repeating way: a short letter squeezed
between two large ones loses its ink to them.** The failures cluster hard by letter sequence —
خير 28, خلق 25, ينصر 24, ينظر 20, كنتم 19, غير 18, لسميع 14. Every one is a narrow medial
letter between wide neighbours.

A worked example, `ٱلسَّمِيعُ` (the letters ل س م ي ع), with each letter's share of the run's ink
against the share its letter draws elsewhere in the mushaf:

| | ل | س | م | **ي** | ع |
|---|---|---|---|---|---|
| expected | 0.144 | 0.187 | 0.168 | **0.101** | 0.400 |
| model | 0.158 | **0.342** | **0.022** | **0.007** | 0.470 |

The model gave the ي 0.7% of the run. Worse than small, its label is in the wrong *place*: the
38 pixels it holds sit nine units **below the baseline**, inside the ع's descending tail, while
the whole word sits at another height. The letter is not shrunken; it is somewhere else.

## 4. What we have that might be useful to you

- **Ground truth is scarce.** The strongest signal we have is 6 runs (12 letters) that the
  project owner cut by hand in a node editor. There are also 312 mouse-drawn cut lines, which
  are *intent* rather than geometry — they are approximate by construction and we treat them as
  opinion, not truth.
- **A per-letter "expected size" table**, median area/width/height for each letter in each
  positional form, over ~330,000 letter instances.
- **Five independent geometry audits** (see §6) that flag letters without needing ground truth.
- **A tajweed-coloured edition of the same artwork**, in which a third party has already cut
  some letters by hand. It covers about 37% of joints and is our main teacher.

## 5. Approaches that worked

**Feed a starved letter from the neighbour holding it, with the accounting decided by the
family.** A letter far under the area its letter draws elsewhere has not lost its ink — a
neighbour is holding it. The donor is the neighbour most *over* its own expected size; it gives
from the end the starved letter reads on, along the reading direction, which leaves the donor in
one piece. This is the single largest improvement we have.

The trigger matters more than the mechanism. It originally fired at "under 2% of the run",
which is not the same question as "almost none of *this letter*": of 255,046 letters, **2,726
hold under 35% of what their family expects and only 434 are under 2% of the run.** Nine in ten
were invisible to it. Changing the trigger to the letter's own expected share moved, mushaf-wide:

| audit | before | after |
|---|---|---|
| letters far below their family size | 3,038 | **1,630** |
| reading order reversed for a pair | 1,262 | **991** |
| a mark nearer another letter than its own | 7,632 | **6,733** |
| words where 3+ independent checks agree | 1,347 | **859** |

**Read the letterform table that was already there.** Which side a letter's dots go (ب below,
ت above) is what the letter *is*. Marks were being matched to letters by distance alone, which
cannot tell a ت's dots from a ي's when the two are neighbours — the nearer pair wins and the two
swap. Ordering candidate pairs by *(wrong-side, distance)* rather than distance alone took dots
on the forbidden side from **548 to 155**, with the mark-count statistics byte-identical: a
mutual exchange is count-neutral by construction.

**Two signals agreeing.** Nothing is corrected on one signal. A transfer is made only where the
text's budget says one is owed *and* the ink says which object and confirms the direction.

**Measuring a quantity mushaf-wide before writing any rule about it.** Where the distribution
has an **empty band**, the outlier is a proof and needs no second signal. This has paid off
repeatedly — e.g. the distance from a mark to its own word's letters has nothing at all between
40 and 150 units, so the 17 marks beyond 150 are proven strays.

## 6. Audits (how we know anything)

Five checks, deliberately of different kinds, because a proof can be acted on and a prior can
only be ranked:

| check | kind | flags |
|---|---|---|
| dots on the side the letter forbids | **proof** — definitional | 156 |
| a mark nearer another letter of the word than the one holding it | **comparative** — no constant needed | 6,727 |
| path node count unlike the letter's family | prior | 3,739 |
| letter far below its family's width/height/area | prior | 1,610 |
| reading order reversed, against that letter *pair's* family | prior | 995 |

They are worked by **agreement, not by count**: 859 words have three or more independent checks
firing, and those are the real defects. The commonest pairing (size + mark-orphan) is one defect
wearing two faces — a letter loses ink to its neighbour, so it measures small *and* its marks now
sit over the neighbour.

## 7. Approaches that did NOT work — please don't suggest these

Each was implemented and measured, not merely considered.

**Training a better model.** Seven fine-tuned checkpoints. Held-out per-pixel accuracy sits at
0.925–0.928 for all of them and they are statistically indistinguishable on every internal
measure; they separate only against the 6 hand-cut runs (median IoU 0.923 / 0.881 / 0.428).
**The constraint is ground truth, not architecture or training.**

**Letterform features as a joint finder.** The intuition — "a letter begins where the baseline
turns sharply up" — is correct about *where* the joints are and useless for *which*:

| formulation | result |
|---|---|
| baseline bars, one per letter | comes to **2n−1** bars for n letters (3 letters → 5, 6 → 10) |
| outline tangent, flat→steep | detector found nothing; a Bézier passes smoothly through every angle |
| baseline centre rising steeply | **6** candidates per run where 2 joints are wanted |

Every letter's own bowl makes the same feature, so it over-generates 2–3×. Recall is excellent
(the true joint is within 1.5u of a candidate for 90.8% of clean letters, within 3u for 99.4%) —
it is a good *candidate set* and a bad *decision rule*.

**Detecting teeth.** A "tooth" is the short tick that ب ت ث ن ي make above the baseline, and س
makes three of. It is attractive because it is **countable and letter-specific**, and the text
predicts the count exactly. Three framings, all measured, all failed:

- on the **cut pieces** (42.9% exact against known counts) — *circular*: a medial ب's piece is
  its tooth plus a stub of baseline, so there is no valley beside it for a detector to find;
- on the **run's upper profile** (46.4% exact, systematically low) — *shadowed*: whatever stands
  higher in the tooth's column owns the top of it, so the tooth is never a local maximum;
- on a **horizontal slice above the baseline**, counting islands (47.8%) — *not isolated*: in a
  joined run the tooth stays connected to whatever rises above it.

All three agree that the **peak is the wrong target**: a tooth is continuous with its neighbours
in every direction.

**Two cures for a repair that gets reverted.** The pipeline has a continuity pass whose rule is
"when a letter is in several regions, keep the one that continues into the next letter and give
the rest away" — written so that a final ك keeps its baseline rather than its arm. It reverts
the starve repair: in the worked example the repair correctly brought the ي to 0.077 and the
pass handed 145 pixels back to the م and 211 to the ع. Both obvious fixes fail:

- *weaken the rule with a share threshold* — the ك relies on it with its contact region at a
  median 17% of the letter across 279 multi-region letters, so any threshold that stops the ي
  moves the ك too;
- *require the repair's grant to be connected to the letter's existing ink* — implemented, and
  over 60 pages it costs size 148→213, reversal 105→140, mark-orphan 690→735. The grants that
  *help* are exactly the disconnected ones, because a starved letter's surviving sliver is
  usually nowhere near the ink it is owed.

**Letting a width prior carry a letter move.** Over 604 pages it changes wrong-sized words by
five — noise — while visibly breaking words. Off by default.

**Using a detector as a corrector.** An audit that finds mark-ownership defects was used to
*move* marks; it made its own score worse (36 → 40), because the intervals it measures come
from the very partition being corrected.

## 8. Where we had got to when this was written

The idea we were building when this brief was requested, and which we think is right:

> **Counted valleys.** Detect joint candidates as minima of the ink's *mass profile* (pixel
> count per column) — a minimum cannot be shadowed the way a peak can, since ink above only
> adds. Valleys alone over-generate ~3:1, but **the text says how many there are**: a run of n
> letters has n−1 joints. So the problem stops being "here are candidates, pick the right ones"
> and becomes "here are n−1 slots and a candidate list, assign them" — no threshold required.

Implemented as `tools/valleys.py` and validated but **not yet wired into the cutter**. Status:

- the count is *always* satisfiable — 0 runs of 31,660 where n−1 separated valleys could not be
  found;
- on the worked example it is clearly right where the model is clearly wrong: the build cuts the
  ي's two boundaries **in the wrong order** (28.92 then 30.44 — they cross), the valleys give
  30.98 and 26.17, a properly ordered span of the right width;
- but agreement with the current build's cut lines is only **51% within 1 unit on letters the
  audits call clean** (versus 38% on flagged letters — the right direction, and a 2.5× separation
  in median distance, but a weak absolute number).

That last figure is the open question. Either the valley positions are noisy, or a cut line
legitimately differs from a mass minimum (a cut is a chord across the stroke, which need not sit
at the thinnest column), or the current build is wrong more often than the audits detect.

## 9. Questions we would value an outside view on

1. **Is the counted-valley formulation the right one, and how would you assign candidates to
   slots?** We currently take the n−1 deepest by prominence with a minimum separation. A global
   assignment — Viterbi/DP over (candidate, slot) with a cost from each letter's expected width
   — seems better but we have not built it. Is there a standard formulation we are missing?

2. **How would you get more ground truth cheaply?** We have 6 hand-cut runs and 7 model
   checkpoints that are indistinguishable without them. The failures cluster by letter sequence,
   so a handful of hand cuts covers many instances — but which handful, and is there a way to
   bootstrap labels we have not thought of? (Note: a synthetic font rendering of the same text
   is available and gives one glyph per letter, but it is a *different drawing* of the same
   words, so it registers only approximately to this artwork.)

3. **Is a per-pixel label map the right intermediate at all?** The output we actually need is
   n−1 *boundaries*, which is a far smaller object than a label map, and the label map lets the
   model produce things a boundary sequence cannot express — such as the out-of-order boundaries
   in the worked example, or a letter whose label is nowhere near its ink. Would you predict the
   boundaries directly, or predict the label map and project it onto a legal boundary sequence?

4. **How would you exploit the interlocking explicitly?** We know per letter-pair how much the
   later letter reaches back (median +4.56u for لج, negative for most pairs), measured over the
   whole mushaf. We use this only to *detect* reversals, never to constrain the cut.

5. **Is there a better repair than taking ink from a neighbour?** Our best result comes from
   post-hoc redistribution driven by expected areas. It feels like a patch on a model that
   should not have needed it.

---

### Appendix: reproducing anything here

```bash
python3 tools/audit_letters.py 1 604 --jobs 32           # the proof gate; failures must be 0
python3 tools/audit_letter_geometry.py 1 604 --agree 3   # the five checks, worked by agreement
python3 tools/audit_glyph_link.py 1 604 --jobs 32        # every character linked to its ink
python3 tools/valleys.py --check 1 120 --jobs 32         # the counted-valley validation of §8
python3 tools/valleys.py --show 54 3:35:17               # the worked example
python3 tools/glyph_link_server.py                       # browse a page, letter by letter
```

Every number in this document comes from one of those and can be re-run. Negative results are
kept as data too: `docs/defects/letterform_joint_probe.json` holds the failed formulations of
§7 with their measurements, so a second attempt starts from them rather than repeating them.

---

## 10. Addendum, 2026-09-16 — the reviewer replied, and one measurement settled §8

A reader outside the project answered the brief. Two of his objections were worth the price of
writing it, and one of them falsified a claim made above.

**"A mass minimum cannot be shadowed" is false.** §8 justifies the valley instrument by saying
that ink above a joint only adds to its column and so cannot hide it. That confuses hiding with
filling: if `m(x) = b(x) + u(x)` with `u ≥ 0`, a minimum of `b` need not be a minimum of `m`. A
kashida, a dagger alef or the tail of the preceding letter can fill a valley in until the
minimum is gone.

**So we measured it, over every joint the build cuts** (`python3 tools/valleys.py --recall 1 604`):

| over 158,362 joints | clean letters | flagged letters |
|---|---|---|
| the joint is a candidate within 0.5u | 88% | 87% |
| …within 1u | **97%** | 97% |
| …within 2u | 100% | 100% |
| the joint is the **nearest** candidate | 32% | 19% |

and for the ones that are not there at all:

| | n | median mass on the joint, as a fraction of the run's tallest column |
|---|---|---|
| joints with a valley within 1u | 153,684 | 0.26 |
| joints with **no** valley within 2u | **592** (0.37%) | **0.78** |

He is right, and the size of the effect is 0.37%. Those 592 joints are not shadowed, they are
**filled** — three quarters of the run's tallest column stands on them. The valley set is
high-recall, not complete; anything built on it needs a fallback for that fraction.

**Then the 97% turned out to be mostly density, and we corrected it.** The candidate set
over-generates **6.7×** (16 valleys per run where 2 joints are wanted), so its members sit about
1.3 units apart and "there is a valley within 1u" is nearly free. The honest measure pairs every
true joint with a **sham** one — a random x in the same run, 2u clear of every real joint, so
the same candidates at the same density with only the target wrong:

| window | true joint | sham joint | lift |
|---|---|---|---|
| within 0.25u | **75%** | 31% | **44 pts** |
| within 0.50u | 87% | 50% | 37 pts |
| within 1.00u | 97% | 72% | 25 pts |
| within 2.00u | 100% | 89% | 10 pts |

median distance to the nearest candidate: **true 0.08u, sham 0.49u**.

Quote the lift, never the bare recall. The instrument does carry real signal, and it is
strongest at tight tolerance — three quarters of joints have a valley within a quarter unit
against 31% by chance, a 6× separation in median distance. But **detection is not solved**: the
joint is the *nearest* candidate only 32% of the time, and the earlier claim that "the answer is
in the set, we only need to rank it" was an artefact of an over-generated set. The work is still
assignment — that conclusion survives — but the candidate generator has to be judged on lift,
and his §22 gate (recall against *reviewer-accepted* boundaries, not against the build's own
cuts, which are the thing under doubt) has **not** been passed and remains the right next test.

That is the strongest argument we now have for his central proposal, which is also the one we
had reached from the other side (§9 Q1): **select boundaries by scoring the letters a partition
produces, not the valleys it cuts at** — a segment-scoring dynamic program over
`D(i,b) = min_{a≺b} [D(i-1,a) + C_i(a,b)]`, where `C_i` scores the *region* assigned to letter
*i* using the model's ownership probabilities, the letter family's own shape and placement
norms, confidently-identified dot groups as attachment evidence, and neighbour compatibility
including the known interlocking pairs. Width enters only as a weak plausibility term — never as
the thing that initiates a move, which is the failure recorded in §7.

**His second observation we should have made ourselves.** In the worked `ٱلسَّمِيعُ` failure of
§3, the ي is starved at 0.7% against an expected 10.1% — and so is the **م**, at 2.2% against
16.8%. Two letters of one run are both starved. A repair that picks one recipient and one donor
cannot express that, which is an argument for re-opening a *window* of letters and reassigning
all the ink inside it jointly, against frozen outer boundaries.

**Three of his challenges do not land, and are recorded so they are not re-litigated.** That
counting valleys "does not identify the correct candidates" is what §8 and §9 Q1 say in their
own words. That agreeing audits are not independent is what §6 says (`size` and `mark-orphan`
are one defect wearing two faces). And an empty band is a proof *about a quantity*, never about
ownership — which is exactly why `dot-side` ships as a preference and not as a veto (§7).

**Two places where he found a real gap in what the audits prove.**

- **Contour-multiset conservation does not cover the letter layer.** `audit_pixels.py` runs on
  `assign_words.assign_page` — the word/element layer, where contours are regrouped but never
  cut. The letter cutter divides Bézier curves, so contour identity is destroyed by construction
  and that proof cannot apply. The letter layer's only preservation evidence is the raster check
  in `audit_letters`, and the brief should not have let the stronger word-layer claim stand
  beside it.
- **The seam test is a scaling argument over a limited zoom range.** "A seam's pixel count
  doubles with zoom, a real gap quadruples" separates a perimeter from an area only once the
  zoom resolves the gap's width. A real gap thinner than the finest raster behaves like a seam
  at every zoom we tried. Honest statement: 602 pages pass strict raster equality and two have
  residual differences whose cause is argued but not established.


---

## 11. Addendum, 2026-09-16 (later) — the oracle, and three corrections accepted

The reviewer replied again with three distinctions, all of which hold, and one question that
found a reporting error.

**1. It is reference coverage, not true-joint recall.** Every figure in §10 is measured against
*the build's own cut lines*. That establishes the candidate generator retains the current
solution; it says nothing about whether the current solution is right. Wording corrected
throughout: **"reference joint"**, never "true joint", until boundaries a human accepted exist.

**2. "The joint is the nearest candidate, 32%" was mislabelled.** `candidates()` returns its list
sorted by *depth*, so that index was the prominence rank of whichever candidate sits nearest the
reference. It means **"the nearest candidate is also the deepest valley in the run"** — a measure
of the ranking, not of coverage, which is why it did not reconcile with the 97%. Relabelled.

**3. Per-joint coverage does not make a whole partition — so we measured that too.** A run can
have a candidate near every joint while no *simultaneous* choice exists: two joints wanting one
valley, or two valleys closer together than a letter can be. `valleys.py --oracle` now asks it
directly, with an oracle allowed to see the reference boundaries and pick the best compatible
candidate sequence (ordered, `MIN_SEP` apart, one per joint). Over 87,057 runs and 158,362
joints:

| | share of runs |
|---|---|
| every joint covered within 1.0u | 94.7% |
| …and **jointly assignable** | **94.6%** (0.1 pts lost) |
| every joint covered within 0.5u | 78.7% |
| …and jointly assignable | 78.7% (0.1 pts lost) |

**Joint feasibility is free.** His concern is real in principle and empirically costs a tenth of
a point — the ordering and separation constraints almost never bind.

And the comparison he asked for, same candidate set, same denominator, same tolerance:

| per-joint error vs the reference | p50 | p90 | ≤1u |
|---|---|---|---|
| today — deepest valleys, in order | 0.86u | 6.01u | **52%** |
| **oracle** — best compatible assignment | 0.08u | 0.58u | **97%** |

| whole runs with every joint within 1u | |
|---|---|
| today | **43%** |
| oracle | **95%** |

**That is the headroom, stated properly.** The candidate set can reproduce the build almost
exactly; today's prominence ranking captures fewer than half the runs where 95% is attainable.
The earlier "97 versus 51 is all assignment" was the right intuition reached through a wrong
measurement — this is the measurement, and the gap is **43% → 95% at run level**, attributable
to ranking alone because the oracle changes nothing but the choice.

The p90 of **6.01u** for today's pick is the sharper finding: prominence ranking does not
degrade gracefully, it fails badly on a tail.

**What this still does not establish.** The oracle's target is the build. A selector that closed
the whole gap would reproduce the current decomposition, including wherever it is wrong. Only
reviewed boundaries can say how much of that recovery is *correctness*, which is why the
reviewed benchmark is the next step and not the scorer.

**Preservation.** His point about the letter layer is accepted as scoped work: carry source-curve
provenance through splitting, then verify complete coverage, no interior overlap, and paired
internal cut edges — with the raster gate kept, since provenance alone cannot establish fill
topology.

---

## 12. Addendum, 2026-09-16 (evening) — 100 reviewed runs, and a wrong question

Abdullah reviewed all 100. Two results, and the second one reframes the problem.

### The gate says: do not write the scorer yet

| over 100 reviewed runs | |
|---|---|
| an acceptable cut was available for **every** joint | **65.7%** |
| for some joints but not all | 26.3% |
| **nothing acceptable at all** | **8.1%** |

The reviewer's own criterion (§10, his §22) was that ~97% means a scoring problem worth
solving and ~65% means fix candidate generation first. We are at **65.7%**. So the segment
scorer is not written, and the oracle's 43→95% headroom — measured against the build's own
boundaries, on a candidate set that cannot propose what a human accepts a third of the time —
was never the number to act on.

### Where he cut, against where we cut

| | within 1u of ours |
|---|---|
| all 174 cuts | **77.6%** (median 0.53u, p90 2.49u) |
| on runs the audits call **clean** | **86.5%** |
| on runs the audits **flag** | 71.0% |

This is the reassurance the whole exercise was for: the build is broadly right where nothing
flags it, and wrong where the audits already point. **The oracle's target is sound.**

### The wrong question: "where are the n−1 cuts?"

Abdullah's instruction was *"for all لا use the input data I gave you, all of the demos I can't
make similar cut in"*. Every لا he was shown came back `none-at-all`, and so did لأ and فو.

The reason is not the angle and not the position. **The ink is already in separate pieces.**

| run | letters | ink pieces | sizes |
|---|---|---|---|
| p50 لا | 2 | **2** | 2375, 1727 |
| p75 لأ | 2 | **2** | 2434, 1718 |
| p433 لكم | 3 | **3** | 8864, 2094, 2076 |

There is nothing to cut. The parting is an **assignment**, and that is exactly why his own hand
records for this family carry `assign`/`regions` — a point clicked on a piece of ink and the
letter it belongs to — rather than `cuts`. Fifteen of his 312 records are in that form, and they
are all this family: كا 10, لا 3, كلا 1, حكا 1.

**Measured over all 89,341 multi-letter runs in the mushaf:**

| | share | runs |
|---|---|---|
| ink already in **as many pieces as letters** — no cut owed | **47.3%** | 42,240 |
| one piece — every joint must be cut | 24.1% | 21,492 |
| in between — some cut, some assigned | 28.7% | 25,609 |

and the cut count that follows:

| | |
|---|---|
| cuts the build makes, at n−1 per run | **165,678** |
| cuts actually owed (letters − pieces, where positive) | **59,620** |

An estimated **64% of the cuts this pipeline makes are not owed at all** — it severs ink that
the artwork already draws as separate pieces. The commonest case by far is **لا, 2,317 runs**,
then لله 1,667, ما 1,310, ين 1,111, لذ 1,035, لأ 876.

(The owed figure is a lower bound assuming each piece serves one letter; a run can have enough
pieces that are nonetheless badly distributed. The direction is not in doubt.)

**So the formulation should be:**

1. split the run's ink into connected pieces — free, and the artwork has already done it;
2. **assign** pieces to letters;
3. **cut** only the pieces that must serve more than one letter.

The sheet asked "where do the n−1 cuts go" and offered chords, which for half the mushaf is a
question with no correct answer. That is the 8.1%, and a good part of the 26.3%.

---

## 13. Retraction, 2026-09-16 (same evening) — §12's central claim does not hold

§12 claimed that 47.3% of runs need no cut, that an estimated 64% of the pipeline's cuts are
unowed, and (after a further pass) that 20,198 of them are provable defects. **The first is
unsupported and the third is withdrawn.** The refutation took about twenty minutes and came from
Abdullah's own answers.

The audit counted a cut wrong only where the mapping looked forced: *n* letters, *n* connected
pieces, every piece's x-range disjoint from the others. Pigeonhole, the argument went, then gives
each letter exactly one piece, so any chord crossing ink splits a letter that was already whole.

**Ten of his hundred reviewed runs meet that criterion, and he cut through the ink on all ten.**

The hole: two components with disjoint x-ranges need not be one letter each. A component can
carry ink from *both* letters while the other component is a detached part of one of them, and
the x-ranges stay disjoint throughout. Pigeonhole requires "no piece spans two letters", and
nothing in the criterion establishes that. Rendering p130 `يؤ` shows it directly — both his cut
and ours fall at the junction inside one component.

The next suspicion was the raster, since Z=12 cannot see a join thinner than 0.083u, and that is
wrong too: the counts hold at Z=24, 48 and 96, and only one of the ten merges. **The pieces are
real; their alignment with the letters was never shown.** Piece counts alone cannot say whether a
cut is owed, and "pieces ≥ letters" carries no information about the partition without the
mapping — which is precisely the quantity the whole project is trying to recover.

`docs/defects/unowed_cuts.json` is deleted. `tools/audit_pieces.py` is kept, unused, carrying the
retraction in its docstring.

**What survives is narrower, and it is his observation rather than my inference.** He answered
"none of these is right" on لا, لأ, فو and لكم, and his hand records for كا, لا, كلا and حكا carry
`assign`/`regions` instead of `cuts`. That family genuinely parts by assignment and not by
cutting. Its true size is unknown: counting it needs the piece-to-letter mapping.

**The lesson, since this is the second time in one day.** The morning's 97% recall was inflated
by candidate density and needed a sham-joint null to expose. This evening's 20,198 was inflated
by an unproven mapping and needed ten human answers to expose. Both were arithmetic over a
population, both looked like proofs, and both measured the instrument rather than the artwork.
A proof here needs an empty band in a measured distribution — not a pigeonhole argument resting
on a premise nobody checked.

---

## 14. Assign mode, 2026-09-16 (night) — the number, this time from answers

§12 asserted that half the mushaf needs no cut, §13 withdrew it because piece **counts** proved
nothing about the piece-to-letter **mapping**. `tools/assign_sheet.py` asks for the mapping
directly: every connected piece of a run painted with the letter that owns it, or marked as
needing a cut because it serves two. Abdullah answered 96 runs.

### What he answered

| | no cut owed |
|---|---|
| all 96 runs | 80.2% |
| the لا/كا family (46) | **89.1%** |
| everything else (50) | 72.0% |

**That 80.2% is not a mushaf-wide figure and must never be quoted as one** — the sheet was built
46/50 toward the لا/كا family and filtered to the ambiguous classes on purpose. It is a rate *for
those classes*.

### Composing a total honestly

Classify every run by what makes it hard, count the classes over all 604 pages, and weight his
answers by how common each class is:

| class | share of 89,340 runs | no cut owed | source |
|---|---|---|---|
| **plain** — one piece per letter, side by side | 20.2% | 100% | by construction |
| **interlocked** — pieces overlap in x | 25.9% | **100%** (33 of 33) | he answered |
| **counts differ** — pieces ≠ letters | 30.4% | **11.1%** (1 of 9) | he answered |
| **single** — one piece holding everything | 23.5% | 0% | by construction |

**Composed: 49.5% of runs are parted by assignment alone.**

Close to the 47.3% of §12 — and that is the point worth keeping. The earlier number was roughly
right and completely untrustworthy, because a pigeonhole argument on piece counts was not
evidence. Only the reasoning changed, and only the reasoning ever mattered.

Two results inside it are sharper than the total:

- **Interlocking is not ambiguity.** 33 of 33 interlocked runs owe no cut, and he corrected the
  presumed reading-order assignment **0 times out of 33**. Pieces that overlap in x are still one
  letter each; the overlap is how Arabic is written, not a sign that ownership is unclear.
- **When the counts differ, a cut is almost always owed** — only 1 of 9. So "pieces ≠ letters" is
  the signal that a cut is needed, and it is the *only* class where the cutter should be running.

### What the pipeline does to the runs that owe nothing

Restricted to the two classes he settled at 100% — `plain` and `interlocked` — the build still
cuts n−1 chords per run, and **60,852** of its cuts land there:

| | |
|---|---|
| crosses ink the whole way, splitting a letter that was already whole | **95.5%** — 58,144 |
| clips ink at one end | 4.0% — 2,426 |
| falls in the gap, severs nothing | 0.5% — 282 |

Commonest: لله 2,861, لا 1,757, ما 1,260, لذ 1,079, ين 1,051, لأ 665.

This *is* the claim §12 made and §13 withdrew, and it is now standing on a class a human
adjudicated rather than on a pigeonhole. **58,144 cuts split letters the artwork had already
drawn whole**, and the fix is not a better chord — it is not cutting.

### The clean A/B — assignment measured against its own norms

§14's change was first measured against tables built from the other arm, which is not a
measurement. Rerun with `QSVG_LETTERS_TAG` isolating each arm completely — its own emitted SVGs,
its own `letter_sizes`, its own `geometry_norms`, sharing only the cut records that neither arm
touches — over pages 1-60:

| | assign OFF | assign ON | |
|---|---|---|---|
| gate `size` | 215 | **267** | **+52** |
| geometry `size` | 179 | 181 | +2 |
| `mark-orphan` | 697 | 703 | +6 |
| `reversal` | 129 | **125** | −4 |
| `nodes` | 388 | 394 | +6 |
| words with 3+ checks agreeing | 80 | 79 | −1 |
| `dot-side` (proof) | 7 | 7 | — |
| proof failures | 0 | 0 | — |
| letters emitted | 32,374 | 32,374 | — |

**The confound was most of it.** The geometry `size` gap was 148 → 229 against shared norms and
is 179 → 181 against honest ones — noise. Every prior except one is now within ±6.

**What survives is one row and it is real.** The gate's `size` count rises by 52, and the rise is
uniform: +2 to +4 on page after page, and **not one page improves**. A per-arm size table moves
its medians with the build, so a uniform rise means the spread widened — more letters sitting far
from their *own* family's median. That is what happens if a letter is handed a whole piece that
the cutter would have divided: it grows, its neighbour shrinks, and both move away from the
median together.

So the reading-order mapping that Abdullah confirmed on 33 interlocked runs does not hold as
widely as the emitter applies it. **Not adopted** (`QSVG_ASSIGN=0`). The next question is not
whether to cut or assign, but which runs the 1:1 mapping is safe on — and the 96 answered runs
are the only ground truth for that, so the honest next step is to check the emitter's firing
condition against them one by one rather than widen it again by argument.
