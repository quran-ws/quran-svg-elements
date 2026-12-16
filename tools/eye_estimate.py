#!/usr/bin/env python3
"""Wrong ink on a random sample, from the agents' verdicts and his (review item 3, 2026-10-20).

Reads the jsonl data under docs/defects/volunteers/ that tools/eye_sample.py writes:
  eye_sheets.jsonl          one header per sheet: arm, strata with their populations, design
  eye_pool.jsonl            one row per sampled run: sheet, id, stratum, design, ink digest
  eye_agent_verdicts.jsonl  one row per agent vote (3 judges per run): sheet, id, verdict, digest
  eye_verdicts.jsonl        his verdicts from scratchpad/eyecal2 (sheet, id, verdict, class, digest)
  eye_calibration_classes.jsonl  his 2026-10-20 calibration verdicts with a class read from his notes

and estimates, per stratum and for the mushaf (strata weighted by their populations):

  A. AGENTS. The majority of three judges per run: k wrong of n decided. Wilson and Jeffreys 95%
     intervals; the mushaf as the population-weighted sum (point; the sum of the strata's Wilson
     bounds, conservative, as the 2026-10-20 audit quoted; and a Jeffreys posterior by Monte Carlo).
     Rogan-Gladen with the agents' sensitivity / specificity from the pool's CONTROLS (runs with an
     IoU truth), and again with the sensitivity / specificity measured against HIS eye (C).
  B. HIS EYE ON A RANDOM JUDGE-FREE SAMPLE (a sheet whose his_design is 'random'): his own k of n
     per stratum, Wilson and Jeffreys, weighted the same way. This is the estimator (plan acceptance 3).
  C. HIS CALIBRATION OF THE AGENTS (the 2026-10-20 headline). When he judged runs the agents had
     judged, P(wrong) = q * a + (1 - q) * b per stratum: q the agents' wrong rate, a = P(his wrong |
     agents wrong) from every agent-wrong run he saw, b = P(his wrong | agents right) from the
     agent-right runs he saw that were drawn AT RANDOM (pooled over strata). Jeffreys Beta(k+1/2,
     n-k+1/2) posteriors for q, a and b, Monte Carlo; median and 95% interval. The agents'
     sensitivity and specificity against him follow from the same three numbers.

Standards (which of his 'wrong' verdicts count): protocol = wrong ink only; slivers = + a sliver
taken across a joint; all = everything he marked wrong (+ the small waw/ya/alif class, + render).

A verdict is used only on the ink it was given on: its digest must equal the pool's, and with
--arm the pool's digest must equal the run's ink in that arm today (a control drawn from another
arm, the nohand348 IoU controls, against its own arm's ink today), so every pool row is checked.
Stale verdicts are counted and listed, never used.

Usage:
  python3 tools/eye_estimate.py --sheet eye-adopt11-2026-10-20             # reproduces 2026-10-20
  python3 tools/eye_estimate.py --sheet eye-adopt12-2026-10-21 --arm adopt12 \\
      --out .cache/reports/eye_estimate_adopt12.json --md .cache/reports/eye_estimate_adopt12.md
  python3 tools/eye_estimate.py import-agents <workflow result.json> --sheet <sheet>
"""
import argparse, collections, json, math, os, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# QSVG_EYE_VOL points the data files elsewhere (tests); the default is the volunteers dir
VOL = os.environ.get("QSVG_EYE_VOL") or os.path.join(ROOT, "docs", "defects", "volunteers")
F = {k: os.path.join(VOL, v) for k, v in (("sheets", "eye_sheets.jsonl"), ("pool", "eye_pool.jsonl"),
                                           ("agents", "eye_agent_verdicts.jsonl"), ("his", "eye_verdicts.jsonl"),
                                           ("classes", "eye_calibration_classes.jsonl"))}
STANDARDS = {"protocol": ("wrong",), "slivers": ("wrong", "sliver"), "all": ("wrong", "sliver", "small-letter", "render")}
Z = 1.959963984540054


