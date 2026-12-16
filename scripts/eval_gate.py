#!/usr/bin/env python3
# round22 C路: Astra候选代码(合成脱敏)+本地评审修复(weighting笔误)后落地。
"""P0-1..P0-7：标准库评测门。

规则：
* a=两路命中，b=裸模命中/增强漏报，c=裸模漏报/增强命中，d=两路漏报。
* 独立单位必须显式登记为 cluster；缺失簇、单文件均不回退 item bootstrap。
* 正式界使用独立簇、固定权重下的 Hoeffding 界；等权单例簇的有害率
  使用 Clopper–Pearson 精确单侧界。bootstrap 仅为描述性区间。
* 逆入选概率权重须在看结果前固定；正式目标为预注册的加权评测总体。
  这些界不自动支持自适应抽样、未知入选概率或总体外推。
* 固定样本/固定轮次；整个预注册家族做 Holm。宣称还须通过家族大小
  Bonferroni 同时界，禁止反复扩样后复用原登记。未实现序贯检验。
* O=判定机会，E=发出告警，T=真阳性，F=假阳性，M=漏报；E=T+F。
  FDR=F/E；FPR=F/(O-T-M)。G、V 必须采用同一预注册负担单位，B=G+V。
* 六项快照绑定代码、提示词、模型、数据、标注规范、评估器；任何改变
  自动降为 tuning。模型运行身份、提示词执行真实性仍须运行系统留证。
* 登记及快照哈希应在评测前写入不可覆盖的外部登记；本文件不冒充时间戳服务。

CLI: python eval_gate.py INPUT.json
退出码：0=pass，1=fail，2=输入/登记错误，3=有害率超线，4=证据不足。
"""
import hashlib
import itertools
import json
import math
from pathlib import Path
import random
import sys

ELEMENTS = (
    "claim_population", "estimand", "sample_unit", "freeze",
    "truth", "inference", "size_stop", "change_discipline",
)
COMPONENTS = ("code", "prompts", "models", "data", "annotation_spec", "evaluator")
KINDS = {"gain", "safety_H_N", "safety_H_B", "noninferiority", "cost_ratio"}
CLAIM_COMPARISONS = {
    "component": "old_vs_new_component",
    "candidate_condition": "bare_vs_candidate",
    "system": "bare_vs_combined",
}
WORDING = {
    "component": "已满足预注册的组件比较门限",
    "candidate_condition": "已满足预注册的候选条件比较门限",
    "system": "已满足预注册的整机对裸模端到端比较门限",
}
EVALUATOR = {
    "name": "eval_gate", "version": "2.0",
    "formal_bounds": "independent_cluster_fixed_weighthoeffding_or_singleton_cp",
    "multiplicity": "holm_and_bonferroni_bounds", "stopping": "fixed",
}


def require(condition, message):
    """P0-1..P0-7：统一输入错误。"""
    if not condition:
        raise ValueError(message)


def number(value):
    """P0-7：排除 bool、NaN 和无穷。"""
    return type(value) in (int, float) and math.isfinite(value)


def probability(value):
    """P0-7：校验概率范围。"""
    return number(value) and 0 <= value <= 1


def identifier(value):
    """P0-1/P0-3：标识必须为非空字符串。"""
    return isinstance(value, str) and bool(value.strip()) \
        and value == value.strip()  # round31 D: "废标 " != "废标" escape


def canonical(value):
    """P0-5：确定性 JSON，禁止非有限值。"""
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def digest(value):
    """P0-5：完整 SHA-256，不截断。"""
    return hashlib.sha256(canonical(value)).hexdigest()


def freeze_snapshot(snapshot):
    """P0-5：六项内容分别哈希，再哈希带名称的清单。"""
    require(isinstance(snapshot, dict) and set(snapshot) == set(COMPONENTS),
            "snapshot 必须且只能包含六项冻结对象")
    require(all(snapshot[k] not in (None, "", {}, []) for k in COMPONENTS),
            "冻结对象不得为空")
    parts = {k: digest(snapshot[k]) for k in COMPONENTS}
    return {"components": parts, "sha256": digest(parts)}


def runtime_code():
    """P0-5：读取实际运行文件，绑定实际代码字节。"""
    root = Path(__file__).resolve().parent
    return {name: hashlib.sha256((root / name).read_bytes()).hexdigest()
            for name in ("eval_gate.py", "paired_eval.py")}


def binomial_cdf(k, n, p):
    """P0-7：稳定计算 P[Bin(n,p)<=k]。"""
    if k < 0:
        return 0.0
    if k >= n or p == 0:
        return 1.0
    if p == 1:
        return 0.0
    logs = [math.lgamma(n + 1) - math.lgamma(i + 1)
            - math.lgamma(n - i + 1) + i * math.log(p)
            + (n - i) * math.log1p(-p) for i in range(k + 1)]
    largest = max(logs)
    return min(1.0, math.exp(largest) * math.fsum(
        math.exp(x - largest) for x in logs))


def zero_event_upper(n, alpha=0.05):
    """P0-7：n 个独立 Bernoulli 单位零事件的精确单侧上界。"""
    require(type(n) is int and n >= 0 and probability(alpha) and 0 < alpha < 1,
            "零事件参数错误")
    return 1.0 if n == 0 else -math.expm1(math.log(alpha) / n)


def required_zero_event_n(limit, alpha=0.05):
    """P0-7：最小 n，使零事件上界严格小于 limit。"""
    require(number(limit) and 0 < limit < 1 and
            probability(alpha) and 0 < alpha < 1, "样本量参数错误")
    n = max(1, math.floor(math.log(alpha) / math.log1p(-limit)) + 1)
    while zero_event_upper(n, alpha) >= limit:
        n += 1
    while n > 1 and zero_event_upper(n - 1, alpha) < limit:
        n -= 1
    return n


