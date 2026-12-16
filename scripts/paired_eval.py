#!/usr/bin/env python3
"""formal 配对增益口径 (round22 评测口径P0落地, 兼容旧文本输出):
四格表 a/b/c/d 强制报; 微平均+文件宏平均并报; 双有害率
H_N=b/N 与 H_B=b/(a+b) 及单侧95%上界 (安全看上界, 点估计<=线
但上界>线=安全性未证明); 有簇时整簇置换p为推断口径, 雷级
McNemar 仅描述性; 缺簇标识不自动单例化——标 descriptive-only
且不给确认性p; 单簇不回退 item bootstrap (CI 不可估计)。
输入校验: 重复ID/未知ID/阈值越界/bool类型错误退出2。
有害率观测超预注册警示线退出2 (机器可读 status=fail 行;
round22 D路先落地口径, 正式门 eval_gate 超线退出3)。
亚型: group 与 subtype 同时披露, 无标签归未知型, 合计须等于N。
正式宣称 (增益下界/非劣/成本比/多重比较) 走 eval_gate.py。
Input JSON: {"mines":[{"id":"M1","file":"A","bare":true,
"enhanced":false,"group":"g","subtype":"s"},...]}
or {"all":[...],"bare":[...],"enhanced":[...],
    "clusters":{"M1":"A"}}; harmful_alert_rate 默认0.05,
harmful_alert_rate_b 为 H_B 线 (默认同值)。
Usage: paired_eval.py RESULT.json; exit 0/2(输入错误或有害超线)。
"""
import json
import math
import random
import sys

try:
    from eval_gate import binomial_upper, cluster_permutation
except ImportError:  # 同目录外调用时退化为本地实现
    def binomial_upper(k, n, alpha=0.05):
        if n == 0:
            return None
        if k >= n:
            return 1.0
        lo, hi = k / n, 1.0
        for _ in range(80):
            mid = (lo + hi) / 2
            cdf = sum(math.comb(n, i) * mid ** i * (1 - mid) ** (n - i)
                      for i in range(k + 1))
            if cdf > alpha:
                lo = mid
            else:
                hi = mid
        return (lo + hi) / 2
    cluster_permutation = None


def mcnemar_exact(bare_only, enhanced_only):
    m = bare_only + enhanced_only
    if m == 0:
        return 1.0
    k = min(bare_only, enhanced_only)
    tail = sum(math.comb(m, i) for i in range(k + 1)) / 2 ** m
    return min(1.0, 2 * tail)


def paired_stats(rows):
    """rows: (id, bare, enhanced, cluster|None). 四格表+双有害率。"""
    rows = list(rows)
    n = len(rows)
    bare_only = [r[0] for r in rows if r[1] and not r[2]]
    enhanced_only = [r[0] for r in rows if r[2] and not r[1]]
    both_hit = [r[0] for r in rows if r[1] and r[2]]
    both_miss = [r[0] for r in rows if not r[1] and not r[2]]
    a, b, c, d = len(both_hit), len(bare_only), len(enhanced_only), len(both_miss)
    m = b + c
    chi2 = (max(abs(b - c) - 1, 0) ** 2 / m) if m else 0.0  # b=c 时为0
    err_union = d + b + c
    return {
        "n": n, "a": a, "b": b, "c": c, "d": d,
        "bare_only_ids": bare_only, "enhanced_only_ids": enhanced_only,
        "both_hit_ids": both_hit, "both_miss_ids": both_miss,
        "discordant_pairs": m,
        "discordant_rate": m / n if n else 0.0,
        "mcnemar_exact_p": mcnemar_exact(b, c),
        "mcnemar_chi2_cc": chi2,
        "same_error_count": d,
        "same_error_rate": d / n if n else 0.0,
        "error_overlap_jaccard": (d / err_union) if err_union else None,
        "both_hit_count": a,
        "agreement_rate": (a + d) / n if n else 0.0,
        "harmful_H_N": b / n if n else None,
        "harmful_H_B": b / (a + b) if (a + b) else None,
        "harmful_H_N_upper95": binomial_upper(b, n) if n else None,
        "harmful_H_B_upper95": binomial_upper(b, a + b) if (a + b) else None,
    }