def jl(path):
    if not os.path.exists(path):
        return []
    out = []
    for l in open(path, encoding="utf-8"):
        l = l.strip()
        if l:
            out.append(json.loads(l))
    return out


def wilson(k, n, z=Z):
    if n == 0:
        return None, None, None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return p, max(0.0, c - h), min(1.0, c + h)


def jeffreys(k, n):
    """Equal-tailed 95% interval of Beta(k+1/2, n-k+1/2); lo = 0 at k = 0 and hi = 1 at k = n
    (Brown, Cai & DasGupta 2001)."""
    if n == 0:
        return None, None
    from scipy.stats import beta
    lo = 0.0 if k == 0 else float(beta.ppf(0.025, k + .5, n - k + .5))
    hi = 1.0 if k == n else float(beta.ppf(0.975, k + .5, n - k + .5))
    return lo, hi


def majority(votes):
    c = collections.Counter(v["verdict"] for v in votes)
    if not c:
        return "unjudged"
    top, n = c.most_common(1)[0]
    return top if n >= 2 else "split"


def load(sheet, arm=None, extra_his=()):
    heads = {h["sheet"]: h for h in jl(F["sheets"])}
    if sheet not in heads:
        sys.exit("no header for sheet %r in %s" % (sheet, F["sheets"]))
    head = heads[sheet]
    pool = {p["id"]: p for p in jl(F["pool"]) if p["sheet"] == sheet}
    stale = collections.Counter()
    stale_rows = []
    checked = collections.Counter()          # {arm: rows whose digest was re-read from that arm's ink}
    if arm:
        sys.path.insert(0, ROOT)
        from tools import eye_sample as E
        _, svg = E.arm_dirs(arm)
        for p in pool.values():
            # a control drawn from another arm (the nohand348 IoU controls) is checked against
            # its own arm's ink today, not skipped, so a clean result covers every pool row
            own = p.get("arm") != head.get("arm") and p.get("design") == "control"
            now, _ = E.ink_digest(E.arm_dirs(p["arm"])[1] if own else svg, p["page"], p["wid"], p["run"])
            checked[p["arm"] if own else arm] += 1
            if now != p.get("digest"):
                p["stale_now"] = now
                stale["pool-vs-arm"] += 1
                stale_rows.append([p["id"], p["page"], p["wid"], p["run"], p["text"], p.get("digest"), now])
    votes = collections.defaultdict(list)
    for v in jl(F["agents"]):
        if v["sheet"] != sheet or v["id"] not in pool:
            continue
        if v.get("digest") and v["digest"] != pool[v["id"]].get("digest"):
            stale["agent-vote"] += 1
            continue
        if "stale_now" in pool[v["id"]]:
            stale["agent-vote-arm"] += 1
            continue
        votes[v["id"]].append(v)
    # his: rows of this sheet, or of a sheet whose pool is this one; the last answer per id counts
    alias = {h["sheet"] for h in heads.values() if h.get("pool_sheet") == sheet} | {sheet} | set(extra_his)
    his = {}
    for src in (F["classes"], F["his"]):
        for v in jl(src):
            if v.get("sheet") not in alias and v.get("pool_sheet") != sheet:
                continue
            if v["id"] not in pool:
                continue
            p = pool[v["id"]]
            if v.get("digest") and v["digest"] != p.get("digest"):
                stale["his-verdict"] += 1
                continue
            if "stale_now" in p:
                stale["his-verdict-arm"] += 1
                continue
            his[v["id"]] = dict(v, _src=os.path.basename(src), _sheet=v.get("sheet"))
    his_design = {heads[a].get("his_design") for a in alias if a in heads and a != sheet} | (
        {head.get("his_design")} if any(h["_sheet"] == sheet for h in his.values()) else set())
    return head, pool, votes, his, his_design, stale, stale_rows, dict(checked)


def his_wrong(v, std):
    """True / False / None (undecided) under a standard."""
    if v["verdict"] == "unsure":
        return None
    if v["verdict"] == "right":
        return False
    return (v.get("class") or "wrong") in STANDARDS[std]


