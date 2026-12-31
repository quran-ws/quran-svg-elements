/* mushaf.js — core
 *
 * Zero dependencies. Browser-first ES module. Operates on the Quran page SVGs
 * described in ../FORMAT.md; it never ships, bundles or writes them.
 *
 * Two rules hold everywhere in this file:
 *   - nothing mutates a page the caller did not hand us;
 *   - every mutating method returns a handle with .remove().
 */

export const SVGNS = 'http://www.w3.org/2000/svg';
export const XHTMLNS = 'http://www.w3.org/1999/xhtml';

/** The text forms of a word, none of them with its signs. FORMAT §6.1. */
export const TEXT_FORMS = ['text', 'text_standard', 'search'];

/** The text of a word with its signs: the ones before it, each with a no-break
 *  space, the word, then the ones after it. FORMAT §6.1. */
export function withSigns(text, signs) {
  const on = side => (signs || []).filter(s => s.side === side).map(s => s.sign);
  return on('before').map(s => s + '\u00A0').join('') + text + on('after').join('');
}

/** The `dataset` key for a `data-*` attribute name: `rubu_al_hizb` and
 *  `rubu-al-hizb` both read `data-rubu-al-hizb`, whose key is `rubuAlHizb`.
 *  Attribute names are hyphenated; the text forms and division names are
 *  snake_case, so the two have to be bridged in one place. */
export function datasetKey(name) {
  return String(name).replace(/[_-]([a-z])/g, (_, c) => c.toUpperCase());
}


/* ---------------------------------------------------------------- taxonomy */

/* An embedded copy of .cache/schema/mark-taxonomy.v2.json (schema
 * mark-taxonomy, version 2.0), name -> {category, family}.
 *
 * We resolve families through THIS table and select on data-mark, never on the
 * data-mark-family attribute. The emitted attribute and the registry disagree
 * in the current build: the files write "diacritic" for harakahs AND tanwin,
 * and never write "tanwin" or "reading_sign" at all. Selecting by name works
 * under either vocabulary. See DESIGN.md §6. */
export const MARK_REGISTRY = Object.freeze({
  fathah:          { category: 'harakah',       family: null },
  kasrah:          { category: 'harakah',       family: null },
  dammah:          { category: 'harakah',       family: null },
  sukun:          { category: 'harakah',       family: null },
  shaddah:         { category: 'harakah',       family: null },
  tanwin_al_fath:       { category: 'tanwin',      family: 'tanwin' },
  tanwin_al_kasr:       { category: 'tanwin',      family: 'tanwin' },
  tanwin_al_damm:       { category: 'tanwin',      family: 'tanwin' },
  dot:            { category: 'letter_dot',   family: 'dots' },
  'two_dots':     { category: 'letter_dot',   family: 'dots' },
  'three_dots':   { category: 'letter_dot',   family: 'dots' },
  hamzah:          { category: 'orthographic', family: null },
  hamzat_al_wasl:          { category: 'orthographic', family: null },
  'omitted_alif':   { category: 'orthographic', family: null },
  maddah:         { category: 'orthographic', family: null },
  'small_waw':    { category: 'orthographic', family: null },
  'small_yaa':     { category: 'orthographic', family: null },
  'small_noon':   { category: 'orthographic', family: null },
  'rounded_zero':{ category: 'dabt',         family: 'sifr' },
  'rectangular_zero':{ category: 'dabt',         family: 'sifr' },
  'small_meem':   { category: 'dabt',         family: null },
  'waqf_jaiz_mustawi_al_tarafayn':    { category: 'waqf',         family: 'waqf' },
  'waqf_jaiz_wasl_awla':    { category: 'waqf',         family: 'waqf' },
  'waqf_jaiz_waqf_awla':    { category: 'waqf',         family: 'waqf' },
  'waqf_lazim':   { category: 'waqf',         family: 'waqf' },
  waqf_al_muanaqah:       { category: 'waqf',         family: 'waqf' },
  waqf:          { category: 'waqf',         family: 'waqf' },
  saktah:         { category: 'reading_sign', family: 'reading_sign' },
  'seen_al_qiraah': { category: 'reading_sign', family: 'reading_sign' },
  imalah:         { category: 'reading_sign', family: 'reading_sign' },
  ishmam:         { category: 'reading_sign', family: 'reading_sign' },
  tashil:         { category: 'reading_sign', family: 'reading_sign' },
  'sajdah_mark':  { category: 'standalone',   family: 'sajdah' },
  'sajdah_line':  { category: 'standalone',   family: 'sajdah' },
  hizb:           { category: 'standalone',   family: null }
});

/* The name the FILES use for harakahs + tanwin. Not in the registry, not in
 * FORMAT.md, but it is what is emitted — so we accept it as a family alias. */
const FAMILY_ALIASES = {
  diacritic: ['fathah', 'kasrah', 'dammah', 'sukun', 'shaddah',
              'tanwin_al_fath', 'tanwin_al_kasr', 'tanwin_al_damm', 'maddah'],
  harakah:    ['fathah', 'kasrah', 'dammah', 'sukun', 'shaddah'],
  vowels:    ['fathah', 'kasrah', 'dammah', 'tanwin_al_fath', 'tanwin_al_kasr', 'tanwin_al_damm']
};

/** Every data-mark name in a registry family or category. */
export function markNames({ family, category, name } = {}) {
  if (name) return Array.isArray(name) ? name.slice() : [name];
  if (family && FAMILY_ALIASES[family]) return FAMILY_ALIASES[family].slice();
  return Object.keys(MARK_REGISTRY).filter(n =>
    (family ? MARK_REGISTRY[n].family === family : true) &&
    (category ? MARK_REGISTRY[n].category === category : true));
}

/** Registry family of a mark name (null for the many that have none). */
export function familyOf(name) { return MARK_REGISTRY[name]?.family ?? null; }
/** Registry category of a mark name. */
export function categoryOf(name) { return MARK_REGISTRY[name]?.category ?? null; }

/* ------------------------------------------------------- Arabic text tools */

/* Harakahs, tanwin (incl. the open forms U+08F0-08F2 this print uses), the
 * dagger alef, the waqf/dabt block U+06D6-06ED, the Quranic annotation block,
 * and tatweel. FORMAT §9.8: the open tanwin is orthography, not mojibake. */
const MARK_RE = /[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED\u08F0-\u08F3\u0640]/g;
/* The rubʿ sign lives in the word text but never in its ink. FORMAT §9.6. */
const RUBU_AL_HIZB_RE = /\u06DE/g;

/** Strip every diacritic, sign and tatweel. Leaves the letters. */
export function stripArabicMarks(s) {
  return String(s ?? '').replace(RUBU_AL_HIZB_RE, '').replace(MARK_RE, '');
}

/** Fold the letter distinctions typists do not make. Nothing is folded in the
 *  stored data on purpose (FORMAT §6.1) — fold on your side. */
export function foldArabic(s) {
  return String(s ?? '')
    .replace(/[\u0623\u0625\u0622\u0671\u0672\u0673\u0675]/g, '\u0627') // أإآٱ -> ا
    .replace(/\u0649/g, '\u064A')   // ى -> ي
    .replace(/\u0629/g, '\u0647')   // ة -> ه
    .replace(/\u0624/g, '\u0648')   // ؤ -> و
    .replace(/\u0626/g, '\u064A');  // ئ -> ي
}

/** The default match key: strip, fold, collapse whitespace. */
export function normalizeQuery(s) {
  return foldArabic(stripArabicMarks(s)).replace(/\s+/g, ' ').trim();
}

/** A deliberately blunter key used only as a SECOND pass when the strict pass
 *  finds nothing: it also drops bare alef and hamzah, so a typed الرحمان finds
 *  the printed الرحمن, whose alef is a dagger alef and is absent from
 *  data-search entirely. Never widens a query that already matched. */
export function loosenQuery(s) {
  return normalizeQuery(s).replace(/[\u0627\u0621]/g, '');
}

/* ------------------------------------------------------------- DOM plumbing */

let hiddenHost = null;
/** A hidden, rendered host. getBBox()/getCTM() need the element in a rendered
 *  document; crops and offscreen pages are parked here and removed again. */
function host() {
  if (hiddenHost && hiddenHost.isConnected) return hiddenHost;
  hiddenHost = document.createElement('div');
  hiddenHost.setAttribute('aria-hidden', 'true');
  // Parked ABOVE the viewport, not to the left of it. In an LTR page,
  // `left:-99999px` is clipped and harmless; in an RTL page the scroll origin
  // is the right edge, so the same rule becomes 99,999 px of real horizontal
  // scroll — a full-width scrollbar and a page that pans into blank space.
  // Negative `top` is safe in both directions because a document never scrolls
  // above its origin. Found by rendering the Arabic page, 2026-08-30.
  hiddenHost.style.cssText =
    'position:absolute;left:0;top:-99999px;width:1px;height:1px;overflow:hidden';
  document.body.appendChild(hiddenHost);
  return hiddenHost;
}