def binomial_upper(k, n, alpha=0.05):
    """P0-7：Clopper–Pearson 单侧上界；空分母返回 None。"""
    require(type(k) is int and type(n) is int and 0 <= k <= n
            and number(alpha) and 0 < alpha < 1, "二项上界参数错误")
    if not n:
        return None
    if not k:
        return zero_event_upper(n, alpha)
    if k == n:
        return 1.0
    lo, hi = k / n, 1.0
    for _ in range(65):
        mid = (lo + hi) / 2
        if binomial_cdf(k, n, mid) > alpha:
            lo = mid
        else:
            hi = mid
    return hi


def holm_adjust(pvalues, family_ids):
    """P0-2：按完整登记家族调整；缺测检验按 p=1，禁止移出家族。"""
    require(isinstance(pvalues, dict) and isinstance(family_ids, list)
            and bool(family_ids) and all(identifier(x) for x in family_ids)
            and len(set(family_ids)) == len(family_ids), "检验家族标识错误")
    require(set(pvalues) <= set(family_ids), "存在未登记检验")
    require(all(probability(p) for p in pvalues.values()), "p 值越界")
    order = sorted(family_ids, key=lambda k: (pvalues.get(k, 1.0), k))
    result, previous = {}, 0.0
    for i, key in enumerate(order):
        previous = max(previous, (len(order) - i) * pvalues.get(key, 1.0))
        result[key] = min(1.0, previous)
    return result


def validate_preregistration(reg):
    """P0-1..P0-7：八要素及可执行子字段校验；不接受仅填标题。"""
    require(isinstance(reg, dict), "preregistration 必须为对象")
    for key in ELEMENTS:
        require(isinstance(reg.get(key), dict) and bool(reg[key]),
                "缺少预注册要素: " + key)
    claim = reg["claim_population"]
    require(claim.get("type") in CLAIM_COMPARISONS and
            claim.get("comparison") == CLAIM_COMPARISONS.get(claim.get("type"))
            and identifier(claim.get("population")), "主张、总体或比较对象不匹配")
    require(reg["estimand"].get("primary") == "weighted_micro_gain"
            and identifier(reg["estimand"].get("burden_unit"))
            and number(reg["estimand"].get("cost_cap"))
            and reg["estimand"]["cost_cap"] > 0, "主要目标量/负担单位/成本上限缺失")
    sample = reg["sample_unit"]
    require(sample.get("independent_unit") == "cluster"
            and sample.get("weighting") in ("none", "inverse_probability")
            and identifier(sample.get("frame")), "独立单位或抽样框未登记")
    frozen = reg["freeze"].get("snapshot_sha256")
    require(isinstance(frozen, str) and len(frozen) == 64
            and all(c in "0123456789abcdef" for c in frozen), "冻结哈希格式错误")
    truth = reg["truth"]
    annotators = truth.get("annotator_models")
    require(isinstance(annotators, list) and bool(annotators)
            and all(identifier(x) for x in annotators)
            and len(set(annotators)) == len(annotators)
            and identifier(truth.get("judge_model"))
            and type(truth.get("independent")) is bool
            and truth.get("disagreement_policy") == "retain_all"
            and identifier(truth.get("construction")), "真值构建登记不完整")
    inference = reg["inference"]
    require(inference.get("method") == "cluster_bounds_holm"
            and inference.get("assumption") == "independent_clusters_fixed_weights"
            and type(inference.get("permutation_exchangeable")) is bool
            and number(inference.get("alpha")) and 0 < inference["alpha"] <= 0.05,
            "推断方案或假设未登记")
    looks = reg["size_stop"].get("looks")
    require(reg["size_stop"].get("rule") == "fixed"
            and isinstance(looks, list) and bool(looks), "仅支持固定规模/固定轮次")
    look_ids = []
    for look in looks:
        require(isinstance(look, dict) and identifier(look.get("id"))
                and type(look.get("completed")) is int and look["completed"] > 0
                and type(look.get("clusters")) is int
                and 0 < look["clusters"] <= look["completed"], "轮次规模错误")
        look_ids.append(look["id"])
    require(len(set(look_ids)) == len(look_ids), "轮次 ID 重复")
    family = inference.get("family")
    require(isinstance(family, list) and bool(family), "检验家族缺失")
    ids = []
    for rule in family:
        require(isinstance(rule, dict) and identifier(rule.get("id"))
                and rule.get("look") in look_ids and rule.get("kind") in KINDS
                and probability(rule.get("threshold")), "检验登记错误")
        scope = rule.get("scope")
        require(scope == "overall" or (isinstance(scope, dict)
                and set(scope) == {"dimension", "value"}
                and scope["dimension"] in ("group", "subtype")
                and (scope["value"] is None or identifier(scope["value"]))),
                "检验范围错误")
        if rule["kind"] == "cost_ratio":
            require(rule["threshold"] <= 0.70, "降负担30%须成本比上界<=0.70")
        if rule["kind"] in ("safety_H_N", "safety_H_B"):
            require(rule["threshold"] < 1,
                    "有害率门限=1无意义，拒绝登记")  # round31 D
        ids.append(rule["id"])
    require(len(ids) == len(set(ids)), "检验 ID 重复")
    primary = claim.get("primary_ids")
    require(isinstance(primary, list) and bool(primary)
            and len(primary) == len(set(primary)) and set(primary) <= set(ids),
            "主要宣称检验未登记")
    critical = claim.get("critical_subtypes")
    require(isinstance(critical, list) and
            all(x is None or identifier(x) for x in critical)
            and len(critical) == len(set(critical)), "关键亚型登记缺失或重复")
    final_look = look_ids[-1]
    # round23 D (Astra P0-2): claim family must contain final-look
    # overall gain + both harmful-rate gates as primary; a cost-only
    # family must not pass a system comparison at 100% harmful.
    for kind in ("gain", "safety_H_N", "safety_H_B"):
        require(any(r["id"] in primary and r["look"] == final_look
                    and r["kind"] == kind and r["scope"] == "overall"
                    for r in family),
                "必需端点缺失(最终轮次overall增益/双有害率): " + kind)
    for label in critical:
        for kind in ("gain", "safety_H_N", "safety_H_B"):
            require(any(r["id"] in primary and r["look"] == final_look
                        and r["kind"] == kind and r["scope"] ==
                        {"dimension": "subtype", "value": label} for r in family),
                    "关键亚型须登记增益及双有害率门: " + repr(label))
    require(reg["change_discipline"].get("on_change") == "tuning"
            and reg["change_discipline"].get("no_optional_stopping") is True
            and reg["change_discipline"].get("reregister_before_new_data") is True,
            "改动纪律缺失")
    return reg