def stratum_table(head, pool, judge):
    """judge(id) -> True wrong / False right / None undecided. Per random stratum: k, n, rate, CIs."""
    rows = collections.OrderedDict()
    for s, info in head["strata"].items():
        ids = [i for i, p in pool.items() if p.get("design") == "random" and p.get("stratum") == s]
        dec = [(i, judge(i)) for i in ids]
        dec = [(i, w) for i, w in dec if w is not None]
        k = sum(1 for _, w in dec if w)
        n = len(dec)
        p, wlo, whi = wilson(k, n)
        jlo, jhi = jeffreys(k, n)
        N = info["population"]
        rows[s] = {"population": N, "sampled": len(ids), "decided": n, "wrong": k, "rate": p,
                   "wilson": [wlo, whi], "jeffreys": [jlo, jhi],
                   "wrong_runs": None if p is None else [N * wlo, N * p, N * whi],
                   "wrong_ids": [i for i, w in dec if w]}
    return rows


def mushaf(rows, mc, seed):
    import numpy as np
    tot = sum(r["population"] for r in rows.values())
    have = [r for r in rows.values() if r["decided"]]
    cover = sum(r["population"] for r in have)
    point = sum(r["population"] * r["rate"] for r in have)
    lo = sum(r["wrong_runs"][0] for r in have)
    hi = sum(r["wrong_runs"][2] for r in have)
    rng = np.random.default_rng(seed)
    t = np.zeros(mc)
    for r in have:
        t += r["population"] * rng.beta(r["wrong"] + .5, r["decided"] - r["wrong"] + .5, mc)
    q = np.percentile(t, [50, 2.5, 97.5])
    return {"population": tot, "covered": cover, "point": point, "share": point / tot if tot else None,
            "wilson_sum": [lo, hi], "jeffreys_mc": {"median": float(q[0]), "ci95": [float(q[1]), float(q[2])],
                                                    "mean": float(t.mean())},
            "accuracy_point": 1 - point / tot, "accuracy_wilson_sum": [1 - hi / tot, 1 - lo / tot]}


def rogan_gladen(p, se, sp):
    if p is None or se is None or sp is None or se + sp <= 1:
        return None
    return max(0.0, min(1.0, (p + sp - 1) / (se + sp - 1)))