/** Run fn with `el` guaranteed to be rendered, restoring it afterwards. */
export function whileRendered(el, fn) {
  if (el.isConnected) return fn();
  const parent = el.parentNode, next = el.nextSibling;
  host().appendChild(el);
  try { return fn(); }
  finally {
    el.remove();
    if (parent) parent.insertBefore(el, next);
  }
}

function svgEl(name, attrs) {
  const e = document.createElementNS(SVGNS, name);
  for (const k in attrs) if (attrs[k] != null) e.setAttribute(k, String(attrs[k]));
  return e;
}

let uid = 0;
const nextId = p => p + '-' + (++uid).toString(36) + Date.now().toString(36).slice(-4);

/* ------------------------------------------------------------------- Word  */

export class Word {
  constructor(el, page) { this.el = el; this._page = page; }
  get wordKey()   { return this.el.dataset.wordKey; }
  get _keyParts() { return this.wordKey.split(':').map(Number); }
  get surah() { return this._keyParts[0]; }
  get ayah()  { return this._keyParts[1]; }
  /** Which word of its ayah this is — the third number of the word key. */
  get number() { return this._keyParts[2]; }
  get ayahKey()   { return this.surah + ':' + this.ayah; }
  get line()  { const l = this.el.closest('g.line'); return l ? Number(l.dataset.line) : null; }
  /** All the forms. FORMAT §6.1. A page carries only `text` inline; the
   *  others come from the page's sidecar once it is attached
   *  (`page.attachWords`), and are `null` until then. */
  get text() {
    const out = {};
    for (const f of TEXT_FORMS) out[f] = this.form(f);
    return out;
  }
  /** One text form: the inline attribute when the page carries it
   *  (`text`), else the attached sidecar, else `null`. */
  form(which = 'text') {
    const v = this.el.dataset[datasetKey(which)];
    if (v != null) return v;
    const rec = this._page && this._page._forms ? this._page._forms.get(this.wordKey) : null;
    return rec && rec[which] != null ? rec[which] : null;
  }
  /** The signs written with the word (waqf, sajdah, division), in the order
   *  they are read: `{kind, side, sign}`. `[]` for a word without any, `null`
   *  when no sidecar is attached. FORMAT §6.1. */
  get signs() {
    const rec = this._page && this._page._forms ? this._page._forms.get(this.wordKey) : null;
    return rec ? (rec.signs || []) : null;
  }
  /** The path that draws sign number `i` of `signs`, or null. It is inside the
   *  word, or outside it with the word's key in `data-sign-word` (one sajdah
   *  line can serve several words). */
  signPath(i) {
    const n = cssq(i);
    return this.el.querySelector(`path[data-sign="${n}"]`)
      || this._page.el.querySelector(`path[data-sign="${n}"][data-sign-word~="${cssq(this.wordKey)}"]`);
  }
  /** Bounding box in the page's own viewBox units. */
  box() { return boxInView(this._page.el, this.el); }
  /** Every path of the word, at any depth: on a letter page the ink sits one
   *  level down, inside `g.letter` (FORMAT §6.9), so never `g.word > path`. */
  paths() { return [...this.el.querySelectorAll('path')]; }

  /* ---- the letter layer (letter pages only; FORMAT §6.9) ----
   * On a word page every one of these fails soft: an empty list or null,
   * never a throw. `page.hasLetters` says which kind of page you have. */

  /** The word's letters in reading order (`data-index`). `[]` on a word page. */
  letters() {
    return [...this.el.querySelectorAll('g.letter')]
      .map(e => new Letter(e, this))
      .sort((a, b) => a.index - b.index);
  }
  /** Letter number `i` (0-based, `data-index`), or null. */
  letter(i) {
    const e = this.el.querySelector(`g.letter[data-index="${cssq(i)}"]`);
    return e ? new Letter(e, this) : null;
  }
  /** The letter that draws code point `offset` of the word's text:
   *  the letter group whose `data-at` is `offset`, else the letter holding a
   *  mark path with that `data-at`. null for a word-level mark (one that
   *  belongs to no letter), an offset nothing draws, and on a word page. */
  letterAt(offset) {
    const v = cssq(offset);
    let e = this.el.querySelector(`g.letter[data-at="${v}"]`);
    if (!e) { const p = this.el.querySelector(`g.letter path[data-at="${v}"]`); e = p && p.closest('g.letter'); }
    return e ? new Letter(e, this) : null;
  }
  /** Marks of the word that belong to no single letter — on a letter page,
   *  the mark paths left as direct children of the word group. `[]` on a
   *  word page, where no mark is a letter's. */
  wordMarks() {
    if (!this.el.querySelector('g.letter')) return [];
    return [...this.el.querySelectorAll('path[data-mark]')].filter(p => !p.closest('g.letter'));
  }
  toString() { return this.wordKey; }
}

/**
 * One letter of a word: a `<g class="letter">` with its body ink and its own
 * marks (FORMAT §6.9). Only letter pages have them. Addressed by word key +
 * `index` (its place in the word's letter sequence) or by `at` (the code-point
 * offset, in the word's text, of the character it draws).
 */
export class Letter {
  constructor(el, word) { this.el = el; this.word = word; this._page = word._page; }
  get wordKey() { return this.word.wordKey; }
  get ayahKey() { return this.word.ayahKey; }
  get line()    { return this.word.line; }
  /** 0-based place in the word, reading order. */
  get index()   { return Number(this.el.dataset.index); }
  /** The letter as the word's text writes it (`data-text`). */
  get text()    { return this.el.dataset.text ?? ''; }
  /** Code-point offset into the word's text, or null if absent. */
  get at()      { const v = this.el.dataset.at; return v == null || v === '' ? null : Number(v); }
  /** The character at `at` in the word's text: the code point this ink
   *  draws. null when `data-at` is missing. */
  get character() {
    const q = this.word.form('text'), at = this.at;
    return q == null || at == null ? null : ([...q][at] ?? null);
  }
  /** `wordKey/index` — unique on the page, stable across builds of the same
   *  segmentation. A label, not a key the files carry. */
  get key()     { return this.wordKey + '/' + this.index; }
  /** Every path of the letter: body first, then its marks as the file has them. */
  paths()  { return [...this.el.querySelectorAll('path')]; }
  /** The body ink (`data-kind="body"`): a whole contour, or a cut piece. */
  body()   { return [...this.el.querySelectorAll('path[data-kind="body"]')]; }
  /** Whether any body piece was cut from a joined contour (`data-cut="1"`). */
  get isCut() { return !!this.el.querySelector('path[data-kind="body"][data-cut="1"]'); }
  /**
   * The letter's named marks, in text order (`data-at`; FORMAT §6.9 — the
   * file's own order is the order the ink was found). Selected on
   * `data-mark`, so the two kinds of body that are also a mark (the dagger
   * alif drawn as a letter, the fused hamzah: `path[data-kind="body"][data-mark]`)
   * are included, exactly as `page.marks()` includes them.
   */
  marks() {
    return [...this.el.querySelectorAll('path[data-mark]')].sort((a, b) => atOf(a) - atOf(b));
  }
  /** The marks' `data-mark` names, in the same order. */
  markNames() { return this.marks().map(p => p.dataset.mark); }
  /** Bounding box in the page's viewBox units, marks included. */
  box() { return boxInView(this._page.el, this.el); }
  toString() { return this.key; }
}
const atOf = p => { const v = p.dataset.at; return v == null || v === '' ? Infinity : Number(v); };

export class Ayah {
  constructor(ayahKey, fragments, page) { this.ayahKey = ayahKey; this.fragments = fragments; this._page = page; }
  get surah() { return Number(this.ayahKey.split(':')[0]); }
  get number() { return Number(this.ayahKey.split(':')[1]); }
  /** How many fragments the file says this ayah has on this page (FORMAT §7). */
  get fragmentCount() { return Number(this.fragments[0]?.dataset.ayahFragments || this.fragments.length); }
  get isComplete() { return this.fragmentCount === this.fragments.length; }
  get markId() { return this.fragments[0]?.dataset.ayahMark || null; }
  get mark() { const id = this.markId; return id ? this._page.el.querySelector('#' + CSS.escape(id)) : null; }
  get lines() { return [...new Set(this.fragments.map(f => Number(f.closest('g.line').dataset.line)))]; }
  words() { return this.fragments.flatMap(f => [...f.querySelectorAll('g.word')]).map(e => new Word(e, this._page)); }
  text(form = 'text') { return this.words().map(w => w.form(form)).join(' '); }
}

export class Line {
  constructor(el, page) { this.el = el; this._page = page; }
  get number() { return Number(this.el.dataset.line); }
  words() { return [...this.el.querySelectorAll('g.word')].map(e => new Word(e, this._page)); }
  text(form = 'text') { return this.words().map(w => w.form(form)).join(' '); }
  /** true for the 226 header lines that hold a banner and no words. */
  get isHeader() { return !this.el.querySelector('g.word'); }
  box() { return boxInView(this._page.el, this.el); }
}

