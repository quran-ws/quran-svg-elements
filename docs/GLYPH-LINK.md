# Linking the KFGQPC text to the ink

> "our goal is simply to map the KFGQPC Word text to the SVG, so every glyph or text
> element is linked to its exact visual shape" — Abdullah, 2026-09-14
>
> "each non zero width in the word should has in ink"
>
> "you need to match KFGQPC character-for-character"

Everything below exists to make those three sentences testable. The output of the link is
one attribute: **`data-at`**, the offset in the word's `data-qpc` of the character an object
draws. It is on every `<g class="letter">` and every `<path data-kind="mark">` the pipeline
can place without guessing.

---

## Why it was not already there

The decomposition is cut on the **uthmani** spelling, and the goal is stated on the
**KFGQPC** one. They are not the same string. `ٱلۡأٓخِرِ` is 9 code points where
`ٱلْـَٔاخِرِ` is 11; one word in six decomposes to a different sequence of letters. So
nothing in the emitted file could say which character a piece of ink belonged to, and the
first version of this link only stamped words where the two sequences matched character for
character — three quarters of them.

Three questions had to be answered before the rest could be linked, and each one had been
answered by a hand-kept table that was wrong somewhere.

---

## 1. What is a glyph? — the font, shaped

`tools/build_glyph_map.py` shapes all 21,526 distinct KFGQPC word texts with the Printing
Complex's own Hafs font and caches the result in `.cache/glyph_map.json`. Shaping runs the
script's real rules: which characters merge into a ligature, which combine onto what, and how
wide each result is.

**`tools/letters_lib.body_code_points()`** reads the answer off that corpus. A character that
shapes to an advancing glyph stands on the line; one that shapes to a zero advance rides on
the glyph before it. Of the 78 code points that ever appear alone in a cluster, **not one is
ever both** — an empty band of the strongest kind available here, which is why this is
derived rather than tabulated. 51 stand on the line; 27 combine.

Two traps this closed:

* **The raw `hmtx` advance is not the answer.** The sukun circle measures 1,442 units there —
  two thirds of an em, wider than a waw — because that is the isolated glyph nobody draws.
  Shaped in a word it advances 0. `.cache/glyph_widths.json` is a prior where the shaped map
  is a measurement.
* **A lam followed by an alef is ONE glyph.** In `ٱلۡأٓخِرِ` the shaper merges characters 1-4
  into a single 1,235-unit lam-alef. That is why the uthmani-keyed decomposition counts six
  letters where KFGQPC has five, and why it emitted a spurious seat letter there.

## 2. What joins what? — the font, probed

`joining()` asks the font directly: shape a character alone, then with a joining letter after
it and before it. A dual-joining letter takes four shapes, a right-joining one two, a
non-joining one always the same. It disagrees with the thirteen-character non-joiner string
twice, and is right both times:

* **A bare `ء` is non-joining.** The old table never needed it there, because the old
  decomposition filed a bare hamza as a *mark*. Read straight, it joins `ءَامَنَ`'s hamza to
  its alef and predicts two runs where the ink draws three — 241 words.
* **`ى` is dual-joining**, which only shows word-medially, where this text does not write it.

`runs_of()` now asks both sides of a join. A join needs the left letter to join forward **and**
the right letter to join backward; only the first was ever asked.

## 3. What is each mark called? — two derivations, each right about half

`tools/build_mark_label_map.py` → `.cache/qpc_mark_labels.json`.

KFGQPC and uthmani swap two code points: KFGQPC writes U+06E1 for a sukun and U+0652 for the
silent circle, where uthmani writes U+0652 and U+06DF. Reading the uthmani table against a
KFGQPC text gives 3,841 circles the name `sukun`.

* **The text gives the family.** Align the two spellings of the same word letter by letter,
  pair the marks of a letter where both agree how many there are, and read the name the
  pipeline already has for the uthmani character. 100% agreement on thirteen of the sixteen
  characters with enough evidence. It cannot split a family: the uthmani table calls both
  circles `small-circle` and every waqf sign `waqf`.