def estimate(sheet, arm=None, mc=200000, seed=0, a_random_only=False, extra_his=()):
    import numpy as np
    head, pool, votes, his, his_design, stale, stale_rows, checked = load(sheet, arm, extra_his)
    maj = {i: majority(votes.get(i, [])) for i in pool}
    out = {"sheet": sheet, "arm": head.get("arm"), "checked_against_arm": arm, "generated": time.strftime("%Y-%m-%dT%H:%M:%S"),
           "strata": head["strata"], "n_pool": len(pool), "n_agent_votes": sum(len(v) for v in votes.values()),
           "n_his": len(his), "his_design": sorted(x for x in his_design if x), "stale": dict(stale),
           "stale_rows": stale_rows[:200], "digests_checked": checked, "mc": mc, "seed": seed}

    # ---- A. agents
    def agent_judge(i):
        m = maj[i]
        return True if m == "wrong" else False if m == "right" else None
    A = {"strata": stratum_table(head, pool, agent_judge)}
    A["mushaf"] = mushaf(A["strata"], mc, seed)
    ctl = [(p["truth"], maj[i]) for i, p in pool.items() if p.get("design") == "control" and p.get("truth")]
    cm = collections.Counter(ctl)
    tp, fn = cm[("wrong", "wrong")], cm[("wrong", "right")]
    tn, fp = cm[("right", "right")], cm[("right", "wrong")]
    A["controls"] = {"confusion(truth,majority)": {"%s,%s" % k: v for k, v in cm.items()},
                     "sensitivity": wilson(tp, tp + fn), "specificity": wilson(tn, tn + fp)}
    se_c = A["controls"]["sensitivity"][0]
    sp_c = A["controls"]["specificity"][0]
    for r in A["strata"].values():
        r["rogan_gladen_controls"] = rogan_gladen(r["rate"], se_c, sp_c)
    A["mushaf"]["sensitivity_corrected_controls"] = A["mushaf"]["point"] / se_c if se_c else None
    A["mushaf"]["rogan_gladen_controls"] = (rogan_gladen(A["mushaf"]["point"] / A["mushaf"]["population"], se_c, sp_c)
                                            or 0) * A["mushaf"]["population"] if se_c else None
    out["agents"] = A

    out["his_direct"] = {}
    out["his_calibrated"] = {}
    out["agreement"] = {}
    random_his_sheet = "random" in his_design
    for std in STANDARDS:
        def hj(i, std=std):
            return his_wrong(his[i], std) if i in his else None
        # ---- B. his eye on a random judge-free sample
        if random_his_sheet:
            B = {"strata": stratum_table(head, pool, hj)}
            B["mushaf"] = mushaf(B["strata"], mc, seed)
            out["his_direct"][std] = B
        # ---- agreement on the runs both judged (raw, not design-weighted)
        both = [(hj(i), agent_judge(i)) for i in his if pool[i].get("design") != "control"
                and hj(i) is not None and agent_judge(i) is not None]
        c = collections.Counter(both)
        out["agreement"][std] = {"his_wrong_agents_wrong": c[(True, True)], "his_wrong_agents_right": c[(True, False)],
                                 "his_right_agents_wrong": c[(False, True)], "his_right_agents_right": c[(False, False)],
                                 "agent_precision": wilson(c[(True, True)], c[(True, True)] + c[(False, True)]),
                                 "agent_sensitivity_raw": wilson(c[(True, True)], c[(True, True)] + c[(True, False)])}
        # ---- C. his calibration of the agents
        aw = [i for i in his if pool[i].get("design") != "control" and maj[i] == "wrong" and hj(i) is not None
              and (not a_random_only or pool[i].get("design") == "random")]
        ar = [i for i in his if pool[i].get("design") == "random" and maj[i] == "right" and hj(i) is not None]
        ak, an = sum(1 for i in aw if hj(i)), len(aw)
        bk, bn = sum(1 for i in ar if hj(i)), len(ar)
        if not an or not bn:
            continue
        rng = np.random.default_rng(seed)
        a = rng.beta(ak + .5, an - ak + .5, mc)
        b = rng.beta(bk + .5, bn - bk + .5, mc)
        tot = np.zeros(mc)
        tp_ = np.zeros(mc)
        tn_ = np.zeros(mc)
        per = collections.OrderedDict()
        Ntot = 0
        for s, r in A["strata"].items():
            N = r["population"]
            Ntot += N
            if not r["decided"]:
                continue
            q = rng.beta(r["wrong"] + .5, r["decided"] - r["wrong"] + .5, mc)
            w = q * a + (1 - q) * b
            tot += N * w
            tp_ += N * q * a
            tn_ += N * (1 - q) * (1 - b)
            qq = np.percentile(w, [50, 2.5, 97.5])
            bs_ = [i for i in ar if pool[i]["stratum"] == s]
            per[s] = {"population": N, "agents": [r["wrong"], r["decided"]],
                      "his_on_agent_right_here": [sum(1 for i in bs_ if hj(i)), len(bs_)],
                      "rate": {"median": float(qq[0]), "ci95": [float(qq[1]), float(qq[2])]},
                      "wrong_runs": {"median": float(N * qq[0]), "ci95": [float(N * qq[1]), float(N * qq[2])]}}
        qq = np.percentile(tot, [50, 2.5, 97.5])
        se = tp_ / tot
        sp = tn_ / (Ntot - tot)
        # point values (k/n for q, a, b): Rogan-Gladen with THESE se/sp gives back the mixture's
        # point estimate exactly, which is the check that the two formulations agree
        a0, b0 = ak / an, bk / bn
        pt = sum(r["population"] * (r["rate"] * a0 + (1 - r["rate"]) * b0) for r in A["strata"].values() if r["decided"])
        se_m = sum(r["population"] * r["rate"] * a0 for r in A["strata"].values() if r["decided"]) / pt
        sp_m = sum(r["population"] * (1 - r["rate"]) * (1 - b0) for r in A["strata"].values() if r["decided"]) / (Ntot - pt)
        obs = A["mushaf"]["point"] / Ntot
        C = {"a": {"his_wrong": ak, "of_agent_wrong": an, "ids": sorted(aw)},
             "b": {"his_wrong": bk, "of_agent_right_random": bn, "ids": sorted(ar),
                   "wrong_ids": sorted(i for i in ar if hj(i))},
             "strata": per,
             "mushaf": {"point": pt, "median": float(qq[0]), "ci95": [float(qq[1]), float(qq[2])], "share": float(qq[0] / Ntot),
                        "share_ci95": [float(qq[1] / Ntot), float(qq[2] / Ntot)], "population": Ntot},
             "agents_vs_him": {"sensitivity": {"point": se_m, "median": float(np.median(se)),
                                               "ci95": [float(x) for x in np.percentile(se, [2.5, 97.5])]},
                               "specificity": {"point": sp_m, "median": float(np.median(sp)),
                                               "ci95": [float(x) for x in np.percentile(sp, [2.5, 97.5])]}},
             "rogan_gladen_his": {"observed_share": obs, "corrected_share": rogan_gladen(obs, se_m, sp_m),
                                  "corrected_runs": (rogan_gladen(obs, se_m, sp_m) or 0) * Ntot,
                                  "per_stratum": {s: rogan_gladen(r["rate"], se_m, sp_m) for s, r in A["strata"].items()}}}
        out["his_calibrated"][std] = C
    return out