/* ------------------------------------------------------------- geometry ---- */

/** An element's box in the root <svg>'s viewBox units.
 *  Every g.line has its own frame (FORMAT §5.2) and the page frame flips y,
 *  so a raw getBBox() is meaningless across lines — compose the CTM. */
export function boxInView(svg, el) {
  return whileRendered(svg, () => {
    const b = el.getBBox();
    let m = null;
    /* getCTM() maps to the nearest VIEWPORT — that is CSS pixels, AFTER the
     * viewBox scaling, so it silently returns the wrong units for anything
     * you then write back into the file as a viewBox coordinate. Compose the
     * screen CTMs instead: svg.getScreenCTM() maps viewBox units to screen,
     * so its inverse takes the element's screen box back into viewBox units. */
    const s = svg.getScreenCTM(), e = el.getScreenCTM();
    if (s && e) m = s.inverse().multiply(e);
    if (!m) { try { m = el.getCTM(); } catch (_) { /* detached */ } }
    if (!m) return { x: b.x, y: b.y, w: b.width, h: b.height, x0: b.x, y0: b.y, x1: b.x + b.width, y1: b.y + b.height };
    const pt = (x, y) => {
      const p = svg.createSVGPoint(); p.x = x; p.y = y; return p.matrixTransform(m);
    };
    const c = [pt(b.x, b.y), pt(b.x + b.width, b.y),
               pt(b.x, b.y + b.height), pt(b.x + b.width, b.y + b.height)];
    const xs = c.map(p => p.x), ys = c.map(p => p.y);
    const x0 = Math.min(...xs), x1 = Math.max(...xs);
    const y0 = Math.min(...ys), y1 = Math.max(...ys);
    return { x: x0, y: y0, w: x1 - x0, h: y1 - y0, x0, y0, x1, y1 };
  });
}

function unionBox(boxes) {
  if (!boxes.length) return null;
  return boxes.reduce((a, b) => ({
    x0: Math.min(a.x0, b.x0), y0: Math.min(a.y0, b.y0),
    x1: Math.max(a.x1, b.x1), y1: Math.max(a.y1, b.y1)
  }), boxes[0]);
}
const withWH = b => b && ({ ...b, x: b.x0, y: b.y0, w: b.x1 - b.x0, h: b.y1 - b.y0 });

/* ------------------------------------------------------------- MushafPage -- */

export class MushafPage {
  /**
   * Wrap an <svg> element. Does NOT clone and does NOT mutate it — if you
   * pass a live page and then call a mutating method, your page changes.
   * Use .clone() first if that is not what you want.
   */
  constructor(el, { number = null, stripPolygons = false } = {}) {
    if (!el || el.nodeName.toLowerCase() !== 'svg') throw new TypeError('MushafPage needs an <svg> element');
    this.el = el;
    this.number = number;
    this._forms = null;
    if (stripPolygons) this.stripPolygons();
  }

  /**
   * Attach the page's text sidecar, `index/by-page/NNN.json`. A production
   * page carries `data-text` only (FORMAT §6.1); `text_standard`, `search` and
   * `signs` live in the sidecar, and `word.form()`, `word.text`, `word.signs`,
   * `page.text()` and `page.search()` read them from here once attached.
   * Accepts the sidecar object (`{words: [...]}`), an array of its word
   * records, or an object / Map keyed by wordKey. Returns the record count.
   * Carried by `clone()`. `createLoader({words: true})` does this for you.
   */
  attachWords(data) {
    let recs;
    if (!data) recs = [];
    else if (Array.isArray(data)) recs = data;
    else if (Array.isArray(data.words)) recs = data.words;
    else if (data instanceof Map) recs = [...data.values()];
    else recs = Object.values(data);
    /* The shipped sidecar spells the key `word_key` (index/by-page/NNN.json,
     * every release from v1.1.0); `wordKey` is accepted for records a caller
     * builds in JavaScript. Keying on `wordKey` alone attached nothing from
     * the real file — every form stayed null and search() kept throwing. */
    const m = new Map();
    for (const r of recs) {
      const k = r && (r.word_key ?? r.wordKey);
      if (k) m.set(k, r);
    }
    this._forms = m;
    return m.size;
  }

  /** Is `form` readable for this page's words — inline, or attached? */
  hasForm(form = 'search') {
    if (form === 'text') return true;
    const w = this.el.querySelector('g.word');
    if (w && w.dataset[datasetKey(form)] != null) return true;
    return !!(this._forms && this._forms.size);
  }

  /** The form for copying and for screen readers: `text_standard` when the
   *  sidecar is attached, else `text`, whose code points need the font of the
   *  Complex. */
  get plainForm() { return this.hasForm('text_standard') ? 'text_standard' : 'text'; }

  /** Parse SVG source. Returns a page you own. */
  static parse(text, opts = {}) {
    const doc = new DOMParser().parseFromString(text, 'image/svg+xml');
    if (doc.querySelector('parsererror')) throw new Error('could not parse page SVG');
    const el = document.importNode(doc.documentElement, true);
    return new MushafPage(el, { stripPolygons: true, ...opts });
  }

  /** Fetch + parse one page. `n` is 1..604. */
  static async load(n, opts = {}) { return createLoader(opts)(n); }

  /* ---- identity ---- */

  /** dev | production, by whether the ligature layer is present (FORMAT §2).
   *  A letter page has no ligature layer in either profile — the letter groups
   *  replace it — so there the dev-only `data-element-id` decides. */
  get profile() {
    return this.el.querySelector('g.ligature, path[data-element-id]') ? 'dev' : 'production';
  }

  /** How deep this file goes, as the root says (`data-decomposition`, FORMAT
   *  §6.6): `'word'`, `'letter'`, `'ayah'` — or, for a file without the
   *  attribute, `'letter'` / `'word'` by what it holds, and null if neither. */
  get decomposition() {
    const d = this.el.getAttribute('data-decomposition');
    if (d) return d;
    if (this.el.querySelector('g.letter')) return 'letter';
    return this.el.querySelector('g.word') ? 'word' : null;
  }

  /** Can this page address letters? True on a letter page (schema 2.0.0),
   *  false on a word page, where every letter method returns [] or null.
   *  Read off the file, never off a version string. */
  get hasLetters() {
    return this.el.getAttribute('data-decomposition') === 'letter' || !!this.el.querySelector('g.letter');
  }

  /** Letter groups on the page; 0 on a word page. */
  get letterCount() { return this.el.querySelectorAll('g.word g.letter').length; }

  /** Read off the file. Pages 1-2 do not use 0 0 345 550. */
  get viewBox() {
    const v = (this.el.getAttribute('viewBox') || '').trim().split(/[\s,]+/).map(Number);
    if (v.length !== 4 || v.some(Number.isNaN)) throw new Error('page has no usable viewBox');
    return { x: v[0], y: v[1], w: v[2], h: v[3] };
  }

  /** The dev-only invisible ayahPolygon layer: different frame, last in
   *  document order, swallows pointer events. Removed by default on load. */
  stripPolygons() {
    const n = this.el.querySelectorAll('path.ayahPolygon');
    n.forEach(p => p.remove());
    return n.length;
  }

  /** Deep copy, with every id namespaced so two copies can share a document. */
  clone() {
    const svg = this.el.cloneNode(true);
    const tag = nextId('m') + '-';
    svg.removeAttribute('id');
    svg.querySelectorAll('[id]').forEach(e => { e.id = tag + e.id; });
    svg.querySelectorAll('g.ayah-fragment[data-ayah-mark]').forEach(g => { g.dataset.ayahMark = tag + g.dataset.ayahMark; });
    const c = new MushafPage(svg, { number: this.number });
    c._forms = this._forms;           // the sidecar is data about the page, not about this element
    return c;
  }

  /* ---- structure ---- */

  lineNumbers() { return this.lines().map(l => l.number); }
  lines() { return [...this.el.querySelectorAll('g.line')].map(e => new Line(e, this)); }
  line(n) { const e = this.el.querySelector(`g.line[data-line="${n}"]`); return e ? new Line(e, this) : null; }
  /** Printed lines that hold words (header lines excluded). */
  textLines() { return this.lines().filter(l => !l.isHeader); }

  get wordCount() { return this.el.querySelectorAll('g.word').length; }

  words(sel = {}) {
    let list = [...this.el.querySelectorAll('g.word')];
    if (sel.line != null) list = list.filter(w => w.closest('g.line')?.dataset.line === String(sel.line));
    if (sel.ayah) list = list.filter(w => w.closest('g.ayah-fragment')?.dataset.ayahKey === sel.ayah);
    if (sel.surah != null) list = list.filter(w => w.dataset.wordKey.startsWith(sel.surah + ':'));
    if (sel.wordKeys) { const s = new Set(sel.wordKeys); list = list.filter(w => s.has(w.dataset.wordKey)); }
    return list.map(e => new Word(e, this));
  }
  word(wordKey) {
    const e = this.el.querySelector(`g.word[data-word-key="${cssq(wordKey)}"]`);
    return e ? new Word(e, this) : null;
  }