def _ids(values, name):
    """P0-1/P0-4：ID 列表拒绝重复及非字符串。"""
    require(isinstance(values, list) and all(identifier(x) for x in values),
            name + " 必须是字符串 ID 列表")
    require(len(values) == len(set(values)), name + " 存在重复 ID")
    return set(values)


def parse_paired(data):
    """P0-1/P0-7：两种输入格式统一；簇缺失绝不猜作单例。"""
    require(isinstance(data, dict), "配对输入必须为对象")
    for key in ("harmful_alert_rate", "harmful_alert_rate_b"):
        if key in data:
            require(probability(data[key]), key + " 必须在[0,1]")
    if "mines" in data:
        require(not any(k in data for k in ("all", "bare", "enhanced")),
                "不可混用 mines 与 hit-ID 格式")
        source = data["mines"]
        require(isinstance(source, list) and bool(source), "mines 为空")
    else:
        extra = set(data) - {"all", "bare", "enhanced", "clusters",
                             "harmful_alert_rate", "harmful_alert_rate_b",
                             "enriched", "burden", "flow", "guardrail"}
        require(not extra,
                "hit-ID格式不支持的字段(权重/分层请用mines): " + str(sorted(extra)))
        universe = _ids(data.get("all"), "all")
        bare = _ids(data.get("bare"), "bare")
        enhanced = _ids(data.get("enhanced"), "enhanced")
        require(bool(universe) and bare <= universe and enhanced <= universe,
                "bare/enhanced 含未知 ID 或 all 为空")
        clusters = data.get("clusters")
        require(isinstance(clusters, dict) and set(clusters) == universe,
                "hit-ID 格式须提供覆盖 all 的 clusters 映射")
        source = [{"id": key, "bare": key in bare, "enhanced": key in enhanced,
                   "cluster": clusters[key]} for key in data["all"]]
    require(all(isinstance(row, dict) for row in source), "mine 必须为对象")
    _ids([row.get("id") for row in source], "mines.id")
    weighted = any("inclusion_probability" in row for row in source)
    require(type(data.get("enriched", False)) is bool, "enriched 必须为 bool")
    require(not data.get("enriched") or weighted, "富集样本缺少入选概率")
    rows = []
    for row in source:
        require(type(row.get("bare")) is bool and type(row.get("enhanced")) is bool,
                row["id"] + ": bare/enhanced 必须是 JSON bool")
        supplied = [row[k] for k in ("file", "cluster") if k in row]
        require(bool(supplied) and all(identifier(x) for x in supplied)
                and len(set(supplied)) == 1, row["id"] + ": 簇缺失、为空或冲突")
        for dimension in ("group", "subtype"):
            require(row.get(dimension) is None or identifier(row[dimension]),
                    dimension + " 必须为非空字符串或 null")
        pi = row.get("inclusion_probability", 1.0)
        require((not weighted or "inclusion_probability" in row)
                and number(pi) and 0 < pi <= 1, "入选概率须逐条完整且在(0,1]")
        require(math.isfinite(1.0 / pi), "逆概率权重溢出")
        rows.append({"id": row["id"], "bare": row["bare"],
                     "enhanced": row["enhanced"], "cluster": supplied[0],
                     "group": row.get("group"), "subtype": row.get("subtype"),
                     "weight": 1.0 / pi})
    require(math.isfinite(math.fsum(r["weight"] for r in rows)), "总权重溢出")
    return rows


def cluster_groups(rows):
    """P0-1：所有推断共享同一显式独立单位。"""
    groups = {}
    for row in rows:
        groups.setdefault(row["cluster"], []).append(row)
    return list(groups.values())


def mcnemar_exact(b, c):
    """P0-1：条目级 McNemar，仅作描述性诊断。"""
    require(type(b) is int and type(c) is int and b >= 0 and c >= 0,
            "McNemar 计数错误")
    return min(1.0, 2 * binomial_cdf(min(b, c), b + c, 0.5))


def cluster_permutation(rows):
    """P0-1：整簇交换两臂；<=20簇精确枚举，含观测排列及双侧尾。"""
    groups = cluster_groups(rows)
    k = len(groups)
    if k > 20:
        return {"p": None, "method": "not_computed_above_20_clusters",
                "clusters": k, "role": "diagnostic"}
    deltas = [math.fsum(r["weight"] * (int(r["enhanced"]) - int(r["bare"]))
                        for r in group) for group in groups]
    scale = max([abs(x) for x in deltas] + [1.0])
    deltas = [x / scale for x in deltas]
    observed = abs(math.fsum(deltas))
    current, previous_gray, tail = -math.fsum(deltas), 0, 0
    tolerance = 1e-12 * max(1.0, observed, math.fsum(abs(x) for x in deltas))
    for index in range(1 << k):
        if index:
            gray = index ^ (index >> 1)
            bit = (gray ^ previous_gray).bit_length() - 1
            current += (2 if gray & (1 << bit) else -2) * deltas[bit]
            previous_gray = gray
        tail += abs(current) + tolerance >= observed
    return {"p": tail / (1 << k), "method": "exact_cluster_arm_swap_two_sided",
            "clusters": k, "enumerations": 1 << k, "role": "diagnostic",
            "assumption": "joint_arm_exchangeability_within_each_independent_cluster"}