def pct(x, d=1):
    return "-" if x is None else ("%." + str(d) + "f%%") % (100 * x)


def num(x):
    return "-" if x is None else "{:,}".format(int(round(x)))


def markdown(E):
    L = ["# Eye estimate: %s (arm %s)" % (E["sheet"], E["arm"]), "",
         "Generated %s by `tools/eye_estimate.py`. Pool %d runs, %d agent votes, %d of his verdicts (his design: %s). "
         "Stale verdicts excluded: %s%s." % (E["generated"], E["n_pool"], E["n_agent_votes"], E["n_his"],
                                             ", ".join(E["his_design"]) or "none", E["stale"] or "none",
                                             "; digests re-read today: " + ", ".join(
                                                 "%d rows against %s" % (n, a) for a, n in sorted(E.get("digests_checked", {}).items()))
                                             if E["checked_against_arm"] else ""), ""]
    A = E["agents"]
    L += ["## A. Agents (majority of 3), a pre-screen, not an estimator", "",
          "| stratum | population | sampled | wrong | rate | Wilson 95% | Jeffreys 95% | wrong runs [Wilson lo, point, hi] | Rogan-Gladen (controls) |",
          "|---|---|---|---|---|---|---|---|---|"]
    for s, r in A["strata"].items():
        L.append("| %s | %s | %d | %d | %s | [%s, %s] | [%s, %s] | [%s, %s, %s] | %s |" % (
            s, num(r["population"]), r["sampled"], r["wrong"], pct(r["rate"]), pct(r["wilson"][0]), pct(r["wilson"][1]),
            pct(r["jeffreys"][0]), pct(r["jeffreys"][1]), *(num(x) for x in (r["wrong_runs"] or [None] * 3)),
            pct(r["rogan_gladen_controls"])))
    m = A["mushaf"]
    sc = A["controls"]
    L += ["", "Mushaf: point **%s** wrong runs of %s (%s; accuracy %s), Wilson-sum [%s, %s], Jeffreys MC median %s [%s, %s]." % (
        num(m["point"]), num(m["population"]), pct(m["share"], 2), pct(m["accuracy_point"], 2), num(m["wilson_sum"][0]),
        num(m["wilson_sum"][1]), num(m["jeffreys_mc"]["median"]), num(m["jeffreys_mc"]["ci95"][0]), num(m["jeffreys_mc"]["ci95"][1])),
        "Controls (IoU truth): sensitivity %s [%s, %s], specificity %s [%s, %s]; sensitivity-corrected point %s (%s); "
        "Rogan-Gladen on the mushaf share %s runs." % (
            pct(sc["sensitivity"][0]), pct(sc["sensitivity"][1]), pct(sc["sensitivity"][2]), pct(sc["specificity"][0]),
            pct(sc["specificity"][1]), pct(sc["specificity"][2]), num(m["sensitivity_corrected_controls"]),
            pct((m["sensitivity_corrected_controls"] or 0) / m["population"], 2), num(m["rogan_gladen_controls"])), ""]
    if E["his_direct"]:
        L += ["## B. His eye on a random judge-free sample (the estimator)", ""]
        for std, B in E["his_direct"].items():
            L += ["### standard: %s" % std, "", "| stratum | population | decided | wrong | rate | Wilson 95% | Jeffreys 95% | wrong runs [lo, point, hi] |",
                  "|---|---|---|---|---|---|---|---|"]
            for s, r in B["strata"].items():
                L.append("| %s | %s | %d | %d | %s | [%s, %s] | [%s, %s] | [%s, %s, %s] |" % (
                    s, num(r["population"]), r["decided"], r["wrong"], pct(r["rate"]), pct(r["wilson"][0]), pct(r["wilson"][1]),
                    pct(r["jeffreys"][0]), pct(r["jeffreys"][1]), *(num(x) for x in (r["wrong_runs"] or [None] * 3))))
            m = B["mushaf"]
            L += ["", "Mushaf (%s): point **%s** (%s), Jeffreys MC %s [%s, %s] = %s [%s, %s]; Wilson-sum [%s, %s]; strata covered %s of %s runs." % (
                std, num(m["point"]), pct(m["share"]), num(m["jeffreys_mc"]["median"]), num(m["jeffreys_mc"]["ci95"][0]),
                num(m["jeffreys_mc"]["ci95"][1]), pct(m["jeffreys_mc"]["median"] / m["population"]),
                pct(m["jeffreys_mc"]["ci95"][0] / m["population"]), pct(m["jeffreys_mc"]["ci95"][1] / m["population"]),
                num(m["wilson_sum"][0]), num(m["wilson_sum"][1]), num(m["covered"]), num(m["population"])), ""]
    if E["his_calibrated"]:
        L += ["## C. His calibration of the agents: P(wrong) = q·a + (1-q)·b", "",
              "| standard | a = his wrong / agents wrong | b = his wrong / agents right (random) | point | wrong runs, median [95%] | share [95%] | agents' sensitivity vs him, point (MC 95%) | specificity | Rogan-Gladen (his se/sp) |",
              "|---|---|---|---|---|---|---|---|---|"]
        for std, C in E["his_calibrated"].items():
            m = C["mushaf"]
            av = C["agents_vs_him"]
            L.append("| %s | %d / %d | %d / %d | %s | **%s** [%s, %s] | %s [%s, %s] | %s (%s, %s) | %s | %s runs |" % (
                std, C["a"]["his_wrong"], C["a"]["of_agent_wrong"], C["b"]["his_wrong"], C["b"]["of_agent_right_random"],
                num(m["point"]), num(m["median"]), num(m["ci95"][0]), num(m["ci95"][1]), pct(m["share"]), pct(m["share_ci95"][0]),
                pct(m["share_ci95"][1]), pct(av["sensitivity"]["point"]), pct(av["sensitivity"]["ci95"][0]),
                pct(av["sensitivity"]["ci95"][1]), pct(av["specificity"]["point"], 2), num(C["rogan_gladen_his"]["corrected_runs"])))
        L += ["", "Per stratum (standard protocol where present, else the first):", "",
              "| stratum | population | agents wrong / n | his wrong / agent-right seen here | rate median [95%] | wrong runs median [95%] |",
              "|---|---|---|---|---|---|"]
        C = E["his_calibrated"].get("protocol") or next(iter(E["his_calibrated"].values()))
        for s, r in C["strata"].items():
            L.append("| %s | %s | %d / %d | %d / %d | %s [%s, %s] | %s [%s, %s] |" % (
                s, num(r["population"]), r["agents"][0], r["agents"][1], r["his_on_agent_right_here"][0], r["his_on_agent_right_here"][1],
                pct(r["rate"]["median"], 2), pct(r["rate"]["ci95"][0], 2), pct(r["rate"]["ci95"][1], 2),
                num(r["wrong_runs"]["median"]), num(r["wrong_runs"]["ci95"][0]), num(r["wrong_runs"]["ci95"][1])))
        L += ["", "b is pooled over strata (the per-stratum counts above are diagnostics, too few to stand alone). "
              "Rogan-Gladen with one se/sp clips a stratum the agents found clean to 0, which is why the mixture is the headline.", ""]
    if E["agreement"]:
        L += ["## Agents against him on the runs both judged (raw counts, not design-weighted)", "",
              "| standard | his wrong, agents wrong | his wrong, agents right | his right, agents wrong | his right, agents right | agents' precision |",
              "|---|---|---|---|---|---|"]
        for std, g in E["agreement"].items():
            L.append("| %s | %d | %d | %d | %d | %s |" % (std, g["his_wrong_agents_wrong"], g["his_wrong_agents_right"],
                                                         g["his_right_agents_wrong"], g["his_right_agents_right"], pct(g["agent_precision"][0])))
    return "\n".join(L) + "\n"