  /* ---- letters (letter pages; [] / null on a word page) ---- */

  /** Every letter of a target — the same targets as `resolve()` — in reading
   *  order, word by word. `[]` on a word page. */
  letters(target = 'page') {
    if (!this.hasLetters) return [];
    return this.resolve(target).flatMap(w => w.letters());
  }
  /** One letter by word key and 0-based index. null if either is absent. */
  letter(wordKey, index) {
    const w = this.word(wordKey);
    return w ? w.letter(index) : null;
  }
  /** One letter by word key and code-point offset in its text (`data-at`). */
  letterAt(wordKey, offset) {
    const w = this.word(wordKey);
    return w ? w.letterAt(offset) : null;
  }
  /** The letter a `g.letter` element, or any node inside one, belongs to. */
  letterOf(node) {
    const el = node && (node.nodeType === 1 ? node : node.parentElement);
    const g = el && el.closest ? el.closest('g.letter') : null;
    const w = g && g.closest('g.word');
    return g && w && this.el.contains(g) ? new Letter(g, new Word(w, this)) : null;
  }

  /** Ayah keys on this page, in reading order, deduplicated. */
  ayahKeys() {
    const seen = new Set(), out = [];
    for (const g of this.el.querySelectorAll('g.ayah-fragment')) {
      const a = g.dataset.ayahKey;
      if (a && !seen.has(a)) { seen.add(a); out.push(a); }
    }
    return out;
  }
  ayahs() { return this.ayahKeys().map(a => this.ayah(a)); }
  /** The WHOLE ayah — all its fragments. Never fragment 1 of N. FORMAT §7. */
  ayah(ayahKey) {
    const frags = [...this.el.querySelectorAll(`g.ayah-fragment[data-ayah-key="${cssq(ayahKey)}"]`)];
    return frags.length ? new Ayah(ayahKey, frags, this) : null;
  }

  /* ---- metadata: the "no database" story ---- */

  /** Surah records. Banner attributes exist only on a surah's first page
   *  (FORMAT §6.6); surahs merely present on the page come back with
   *  hasBanner:false and only their number. */
  surahs() {
    const out = new Map();
    for (const g of this.el.querySelectorAll('g.surah-name, g.basmalah')) {
      const d = g.dataset, n = Number(d.sid);
      const rec = out.get(n) || { number: n, hasBanner: false, hasBasmalah: false };
      rec.arabic = d.surahNameAr; rec.latin = d.surahNameLatin; rec.english = d.surahNameEn;
      rec.revelationPlace = d.revelationPlace;
      rec.ayahCount = d.ayahCount != null ? Number(d.ayahCount) : undefined;
      if (g.classList.contains('surah-name')) rec.hasBanner = true; else rec.hasBasmalah = true;
      out.set(n, rec);
    }
    for (const w of this.el.querySelectorAll('g.word')) {
      const n = Number(w.dataset.wordKey.split(':')[0]);
      if (!out.has(n)) out.set(n, { number: n, hasBanner: false, hasBasmalah: false });
    }
    return [...out.values()].sort((a, b) => a.number - b.number);
  }

  /** Divisions that START on this page. All 240 rubʿ boundaries are tagged
   *  even where no rosette is drawn (FORMAT §9.6). */
  divisions() {
    const out = { juz: [], hizb: [], nisf: [], rubu_al_hizb: [] };
    const keys = { juz: 'juzStart', hizb: 'hizbStart', nisf: 'nisfStart', rubu_al_hizb: 'rubuAlHizbStart' };
    for (const k in keys) {
      const seen = new Set();
      for (const g of this.el.querySelectorAll(`g.ayah-fragment[data-${k.replace(/_/g, '-')}-start]`)) {
        const n = Number(g.dataset[keys[k]]), ayahKey = g.dataset.ayahKey;
        const id = n + '@' + ayahKey;
        if (seen.has(id)) continue;      // repeated on every fragment
        seen.add(id);
        out[k].push({ n, ayahKey, line: Number(g.closest('g.line').dataset.line) });
      }
      out[k].sort((a, b) => a.n - b.n);
    }
    return out;
  }

  /** The DRAWN hizb/rubʿ rosettes (199 corpus-wide for 240 boundaries). */
  divisionMarks() {
    return [...this.el.querySelectorAll('g.division-mark')].map(g => ({
      el: g, ayahKey: g.dataset.ayahKey,
      rubu_al_hizb: Number(g.dataset.rubuAlHizb), rubuAlHizbInHizb: Number(g.dataset.rubuAlHizbInHizb),
      nisf: Number(g.dataset.nisf), hizb: Number(g.dataset.hizb), juz: Number(g.dataset.juz)
    }));
  }

  /** Sajdah sites, counted by the SIGN not the group: two sites in the corpus
   *  are split into two groups with unreliable data-ayah-key (FORMAT §10.6). */
  sajdahs() {
    return [...this.el.querySelectorAll('path[data-mark="sajdah_mark"]')].map(p => {
      const g = p.closest('g.sajdah-mark');
      return { el: g || p, sign: p, ayahKey: (g && g.dataset.ayahKey) || p.dataset.ayahKey || null,
               line: g ? Number(g.closest('g.line')?.dataset.line) || null : null };
    });
  }

  /** One record per ayah marker, `g.ayah-mark[data-ayah-key]`. Since 2026-09-04
   *  every marker group carries data-ayah-key; the filter still excludes the 12
   *  id-less "decorative" groups of page files built before that. On pages
   *  1-2 the artwork draws each ring twice and the copy sits inside the same
   *  group as [data-duplicate] (FORMAT §9.2): `ring` is the first, `ringCopies`
   *  the rest, so a replacement ring can hide them too. */
  ayahMarks() {
    return [...this.el.querySelectorAll('g.ayah-mark[data-ayah-key]')].map(g => ({
      el: g, ayahKey: g.dataset.ayahKey, id: g.id,
      ring: g.querySelector('[data-kind="ayah_mark_ornament"]:not([data-duplicate])'),
      ringCopies: [...g.querySelectorAll('[data-kind="ayah_mark_ornament"][data-duplicate]')],
      numeral: g.querySelector('[data-kind="ayah_number"]')
    }));
  }
  /** Every .ayah-mark group, the id-less groups of older page files included. */
  ayahMarkGroups() { return [...this.el.querySelectorAll('g.ayah-mark')]; }

  summary() {
    const vb = this.viewBox, lines = this.lines();
    return {
      page: this.number, profile: this.profile,
      viewBox: vb, lines: lines.length,
      textLines: lines.filter(l => !l.isHeader).length,
      words: this.wordCount, ayahs: this.ayahKeys().length,
      surahs: this.surahs().map(s => s.number),
      ayahMarks: this.ayahMarks().length,
      decorativeAyahMarks: this.ayahMarkGroups().length - this.ayahMarks().length,
      sajdahs: this.sajdahs().length, divisionMarks: this.divisionMarks().length,
      divisions: this.divisions()
    };
  }

  /* ---- targets: everything below accepts the same `target` ---- */

  /**
   * Resolve a target to Word[].
   *   'page' | '*'            every word
   *   '2:255'                 an ayah (all its fragments, all its lines)
   *   '2:255:3'               one word
   *   {line: 7} {ayah}{wordKeys}{surah}   a selector
   *   Word | Word[] | Element | Element[]
   */
  resolve(target) {
    if (target == null || target === 'page' || target === '*') return this.words();
    if (typeof target === 'string') {
      const n = target.split(':').length;
      if (n === 3) { const w = this.word(target); return w ? [w] : []; }
      if (n === 2) { const a = this.ayah(target); return a ? a.words() : []; }
      return this.words({ surah: Number(target) });
    }
    if (Array.isArray(target)) return target.flatMap(t => this.resolve(t));
    if (target instanceof Word) return [target];
    if (target instanceof Letter) return [target.word];
    if (target instanceof Ayah) return target.words();
    if (target instanceof Line) return target.words();
    if (target && target.nodeType === 1) {
      if (target.classList.contains('word')) return [new Word(target, this)];
      const up = target.closest && target.closest('g.word');
      if (up && target.classList.contains('letter')) return [new Word(up, this)];
      return [...target.querySelectorAll('g.word')].map(e => new Word(e, this));
    }
    if (typeof target === 'object') return this.words(target);
    return [];
  }

  /**
   * What highlight() and band() paint: letters where the target names
   * letters — a Letter, a `g.letter` element, `{wordKey, letter: i}` or
   * `{wordKey, at: n}`, or an array of them — otherwise the words of
   * resolve(). Both kinds carry paths(), box() and line. A letter target on a
   * word page resolves to nothing, so the paint is a no-op (count 0).
   */
  _inkUnits(target) {
    if (Array.isArray(target)) return target.flatMap(t => this._inkUnits(t));
    if (target instanceof Letter) return [target];
    if (target && target.nodeType === 1 && target.classList.contains('letter')) {
      const l = this.letterOf(target); return l ? [l] : [];
    }
    if (target && typeof target === 'object' && !(target instanceof Word) && target.wordKey != null &&
        (target.letter != null || target.at != null)) {
      const l = target.letter != null ? this.letter(target.wordKey, target.letter)
                                      : this.letterAt(target.wordKey, target.at);
      return l ? [l] : [];
    }
    return this.resolve(target);
  }