def cluster_bootstrap(rows, repetitions=10000):
    """P0-1：只整簇抽样；单簇区间不可估计；区间不供正式宣称。"""
    require(type(repetitions) is int and repetitions >= 0, "bootstrap 次数错误")
    groups = cluster_groups(rows)
    if len(groups) < 2 or repetitions == 0:
        return {"ci95": None, "method": "cluster_bootstrap",
                "role": "descriptive", "reason": "one_cluster_or_disabled"}
    parts = [(math.fsum(r["weight"] * (int(r["enhanced"]) - int(r["bare"]))
                       for r in group), math.fsum(r["weight"] for r in group))
             for group in groups]
    rng, values = random.Random(151), []
    for _ in range(repetitions):
        chosen = [parts[rng.randrange(len(parts))] for _ in parts]
        values.append(math.fsum(x[0] for x in chosen) / math.fsum(x[1] for x in chosen))
    values.sort()
    return {"ci95": [values[int(0.025 * (repetitions - 1))],
                     values[int(0.975 * (repetitions - 1))]],
            "method": "cluster_bootstrap", "clusters": len(groups),
            "repetitions": repetitions, "role": "descriptive"}


def rate_evidence(rows, baseline_denominator, alpha, limit=None):
    """P0-1/P0-7：H_N/H_B 的点估计、单侧界及阈值检验。"""
    selected = [r for r in rows if not baseline_denominator or r["bare"]]
    if not selected:
        return {"rate": None, "upper": None, "p": 1.0,
                "method": "undefined_denominator", "independent_units": 0}
    total = math.fsum(r["weight"] for r in selected)
    harmful = [r for r in selected if r["bare"] and not r["enhanced"]]
    rate = math.fsum(r["weight"] for r in harmful) / total
    groups = cluster_groups(selected)
    singleton_equal = (all(len(g) == 1 for g in groups)
                       and len({r["weight"] for r in selected}) == 1)
    if singleton_equal:
        upper = binomial_upper(len(harmful), len(selected), alpha)
        p = binomial_cdf(len(harmful), len(selected), limit) if limit is not None else None
        method = "clopper_pearson_independent_equal_weight_singletons"
    else:
        squares = math.fsum((math.fsum(r["weight"] for r in g) / total) ** 2
                            for g in groups)
        upper = min(1.0, rate + math.sqrt(math.log(1 / alpha) * squares / 2))
        p = (math.exp(-2 * (limit - rate) ** 2 / squares)
             if limit is not None and limit > rate else 1.0)
        method = "cluster_weighted_hoeffding"
    return {"rate": rate, "upper": upper, "p": p, "method": method,
            "confidence": 1 - alpha, "independent_units": len(groups)}


def summary(rows, alpha=0.05):
    """P0-1/P0-7：微/宏、四格表、双有害率与正式簇界。"""
    cells = {key: [] for key in "abcd"}
    for row in rows:
        key = "a" if row["bare"] and row["enhanced"] else (
            "b" if row["bare"] else "c" if row["enhanced"] else "d")
        cells[key].append(row)
    a, b, c, d = [len(cells[key]) for key in "abcd"]
    n = len(rows)
    groups = cluster_groups(rows)
    total = math.fsum(r["weight"] for r in rows)
    weighted = {key: math.fsum(r["weight"] for r in cells[key]) for key in "abcd"}
    gain = (weighted["c"] - weighted["b"]) / total if total else None
    squares = math.fsum((math.fsum(r["weight"] for r in g) / total) ** 2
                        for g in groups) if total else None
    radius = math.sqrt(2 * math.log(1 / alpha) * squares) if total else None
    radius_two = math.sqrt(2 * math.log(2 / alpha) * squares) if total else None
    macro_bare = [sum(r["bare"] for r in g) / len(g) for g in groups]
    macro_enh = [sum(r["enhanced"] for r in g) / len(g) for g in groups]
    macro = {"unit": "cluster_equal_weight", "clusters": len(groups),
             "bare_rate": math.fsum(macro_bare) / len(groups) if groups else None,
             "enhanced_rate": math.fsum(macro_enh) / len(groups) if groups else None,
             "gain": math.fsum(e - b0 for b0, e in zip(macro_bare, macro_enh))
                     / len(groups) if groups else None}
    return {
        "n": n, "clusters": len(groups), "four": {"a": a, "b": b, "c": c, "d": d},
        "micro": {"bare_rate": (a + b) / n if n else None,
                  "enhanced_rate": (a + c) / n if n else None,
                  "gain": (c - b) / n if n else None,
                  "H_N": b / n if n else None,
                  "H_B": b / (a + b) if a + b else None},
        "macro": macro,
        "weighted_micro": {"four": weighted, "gain": gain,
                           "bare_rate": (weighted["a"] + weighted["b"]) / total
                           if total else None,
                           "enhanced_rate": (weighted["a"] + weighted["c"]) / total
                           if total else None},
        "harmful_N": rate_evidence(rows, False, alpha),
        "harmful_B": rate_evidence(rows, True, alpha),
        "gain_lower": max(-1.0, gain - radius) if total else None,
        "gain_upper": min(1.0, gain + radius) if total else None,
        "gain_ci_two_sided": [max(-1.0, gain - radius_two),
                               min(1.0, gain + radius_two)] if total else None,
        "miss_rate_increase": -gain if total else None,
        "miss_rate_increase_upper": min(1.0, -gain + radius) if total else None,
        "confidence": 1 - alpha, "cluster_weight_squares": squares,
        "effective_clusters": 1 / squares if squares else 0,
        "bare_only_ids": [r["id"] for r in cells["b"]],
        "enhanced_only_ids": [r["id"] for r in cells["c"]],
        "both_hit_ids": [r["id"] for r in cells["a"]],
        "both_miss_ids": [r["id"] for r in cells["d"]],
        "discordant_pairs": b + c,
        "mcnemar_exact_p": mcnemar_exact(b, c),
        "mcnemar_chi2_cc": max(abs(b - c) - 1, 0) ** 2 / (b + c) if b + c else 0.0,
        "mcnemar_role": "descriptive_only_cluster_dependence_not_adjusted",
        "same_error_rate": d / n if n else None,
        "error_overlap_jaccard": d / (b + c + d) if b + c + d else None,
        "agreement_rate": (a + d) / n if n else None,
    }


