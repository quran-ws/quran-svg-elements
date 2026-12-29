<div align="center">

<img src=".github/banner.svg" alt="Quran SVG Elements — Pages & Assets, Beta" width="820">

**Fully decomposed Mushaf pages where words, letters, marks, and other page elements can be addressed programmatically.**

</div>

Use it when your application needs interaction at word, letter or mark level, such as recitation highlighting, learning tools, word-level audio, meanings, or linguistic data.

> صفحات مصحف مفصّلة إلى عناصر يمكن الوصول إليها برمجيًا، من الكلمات والحروف إلى العلامات الدقيقة داخل الصفحة.
>
> استخدمها عندما تحتاج التفاعل على مستوى الكلمة أو الحرف أو العلامة، مثل التظليل أثناء التلاوة، والتعليم، وربط الكلمات بالصوت أو المعاني أو البيانات اللغوية.

| | |
|---|---|
| **Split into** | lines · ayahs · words · letters · marks |
| **Split so far** | Hafs (KFGQPC), 604 pages, in two editions: 1441H and 1405H writing |
| **Licence** | CC BY 4.0 (the work) · KFGQPC terms (the artwork) |

## Two bundles

A release holds the same pages twice, from one build. Choose by what your
application addresses.

| | archive | what it holds |
|---|---|---|
| **Words** | `quran-svg-elements-hafs-kfgqpc-words.tar.gz` | every word as one group, with its marks. The page shape of v1.1.2 with one attribute added (`data-w`). |
| **Letters** | `quran-svg-elements-hafs-kfgqpc-letters.tar.gz` | the same pages with every word divided into its letters: one `<g class="letter">` per letter, holding its own ink and its own marks. |

```sh
gh release download v2.0.0 -R quran-ws/quran-svg-elements -p '*-words.tar.gz*'
gh release download v2.0.0 -R quran-ws/quran-svg-elements -p '*-letters.tar.gz*'
```

Both bundles draw the same ink: the letter pages are checked against the word
pages for ink lost, added or shared between two letters. In the letter bundle a
word's paths sit inside its letter groups, so select them with `g.word path`,
not `g.word > path`. The format is specified in `schema/FORMAT.md` inside each
bundle.

The division into letters comes from DigitalKhatt's
[medinamushafanalyzer](https://github.com/DigitalKhatt/medinamushafanalyzer)
(MIT licence), joined onto these words. See `NOTICE.md`.

## A second edition: hafs-1405

`hafs-1405` is the Madinah mushaf in its 1405H writing, Hafs from Asim. Quran.ws
traced it from a print scanned for this project. It is not the Complex's own
vector file, and the Complex did not make or review it. It comes in one weight,
Normal, with the same two bundles:

```
quran-svg-elements-hafs-1405-words.tar.gz
quran-svg-elements-hafs-1405-letters.tar.gz
```

| | |
|---|---|
| pages | 604 |
| surahs | 114 |
| ayahs | 6,236 |
| words | 77,432 |
| letters (letter bundle) | 333,220 |
| marks (word bundle) | 436,485 |
| division marks | 199 |

The words and their `data-word-key` are those of `hafs-kfgqpc`. The layout is
not: 305 words are on another page, and 9,414 words are on another page or line.
Do not use a page or line number of one edition with the other. See
[what differs](docs/shipping/FORMAT.md#the-edition-hafs-1405).

## Thanks

With gratitude to **Dr. Amine Anane** of [DigitalKhatt](https://digitalkhatt.org).
His [medinamushafanalyzer](https://github.com/DigitalKhatt/medinamushafanalyzer)
is what enabled us to provide the letter segmentation.

> جزاه الله خير الجزاء، وجعل هذا العمل في ميزان حسناته.

## On the CDN

Releases are mirrored to `cdn.quran.ws` under immutable, versioned URLs, so an
application can fetch one page over HTTPS without downloading the whole release:

```
https://cdn.quran.ws/svg/elements/v2.0.0/manifest.json
https://cdn.quran.ws/svg/elements/v2.0.0/words/manifest.json
https://cdn.quran.ws/svg/elements/v2.0.0/words/pages/001.svg
https://cdn.quran.ws/svg/elements/v2.0.0/words/index/by-page/001.json
https://cdn.quran.ws/svg/elements/v2.0.0/letters/pages/001.svg
```

`hafs-1405` has its own folder inside the version folder, with the same two
levels. The paths of `hafs-kfgqpc` do not change.

```
https://cdn.quran.ws/svg/elements/<version>/hafs-1405/words/pages/001.svg
https://cdn.quran.ws/svg/elements/<version>/hafs-1405/letters/pages/001.svg
```

The version's `manifest.json` names both editions under `editions`.

From v2.0.0 a version folder holds one folder per level, `words/` and
`letters/`. Versions up to v1.1.2 are word pages directly under the version
folder.

A folder is written once and never rewritten, so every file is served
`Cache-Control: immutable`. `manifest.json` lists each file with its size and
sha256. `https://cdn.quran.ws/svg/elements/latest.json` names the current version.

The CDN mirrors the GitHub release, which remains the canonical artifact.

## What is in here

| | |
|---|---|
| `tools/` | the decomposition pipeline, the audits, and the review platform |
| `conformance/` | the gates that must stay green |
| `docs/` | the process, the shape labels, and how to work on this repository |
| `LICENSES/` | per-file licence texts |

Issues and pull requests are welcome here. Everything that is not about *changing* this repository is on the site.
