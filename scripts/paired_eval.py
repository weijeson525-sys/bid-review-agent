#!/usr/bin/env python3
"""formal 配对增益口径 (v1.13.0, 借鉴 W02 增强器 D8 formal):
paired bare-vs-enhanced evaluation on the same planted-error set.
Reports per-arm hit rate, paired gain (pp), unique hits, harmful
flips (bare hit -> enhanced miss, always listed separately, never
netted away), and a bootstrap 95% CI (seed fixed). When mines carry
a "file"/"cluster" field, CI uses cluster bootstrap resampling whole
files (round15, W02 D8 formal F167-F178 口径: 同文件雷相关, 按条
bootstrap 低估区间宽度); otherwise item bootstrap as before.

Round19 (借鉴 W02 不一致对/McNemar/同错率): also reports the
discordant pairs (不一致对: bare-only vs enhanced-only, ids listed),
McNemar exact two-sided p on the discordant split (binomial,
preferred at small discordant counts) plus the continuity-corrected
chi-square, and same-error accounting: both_miss (同错) count and
rate over n, error-set Jaccard overlap, both_hit (同对) and raw
agreement. Gain pp alone hides whether the two arms fail on the
same mines (同错率高 = 增益无新信息) or on different ones.
Round21 (借鉴 W02 F191 有害翻转警示线+分亚型披露）: harmful-flip
rate (harmful/n) is reported against a pre-registered alert line
(input "harmful_alert_rate", default 0.05 as in F191); exceeding it
prints 警示 and the run must not be reported as a clean gain even
when the merged gain is significant. Mines carrying "group"/
"subtype" also get a per-group paired breakdown, so a reversed
subgroup (F191 A4 -5.0pp inside merged +39.2pp) cannot hide inside
the merged number. Groups are disclosure only, never re-weighted.
Input JSON: {"mines":[{"id":"M1","file":"A","bare":true,
"enhanced":false},...]}
or two hit-id lists: {"all":[...],"bare":[...],"enhanced":[...]}
Usage: paired_eval.py RESULT.json ; exit 0.
"""
import json
import math
import random
import sys


def mcnemar_exact(bare_only, enhanced_only):
    """McNemar exact two-sided p for discordant pair counts.

    Under H0 (no paired difference) the discordant split is
    Bin(b+c, 0.5); p = 2 * P(X <= min(b, c)), capped at 1.
    No discordant pairs -> p = 1.0 (no evidence either way)."""
    m = bare_only + enhanced_only
    if m == 0:
        return 1.0
    k = min(bare_only, enhanced_only)
    tail = sum(math.comb(m, i) for i in range(k + 1)) / 2 ** m
    return min(1.0, 2 * tail)