  /* ---- text ---- */

  /**
   * Text of any target, in any form. Line breaks are the mushaf's own.
   * FORMAT §9.4: never tokenise on whitespace — data-word-key is the word key.
   * The forms have no signs. `signs: true` puts them back (needs the sidecar).
   */
  text(target = 'page', { form = 'text', signs = false, wordSep = ' ', lineSep = '\n' } = {}) {
    if (signs && !this._forms) throw new Error('the signs are in index/by-page/NNN.json: attach it with page.attachWords()');
    const words = this.resolve(target);
    let out = '', prevLine = null;
    for (const w of words) {
      const v = w.form(form);
      if (v == null) continue;
      if (out) out += (prevLine !== null && w.line !== prevLine) ? lineSep : wordSep;
      out += signs ? withSigns(v, w.signs) : v;
      prevLine = w.line;
    }
    return out;
  }

  /* ---- search ---- */

  /**
   * Search this page's words.
   * Defaults to the `search` form, the diacritic-free modern spelling,
   * normalised — so a plain typed query works. FORMAT §6.1: never search the
   * rasm. The form comes from the sidecar: attach it
   * first (`page.attachWords`, or `createLoader({words: true})`).
   */
  search(query, {
    form = 'search', mode = 'includes', normalize = true, loose = true, limit = Infinity
  } = {}) {
    const q0 = String(query ?? '');
    if (!q0.trim()) return [];
    if (!this.hasForm(form)) {
      throw new Error(`text form '${form}' is not on this page: a page carries ` +
        `data-text only. Attach the sidecar first — page.attachWords(await (await ` +
        `fetch('index/by-page/NNN.json')).json()) — or load with createLoader({words: true}).`);
    }
    const words = this.words();
    const key = normalize ? normalizeQuery : (s => String(s ?? ''));

    const run = (needle, keyFn) => {
      const out = [];
      let re = null;
      if (mode === 'regex') re = needle instanceof RegExp ? needle : new RegExp(needle, 'u');
      for (const w of words) {
        const raw = w.form(form);
        if (raw == null) continue;
        const hay = keyFn(raw);
        let hit = false, index = -1;
        if (mode === 'regex') { const m = re.exec(hay); hit = !!m; index = m ? m.index : -1; }
        else if (mode === 'exact') { hit = hay === needle; index = hit ? 0 : -1; }
        else if (mode === 'prefix') { hit = hay.startsWith(needle); index = hit ? 0 : -1; }
        else { index = hay.indexOf(needle); hit = index >= 0; }
        if (hit) { out.push({ word: w, wordKey: w.wordKey, value: raw, index }); if (out.length >= limit) break; }
      }
      return out;
    };

    let hits = run(mode === 'regex' ? q0 : key(q0), key);
    /* second pass only when the strict pass found nothing, so a query that
     * already worked is never silently widened */
    if (!hits.length && loose && mode !== 'regex' && normalize) hits = run(loosenQuery(q0), loosenQuery);
    return hits;
  }

  /* ---- highlighting ---- */

  /** Recolour a target's ink. Returns a handle that restores the exact
   *  previous inline value. Mutates THIS page. */
  highlight(target, { className = null, fill = '#c0392b', opacity = null } = {}) {
    const paths = this._inkUnits(target).flatMap(w => w.paths());
    const prev = paths.map(p => [p, p.style.fill, p.style.opacity]);
    for (const p of paths) {
      if (className) p.classList.add(className);
      if (fill) p.style.fill = fill;
      if (opacity != null) p.style.opacity = String(opacity);
    }
    return {
      paths, count: paths.length,
      remove() {
        for (const [p, f, o] of prev) {
          if (className) p.classList.remove(className);
          p.style.fill = f || ''; p.style.opacity = o || '';
        }
      }
    };
  }

  /**
   * The vertical band of each printed line, derived from the line PITCH — the
   * midpoints between neighbouring lines — and NOT from each line's bounding
   * box.
   *
   * This distinction is the whole reason the method exists. A line group's box
   * includes ascenders and descenders that overrun into its neighbours, so
   * bands built from it OVERLAP: two adjacent highlighted lines then paint
   * each other's edges twice and the seam reads as a dark stripe. Pitch-derived
   * bands stack flush by construction and cannot overlap. The first and last
   * lines have only one neighbour, so they are clamped to half the pitch on
   * the open side.
   *
   * Values are in viewBox units, keyed by line number. Cached; invalidated by
   * refreshGeometry().
   */
  lineBands() {
    if (this._lineBands) return this._lineBands;
    const rows = [];
    for (const l of this.lines()) {
      const words = l.words();
      if (!words.length) continue;                 // header lines have no band
      const u = unionBox(words.map(w => w.box()));
      rows.push({ line: l.number, mid: (u.y0 + u.y1) / 2, y0: u.y0, y1: u.y1 });
    }
    rows.sort((a, b) => a.mid - b.mid);
    const out = new Map();
    for (let i = 0; i < rows.length; i++) {
      const prev = rows[i - 1], next = rows[i + 1], r = rows[i];
      const halfUp = prev ? (r.mid - prev.mid) / 2 : (next ? (next.mid - r.mid) / 2 : (r.y1 - r.y0));
      const halfDown = next ? (next.mid - r.mid) / 2 : (prev ? (r.mid - prev.mid) / 2 : (r.y1 - r.y0));
      out.set(r.line, { line: r.line, y0: r.mid - halfUp, y1: r.mid + halfDown, mid: r.mid,
                        inkY0: r.y0, inkY1: r.y1 });
    }
    return (this._lineBands = out);
  }

  /**
   * The coloured stripe behind a target: ONE rect per printed line it occupies
   * — never one per word, which would show the gaps between words as notches
   * and vary in height word to word.
   *
   * Horizontal extent comes from the words' INK boxes, so a band never
   * overhangs the text at a line end. Vertical extent comes from the line
   * PITCH (see lineBands()), so bands on adjacent lines stack flush instead of
   * overlapping.
   *
   * All the rects live in ONE group carrying ONE opacity, so where two do
   * touch they stay a single flat tone, and the group is the first child of
   * <svg> with pointer-events:none — behind the ink, and unable to eat a click.
   */
  band(target, {
    padX = 1.2, padY = 0, fill = '#d6a326', opacity = 0.30,
    className = 'mushaf-band', height = 'pitch', seam = 0.25
  } = {}) {
    const byLine = new Map();
    for (const w of this._inkUnits(target)) {
      const b = w.box();                            // INK box: horizontal extent
      const c = byLine.get(w.line);
      byLine.set(w.line, c ? unionBox([c, b]) : b);
    }
    const bands = height === 'pitch' ? this.lineBands() : null;

    const boxes = [];
    for (const [ln, b] of byLine) {
      const v = bands && bands.get(ln);
      boxes.push({
        line: ln, x0: b.x0 - padX, x1: b.x1 + padX,
        y0: v ? v.y0 : b.y0 - padY, y1: v ? v.y1 : b.y1 + padY
      });
    }

    /* ONE PATH, one subpath per printed line.
     *
     * A stack of separate rects shows a hairline seam at every join — the
     * antialiased edges of two abutting shapes do not add up to opaque — so a
     * five-line ayah reads as five stripes instead of one highlight.
     *
     * The subpaths are all wound the SAME direction and the path declares
     * fill-rule="nonzero", which UNIONS them. That is what lets neighbouring
     * subpaths overlap by `seam` to kill the hairline without the overlap
     * painting twice and darkening.
     *
     * fill-rule is set EXPLICITLY and never inherited. The page's own ink is
     * evenodd, where overlapping contours inside one path CANCEL — inheriting
     * it here would turn every overlap into a hole, which is the same trap
     * that once filled the counter of a ح as a solid blob. */
    const order = boxes.slice().sort((a, b) => a.y0 - b.y0);
    const draw = order.map(b => ({ ...b }));
    for (let i = 0; i < draw.length - 1; i++) {
      /* only where two bands actually meet — a highlight on lines 3 and 7
       * must not grow tails into the untouched lines between them */
      if (Math.abs(draw[i + 1].y0 - draw[i].y1) < 0.5) {
        draw[i].y1 += seam / 2;
        draw[i + 1].y0 -= seam / 2;
      }
    }
    const n = v => v.toFixed(3);
    /* every subpath clockwise: same winding, so nonzero unions them */
    const d = draw.map(b =>
      `M${n(b.x0)} ${n(b.y0)}H${n(b.x1)}V${n(b.y1)}H${n(b.x0)}Z`).join('');

    const layer = svgEl('g', { class: className, opacity, 'pointer-events': 'none' });
    const path = svgEl('path', { d, fill, 'fill-rule': 'nonzero', class: className + '-shape' });
    layer.appendChild(path);
    this.el.insertBefore(layer, this.el.firstChild);
    return {
      el: layer, path, d, bands: byLine.size, boxes, seam,
      remove() { layer.remove(); }
    };
  }

