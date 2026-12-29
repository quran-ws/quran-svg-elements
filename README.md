<div align="center">

<img src=".github/banner.svg" alt="Quran SVG Elements — Pages & Assets, Beta" width="820">

**Fully decomposed Mushaf pages where words, letters, marks, and other page elements can be addressed programmatically.**

</div>

Use it when your application needs interaction at word, letter or mark level, such as recitation highlighting, learning tools, word-level audio, meanings, or linguistic data.

> صفحات مصحف مفصّلة إلى عناصر يمكن الوصول إليها برمجيًا، من الكلمات والحروف إلى العلامات الدقيقة داخل الصفحة.
>
> استخدمها عندما تحتاج التفاعل على مستوى الكلمة أو الحرف أو العلامة، مثل التظليل أثناء التلاوة، والتعليم، وربط الكلمات بالصوت أو المعاني أو البيانات اللغوية.

## Mushafs

| Mushaf | Riwayah | Print | Pages | Words | Letters | Release and CDN name |
|---|---|---|---|---|---|---|
| Madinah Mushaf | Hafs from Asim | 1441H | 604 | 77,432 | 333,220 | `hafs-kfqc-1441` |
| Madinah Mushaf | Hafs from Asim | 1405H | 604 | 77,432 | 333,220 | `hafs-kfqc-1405` |

A name is `<riwayah>-kfqc-<year>`: the riwayah, the King Fahd Glorious Quran Printing
Complex, and the Hijri year of the edition. Every mushaf ships the same files in the same
format, so code written for one works with the others. Page and line breaks differ from one
mushaf to another. [Where the prints differ](docs/shipping/FORMAT.md#the-mushafs) ·
[where each mushaf came from and how it was made](docs/PROVENANCE.md).

## Two levels

Each mushaf comes at two levels. Choose by what your application addresses.

| Level | What one word holds | Select a word's ink with |
|---|---|---|
| `words` | its letter ink and each of its marks, one path each | `g.word > path` |
| `letters` | one `<g class="letter">` for each letter, with that letter's ink and marks | `g.word path` |

Both levels draw the same words. The division into letters comes from DigitalKhatt's
[medinamushafanalyzer](https://github.com/DigitalKhatt/medinamushafanalyzer) (MIT licence),
joined onto these words. See [`NOTICE.md`](NOTICE.md).

| File in a bundle | What it holds |
|---|---|
| `pages/001.svg` | a page |
| `index/by-page/001.json` | the words of the page: text forms, line and box |
| `index/words.json`, `index/pages.json`, `index/surahs.json`, `index/divisions.json` | the indexes of the whole mushaf |
| `schema/FORMAT.md`, `schema/*.json` | the format, the mark names and the JSON Schemas |

## Get the files

```sh
# one page and its words, from the CDN
curl --compressed -O https://cdn.quran.ws/svg/elements/v3.0.0/hafs-kfqc-1441/words/pages/001.svg
curl --compressed -O https://cdn.quran.ws/svg/elements/v3.0.0/hafs-kfqc-1441/words/index/by-page/001.json

# one whole mushaf at one level, from the release
gh release download v3.0.0 -R quran-ws/quran-svg-elements -p 'quran-svg-elements-hafs-kfqc-1441-words.tar.gz*'
sha256sum -c quran-svg-elements-hafs-kfqc-1441-words.tar.gz.sha256
tar xzf quran-svg-elements-hafs-kfqc-1441-words.tar.gz
```

## Example

Show a page and highlight a word with a click. Change `mushaf` to any name in the table,
and `level` to `words` or `letters`.

```html
<!doctype html>
<meta charset="utf-8">
<div id="page"></div>
<p id="picked"></p>
<style>
  #page svg { width: 100%; max-width: 480px }
  g.word { cursor: pointer }
  g.word.on path { fill: #b7791f }
</style>
<script type="module">
  const mushaf = 'hafs-kfqc-1441', level = 'words', page = '003'
  const base = `https://cdn.quran.ws/svg/elements/v3.0.0/${mushaf}/${level}`
  const box = document.querySelector('#page')
  box.innerHTML = await (await fetch(`${base}/pages/${page}.svg`)).text()
  box.addEventListener('click', (event) => {
    const word = event.target.closest('g.word')
    if (!word) return
    box.querySelectorAll('g.word.on').forEach((w) => w.classList.remove('on'))
    word.classList.add('on')
    document.querySelector('#picked').textContent =
      `${word.dataset.wordKey}  ${word.dataset.rasmUthmani}`
  })
</script>
```

## On the CDN

Releases are mirrored to `cdn.quran.ws` under versioned URLs:

```
https://cdn.quran.ws/svg/elements/v3.0.0/manifest.json
https://cdn.quran.ws/svg/elements/v3.0.0/<mushaf>/<level>/manifest.json
https://cdn.quran.ws/svg/elements/v3.0.0/<mushaf>/<level>/pages/001.svg
https://cdn.quran.ws/svg/elements/v3.0.0/<mushaf>/<level>/index/by-page/001.json
```

The version's `manifest.json` names the mushafs under `editions`. Each level's
`manifest.json` lists each file with its size and sha256.
`https://cdn.quran.ws/svg/elements/latest.json` names the current version. A version folder is
written once and never changed, so every file is served `Cache-Control: immutable`. The CDN
compresses with zstd, brotli or gzip for each client. The GitHub release is the canonical copy.

v3.0.0 changed the names and the paths. The URLs of earlier versions still work:
[old and new paths](docs/shipping/RELEASE-v3.0.0.md#old-and-new-paths).

## Licence

CC BY 4.0 for the work of Quran.ws, MIT for `tools/`. Attribution is waived for use inside a
product. The page writing and the Quran text are the publisher's: see [`NOTICE.md`](NOTICE.md).

## Thanks

With gratitude to **Dr. Amine Anane** of [DigitalKhatt](https://digitalkhatt.org).
His [medinamushafanalyzer](https://github.com/DigitalKhatt/medinamushafanalyzer)
is what enabled us to provide the letter segmentation.

> جزاه الله خير الجزاء، وجعل هذا العمل في ميزان حسناته.

## What is in here

| | |
|---|---|
| `tools/` | the decomposition pipeline, the audits, and the review platform |
| `conformance/` | the gates that must stay green |
| `docs/` | the format, the provenance, the process and how to work on this repository |
| `LICENSES/` | per-file licence texts |

Issues and pull requests are welcome here. Everything that is not about *changing* this repository is on the site.