def paired_stats(rows):
    """Discordant-pair / McNemar / same-error stats for paired rows.

    rows: iterable of (id, bare_hit, enhanced_hit, cluster|None).
    Definitions (all rates over n unless named otherwise):
      discordant = bare_only + enhanced_only (不一致对)
      same_error_rate = both_miss / n (同错率: 两路同漏占比)
      error_overlap_jaccard = both_miss / |bare_miss ∪ enhanced_miss|
        (1.0 = error sets identical; None when neither arm misses)
      agreement_rate = (both_hit + both_miss) / n
    """
    rows = list(rows)
    n = len(rows)
    bare_only = [r[0] for r in rows if r[1] and not r[2]]
    enhanced_only = [r[0] for r in rows if r[2] and not r[1]]
    both_hit = [r[0] for r in rows if r[1] and r[2]]
    both_miss = [r[0] for r in rows if not r[1] and not r[2]]
    b, c = len(bare_only), len(enhanced_only)
    m = b + c
    # Continuity-corrected McNemar chi-square (df=1); exact p above
    # is the headline at small m, chi2 kept for comparability.
    chi2 = ((abs(b - c) - 1) ** 2 / m) if m else 0.0
    err_union = len(both_miss) + b + c
    return {
        "n": n,
        "bare_only_ids": bare_only, "enhanced_only_ids": enhanced_only,
        "both_hit_ids": both_hit, "both_miss_ids": both_miss,
        "discordant_pairs": m,
        "discordant_rate": m / n if n else 0.0,
        "mcnemar_exact_p": mcnemar_exact(b, c),
        "mcnemar_chi2_cc": chi2,
        "same_error_count": len(both_miss),
        "same_error_rate": len(both_miss) / n if n else 0.0,
        "error_overlap_jaccard":
            (len(both_miss) / err_union) if err_union else None,
        "both_hit_count": len(both_hit),
        "agreement_rate": (len(both_hit) + len(both_miss)) / n if n else 0.0,
    }


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    with open(sys.argv[1], encoding="utf-8") as f:
        d = json.load(f)
    if "mines" in d:
        rows = []
        for m in d["mines"]:
            if type(m.get("bare")) is not bool or \
                    type(m.get("enhanced")) is not bool:
                print(f"paired_eval 字段类型错误 {m.get('id')}: "
                      "bare/enhanced 须为 JSON bool（字符串'false'会被"
                      "bool()误判为命中）", file=sys.stderr)
                return 2
            rows.append((m["id"], m["bare"], m["enhanced"],
                         m.get("file") or m.get("cluster")))
    else:
        bare, enh = set(d.get("bare", [])), set(d.get("enhanced", []))
        rows = [(i, i in bare, i in enh, None) for i in d["all"]]
    n = len(rows)
    if not n:
        print("paired_eval n=0 无样本")
        return 2
    b = sum(r[1] for r in rows)
    e = sum(r[2] for r in rows)
    unique = [r[0] for r in rows if r[2] and not r[1]]
    harmful = [r[0] for r in rows if r[1] and not r[2]]
    rng = random.Random(151)
    clusters = {}
    for r in rows:
        if r[3] is not None:
            clusters.setdefault(r[3], []).append(r)
    gains = []
    if len(clusters) >= 2:
        # Cluster bootstrap: resample whole files; mines without a
        # file field form singleton clusters so nothing is dropped.
        groups = list(clusters.values()) + \
            [[r] for r in rows if r[3] is None]
        k = len(groups)
        for _ in range(10000):
            sample = [r for _ in range(k)
                      for r in groups[rng.randrange(k)]]
            gains.append((sum(r[2] for r in sample)
                          - sum(r[1] for r in sample))
                         / len(sample) * 100)
        ci_kind = f"cluster-bootstrap files={len(clusters)}"
    else:
        for _ in range(10000):
            sample = [rows[rng.randrange(n)] for _ in range(n)]
            gains.append((sum(r[2] for r in sample)
                          - sum(r[1] for r in sample)) / n * 100)
        ci_kind = "item-bootstrap"
    gains.sort()
    print(f"paired n={n} bare={b}/{n} ({b/n:.1%}) "
          f"enhanced={e}/{n} ({e/n:.1%}) gain={(e-b)/n*100:+.1f}pp "
          f"CI95[{gains[250]:+.1f},{gains[9750]:+.1f}] ({ci_kind})")
    print(f"unique_hits={unique} harmful_flips={harmful}")
    st = paired_stats(rows)
    jac = st["error_overlap_jaccard"]
    print(f"discordant_pairs={st['discordant_pairs']}/{n} "
          f"({st['discordant_rate']:.1%}) "
          f"bare_only={len(st['bare_only_ids'])} "
          f"enhanced_only={len(st['enhanced_only_ids'])} "
          f"mcnemar_exact_p={st['mcnemar_exact_p']:.4g} "
          f"mcnemar_chi2_cc={st['mcnemar_chi2_cc']:.3f}")
    print(f"same_error both_miss={st['same_error_count']}/{n} "
          f"same_error_rate={st['same_error_rate']:.1%} "
          f"error_overlap_jaccard="
          f"{'n/a(两路无漏)' if jac is None else format(jac, '.3f')} "
          f"both_hit={st['both_hit_count']}/{n} "
          f"agreement={st['agreement_rate']:.1%}")
    print(f"both_miss_ids={st['both_miss_ids']}")
    # round21 F191 harmful-flip alert line + subgroup disclosure
    alert = d.get("harmful_alert_rate", 0.05)
    hrate = len(harmful) / n
    print(f"harmful_flip_rate={len(harmful)}/{n} ({hrate:.1%}) "
          f"alert_line={alert:.1%}"
          + (" 警示:有害翻转率超预注册警示线,不得报干净增益"
             if hrate > alert else ""))
    if "mines" in d:
        groups = {}
        for m in d["mines"]:
            g = m.get("group") or m.get("subtype")
            if g:
                groups.setdefault(g, []).append(m)
        for g in sorted(groups):
            gm = groups[g]
            gb = sum(m["bare"] for m in gm)
            ge = sum(m["enhanced"] for m in gm)
            gh = [m["id"] for m in gm if m["bare"] and not m["enhanced"]]
            print(f"group {g}: n={len(gm)} bare={gb}/{len(gm)} "
                  f"enhanced={ge}/{len(gm)} "
                  f"gain={(ge-gb)/len(gm)*100:+.1f}pp "
                  f"harmful={gh} ({len(gh)/len(gm):.1%})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