  /** Band + ink highlight, the common case. */
  highlightAyah(ayahKey, opts = {}) {
    const band = this.band(ayahKey, opts.band || opts);
    const ink = opts.ink === false ? null : this.highlight(ayahKey, opts.ink || { fill: null, className: 'mushaf-ayah-hl' });
    return { band, ink, bands: band.bands, remove() { band.remove(); ink && ink.remove(); } };
  }

  /** Remove every band this library drew on this page. */
  clearBands(className = 'mushaf-band') {
    const n = this.el.querySelectorAll('g.' + className);
    n.forEach(g => g.remove());
    return n.length;
  }

  /* ---- hit testing ---- */

  /**
   * Widen the tap target without changing a pixel: a transparent stroke
   * behind the fill is still hit-tested. `halo` is in page units.
   */
  enableHitTargets({ halo = 1.6 } = {}) {
    const style = svgEl('style', {});
    style.textContent =
      `g.word path{stroke:transparent;stroke-width:${halo};paint-order:stroke fill;pointer-events:all}`;
    this.el.insertBefore(style, this.el.firstChild);
    return { el: style, remove() { style.remove(); } };
  }

  /** Convert a client (screen) point into this page's viewBox units. */
  clientToView(x, y) {
    const m = this.el.getScreenCTM();
    if (!m) return null;
    const p = this.el.createSVGPoint(); p.x = x; p.y = y;
    return p.matrixTransform(m.inverse());
  }

  /**
   * Which word did the user mean?  Nearest-WITH-DIRECTION, not naive nearest.
   *
   * The point is resolved to a printed line first (by vertical band), then to
   * a word on that line. A point in the GAP between two words is awarded with
   * a bias toward the PRECEDING word, because in this print a word's trailing
   * ink — the tanwin of a final ة, the small waw of a pronominal suffix —
   * is drawn into the following gap (FORMAT §9.9, §9.10). Naive nearest gets
   * those gaps wrong systematically, always in the same direction.
   *
   * @param gapBias 0..1, share of a gap awarded to the preceding word.
   */
  hitTest(x, y, { space = 'client', maxDistance = Infinity, gapBias = 0.6 } = {}) {
    let px = x, py = y;
    if (space === 'client') {
      const p = this.clientToView(x, y);
      if (!p) return null;
      px = p.x; py = p.y;
    }
    const cache = this._hitCache || (this._hitCache = new Map());
    const boxes = [];
    for (const w of this.words()) {
      let b = cache.get(w.wordKey);
      if (!b) { b = w.box(); cache.set(w.wordKey, b); }
      boxes.push({ w, b });
    }
    if (!boxes.length) return null;

    /* exact hit first */
    for (const { w, b } of boxes) {
      if (px >= b.x0 && px <= b.x1 && py >= b.y0 && py <= b.y1) return hit(w, 0, true);
    }

    /* choose the printed line by vertical distance to its band */
    const byLine = new Map();
    for (const e of boxes) {
      const k = e.w.line;
      const g = byLine.get(k) || [];
      g.push(e); byLine.set(k, g);
    }
    let best = null;
    for (const [ln, group] of byLine) {
      const u = unionBox(group.map(e => e.b));
      const dy = py < u.y0 ? u.y0 - py : py > u.y1 ? py - u.y1 : 0;
      if (!best || dy < best.dy) best = { ln, group, dy, u };
    }
    if (!best) return null;

    /* on that line, award the gap with direction.
     * Reading order is right-to-left, so the PRECEDING word is the one with
     * the larger x. Sort by descending x0 = reading order. */
    const row = best.group.slice().sort((a, b) => b.b.x1 - a.b.x1);
    let chosen = null;
    for (let i = 0; i < row.length; i++) {
      const cur = row[i], nxt = row[i + 1];
      if (px <= cur.b.x1 && px >= cur.b.x0) { chosen = cur; break; }
      if (nxt && px < cur.b.x0 && px > nxt.b.x1) {
        /* the gap between cur (preceding, to the right) and nxt (following) */
        const edge = cur.b.x0 - (cur.b.x0 - nxt.b.x1) * gapBias;
        chosen = px >= edge ? cur : nxt;
        break;
      }
    }
    if (!chosen) {
      /* outside the row entirely: nearest end */
      let d0 = Infinity;
      for (const e of row) {
        const d = gapTo(e.b);
        if (d < d0) { d0 = d; chosen = e; }
      }
    }
    /* distance is always to the CHOSEN WORD's own box, never to the line
     * band — otherwise a point a line's height away reports zero. */
    const dist = chosen ? gapTo(chosen.b) : Infinity;
    if (!chosen || dist > maxDistance) return null;
    return hit(chosen.w, dist, false);

    function gapTo(b) {
      const dx = px < b.x0 ? b.x0 - px : px > b.x1 ? px - b.x1 : 0;
      const dy = py < b.y0 ? b.y0 - py : py > b.y1 ? py - b.y1 : 0;
      return Math.hypot(dx, dy);
    }

    function hit(w, distance, exact) {
      return { word: w, wordKey: w.wordKey, ayahKey: w.ayahKey, line: w.line, distance, exact };
    }
  }

  /**
   * Which LETTER is at this point? null on a word page, and null when no word
   * is within `maxDistance`.
   *
   * Two steps, the word first: the point goes through hitTest() — so the
   * line, the gap bias and `maxDistance` mean exactly what they mean for
   * words — or straight to `word` when the caller already knows it. Then,
   * inside that word, the letter whose INK is under the point (the path's own
   * fill, `isPointInFill`, so a mark sitting over its neighbour's box still
   * answers for its own letter), else the letter whose box is nearest.
   * Letter boxes overlap — a joined letter's box covers its neighbour's
   * stroke — so a box test alone would answer wrongly on most joins.
   *
   * @returns {letter, word, wordKey, index, at, ayahKey, line, distance, exact}
   *          `exact` is true only when the point is on the letter's ink;
   *          `distance` is from the point to the letter's box, in viewBox units.
   */
  letterHitTest(x, y, { space = 'client', maxDistance = Infinity, gapBias = 0.6, word = null } = {}) {
    if (!this.hasLetters) return null;
    let px = x, py = y;
    if (space === 'client') {
      const p = this.clientToView(x, y);
      if (!p) return null;
      px = p.x; py = p.y;
    }
    let w = word;
    if (w && !(w instanceof Word)) w = this.resolve(w)[0] || null;
    /* Word boxes overlap where a word's tail runs under its neighbour, and
     * hitTest() answers a point inside two boxes with the first. The INK
     * decides: test the letters of every word whose box holds the point, the
     * hitTest() word first, before falling back to boxes in that word. */
    let candidates = [];
    if (!w) {
      const h = this.hitTest(px, py, { space: 'view', maxDistance, gapBias });
      w = h && h.word;
      if (!w) return null;
      const cache = this._hitCache || (this._hitCache = new Map());
      for (const o of this.words({ line: w.line })) {
        if (o.wordKey === w.wordKey) continue;
        let b = cache.get(o.wordKey);
        if (!b) { b = o.box(); cache.set(o.wordKey, b); }
        if (px >= b.x0 && px <= b.x1 && py >= b.y0 && py <= b.y1) candidates.push(o);
      }
    }
    const letters = w.letters();
    if (!letters.length) return null;
    const inkLetters = letters.concat(candidates.flatMap(o => o.letters()));
    const svg = this.el;

    /* ink first: is the point inside one of this letter's filled paths? */
    const inked = whileRendered(svg, () => {
      const vp = svg.createSVGPoint(); vp.x = px; vp.y = py;
      const toScreen = svg.getScreenCTM();
      if (!toScreen) return null;
      const sp = vp.matrixTransform(toScreen);
      for (const l of inkLetters) {
        for (const p of l.paths()) {
          const m = p.getScreenCTM();
          if (!m || typeof p.isPointInFill !== 'function') continue;
          const lp = sp.matrixTransform(m.inverse());
          if (p.isPointInFill(lp)) return l;
        }
      }
      return null;
    });
    if (inked) return rec(inked, 0, true);

    /* else the nearest letter box; the smaller box wins a tie, since a
     * point inside two boxes is far likelier on the narrow letter */
    let best = null;
    for (const l of letters) {
      const b = l.box();
      const dx = px < b.x0 ? b.x0 - px : px > b.x1 ? px - b.x1 : 0;
      const dy = py < b.y0 ? b.y0 - py : py > b.y1 ? py - b.y1 : 0;
      const d = Math.hypot(dx, dy), area = b.w * b.h;
      if (!best || d < best.d - 1e-9 || (Math.abs(d - best.d) <= 1e-9 && area < best.area)) best = { l, d, area };
    }
    if (!best || best.d > maxDistance) return null;
    return rec(best.l, best.d, false);

    function rec(l, distance, exact) {
      return { letter: l, word: l.word, wordKey: l.wordKey, index: l.index, at: l.at,
               ayahKey: l.ayahKey, line: l.line, distance, exact };
    }
  }