* **The ink splits the family.** Count the words where a character's count equals a mark
  label's count. Read only where it is clean, because marks share their words: a fatha's count
  matches some `dot` count in one word in six, and U+0652's matches a `damma` in three
  quarters of its words, because `كَفَرُواْ` has both.

Rule: the ink's name where its evidence is unambiguous (counts agree in 95% of the character's
words, over at least 20), the text's family otherwise. That settles both circles — U+0652 the
round one, U+06E0 the upright — and names every waqf sign individually. 24 of 30 characters
settled; the six that are not are seen 26 times or fewer and are recorded `"proven": false`.

---

## How a word gets linked

`letters_lib.letters_of_qpc(qpc)` decomposes the KFGQPC text into one object per character
that stands on the line, each carrying `at` (its offset), `glyph` (which shaped glyph draws
it — two letters share a number when the script draws them as one shape), its marks and each
mark's own offset.

`letters_lib.align_to_qpc(letters, qpc)` pairs that against the uthmani-keyed cut with
Needleman-Wunsch: an exact character match is free, a match within a family (`ى`/`ي`, the alef
carriers, the hamza carriers and their seat, `ه`/`ة`, `و`/`ۥ`, `ي`/`ۦ`) costs a little,
anything else is a gap. `ى`/`ي` alone is 4,145 of the 6,727 words where the two disagree.

`emit_letters` then stamps, in three passes, each stricter than the next is general:

1. **Per letter.** The letter group takes the offset of the character it was paired with. A
   mark takes its own character's offset, matched by NAME and only where the ink and the text
   carry the same number of that name on that letter. A letter's dots, and the hamza inside a
   precomposed `أ`, take the letter's own offset — they are part of that character's shape and
   there is no other character they could point at.
2. **Unsplit runs.** A run the cutter could not separate is one group covering several
   characters, so it carries *all* their offsets. Stamping only the first would read as "these
   characters have no ink", when the truth is that their ink is here and not yet divided.
3. **Word level.** What is left is matched across the whole word by name, where the ink has as
   many unstamped objects of a name as the text has characters of it left unclaimed. Then the
   k-th is the k-th, because both lists are in reading order — the marks are emitted inside
   their letters and the letters run right to left, the characters come from the text. This is
   what links the small waw and small ya of a pronominal suffix (2,213 characters the font
   calls glyphs whose ink the uthmani-keyed cut still emits as a mark), and the dots inside a
   run the cutter could not split, where the mark pass files them on whichever letter it can
   and the per-letter rule rightly declines.

The word's pool of characters is not just its combining marks. It also holds the things no
character of its own is written for: a letter's **dots**, which take their letter's offset; the
**hamza or wasla inside a precomposed carrier**, likewise; the **dagger alef**, a letter whose
body is a mark path; and the **waqf sign**, which belongs to the word rather than a letter.

**Nothing is stamped on a guess.** Where the counts differ, nothing is linked — the ink and the
text disagree about the word, and a wrong offset claims a link to the wrong shape, which is the
one thing this mapping exists to be right about. An unstamped object is an honest gap, and
`audit_glyph_link` counts it.

---

## The standing audit

`tools/audit_glyph_link.py 1 604 --jobs 32` tests both sides, because either alone is easy to
satisfy and worthless — cover every character and ink can still belong to nothing; account for
every path and a character can still have no shape.

| check | meaning |
|---|---|
| `glyph-without-ink` | a character the font advances with NOTHING claiming it, or a letter group holding no body path. **Abdullah's criterion, exactly.** |
| `glyph-drawn-as-a-mark` | its shape is linked, but by a mark path rather than a letter group — the small waw and ya, and the tatweel that seats a hamza |
| `glyph-sharing-ink` | linked, but still drawn in one group with its neighbours — the cutter's remaining work, counted apart |
| `mark-without-ink` | a combining character no mark path claims |
| `ink-without-a-glyph` | a letter group or mark path carrying no `data-at` |
| `two-glyphs-one-ink` | one offset claimed by two letter groups |

It is blind to whether a link is **right** — it reads the offsets the emitter wrote and checks
they cover the text and the ink. The emitter's own never-guess rule is what guards correctness,
and `audit_pixels` guards the ink.
