# quran-svg-elements 5.0.0

**A breaking release: the text of a word no longer holds the signs written with it.**

The drawing does not change. Every page has the same paths as in v4.0.0.

## If you show the text with a font

Add the signs yourself, or the reader sees no waqf signs:

```js
const withSigns = ({text, signs = []}) =>
  signs.filter(s => s.side === 'before').map(s => s.sign + '\u00A0').join('') + text +
  signs.filter(s => s.side === 'after').map(s => s.sign).join('');
```

## The index

A word in `index/by-page/NNN.json` has `word_key`, `line`, `box`, `text`, `text_standard`, `search`,
and `signs` when it has any.

| in v4 | in v5 |
|---|---|
| `qpc` | `text`, without signs: the word as [quran-text](https://github.com/quran-ws/quran-text) 1.0.0 writes it |
| `rasm_uthmani` | `text_standard`, without signs: for copying, screen readers and ordinary fonts |
| the waqf signs, ۩, the line over the sajdah words and ۞ inside the text | `signs`: `kind`, `side` and `sign` |
| `ayah_key` | the first two numbers of `word_key` |
| `w`, `rasm`, `rasm_imlai`, `letters` of a word | removed |

`index/words.json` has `word_key`, `page`, `line`, `text` and `search`. Read its `fields`.

`schema_version` is 3.0.0 in `index/by-page/NNN.json` and 2.0.0 in `index/words.json`. The other
files keep theirs.

## The pages

| in v4 | in v5 |
|---|---|
| `data-rasm-uthmani` on a word | `data-text`, the same as `text` |
| `data-w` | removed |
| `data-at`, counted in `qpc` | `data-at`, counted in `data-text` |
| `data-at` on the drawing of a sign | `data-sign`, the place of the sign in `signs` |
| – | `data-sign-word`, on the drawing of a sign outside its word. One sajdah line can name several words, and its number is the same in all of them |

## Corrections

- `hafs-kfgqpc-1405`: 39 words had lost their sajdah signs (U+06E4 and U+06E9) in the index. They
  are in `signs` now.

## The library

`TEXT_FORMS` is `text`, `text_standard` and `search`. `word.signs`, `word.signPath(i)`, `withSigns()`
and `page.text(target, {signs: true})` are new. `letter.qpc` is now `letter.character`. Copying and
screen readers use `text_standard`.

`scripts/split_signs.py` makes the change, and `scripts/verify_split.py`, which shares no code with
it, compares every page and every word with v4 and with quran-text.