  /** Invalidate the cached geometry (after a layout change). */
  refreshGeometry() { this._hitCache = null; this._lineBands = null; }

  /**
   * One delegated listener that gives you the word or ayah the user MEANT,
   * including taps that land between ink.
   *
   * This is the OVERLAY-FREE path: it listens on the page's container, so it
   * keeps working whether the ink takes pointer events or the shared hit layer
   * does (overlay.mjs). If you are already using the hit layer, prefer
   * onWordClick(page, …) — same answer, one fewer listener.
   */
  onTap(handler, {
    level = 'word', event = 'click', halo = 1.6, maxDistance = 14, gapBias = 0.6, root = null
  } = {}) {
    const targets = halo ? this.enableHitTargets({ halo }) : null;
    const self = this;
    const host = root || this.el.parentElement || this.el;
    const fn = ev => {
      const direct = ev.target.closest ? ev.target.closest('g.word') : null;
      const wordKey = direct ? direct.dataset.wordKey
        : (ev.target.closest && ev.target.closest('[data-word-key]')?.dataset.wordKey) || null;
      let res;
      if (wordKey && self.word(wordKey)) {
        const w = self.word(wordKey);
        res = { word: w, wordKey: w.wordKey, ayahKey: w.ayahKey, line: w.line, distance: 0, exact: true };
      } else {
        res = self.hitTest(ev.clientX, ev.clientY, { maxDistance, gapBias });
      }
      if (!res) return;
      if (level === 'ayah') handler({ ...res, ayah: self.ayah(res.ayahKey) }, ev);
      else if (level === 'letter') {
        /* the word is settled above; the letter is the one under the point in
         * it. On a word page there is none and the handler gets letter: null */
        const lh = self.letterHitTest(ev.clientX, ev.clientY, { maxDistance, gapBias });
        handler(letterResult(res, lh), ev);
      }
      else handler(res, ev);
    };
    host.addEventListener(event, fn);
    return { remove() { host.removeEventListener(event, fn); targets && targets.remove(); } };
  }

  /* ---- marks ---- */

  /**
   * Select mark paths by name, registry family or registry category.
   * Resolved to data-mark names, never to the data-mark-family attribute —
   * see DESIGN.md §6.
   */
  marks(sel = {}) {
    const names = (sel.name || sel.family || sel.category) ? markNames(sel) : null;
    /* `path[data-mark]`, not `path[data-kind="mark"]`: on a letter page the
     * dagger alif drawn as a letter and the two fused hamzahs are a letter's
     * BODY that is also a named mark (FORMAT §6.9). On every word page the
     * two selectors pick the same paths (436,627 each over 604 pages). */
    let list = [...this.el.querySelectorAll('path[data-mark]')];
    if (names) { const s = new Set(names); list = list.filter(p => s.has(p.dataset.mark)); }
    if (sel.wordKey) list = list.filter(p => p.closest('g.word')?.dataset.wordKey === sel.wordKey);
    if (sel.ayah) list = list.filter(p => p.closest('g.ayah-fragment')?.dataset.ayahKey === sel.ayah);
    if (sel.line != null) list = list.filter(p => p.closest('g.line')?.dataset.line === String(sel.line));
    return list;
  }

  /** Restyle marks. Handle restores the previous inline values. */
  styleMarks(sel, style = {}) {
    const paths = Array.isArray(sel) ? sel : this.marks(sel);
    const prev = paths.map(p => [p, p.getAttribute('style')]);
    for (const p of paths) for (const k in style) p.style.setProperty(k, String(style[k]));
    return {
      paths, count: paths.length,
      remove() { for (const [p, s] of prev) s == null ? p.removeAttribute('style') : p.setAttribute('style', s); }
    };
  }

  /** Hide diacritics without touching dots or waqf signs:
   *  page.hideMarks({family: 'diacritic'})  */
  hideMarks(sel) { return this.styleMarks(sel, { display: 'none' }); }

  /* ---- theme ---- */

  /**
   * Every ink path in the mushaf ships as fill="#231f20", so one rule reaches
   * all of them. `paper` becomes a background <rect> sized to the viewBox and
   * inserted first, so the theme survives cropping and raster export instead
   * of living on a container the export does not see.
   */
  theme({ paper, ink, diacritics, dots, waqf, sifr, marker, numeral, marks: byName } = {}) {
    const cls = nextId('mushaf-theme');
    this.el.classList.add(cls);
    const s = [], p = `.${cls} `;
    const nameSel = names => names.map(n => `path[data-mark="${n}"]`).join(',');
    if (ink) s.push(`${p}path{fill:${ink}}`);
    if (diacritics) s.push(names(p, markNames({ family: 'diacritic' }), diacritics));
    if (dots) s.push(names(p, markNames({ family: 'dots' }), dots));
    if (waqf) s.push(names(p, markNames({ family: 'waqf' }), waqf));
    if (sifr) s.push(names(p, markNames({ family: 'sifr' }), sifr));
    if (marker) s.push(`${p}[data-kind="ayah_mark_ornament"]{fill:${marker}}`);
    if (numeral) s.push(`${p}[data-kind="ayah_number"]{fill:${numeral}}`);
    if (byName) for (const n in byName) s.push(`${p}path[data-mark="${n}"]{fill:${byName[n]}}`);

    const style = svgEl('style', {});
    style.textContent = s.join('\n');
    this.el.insertBefore(style, this.el.firstChild);

    let rect = null;
    if (paper) {
      const vb = this.viewBox;
      rect = svgEl('rect', { x: vb.x, y: vb.y, width: vb.w, height: vb.h, fill: paper,
                             class: 'mushaf-paper', 'pointer-events': 'none' });
      this.el.insertBefore(rect, this.el.firstChild);
    }
    const el = this.el;
    return { style, rect, className: cls,
             remove() { style.remove(); rect && rect.remove(); el.classList.remove(cls); } };

    function names(prefix, list, fill) { return `${prefix}:is(${nameSel(list)}){fill:${fill}}`; }
  }

  /* ---- ayah end-marks ---- */

  /**
   * Restyle the ring and the numeral independently, scale the medallion,
   * replace the ring with a shape of your own while keeping the printed
   * numeral, or hide markers entirely.
   * Only real markers (g.ayah-mark[data-ayah-key]) are touched — pages 1-2 carry
   * 12 decorative rosettes with no ayah.
   */
  styleAyahMarks({ ring, numeral, scale, hide = false, replaceRing = null } = {}) {
    const undo = [];
    for (const m of this.ayahMarks()) {
      const g = m.el, prevStyle = g.getAttribute('style');
      undo.push(() => prevStyle == null ? g.removeAttribute('style') : g.setAttribute('style', prevStyle));
      if (hide) { g.style.display = 'none'; continue; }
      if (scale != null) {
        g.style.transformBox = 'fill-box';
        g.style.transformOrigin = 'center';
        g.style.transform = `scale(${scale})`;
      }
      if (numeral && m.numeral) {
        const prev = m.numeral.getAttribute('fill');
        m.numeral.setAttribute('fill', numeral);
        undo.push(() => m.numeral.setAttribute('fill', prev));
      }
      if (!m.ring) continue;
      if (replaceRing) {
        const b = m.ring.getBBox();
        const made = typeof replaceRing === 'function'
          ? replaceRing({ x: b.x, y: b.y, w: b.width, h: b.height,
                          cx: b.x + b.width / 2, cy: b.y + b.height / 2,
                          r: Math.max(b.width, b.height) / 2 }, m)
          : circleRing(b, ring || '#b08d2e');
        if (made) {
          const old = m.ring, parent = old.parentNode, next = old.nextSibling;
          old.replaceWith(made);
          undo.push(() => { made.remove(); parent.insertBefore(old, next); });
          // pages 1-2: the artwork's second copy of the ring would show
          // through the replacement — hide it with the ring it duplicates
          for (const c of m.ringCopies) {
            // presentation attribute, not el.style: exact restore (see markers.mjs)
            const prev = c.getAttribute('display');
            c.setAttribute('display', 'none');
            undo.push(() => prev == null ? c.removeAttribute('display') : c.setAttribute('display', prev));
          }
          continue;
        }
      }
      if (ring) {
        // the ring and, on pages 1-2, the artwork's copy of it drawn on top:
        // colouring only the first would leave the copy in the old ink
        for (const r of [m.ring, ...m.ringCopies]) {
          const prev = r.getAttribute('fill');
          r.setAttribute('fill', ring);
          undo.push(() => r.setAttribute('fill', prev));
        }
      }
    }
    return { count: this.ayahMarks().length, remove() { undo.reverse().forEach(f => f()); } };

    function circleRing(b, colour) {
      return svgEl('circle', {
        cx: b.x + b.width / 2, cy: b.y + b.height / 2,
        r: Math.max(b.width, b.height) / 2, fill: 'none', stroke: colour,
        'stroke-width': Math.max(b.width, b.height) / 14
      });
    }
  }

