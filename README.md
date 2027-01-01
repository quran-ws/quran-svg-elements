<div align="center">

<img src=".github/banner.svg" alt="Quran SVG Elements — Pages & Assets, Beta" width="820">

**Fully decomposed Mushaf pages where words, letters, marks, and other page elements can be addressed programmatically.**

</div>

Use it when your application needs interaction at word, letter or mark level, such as recitation highlighting, learning tools, word-level audio, meanings, or linguistic data.

> صفحات مصحف مفصّلة إلى عناصر يمكن الوصول إليها برمجيًا، من الكلمات والحروف إلى العلامات الدقيقة داخل الصفحة.
>
> استخدمها عندما تحتاج التفاعل على مستوى الكلمة أو الحرف أو العلامة، مثل التظليل أثناء التلاوة، والتعليم، وربط الكلمات بالصوت أو المعاني أو البيانات اللغوية.

## Mushafs

| Madinah Mushaf | Print | Name |
|---|---|---|
| Hafs from Asim | 1441H | `hafs-kfgqpc-1441` |
| Hafs from Asim | 1405H | `hafs-kfgqpc-1405` |

All mushafs have 604 pages and the same files in the same format, at two levels:

| Level | Smallest part of a word |
|---|---|
| `words` | the word and its marks |
| `letters` | each letter and its marks |

## Get the files

```sh
# one page and its words
curl --compressed -O https://cdn.quran.ws/svg/elements/v5.0.2/hafs-kfgqpc-1441/words/pages/001.svg
curl --compressed -O https://cdn.quran.ws/svg/elements/v5.0.2/hafs-kfgqpc-1441/words/index/by-page/001.json
```

Whole mushafs are in the [releases](https://github.com/quran-ws/quran-svg-elements/releases/latest).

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
  const mushaf = 'hafs-kfgqpc-1441', level = 'words', page = '003'
  const base = `https://cdn.quran.ws/svg/elements/v5.0.2/${mushaf}/${level}`
  const box = document.querySelector('#page')
  box.innerHTML = await (await fetch(`${base}/pages/${page}.svg`)).text()
  box.addEventListener('click', (event) => {
    const word = event.target.closest('g.word')
    if (!word) return
    box.querySelectorAll('g.word.on').forEach((w) => w.classList.remove('on'))
    word.classList.add('on')
    document.querySelector('#picked').textContent =
      `${word.dataset.wordKey}  ${word.dataset.text}`
  })
</script>
```

## More

- [Getting the files](docs/GETTING-THE-FILES.md): CDN and releases
- [Format](docs/shipping/FORMAT.md)
- [Where each mushaf came from and how it was made](docs/PROVENANCE.md)
- [Which code builds the pages of `hafs-kfgqpc-1441`](docs/PROVENANCE.md#the-build-code): the `release-pipeline` branch, not `tools/` on `main`
- [What changed in 5.0.2: markers, surah names, small waws, 15 letters and two sajdah lines of the 1405H mushaf](docs/shipping/RELEASE-v5.0.2.md)
- [What changed in 5.0.1: the letters of the 1405H mushaf](docs/shipping/RELEASE-v5.0.1.md)
- [What changed in 5.0.0, and how to move to it](docs/shipping/RELEASE-v5.0.0.md)
- [Old and new names and paths](docs/shipping/RELEASE-v4.0.0.md)

## Licence

CC BY 4.0 for the work of Quran.ws, MIT for `tools/`. No attribution is needed inside a product.
Terms of the publisher: [`NOTICE.md`](NOTICE.md).

## Thanks

With gratitude to **Dr. Amine Anane** of [DigitalKhatt](https://digitalkhatt.org).
His [medinamushafanalyzer](https://github.com/DigitalKhatt/medinamushafanalyzer)
is what enabled us to provide the letter segmentation.

> جزاه الله خير الجزاء، وجعل هذا العمل في ميزان حسناته.