def paired_report(data, bootstrap_reps=10000):
    """P0-1/P0-6/P0-7：独立描述性报告，同时披露 group/subtype/未知型。"""
    rows = parse_paired(data)
    report = summary(rows)
    report["cluster_permutation"] = cluster_permutation(rows)
    report["bootstrap"] = cluster_bootstrap(rows, bootstrap_reps)
    report["disclosure"] = {}
    for dimension in ("group", "subtype"):
        labels = {None} | {r[dimension] for r in rows}
        report["disclosure"][dimension] = [
            {"label": label, "unknown": label is None,
             "metrics": summary([r for r in rows if r[dimension] == label])}
            for label in sorted(labels, key=lambda x: (x is not None, x or ""))]
    alert_n = data.get("harmful_alert_rate", 0.05)
    alert_b = data.get("harmful_alert_rate_b", alert_n)
    require(probability(alert_n) and probability(alert_b),
            "有害告警线必须在[0,1]")  # round31 D: NaN/2/null must not pass
    breaches = []
    for name, limit in (("harmful_N", alert_n), ("harmful_B", alert_b)):
        rate = report[name]["rate"]
        if rate is not None and rate > limit:
            breaches.append({"metric": name, "rate": rate, "limit": limit})
    report["harmful_alert"] = {"status": "fail" if breaches else "pass",
                               "breaches": breaches,
                               "limits": {"H_N": alert_n, "H_B": alert_b}}
    report["status"] = "fail" if breaches else "insufficient_evidence"
    report["allowed_wording"] = None
    report["reason"] = "paired_report_alone_is_not_a_preregistered_claim"
    return report


def sample_flow(data, rows):
    """P0-4：逐样本强制流转，校验完成集合；排除必须有理由码。"""
    flow = data.get("flow")
    require(isinstance(flow, list) and bool(flow)
            and all(isinstance(x, dict) for x in flow), "缺少完整 flow")
    _ids([x.get("id") for x in flow], "flow.id")
    counts = {k: 0 for k in ("generated", "valid", "selected", "completed")}
    exclusions = {k: {} for k in ("invalid", "not_selected", "not_completed")}
    completed = set()
    for item in flow:
        flags = [item.get(k) for k in counts]
        require(all(type(x) is bool for x in flags) and flags[0]
                and flags == sorted(flags, reverse=True), "flow 状态顺序错误")
        for key, flag in zip(counts, flags):
            counts[key] += flag
        if item["completed"]:
            require(item.get("reason_code") is None, "完成样本不可有排除理由")
            completed.add(item["id"])
        else:
            reason = item.get("reason_code")
            require(identifier(reason), "排除缺少 reason_code")
            stage = "invalid" if not item["valid"] else (
                "not_selected" if not item["selected"] else "not_completed")
            exclusions[stage][reason] = exclusions[stage].get(reason, 0) + 1
    require(completed == {r["id"] for r in rows}, "flow.completed 与实际配对集不一致")
    return {"counts": counts, "exclusions": exclusions, "records": flow,
            "selected_incomplete": sum(exclusions["not_completed"].values())}


def truth_report(data, reg, flow, rows=()):
    """P0-3/P0-4：保留各标注者原始标签及分歧；同模型自动降级。"""
    truth = reg["truth"]
    records = data.get("truth_records")
    require(isinstance(records, list) and all(isinstance(x, dict) for x in records),
            "缺少 truth_records")
    seen = _ids([x.get("id") for x in records], "truth_records.id")
    universe = {x["id"] for x in flow["records"]}
    completed = {x["id"] for x in flow["records"] if x["completed"]}
    require(completed <= seen <= universe, "真值记录缺完成样本或含未知 ID")
    disagreements = []
    for record in records:
        labels = record.get("labels")
        require(isinstance(labels, dict)
                and set(labels) == set(truth["annotator_models"])
                and all(identifier(x) for x in labels.values())
                and identifier(record.get("final_label"))
                and record.get("judge_model") == truth["judge_model"],
                "真值记录未保存完整模型标识/原始标签")
        require(set(labels.values()) <= {"DEFECT", "NO_DEFECT"}
                and record.get("final_label") in ("DEFECT", "NO_DEFECT"),
                "真值标签须为DEFECT/NO_DEFECT枚举")
        if len(set(labels.values())) > 1 or \
                set(labels.values()) != {record["final_label"]}:
            require(identifier(record.get("resolution")), "分歧缺少处置记录")
            disagreements.append(record)
    # round23 D (Astra P0-4): NO_DEFECT rows cannot carry hit booleans;
    # clean-sample alarms are false positives, not gain hits.
    by_id = {r["id"]: r for r in rows}
    for record in records:
        row = by_id.get(record["id"])
        if row is not None and record["final_label"] == "NO_DEFECT":
            # round24 E02: clean rows in the paired set dilute H_N
            # denominator (1.0 -> 0.01 with 99 clean rows). Clean
            # samples belong to the guardrail FPR ledger only.
            require(False, "NO_DEFECT样本不得进入配对缺陷集: "
                    + record["id"])
    def _canon_model(m):
        m = str(m).strip().lower()
        changed = True
        while changed:  # round31 D: m-alias-latest must fully strip
            changed = False
            for suf in ("-alias", "-latest", "-default"):
                if m.endswith(suf):
                    m = m[:-len(suf)]; changed = True
        return m
    same = _canon_model(truth["judge_model"]) in \
        {_canon_model(m) for m in truth["annotator_models"]}
    independent = truth["independent"] and not same
    return {"independent": independent, "same_model": same,
            "status": "pass" if independent else "insufficient_evidence",
            "records": records, "disagreements": disagreements,
            "annotator_models": truth["annotator_models"],
            "judge_model": truth["judge_model"]}