  hideAyahMarks() { return this.styleAyahMarks({ hide: true }); }

  /* ---- viewBox ---- */

  /** Refit the viewBox around whatever the page now contains. */
  refit(pad = 4) {
    const svg = this.el;
    const vb = whileRendered(svg, () => {
      const b = svg.getBBox(), r = v => Math.round(v * 1000) / 1000;
      return [r(b.x - pad), r(b.y - pad), r(b.width + 2 * pad), r(b.height + 2 * pad)].join(' ');
    });
    svg.setAttribute('viewBox', vb);
    this.refreshGeometry();
    return vb;
  }

  /* ---- crop ---- */

  /**
   * A standalone SVG around any target, usable as an image anywhere.
   * A medallion is kept only when the WHOLE ayah survived — otherwise a
   * one-word crop frames itself around a marker at the far end of the ayah.
   */
  crop(target, { pad = 4, keepMarks = true, background = null } = {}) {
    const keep = new Set(this.resolve(target).map(w => w.wordKey));
    if (!keep.size) return null;
    const copy = this.clone();
    const svg = copy.el;
    svg.querySelectorAll('g.word').forEach(w => { if (!keep.has(w.dataset.wordKey)) w.remove(); });
    svg.querySelectorAll('g.ayah-fragment, g.line').forEach(g => { if (!g.querySelector('g.word')) g.remove(); });
    svg.querySelectorAll('g.ayah-mark').forEach(m => {
      const ayahKey = m.dataset.ayahKey;
      if (!keepMarks || !ayahKey) { m.remove(); return; }
      const sel = `g.ayah-fragment[data-ayah-key="${cssq(ayahKey)}"] g.word`;
      if (svg.querySelectorAll(sel).length !== this.el.querySelectorAll(sel).length) m.remove();
    });
    svg.querySelectorAll('g.surah-name, g.basmalah, g.division-mark, g.sajdah-mark')
       .forEach(g => { if (!g.querySelector('g.word')) g.remove(); });
    const layer = svg.querySelector('[id$="ayah_markers"]');
    if (layer && !layer.children.length) layer.remove();

    const viewBox = copy.refit(pad);
    if (background) {
      const v = copy.viewBox;
      svg.insertBefore(svgEl('rect', { x: v.x, y: v.y, width: v.w, height: v.h, fill: background }), svg.firstChild);
    }
    return {
      el: svg, page: copy, viewBox,
      words: [...svg.querySelectorAll('g.word')].map(e => e.dataset.wordKey),
      toString() { return new XMLSerializer().serializeToString(svg); },
      toDataUrl() {
        return 'data:image/svg+xml;charset=utf-8,' +
          encodeURIComponent(new XMLSerializer().serializeToString(svg));
      }
    };
  }
}

/** A word-level pointer result carried to letter level. The ink decides:
 *  where the letter under the point belongs to the neighbouring word (a tail
 *  drawn under the next word's box), the result names that word too, so
 *  `word` and `letter` never disagree. No letter (a word page, or nothing
 *  near): the word result as it was, with `letter: null`. */
export function letterResult(res, lh) {
  if (!lh) return { ...res, letter: null, letterHit: null };
  return { ...res, word: lh.word, wordKey: lh.wordKey, ayahKey: lh.ayahKey, line: lh.line,
           letter: lh.letter, letterHit: lh };
}

/* CSS attribute-selector value: the keys are [0-9:] so this is belt and
 * braces, but a caller can pass anything. */
function cssq(v) { return String(v).replace(/["\\]/g, '\\$&'); }

/* ------------------------------------------------------------------ loader */

/**
 * A page loader with its own cache. Every call hands out a CLONE, so two
 * callers can never disturb each other.
 *   const load = createLoader({baseUrl: 'pages/'});
 *   const page = await load(42);
 *
 * `words` also fetches and attaches the page's text sidecar
 * (`index/by-page/NNN.json`, the four forms a production page does not carry
 * inline): `true` resolves it next to `baseUrl` as `../index/by-page/`, a
 * string is a base URL, a function is `n => url`. A sidecar that fails to
 * fetch is an error, not a silent page without search.
 */
export function createLoader({
  baseUrl = 'pages/', pad = 3, ext = '.svg', fetch: f = null,
  cache = true, stripPolygons = true, name = null, words = null,
  root = null, version = null, level = 'words'
} = {}) {
  const store = new Map();
  const fetcher = f || ((...a) => globalThis.fetch(...a));
  /* With `version` (and `root`, the folder that holds the version folders),
   * the page base is read off the published manifests, once, before the
   * first page — see resolveRelease(). Without it, `baseUrl` is used as given. */
  let release = null;
  const ready = version
    ? () => (release || (release = resolveRelease({ root, version, level, fetch: fetcher })
        .catch(e => { release = null; throw e; })))
    : () => Promise.resolve(null);
  let base = baseUrl, indexBase = null;
  const url = n => base + (name ? name(n) : String(n).padStart(pad, '0') + ext);
  const wordsUrl = words === true
    ? (n => (indexBase || base + '../index/') + 'by-page/' + String(n).padStart(3, '0') + '.json')
    : typeof words === 'string' ? (n => words + String(n).padStart(3, '0') + '.json')
    : typeof words === 'function' ? words : null;

  async function load(n) {
    const rel = await ready();
    if (rel) { base = rel.pages; indexBase = rel.index; }
    const key = String(n);
    if (cache && store.has(key)) return (await store.get(key)).clone();
    const p = (async () => {
      const res = await fetcher(url(n));
      if (!res.ok) throw new Error(`HTTP ${res.status} for page ${n} (${url(n)})`);
      const page = MushafPage.parse(await res.text(), { number: Number(n), stripPolygons });
      if (wordsUrl) {
        const wr = await fetcher(wordsUrl(n));
        if (!wr.ok) throw new Error(`HTTP ${wr.status} for the words of page ${n} (${wordsUrl(n)})`);
        page.attachWords(await wr.json());
      }
      return page;
    })();
    if (cache) store.set(key, p);
    try { return (await p).clone(); }
    catch (e) { store.delete(key); throw e; }
  }
  /** The release this loader reads — `{version, level, layout, base, pages,
   *  index, manifest, levels}` — or null when it was given a plain baseUrl. */
  load.release = () => ready();
  return load;
}

/**
 * Where a published version's pages are, read off its manifests.
 *
 *   root      the folder that holds the version folders, e.g.
 *             'https://cdn.quran.ws/svg/elements/'
 *   version   'v1.1.2', 'v2.0.0', … or 'latest' (reads `root/latest.json`)
 *   level     'words' (default) | 'letters'
 *
 * The version's `manifest.json` decides the layout, not the version number:
 *   - it names `levels` → each level has its own folder:
 *       {version}/words/pages/…, {version}/letters/pages/… (from v2.0.0);
 *   - it does not → the version is word pages only, directly under its
 *     folder: {version}/pages/… (every version up to v1.1.2).
 * Asking a word-only version for `letters`, or naming a level the manifest
 * does not list, is an error that names what the version does have: a loader
 * that quietly served words when asked for letters would hide the mistake.
 */
export async function resolveRelease({ root, version = 'latest', level = 'words', fetch: f = null } = {}) {
  if (!root) throw new Error('resolveRelease needs `root`, the folder that holds the version folders');
  const fetcher = f || ((...a) => globalThis.fetch(...a));
  const slash = s => (s.endsWith('/') ? s : s + '/');
  const r = slash(String(root));
  const getJson = async u => {
    const res = await fetcher(u);
    if (!res.ok) throw new Error(`HTTP ${res.status} for ${u}`);
    return res.json();
  };
  let manifestUrl;
  if (version === 'latest') {
    const latest = await getJson(r + 'latest.json');
    version = latest.version;
    manifestUrl = latest.manifest || r + version + '/manifest.json';
  } else {
    manifestUrl = r + version + '/manifest.json';
  }
  const manifest = await getJson(manifestUrl);
  const versionBase = slash(manifest.base || manifestUrl.replace(/manifest\.json$/, ''));
  if (manifest.levels && typeof manifest.levels === 'object') {
    const have = Object.keys(manifest.levels);
    const lv = manifest.levels[level];
    if (!lv) throw new Error(`${version} has no '${level}' level; it has: ${have.join(', ')}`);
    const base = slash(lv.base || versionBase + level + '/');
    return { version, level, layout: 'levels', base, pages: base + 'pages/', index: base + 'index/',
             manifest: lv.manifest || base + 'manifest.json', levels: have };
  }
  if (level !== 'words') {
    throw new Error(`${version} has word pages only (no 'levels' in its manifest); ` +
                    `'${level}' needs a version that publishes levels`);
  }
  return { version, level: 'words', layout: 'flat', base: versionBase, pages: versionBase + 'pages/',
           index: versionBase + 'index/', manifest: manifestUrl, levels: ['words'] };
}

export const version = '0.3.0';