def cmd_import_agents(a):
    """A judge workflow's result (a list of {batch, judges: [[{id, verdict, ...}], ...]}) as jsonl rows,
    each with the pool's digest for that id (the ink the sheet was rendered from)."""
    pool = {p["id"]: p for p in jl(F["pool"]) if p["sheet"] == a.sheet}
    if not pool:
        sys.exit("no pool rows for sheet %r" % a.sheet)
    have = {(v["id"], v.get("batch"), v.get("judge")) for v in jl(F["agents"]) if v["sheet"] == a.sheet}
    res = json.load(open(a.result, encoding="utf-8"))
    if isinstance(res, dict) and "result" in res:
        res = res["result"]
    rows = []
    for b in res:
        for j, jv in enumerate(b.get("judges") or []):
            for v in jv or []:
                if v.get("id") not in pool or (v["id"], b.get("batch"), j + 1) in have:
                    continue
                rows.append({"sheet": a.sheet, "id": v["id"], "batch": b.get("batch"), "judge": j + 1, "model": a.model,
                             "verdict": v.get("verdict"), "confidence": v.get("confidence"),
                             "wrong_letters": v.get("wrong_letters", []), "note": v.get("note", ""),
                             "digest": pool[v["id"]].get("digest"), "protocol": a.protocol})
    with open(F["agents"], "a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("appended %d agent votes for %s (%d runs)" % (len(rows), a.sheet, len({r["id"] for r in rows})))


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "import-agents":
        ap = argparse.ArgumentParser(prog="eye_estimate.py import-agents")
        ap.add_argument("result")
        ap.add_argument("--sheet", required=True)
        ap.add_argument("--model", default="opus")
        ap.add_argument("--protocol", default="judge_workflow.js (eye_sample.py copy of 2026-10-20)")
        return cmd_import_agents(ap.parse_args(sys.argv[2:]))
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--sheet", required=True)
    ap.add_argument("--arm", help="check every pool digest against this arm's ink today "
                                  "(a control drawn from another arm: against its own arm)")
    ap.add_argument("--his-sheet", action="append", default=[], help="extra sheet ids holding his verdicts on this pool")
    ap.add_argument("--mc", type=int, default=200000)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--a-random-only", action="store_true", help="a from agent-wrong runs drawn at random only")
    ap.add_argument("--out")
    ap.add_argument("--md")
    a = ap.parse_args()
    E = estimate(a.sheet, a.arm, a.mc, a.seed, a.a_random_only, a.his_sheet)
    md = markdown(E)
    if a.out:
        json.dump(E, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if a.md:
        open(a.md, "w", encoding="utf-8").write(md)
    print(md)


if __name__ == "__main__":
    main()