def guardrail_ledger(data, rows=()):
    """P0-4/P0-7：O/E/T/F/M 双臂对账，严格分离 FDR 和 FPR。"""
    source = data.get("guardrails")
    require(isinstance(source, dict) and set(source) == {"bare", "enhanced"},
            "护栏账须包含双臂")
    result = {}
    for arm in ("bare", "enhanced"):
        ledger = source[arm]
        require(isinstance(ledger, dict) and set(ledger) == set("OETFM")
                and all(type(x) is int and x >= 0 for x in ledger.values()),
                "护栏账须为非负整数 O/E/T/F/M")
        O, E, T, F, M = [ledger[k] for k in "OETFM"]
        require(E == T + F and T + F + M <= O, "护栏账不守恒")
        negatives = O - T - M
        result[arm] = dict(ledger, TN=O - T - F - M,
                           FDR=F / E if E else None,
                           FPR=F / negatives if negatives else None,
                           FNR=M / (T + M) if T + M else None)
    # round23 D (Astra P0-5): ledger T/M must reconcile with paired
    # hits/misses on the defect set; fabricated/zero ledgers rejected.
    if rows:
        for arm in ("bare", "enhanced"):
            hits = sum(1 for r in rows if r[arm])
            require(result[arm]["T"] == hits
                    and result[arm]["M"] == len(rows) - hits,
                    "护栏账T/M与配对命中不一致: " + arm)
    return result


def burden_records(data, rows, cap):
    """P0-7：逐条负担 G+V，校验预注册上限并与配对集绑定。"""
    items = data.get("burden")
    require(isinstance(items, list) and all(isinstance(x, dict) for x in items),
            "缺少 burden")
    ids = _ids([x.get("id") for x in items], "burden.id")
    require(ids == {r["id"] for r in rows}, "burden ID 与配对集不一致")
    result = {}
    for item in items:
        result[item["id"]] = {}
        for arm in ("bare", "enhanced"):
            parts = item.get(arm)
            require(isinstance(parts, dict)
                    and {"G", "V"} <= set(parts) <= {"G", "V", "unit"}
                    and all(number(parts[k]) and parts[k] >= 0
                            for k in ("G", "V")),
                    "G/V 必须为同单位的非负有限数")
            # round24 E03: declared unit, when present, is machine-
            # checked; undeclared units remain self-attested.
            if "unit" in parts:
                require(isinstance(parts["unit"], str)
                        and parts["unit"], "burden unit须为非空字符串")
            cost = parts["G"] + parts["V"]
            require(cost <= cap, "实际 B 超出预注册 cost_cap")
            result[item["id"]][arm] = dict(parts, B=cost)
    return result


def cost_evidence(rows, costs, cap, alpha, limit=0.70):
    """P0-1/P0-7：成本比上界，分子上界/分母下界；零分母不判通过。"""
    if not rows:
        return {"ratio": None, "upper": None, "p": 1.0}
    total = math.fsum(r["weight"] for r in rows)
    groups = cluster_groups(rows)
    squares = math.fsum((math.fsum(r["weight"] for r in g) / total) ** 2
                        for g in groups)
    # round23 D (Astra P0-7/P1-9): normalise by cap and total weight
    # BEFORE multiplying; subnormal caps / huge weights must not
    # under/overflow the Hoeffding radius or means.
    require(math.isfinite(total) and total > 0, "权重总和非有限")
    arms = {}
    for arm in ("bare", "enhanced"):
        arms[arm] = {part: math.fsum((r["weight"] / total)
                                      * (costs[r["id"]][arm][part] / cap)
                                      for r in rows) for part in ("G", "V", "B")}
    bare, enhanced = arms["bare"]["B"], arms["enhanced"]["B"]
    radius = math.sqrt(math.log(2 / alpha) * squares / 2)
    lower_bare, upper_enhanced = max(0.0, bare - radius), min(1.0, enhanced + radius)
    gap = (limit * bare - enhanced) / (1 + limit)
    p = min(1.0, 2 * math.exp(-2 * gap * gap / squares)) if gap > 0 else 1.0
    return {"arms": arms, "ratio": enhanced / bare if bare else None,
            "upper": upper_enhanced / lower_bare if lower_bare > 0 else None,
            "bare_lower": lower_bare, "enhanced_upper": upper_enhanced,
            "confidence": 1 - alpha, "p": p}


def compute_metrics(data, reg, alpha=0.05):
    """P0-1/P0-3/P0-4/P0-7：强制指标表，缺账即错误而非省略输出。"""
    rows = parse_paired(data)
    weighting = reg["sample_unit"]["weighting"]
    raw = data.get("mines", [])
    has_pi = bool(raw) and all("inclusion_probability" in x for x in raw)
    require((weighting == "inverse_probability" and has_pi)
            or (weighting == "none" and all(r["weight"] == 1 for r in rows)
                and not data.get("enriched")), "数据权重与预注册不一致")
    flow = sample_flow(data, rows)
    truth = truth_report(data, reg, flow, rows)
    guardrails = guardrail_ledger(data, rows)
    cap = reg["estimand"]["cost_cap"]
    costs = burden_records(data, rows, cap)
    return {"paired": summary(rows, alpha), "sample_flow": flow,
            "truth": truth, "guardrails": guardrails,
            "burden": cost_evidence(rows, costs, cap, alpha)}, rows, costs