def _validate_ids(ids, name):
    if len(ids) != len(set(ids)):
        raise ValueError(f"{name} 含重复ID")
    if not all(isinstance(i, str) and i for i in ids):
        raise ValueError(f"{name} ID 须为非空字符串")


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    try:
        with open(sys.argv[1], encoding="utf-8") as f:
            d = json.load(f)
        if not isinstance(d, dict):
            raise ValueError("顶层须为JSON对象")
        alert = d.get("harmful_alert_rate", 0.05)
        alert_b = d.get("harmful_alert_rate_b", alert)
        for v, nm in ((alert, "harmful_alert_rate"),
                      (alert_b, "harmful_alert_rate_b")):
            if type(v) not in (int, float) or not 0 <= v <= 1:
                raise ValueError(f"{nm} 须为[0,1]数值")
        if "mines" in d:
            if not isinstance(d["mines"], list) or \
                    not all(isinstance(m, dict) for m in d["mines"]):
                raise ValueError("mines 须为对象数组")
            for m in d["mines"]:
                for _f in ("file", "cluster", "group", "subtype"):
                    if m.get(_f) is not None and \
                            not (isinstance(m[_f], str) and m[_f].strip()):
                        raise ValueError(f"{_f} 须为非空字符串 {m.get('id')}")
            _validate_ids([m.get("id") for m in d["mines"]], "mines")
            rows = []
            for m in d["mines"]:
                if type(m.get("bare")) is not bool or \
                        type(m.get("enhanced")) is not bool:
                    raise ValueError(
                        f"字段类型错误 {m.get('id')}: bare/enhanced 须为 bool")
                rows.append((m["id"], m["bare"], m["enhanced"],
                             m.get("file") or m.get("cluster")))
        else:
            for _k in ("all", "bare", "enhanced"):
                if _k in d and not isinstance(d[_k], list):
                    raise ValueError(f"{_k} 须为ID数组")  # r32D 字符串拆字
            all_ids = list(d.get("all", []))
            _validate_ids(all_ids, "all")
            _validate_ids(list(d.get("bare", [])), "bare")
            _validate_ids(list(d.get("enhanced", [])), "enhanced")
            bare, enh = set(d.get("bare", [])), set(d.get("enhanced", []))
            unknown = (bare | enh) - set(all_ids)
            if unknown:
                raise ValueError(f"未知ID(不在all中): {sorted(unknown)}")
            clusters = d.get("clusters", {})
            if not isinstance(clusters, dict):
                raise ValueError("clusters 须为对象")
            _unk_c = set(clusters) - set(all_ids)
            if _unk_c:
                raise ValueError(f"clusters 未知ID: {sorted(_unk_c)}")
            if any(not (isinstance(v, str) and v.strip())
                   for v in clusters.values()):
                raise ValueError("簇标识须为非空字符串")
            rows = [(i, i in bare, i in enh, clusters.get(i))
                    for i in all_ids]
    except (ValueError, TypeError, KeyError, OSError) as exc:
        print(f"paired_eval 输入错误: {exc}", file=sys.stderr)
        return 2
    n = len(rows)
    if not n:
        print("paired_eval n=0 无样本")
        return 2
    st = paired_stats(rows)
    a, b, c, dd = st["a"], st["b"], st["c"], st["d"]
    bare_hits, enh_hits = a + b, a + c
    missing_cluster = [r[0] for r in rows if r[3] is None]
    clusters = {}
    for r in rows:
        if r[3] is not None:
            clusters.setdefault(r[3], []).append(r)
    rng = random.Random(151)
    if missing_cluster:
        ci_txt = "CI_DEGENERATE CI不可估计(缺簇标识,descriptive-only)"
        macro_txt = "macro=n/a(缺簇)"
    elif len(clusters) < 2:
        ci_txt = "CI_DEGENERATE CI不可估计(单簇,不回退item-bootstrap)"
        macro_txt = "macro=n/a(单簇)"
    else:
        groups = list(clusters.values())
        gains = []
        for _ in range(10000):
            sample = [r for _ in groups
                      for r in groups[rng.randrange(len(groups))]]
            gains.append((sum(r[2] for r in sample)
                          - sum(r[1] for r in sample)) / len(sample) * 100)
        gains.sort()
        ci_txt = (f"CI95[{gains[250]:+.1f},{gains[9750]:+.1f}] "
                  f"(cluster-bootstrap files={len(clusters)},描述性)")
        macro = sum((sum(r[2] for r in g) - sum(r[1] for r in g)) / len(g)
                    for g in groups) / len(groups) * 100
        max_w = max(len(g) for g in groups) / n
        macro_txt = (f"macro_gain={macro:+.1f}pp files={len(clusters)} "
                     f"max_file_weight={max_w:.1%}")
    print(f"paired n={n} bare={bare_hits}/{n} ({bare_hits/n:.1%}) "
          f"enhanced={enh_hits}/{n} ({enh_hits/n:.1%}) "
          f"gain={(c-b)/n*100:+.1f}pp {ci_txt}")
    print(f"four_cell a={a} b={b} c={c} d={dd} {macro_txt}")
    print(f"unique_hits={st['enhanced_only_ids']} "
          f"harmful_flips={st['bare_only_ids']}")
    print(f"discordant_pairs={st['discordant_pairs']}/{n} "
          f"({st['discordant_rate']:.1%}) bare_only={b} enhanced_only={c} "
          f"mcnemar_exact_p={st['mcnemar_exact_p']:.4g}(描述性) "
          f"mcnemar_chi2_cc={st['mcnemar_chi2_cc']:.3f}")
    if not missing_cluster and len(clusters) >= 2 and cluster_permutation:
        perm = cluster_permutation(
            [{"id": r[0], "bare": r[1], "enhanced": r[2],
              "cluster": r[3], "weight": 1.0} for r in rows])
        print(f"cluster_permutation_p={perm['p']} clusters={perm['clusters']}"
              f" method={perm['method']}")
    jac = st["error_overlap_jaccard"]
    print(f"same_error both_miss={dd}/{n} "
          f"same_error_rate={st['same_error_rate']:.1%} "
          f"error_overlap_jaccard="
          f"{'n/a(两路无漏)' if jac is None else format(jac, '.3f')} "
          f"both_hit={a}/{n} agreement={st['agreement_rate']:.1%}")
    print(f"both_miss_ids={st['both_miss_ids']}")
    h_n, h_b = st["harmful_H_N"], st["harmful_H_B"]
    up_n, up_b = st["harmful_H_N_upper95"], st["harmful_H_B_upper95"]
    over = h_n > alert or (h_b is not None and h_b > alert_b)
    unproven = (not over) and (up_n > alert or
                               (up_b is not None and up_b > alert_b))
    print(f"harmful_flip_rate={b}/{n} ({h_n:.1%}) alert_line={alert:.1%}"
          + (" 警示:有害翻转率超预注册警示线,不得报干净增益" if over else ""))
    print(f"harmful_H_N={h_n:.1%} upper95={up_n:.1%} "
          f"harmful_H_B={'n/a' if h_b is None else format(h_b, '.1%')} "
          f"upper95={'n/a' if up_b is None else format(up_b, '.1%')} "
          f"alert_line_b={alert_b:.1%}"
          + (" 安全性未证明(上界超线)" if unproven else ""))
    print(f"status={'fail' if over else 'insufficient_evidence' if unproven else 'pass'}")
    if "mines" in d:
        for dim in ("group", "subtype"):
            groups = {}
            for m in d["mines"]:
                groups.setdefault(m.get(dim) or "未知型", []).append(m)
            for g in sorted(groups, key=str):
                gm = groups[g]
                gb = sum(m["bare"] for m in gm)
                ge = sum(m["enhanced"] for m in gm)
                gh = [m["id"] for m in gm if m["bare"] and not m["enhanced"]]
                print(f"{dim} {g}: n={len(gm)} bare={gb}/{len(gm)} "
                      f"enhanced={ge}/{len(gm)} "
                      f"gain={(ge-gb)/len(gm)*100:+.1f}pp "
                      f"harmful={gh} ({len(gh)/len(gm):.1%})")
    return 2 if over else 0


if __name__ == "__main__":
    raise SystemExit(main())
