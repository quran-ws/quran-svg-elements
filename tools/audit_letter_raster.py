#!/usr/bin/env python3
"""Does the letter bundle draw the ink of the word bundle? A second gate, by raster.

    python3 tools/audit_letter_raster.py WORD_PAGES LETTER_PAGES [--jobs N] [--json OUT] [FIRST LAST]

tools/audit_letter_ink.py asks the same question with polygons, and shares its flattening and its
width test with the join that makes the letters; a slit both of them miss passes it (2026-11-22:
31 words kept a slit of 0.016-0.024 u that way, found by the first version of this file, written
by a reviewer). This one shares nothing with either: cairo draws the true curves at 160 pixels
per unit. For every word, the paths that are not byte-identical between the two pages are drawn
from each side, and a word fails if

  * ink of the word page is missing from the letter page, or ink was added, in a patch that
    survives a 3x3 erosion (3 pixels = 0.019 u wide both ways);
  * two letters of the word both cover such a patch;
  * a path is written more often in the letter page than in the word page (a piece drawn twice
    in place adds no ink under one colour, so no ink test sees it).

Ink that only changes group between the page and a word (the hizb rosette) is paired off first;
what is left at page level is compared the same way. Exit status 1 if any word or page fails.
"""
import argparse
import re, json, collections, math
import numpy as np, cairo
from fontTools.svgLib.path import parse_path
from fontTools.pens.basePen import BasePen
S = 160.0
TAG = re.compile(r"<(/?)([A-Za-z][\w:-]*)((?:[^>\"']|\"[^\"]*\"|'[^']*')*?)(/?)>")
ATTR = re.compile(r'([\w:-]+)="([^"]*)"')
def tmat(t):
    M = np.eye(3)
    for name, args in re.findall(r"(\w+)\s*\(([^)]*)\)", t or ""):
        a = [float(x) for x in re.split(r"[\s,]+", args.strip()) if x]
        if name == "matrix": X = np.array([[a[0],a[2],a[4]],[a[1],a[3],a[5]],[0,0,1]])
        elif name == "translate": X = np.array([[1,0,a[0]],[0,1,a[1] if len(a)>1 else 0],[0,0,1]])
        elif name == "scale": X = np.array([[a[0],0,0],[0,a[1] if len(a)>1 else a[0],0],[0,0,1]])
        else: raise SystemExit("transform "+name)
        M = M @ X
    return M
class CP(BasePen):
    def __init__(self, ctx, M): BasePen.__init__(self, None); self.c=ctx; self.M=M
    def t(self,p): return (self.M[0,0]*p[0]+self.M[0,1]*p[1]+self.M[0,2], self.M[1,0]*p[0]+self.M[1,1]*p[1]+self.M[1,2])
    def _moveTo(self,p): self.c.move_to(*self.t(p))
    def _lineTo(self,p): self.c.line_to(*self.t(p))
    def _curveToOne(self,a,b,c): self.c.curve_to(*self.t(a),*self.t(b),*self.t(c))
    def _closePath(self): self.c.close_path()
class BB(BasePen):
    def __init__(self,M): BasePen.__init__(self,None); self.M=M; self.pts=[]
    def t(self,p): return (self.M[0,0]*p[0]+self.M[0,1]*p[1]+self.M[0,2], self.M[1,0]*p[0]+self.M[1,1]*p[1]+self.M[1,2])
    def _moveTo(self,p): self.pts.append(self.t(p))
    def _lineTo(self,p): self.pts.append(self.t(p))
    def _curveToOne(self,a,b,c): self.pts += [self.t(a),self.t(b),self.t(c)]
def read(svg):
    key = "data-word-key" if "data-word-key" in svg else "data-wid"
    words = collections.OrderedDict(); page=[]
    st=[np.eye(3)]; kinds=[]; word=None; letter=None; nl=0
    for m in TAG.finditer(svg):
        close,name,attrs,_ = m.groups()
        if name=="g":
            if close:
                st.pop(); k=kinds.pop()
                if k=="word": word=None
                elif k=="letter": letter=None
                continue
            a=dict(ATTR.findall(attrs)); st.append(st[-1]@tmat(a.get("transform")))
            c=a.get("class")
            if c=="word" and word is None:
                word=a.get(key); nl=0; letter=None; kinds.append("word"); words.setdefault(word,[])
            elif c=="letter" and word is not None:
                letter=nl; nl+=1; kinds.append("letter")
            else: kinds.append("")
        elif name=="path":
            a=dict(ATTR.findall(attrs))
            if a.get("fill")=="none" or a.get("class")=="ayahPolygon": continue
            rec=(letter if word is not None else None, a["d"], st[-1].copy(), a.get("fill-rule","nonzero"))
            (page if word is None else words[word]).append(rec)
    return words, page
def render(paths, x0, y0, w, h):
    surf = cairo.ImageSurface(cairo.FORMAT_A8, w, h); ctx = cairo.Context(surf)
    T = np.array([[S,0,-x0*S],[0,S,-y0*S],[0,0,1]])
    for _, d, M, fr in paths:
        ctx.new_path(); parse_path(d, CP(ctx, T@M))
        ctx.set_fill_rule(cairo.FILL_RULE_EVEN_ODD if fr=="evenodd" else cairo.FILL_RULE_WINDING)
        ctx.fill()
    surf.flush()
    a = np.frombuffer(surf.get_data(), np.uint8).reshape(h, surf.get_stride())[:, :w]
    return a >= 128