def scoped_rows(rows, scope):
    """P0-6/P0-7：预注册范围，不以结果选择亚型。"""
    if scope == "overall":
        return rows
    return [r for r in rows if r[scope["dimension"]] == scope["value"]]


def endpoint_evidence(rule, rows, costs, cap, alpha):
    """P0-1/P0-2/P0-7：从原始配对数据导出界与 p，不接收自填 CI。"""
    rows = scoped_rows(rows, rule["scope"])
    if not rows:
        return {"estimate": None, "bound": None, "p": 1.0, "direction": "upper"}
    kind, limit = rule["kind"], rule["threshold"]
    st = summary(rows, alpha)
    squares, gain = st["cluster_weight_squares"], st["weighted_micro"]["gain"]
    if kind == "gain":
        gap = gain - limit
        return {"estimate": gain, "bound": st["gain_lower"],
                "opposite_bound": st["gain_upper"], "direction": "lower",
                "p": math.exp(-gap * gap / (2 * squares)) if gap > 0 else 1.0}
    if kind.startswith("safety_"):
        rate = rate_evidence(rows, kind == "safety_H_B", alpha, limit)
        return {"estimate": rate["rate"], "bound": rate["upper"],
                "p": rate["p"], "direction": "upper", "method": rate["method"]}
    if kind == "noninferiority":
        increase = -gain
        gap = limit - increase
        return {"estimate": increase, "bound": st["miss_rate_increase_upper"],
                "p": math.exp(-gap * gap / (2 * squares)) if gap > 0 else 1.0,
                "direction": "upper", "metric": "paired_miss_rate_increase"}
    cost = cost_evidence(rows, costs, cap, alpha, limit)
    return {"estimate": cost["ratio"], "bound": cost["upper"],
            "p": cost["p"], "direction": "upper"}


def judge_claim(rule, evidence, adjusted_p, family_alpha):
    """P0-2/P0-7：增益下界严格>δ，其余上界<=线；点估计不替代界。"""
    estimate, bound, limit = evidence["estimate"], evidence["bound"], rule["threshold"]
    if estimate is None or bound is None:
        status, reason = "insufficient_evidence", "undefined_or_unbounded"
    else:
        within = bound > limit if evidence["direction"] == "lower" else bound <= limit
        if within and adjusted_p <= family_alpha:
            status, reason = "pass", "bound_and_holm_pass"
        elif ((evidence["direction"] == "upper" and estimate > limit)
              or (evidence["direction"] == "lower"
                  and evidence.get("opposite_bound", 1.0) <= limit)):
            status, reason = "fail", "observed_violation_or_opposite_bound"
        else:
            status, reason = "insufficient_evidence", "interval_or_multiplicity_not_passed"
    return {"id": rule["id"], "kind": rule["kind"], "scope": rule["scope"],
            "threshold": limit, "status": status, "reason": reason,
            "adjusted_p": adjusted_p, **evidence}


def run_gate(document, anchor_sha256=None, require_anchor=False):
    """P0-1..P0-7：固定完整家族评测；改动或同模型禁止正式通过。"""
    require(isinstance(document, dict), "输入必须为对象")
    reg = validate_preregistration(document.get("preregistration"))
    looks = document.get("looks")
    planned = reg["size_stop"]["looks"]
    require(isinstance(looks, dict) and set(looks) == {x["id"] for x in planned},
            "必须提供全部且仅提供已登记轮次，不可挑轮")
    snapshot = document.get("snapshot")
    supplied = freeze_snapshot(snapshot)
    require(isinstance(snapshot["models"], dict)
            and snapshot["models"].get("judge") == reg["truth"]["judge_model"]
            and snapshot["models"].get("annotators") == reg["truth"]["annotator_models"]
            and identifier(snapshot["models"].get("bare"))
            and identifier(snapshot["models"].get("enhanced")), "模型快照与登记不一致")
    current = dict(snapshot)
    # round23 D (Astra P0-1): registration rules (family/thresholds/
    # alpha/primary/looks) are part of the frozen data component;
    # editing them after sealing burns the snapshot -> tuning.
    reg_projection = {k: v for k, v in reg.items() if k != "freeze"}
    current.update(code=runtime_code(),
                   data={"looks": looks, "registration": reg_projection},
                   annotation_spec=reg["truth"], evaluator=EVALUATOR)
    actual = freeze_snapshot(current)
    changed = [k for k in COMPONENTS
               if supplied["components"][k] != actual["components"][k]]
    burned = (actual["sha256"] != reg["freeze"]["snapshot_sha256"] or bool(changed))
    family = reg["inference"]["family"]
    alpha = reg["inference"]["alpha"]
    bound_alpha = alpha / len(family)
    require(bound_alpha > 0 and math.isfinite(math.log(1 / bound_alpha)),
            "alpha经家族分配后下溢")
    metrics, internal, design_issues = {}, {}, []
    for plan in planned:
        look_id = plan["id"]
        table, rows, costs = compute_metrics(looks[look_id], reg)
        metrics[look_id] = table
        internal[look_id] = (rows, costs)
        table["disclosure"] = {
            dimension: [{"label": label, "unknown": label is None,
                         "metrics": summary([r for r in rows if r[dimension] == label])}
                        for label in sorted({None} | {r[dimension] for r in rows},
                                            key=lambda x: (x is not None, x or ""))]
            for dimension in ("group", "subtype")}
        table["cluster_permutation"] = cluster_permutation(rows)
        if reg["inference"]["permutation_exchangeable"]:
            table["cluster_permutation"]["role"] = "registered_secondary_cluster_test"
        if len(rows) != plan["completed"] or len(cluster_groups(rows)) != plan["clusters"]:
            design_issues.append({"look": look_id, "reason": "planned_size_mismatch"})
            if len(rows) > plan["completed"] or len(cluster_groups(rows)) > plan["clusters"]:
                burned = True
    evidence = {}
    cap = reg["estimand"]["cost_cap"]
    for rule in family:
        rows, costs = internal[rule["look"]]
        evidence[rule["id"]] = endpoint_evidence(rule, rows, costs, cap, bound_alpha)
    adjusted = holm_adjust({k: v["p"] for k, v in evidence.items()},
                           [r["id"] for r in family])
    gates = [judge_claim(r, evidence[r["id"]], adjusted[r["id"]], alpha) for r in family]
    selected = [g for g in gates if g["id"] in reg["claim_population"]["primary_ids"]]
    status = ("fail" if any(g["status"] == "fail" for g in selected) else
              "pass" if all(g["status"] == "pass" for g in selected) else
              "insufficient_evidence")
    independence = all(m["truth"]["independent"] for m in metrics.values())
    # round23 D (Astra P0-3/P0-6): selected-but-incomplete samples and
    # input harmful-alert red lines block formal pass.
    alert_breaches = []
    for plan in planned:
        look_id = plan["id"]
        if metrics[look_id]["sample_flow"].get("selected_incomplete"):
            design_issues.append({"look": look_id,
                                  "reason": "selected_samples_incomplete"})
        data = looks[look_id]
        st = metrics[look_id]["paired"]
        _alert_n = data.get("harmful_alert_rate", 0.05)
        for name, key in (("harmful_N", "harmful_alert_rate"),
                          ("harmful_B", "harmful_alert_rate_b")):
            if True:  # round31 D: missing key = default 0.05, not skip
                limit = data.get(key, _alert_n)
                require(probability(limit), "有害告警线越界")
                rate = st[name]["rate"]
                if rate is not None and rate > limit:
                    alert_breaches.append({"look": look_id, "metric": name,
                                           "rate": rate, "limit": limit})
    downgrade = []
    if burned:
        downgrade.append("snapshot_changed_reclassify_as_tuning")
    if not independence:
        downgrade.append("annotation_judgment_not_independent")
    if design_issues:
        downgrade.append("planned_size_not_met")
    if status == "pass" and downgrade:
        status = "insufficient_evidence"
    harmful_breaches = [g for g in gates
                       if g["kind"].startswith("safety_") and g["status"] == "fail"]
    if harmful_breaches or alert_breaches:
        status = "fail"
    # round24 E01: snapshot/registration in one input is
    # self-attested; only an externally supplied anchor hash
    # (independent registry/timestamp) upgrades attestation.
    attestation = "self_attested"
    if anchor_sha256:
        if anchor_sha256 == digest(reg):
            attestation = "external_anchor"
        else:
            downgrade.append("anchor_mismatch")
            if status == "pass":
                status = "insufficient_evidence"
    elif require_anchor:
        downgrade.append("external_anchor_required")
        if status == "pass":
            status = "insufficient_evidence"
    claim_type = reg["claim_population"]["type"]
    report = {"status": status, "claim_type": claim_type,
              "allowed_wording": WORDING[claim_type] if status == "pass" else None,
              "purpose": "tuning" if burned else "formal",
              "registration_sha256": digest(reg),
              "attestation": attestation, "snapshot": actual,
              "snapshot_component_mismatches": changed,
              "downgrade_reasons": downgrade, "design_issues": design_issues,
              "family_alpha": alpha, "simultaneous_bound_alpha": bound_alpha,
              "metrics": metrics, "gates": gates,
              "harmful_alert": {"status": "fail" if (harmful_breaches or alert_breaches) else "pass",
                                "breached_ids": [g["id"] for g in harmful_breaches],
                                "input_alert_breaches": alert_breaches}}
    code = 3 if (harmful_breaches or alert_breaches) else {"pass": 0, "fail": 1,
                                      "insufficient_evidence": 4}[status]
    return report, code


def unique_object(pairs):
    """P0-1/P0-5：JSON 对象重复键也不能静默覆盖。"""
    result = {}
    for key, value in pairs:
        require(key not in result, "JSON 重复键: " + key)
        result[key] = value
    return result


def reject_constant(value):
    """P0-7：拒绝 JSON 扩展 NaN/Infinity。"""
    raise ValueError("非法 JSON 常量: " + value)


def load_json(path):
    """P0-1/P0-5/P0-7：严格 JSON 读取。"""
    with open(path, encoding="utf-8") as handle:
        return json.load(handle, object_pairs_hook=unique_object,
                         parse_constant=reject_constant)


def main(argv=None):
    """P0-1..P0-7：所有错误输出机器可读状态，登记错误退出2。"""
    args = sys.argv[1:] if argv is None else list(argv)
    try:
        anchor = None
        require_anchor = "--require-anchor" in args
        args = [a for a in args if a != "--require-anchor"]
        if "--anchor-sha256" in args:
            i = args.index("--anchor-sha256")
            anchor = args[i + 1]
            args = args[:i] + args[i + 2:]
        require(len(args) == 1,
                "usage: eval_gate.py INPUT.json [--anchor-sha256 HEX] "
                "[--require-anchor]")
        report, code = run_gate(load_json(args[0]),
                                anchor_sha256=anchor,
                                require_anchor=require_anchor)
    except (ValueError, TypeError, KeyError, OSError, ArithmeticError) as exc:
        report, code = {"status": "error", "error": str(exc)}, 2
    try:
        print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
    except (ValueError, TypeError) as exc:
        print(json.dumps({"status": "error", "error": str(exc)},
                         ensure_ascii=False))
        return 2
    return code


if __name__ == "__main__":
    raise SystemExit(main())