def er(b):
    e = np.zeros_like(b)
    if b.shape[0] < 3 or b.shape[1] < 3 or not b.any(): return e
    c = b[1:-1,1:-1].copy()
    for dy in (0,1,2):
        for dx in (0,1,2):
            c &= b[dy:b.shape[0]-2+dy, dx:b.shape[1]-2+dx]
    e[1:-1,1:-1] = c
    return e
def render_add(paths, x0, y0, w, h):
    surf = cairo.ImageSurface(cairo.FORMAT_A8, w, h); ctx = cairo.Context(surf)
    ctx.set_operator(cairo.OPERATOR_ADD); ctx.set_source_rgba(0,0,0,0.4)
    T = np.array([[S,0,-x0*S],[0,S,-y0*S],[0,0,1]])
    for _, d, M, fr in paths:
        ctx.new_path(); parse_path(d, CP(ctx, T@M))
        ctx.set_fill_rule(cairo.FILL_RULE_EVEN_ODD if fr=="evenodd" else cairo.FILL_RULE_WINDING)
        ctx.fill()
    surf.flush()
    a = np.frombuffer(surf.get_data(), np.uint8).reshape(h, surf.get_stride())[:, :w]
    return a >= 180
def sig(p): return (p[1], p[2].round(6).tobytes(), p[3])
def word(k, wp, bp):
    cw = collections.Counter(sig(p) for p in wp); cb = collections.Counter(sig(p) for p in bp)
    ow, ob = [], []
    left = collections.Counter(cb)
    for p in wp:
        if left[sig(p)]>0: left[sig(p)]-=1
        else: ow.append(p)
    left = collections.Counter(cw)
    for p in bp:
        if left[sig(p)]>0: left[sig(p)]-=1
        else: ob.append(p)
    if not ow and not ob: return None
    dup = sum(1 for s_, c in cb.items() if c > max(1, cw[s_]))
    pts=[]
    for _,d,M,_f in ow+ob:
        b=BB(M); parse_path(d,b); pts+=b.pts
    P=np.array(pts); x0,y0=P.min(0)-0.2; x1,y1=P.max(0)+0.2
    w,h=int(math.ceil((x1-x0)*S)),int(math.ceil((y1-y0)*S))
    if w*h>120e6: return {"k":k,"err":"too big %dx%d"%(w,h)}
    A=render(ow,x0,y0,w,h); B=render(ob,x0,y0,w,h)
    lost=er(A&~B).sum(); added=er(B&~A).sum()
    lostraw=(A&~B).sum(); addraw=(B&~A).sum()
    # overlap between letters
    by=collections.OrderedDict()
    for p in ob:
        if p[0] is not None: by.setdefault(p[0],[]).append(p)
    ov=0
    if len(by)>1 and er(render_add([p for ps in by.values() for p in ps],x0,y0,w,h)).any():
        cnt=np.zeros((h,w),np.uint8)
        for li,ps in by.items(): cnt+=render(ps,x0,y0,w,h)
        ov=er(cnt>=2).sum()
    return {"k":k,"lost":int(lost),"added":int(added),"ov":int(ov),"lostraw":int(lostraw),"addraw":int(addraw),"n":[len(ow),len(ob)],"noletter":sum(1 for p in ob if p[0] is None),"dup":dup}


def one_page(a):
    wd, ld, pg = a
    W, wp = read(open("%s/%03d.svg" % (wd, pg), encoding="utf-8").read())
    B, bp = read(open("%s/%03d.svg" % (ld, pg), encoding="utf-8").read())
    res = {"page": pg, "words": len(W), "keys_diff": sorted(set(W) ^ set(B)), "bad": [], "compared": 0, "pg": None}
    pgsig = collections.Counter(sig(q) for q in wp)
    for k in B:
        keep = []
        for q in B[k]:
            if q[0] is None and pgsig[sig(q)] > 0:
                pgsig[sig(q)] -= 1
                for i, z in enumerate(wp):
                    if sig(z) == sig(q):
                        wp.pop(i)
                        break
            else:
                keep.append(q)
        B[k] = keep
    for k in W:
        if k not in B:
            continue
        r = word(k, W[k], B[k])
        if r is None:
            continue
        res["compared"] += 1
        if "err" in r or r["lost"] or r["added"] or r["ov"] or r["dup"]:
            res["bad"].append(r)
    r = word("_page", wp, bp)
    if r and (r.get("err") or r["lost"] or r["added"] or r["dup"]):
        res["pg"] = r
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("words")
    ap.add_argument("letters")
    ap.add_argument("first", type=int, nargs="?", default=1)
    ap.add_argument("last", type=int, nargs="?", default=604)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--json")
    a = ap.parse_args()
    import multiprocessing
    jobs = [(a.words, a.letters, p) for p in range(a.first, a.last + 1)]
    # one process per page and then a new one: a page's bitmaps are not carried to the next
    with multiprocessing.Pool(a.jobs, maxtasksperchild=1) as pool:
        R = pool.map(one_page, jobs, chunksize=1)
    bad = 0
    for r in R:
        for b in r["bad"]:
            bad += 1
            print("p%03d %s %s" % (r["page"], b["k"], json.dumps({k: v for k, v in b.items() if k != "k"})))
        if r["pg"] or r["keys_diff"]:
            bad += 1
            print("p%03d page level %s word keys %s" % (r["page"], r["pg"], r["keys_diff"]))
    if a.json:
        json.dump(R, open(a.json, "w"), ensure_ascii=False)
    print("pages %d words %d, of which %d differ in some path and were drawn | failing words and pages: %d "
          "(patches 3 px wide at %d px per unit)" % (len(R), sum(r["words"] for r in R), sum(r["compared"] for r in R), bad, int(S)))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
