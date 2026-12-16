#!/usr/bin/env python3
"""评测账本三机制 (round20-C, 借鉴 W02 增强器 fleet-archive):

1) 零重叠 + 双账 (F152 SHA+项目名去重; F185-F187 D7 新题与历批
   792/836/880 条零重叠、D8 formal 新 4 份零重叠单独披露):
   新样本集与历批逐条比对身份键 (id / 文件 SHA / 归一化 quote
   哈希 / 项目名+子型), 近重复 (字符 shingle Jaccard>=0.8) 标
   suspect 不冒充零重叠。调优账与复验账分开记、分开报:
   曾进调优账的样本再声称「新鲜复验」= 违规 (样本内调优冒充
   复验, round18 计数 84.6% 样本内 vs round19 新鲜 56.0% 即此
   坑); 复验样本一旦被用来改规则即 burned, 之后只能进调优账。
   两账查出率永不合并成一个数。

2) 难度带校准 (F125/F182/F184/F185: 裸模 25-55% 校准带;
   F184 E-hard-algo 33.3% 落带内、F185 扩样裸模 80% 带外近
   天花板增益 -10pp 未证实; round19 难样本裸模 100% 天花板
   配对 0pp): 雷按难度特征分带, 查出率按带报 (裸模/增强/增益
   pp/Wilson CI), 裸模>=90% 的带标天花板带——该带增益≈0 不
   构成「无增益」证据、也不许拿它刷增益; 样本过半落在天花板
   带时报区分度不足。声明难度与实测裸模率对不上标校准失败
   (声明难但裸模全对 = 造题降难度, 跨轮比较须注明)。

3) 语料批次账 (F152 第三批+59 三批合计121、F159 第四批+30
   带地区/类型分层与排除数、F167 第五批+59 合计210、F179
   第六批+32 合计242、F181 第七批+45 合计287; F155-F187
   formal 新4份单独报增益): 每批登记来源/日期/总量/有效/
   无效/排除原因/分层/用途, 有效率脚本复算不手写, 累计账
   逐批对账, 累计率必须伴随本批单独率 (只报累计=用旧账稀释
   新批退化)。

纯本地确定性脚本, 无号池调用。输入 JSON, 输出 JSON。
Usage:
  eval_ledger.py overlap NEW.json PRIOR.json   # {samples:[...]}
  eval_ledger.py ledger  ENTRIES.json          # {entries:[...]}
  eval_ledger.py bands   MINES.json            # {mines:[...]}
  eval_ledger.py batch   BATCHES.json          # {batches:[...]}
样本字段: id 必填; sha/file_sha、quote/text、project、subtype
可选 (身份键越多重叠检出越全; 无任何身份键的样本标 unkeyed,
零重叠结论对其不成立)。退出码: 0 无违规; 2 违规/输入错误。
"""
import hashlib
import json
import math
import re
import sys
import unicodedata

PURPOSES = {"tuning", "verification", "formal", "annotation",
            "coverage", "sentinel"}
# 裸模率难度带 (F125/F185 校准带 25-55%; >=90% 天花板 round19)
BANDS = [
    ("hard", "过难带", 0.0, 0.25),
    ("calibrated", "校准带", 0.25, 0.55),
    ("easy", "偏易带", 0.55, 0.90),
    ("ceiling", "天花板带", 0.90, 1.0001),
]
# 雷难度特征权重 (round19 难样本特征集): 分越高越难
FEATURE_WEIGHTS = {
    "implicit_rule": 2,      # 规则隐含于合同章/附件, 未明写
    "cross_chapter": 2,      # 跨章两事实互核
    "three_party": 2,        # 招标/标书/证明材料三方互核
    "proof_chain": 1,        # 证明链缺环
    "decoy": 1,              # 正确诱饵干扰
    "table": 1,              # 表格行雷
    "form_vs_body": 1,       # 偏离表 vs 正文矛盾
    "conditional": 1,        # 附条件承诺
    "tax_conversion": 1,     # 含税/折算口径
    "explicit_rule": -2,     # 规则句明写判定口径 (降难度)
    "single_doc": -1,        # 单文档内可查
}
NEAR_THRESHOLD = 0.8


def normalize_text(s):
    """归一化: 全半角/大小写/空白标点抹除, 数字保留 (quote 身份)。"""
    s = unicodedata.normalize("NFKC", str(s)).lower()
    return re.sub(r"[\s\W_]+", "", s, flags=re.UNICODE)


def _hash(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]


def sample_keys(sample):
    """身份键集: 任一键相同即同一/同源样本 (F152 SHA+项目名)。"""
    keys = {}
    if sample.get("id"):
        keys["id"] = str(sample["id"])
    # round22 R22-10: aliases both register identity under the
    # SAME kind (alt slot when both present and different) -- a
    # high-priority field must not mask a duplicate in its alias
    _shas = [str(sample[k]).lower() for k in ("sha", "file_sha")
             if sample.get(k)]
    if _shas:
        keys["sha"] = _shas[0]
        if len(set(_shas)) > 1:
            keys["sha_alt"] = _shas[1]
    _texts = [_hash(normalize_text(sample[k]))
              for k in ("quote", "text") if sample.get(k)]
    if _texts:
        keys["quote_hash"] = _texts[0]
        if len(set(_texts)) > 1:
            keys["quote_hash_alt"] = _texts[1]
    if sample.get("project"):
        keys["project_subtype"] = (
            normalize_text(sample["project"]) + "|"
            + normalize_text(sample.get("subtype", "")))
    return keys


def _key_items(keys):
    """(base_kind, value) pairs: sha/file_sha and quote/text aliases
    share one namespace both directions (round30 D s06-1)."""
    seen, out = set(), []
    for kind, val in keys.items():
        base = kind.replace("_alt", "")
        if (base, val) not in seen:
            seen.add((base, val)); out.append((base, val))
    return out


def _shingles(text, k=8):
    t = normalize_text(text)
    if len(t) < k:
        return {t} if t else set()
    return {t[i:i + k] for i in range(len(t) - k + 1)}


def overlap_report(new_samples, prior_samples,
                   near_threshold=NEAR_THRESHOLD):
    """新集 vs 历批零重叠校验。exact=身份键命中; near=文本近重复
    suspect (改写换皮雷), 不算零重叠通过、须人工确认。"""
    prior_by_key = {}
    prior_shingles = []
    for p in prior_samples:
        if not isinstance(p, dict):
            raise ValueError("样本须为JSON对象")  # r32D
        for kind, val in _key_items(sample_keys(p)):
            prior_by_key.setdefault((kind, val), []).append(p.get("id"))
        prior_shingles.append((p.get("id"), [_shingles(str(p.get(k))) for k in ("quote", "text") if p.get(k)]))  # r32D 双字段分别比
    exact, near, unkeyed = [], [], []
    for s in new_samples:
        if not isinstance(s, dict):
            raise ValueError("样本须为JSON对象")
        keys = sample_keys(s)
        if not ({"sha", "quote_hash"} & set(keys)):
            unkeyed.append(s.get("id"))
        hit_via = {}
        for kind, val in _key_items(keys):
            for pid in prior_by_key.get((kind, val), []):
                if pid != s.get("id") or kind != "id":
                    hit_via.setdefault(pid, []).append(kind)
                elif pid == s.get("id"):
                    hit_via.setdefault(pid, []).append(kind)
        for pid, vias in sorted(hit_via.items(), key=lambda x: str(x[0])):
            exact.append({"new_id": s.get("id"), "prior_id": pid,
                          "via": sorted(set(vias))})
        _shs = [_shingles(str(s.get(k))) for k in ("quote", "text") if s.get(k)]
        if _shs:
            for pid, pshs in prior_shingles:
                j = max((len(sh & psh) / len(sh | psh) for sh in _shs for psh in pshs if sh and psh), default=0)
                if j >= near_threshold:
                    near.append({"new_id": s.get("id"), "prior_id": pid,
                                 "jaccard": round(j, 4)})
    return {
        "n_new": len(new_samples), "n_prior": len(prior_samples),
        "exact_overlaps": exact, "near_suspects": near,
        "unkeyed_new_ids": unkeyed,
        "zero_overlap": not exact and not near and not unkeyed,
        "note": ("unkeyed 样本无身份键, 零重叠结论对其不成立"
                 if unkeyed else
                 "near suspect 须人工确认非换皮重题" if near else ""),
    }


def dual_ledger(entries):
    """调优/复验双账。entries 按时间序: {id, purpose, hit?,
    round?, burned?, ...身份键字段}。规则:
    - verification 样本与此前任一 tuning 样本身份键重叠 = 违规
      (样本内调优冒充复验), 该条降级记入 tuning 账;
    - verification 条目 burned=true (复验后被用来改规则) 后,
      同一样本再声称 verification = 违规;
    - 两账查出率分开报, merged_rate 恒为 None 并注明拒绝合并。
    """
    tuning_keys = {}       # (kind,val) -> 首个 tuning 样本 id
    burned_keys = {}
    consumed_keys = {}     # round22: 已消费复验身份，防自重复刷新鲜率
    violations, suspects = [], []
    books = {"tuning": [], "verification": []}
    prior_tuning_samples = []
    for e in entries:
        purpose = e.get("purpose")
        if purpose not in ("tuning", "verification"):
            violations.append({"id": e.get("id"),
                               "kind": "bad_purpose",
                               "detail": f"purpose={purpose!r} "
                                         "须为 tuning/verification"})
            continue
        keys = sample_keys(e)
        # round22 R22-08/09: identity + scoring integrity gates.
        # Unkeyed verification (id only) cannot prove freshness;
        # non-bool hit silently shrinks the denominator.
        if purpose == "verification" and not (
                {"sha", "quote_hash"} & set(keys)):
            violations.append({"id": e.get("id"), "kind": "unkeyed",
                               "detail": "复验样本无内容/来源身份键，"
                                         "不得计入新鲜复验账"})
            continue
        if "hit" in e and type(e.get("hit")) is not bool:
            violations.append({"id": e.get("id"), "kind": "bad_hit_type",
                               "detail": "hit须为JSON bool，非布尔不得"
                                         "静默排出分母"})
            continue
        if purpose == "verification":
            clash = []
            for kind, val in _key_items(keys):
                for _k in {kind}:
                    if (_k, val) in tuning_keys:
                        clash.append({"via": kind,
                                      "tuning_id": tuning_keys[(_k, val)]})
                    if (_k, val) in burned_keys:
                        clash.append({"via": kind + ":burned",
                                      "tuning_id": burned_keys[(_k, val)]})
                    if (_k, val) in consumed_keys:
                        clash.append({"via": kind + ":consumed",
                                      "tuning_id": consumed_keys[(_k, val)]})
            if clash:
                violations.append({
                    "id": e.get("id"), "kind": "in_sample_as_fresh",
                    "detail": "样本已进调优账/burned, 不得声称新鲜复验",
                    "clash": clash})
                books["tuning"].append(e)   # 降级入调优账, 不丢弃
                # round22 R22-12: downgraded entry still propagates
                # its identity/burned state into the indexes
                prior_tuning_samples.append(e)
                for kind, val in _key_items(keys):
                    tuning_keys.setdefault((kind, val), e.get("id"))
                    if e.get("burned"):
                        burned_keys[(kind, val)] = e.get("id")
                continue
            rep = overlap_report([e], prior_tuning_samples)
            if rep["near_suspects"]:
                # round22 R22-13: suspect waits in pending, never
                # counted in the fresh-verification rate pre-review
                suspects.append({"id": e.get("id"),
                                 "near": rep["near_suspects"]})
                for kind, val in _key_items(keys):
                    consumed_keys.setdefault((kind, val), e.get("id"))
                continue
            books["verification"].append(e)
            for kind, val in _key_items(keys):
                consumed_keys.setdefault((kind, val), e.get("id"))
                if e.get("burned"):
                    burned_keys[(kind, val)] = e.get("id")
        else:
            books["tuning"].append(e)
            prior_tuning_samples.append(e)
            for kind, val in _key_items(keys):
                tuning_keys.setdefault((kind, val), e.get("id"))

    def rate(rows):
        hits = [r for r in rows if type(r.get("hit")) is bool]
        if not hits:
            return {"n": len(rows), "n_scored": 0, "rate": None}
        k = sum(r["hit"] for r in hits)
        return {"n": len(rows), "n_scored": len(hits), "hits": k,
                "rate": k / len(hits), "ci95": wilson(k, len(hits))}

    return {
        "tuning_book": rate(books["tuning"]),
        "verification_book": rate(books["verification"]),
        "merged_rate": None,
        "merged_note": "调优(样本内)与复验(新鲜)两账永不合并报率",
        "violations": violations, "near_suspects": suspects,
        "ok": not violations and not suspects,  # r32D 近重复未决不得PASS
    }


def wilson(k, n, z=1.96):
    if not n:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [max(0.0, c - h), min(1.0, c + h)]


def difficulty_score(mine):
    feats = mine.get("features") if mine.get("features") is not None else []
    if not isinstance(feats, list) or \
            not all(isinstance(f, str) for f in feats):
        raise ValueError("features 须为字符串数组")
    unknown = [f for f in feats if f not in FEATURE_WEIGHTS]
    score = sum(FEATURE_WEIGHTS.get(f, 0) for f in feats)
    return score, unknown


def predicted_band(mine):
    """声明难度优先 (declared: hard/calibrated/easy/ceiling),
    否则特征分映射: >=4 过难, 2-3 校准, 1 偏易, <=0 天花板倾向。"""
    d = mine.get("declared_band") or mine.get("declared")
    if isinstance(d, str) and d in {b[0] for b in BANDS}:
        return d
    score, _ = difficulty_score(mine)
    if score >= 4:
        return "hard"
    if score >= 2:
        return "calibrated"
    if score == 1:
        return "easy"
    return "ceiling"


def band_of_rate(rate):
    for name, _label, lo, hi in BANDS:
        if lo <= rate < hi:
            return name
    return "ceiling"


def band_report(mines):
    """按预测难度带报查出率 + 校准判定 + 天花板带识别。
    mines: {id, bare: bool, enhanced: bool, features?/declared?}"""
    groups = {b[0]: [] for b in BANDS}
    unknown_feats = set()
    for m in mines:
        if type(m.get("bare")) is not bool or \
                type(m.get("enhanced")) is not bool:
            return {"ok": False, "error":
                    f"{m.get('id')}: bare/enhanced 须为 JSON bool"}
        try:
            _, unk = difficulty_score(m)
        except ValueError as exc:
            return {"ok": False, "error": f"{m.get('id')}: {exc}"}
        unknown_feats.update(unk)
        groups[predicted_band(m)].append(m)
    bands, ceiling_n = {}, 0
    for name, label, lo, hi in BANDS:
        rows = groups[name]
        if not rows:
            bands[name] = {"label": label, "n": 0}
            continue
        n = len(rows)
        bare_k = sum(r["bare"] for r in rows)
        enh_k = sum(r["enhanced"] for r in rows)
        bare_rate, enh_rate = bare_k / n, enh_k / n
        is_ceiling = bare_rate >= 0.90
        if is_ceiling:
            ceiling_n += n
        bands[name] = {
            "label": label, "n": n, "ids": [r.get("id") for r in rows],
            "bare_rate": bare_rate, "bare_ci95": wilson(bare_k, n),
            "enhanced_rate": enh_rate,
            "gain_pp": round((enh_rate - bare_rate) * 100, 2),
            "expected_bare_range": [lo, min(hi, 1.0)],
            "empirical_band": band_of_rate(bare_rate),
            "calibration": ("in_band" if lo <= bare_rate < hi else
                            "above_band_too_easy" if bare_rate >= hi
                            else "below_band_too_hard"),
            "ceiling": is_ceiling,
            "gain_note": ("天花板带: 增益≈0 不构成无增益证据, "
                          "该带不计入增益结论" if is_ceiling else ""),
        }
    total = len(mines)
    warnings = []
    if total and ceiling_n / total >= 0.5:
        warnings.append(
            f"区分度不足: {ceiling_n}/{total} 雷落在裸模>=90% "
            "天花板带 (round19 型), 配对差无信息量, 须升难"
            "(规则隐含/三方互核) 或换真实样本")
    for name, b in bands.items():
        if b.get("calibration") == "above_band_too_easy":
            warnings.append(
                f"{b['label']}校准失败: 实测裸模 {b['bare_rate']:.1%} "
                f"高于声明带上限 {b['expected_bare_range'][1]:.0%} "
                "(造题降难度须跨轮注明, F185 型)")
    return {"ok": True, "n": total, "bands": bands,
            "ceiling_share": ceiling_n / total if total else 0.0,
            "unknown_features": sorted(unknown_feats),
            "warnings": warnings}


def validate_batches(batches):
    """语料批次账校验。batch: {batch_id, source, date?, purpose,
    n_total, n_valid, n_invalid?, excluded?: {原因:数} 或 int,
    strata?: {层:数}, claimed_validity_rate?, claimed_cumulative?,
    new_only_rate?, cumulative_rate?}"""
    errors, warnings, rows = [], [], []
    seen_ids, cum_total, cum_valid = set(), 0, 0
    for b in batches:
        if not isinstance(b, dict):
            errors.append({"batch_id": None, "kind": "bad_batch_type"}); continue
        bid = b.get("batch_id")
        if not bid or bid in seen_ids:
            errors.append({"batch_id": bid, "kind": "dup_or_missing_id"})
        seen_ids.add(bid)
        if not b.get("source"):
            errors.append({"batch_id": bid, "kind": "missing_source",
                           "detail": "每批须登记来源 (造题模型/真实文件/标注)"})
        if b.get("purpose") not in PURPOSES:
            errors.append({"batch_id": bid, "kind": "bad_purpose",
                           "detail": f"purpose={b.get('purpose')!r}"})
        total, valid = b.get("n_total"), b.get("n_valid")
        if type(total) is not int or type(valid) is not int \
                or total <= 0 or not 0 <= valid <= total:
            errors.append({"batch_id": bid, "kind": "bad_counts",
                           "detail": f"n_total={total} n_valid={valid}"})
            continue
        invalid = b.get("n_invalid", total - valid)
        if type(invalid) is not int or invalid < 0:
            errors.append({"batch_id": bid, "kind": "bad_counts",
                           "detail": f"n_invalid={invalid!r}"})
            continue
        if valid + invalid != total:
            errors.append({"batch_id": bid, "kind": "counts_mismatch",
                           "detail": f"valid{valid}+invalid{invalid}"
                                     f"!=total{total}"})
        excl = b.get("excluded")
        if excl is not None and not isinstance(excl, (dict, int)) or \
                (type(excl) is int and excl < 0):  # r32D 整数excluded校验
            errors.append({"batch_id": bid, "kind": "bad_counts",
                           "detail": f"excluded={excl!r}"})
        if isinstance(excl, dict) and not all(
                type(v) is int and v >= 0 for v in excl.values()):
            errors.append({"batch_id": bid, "kind": "bad_counts",
                           "detail": "excluded 计数须为非负整数"})
            excl = None
        if isinstance(excl, dict) and sum(excl.values()) != invalid:
            warnings.append({"batch_id": bid, "kind": "excluded_mismatch",
                             "detail": f"排除原因合计{sum(excl.values())}"
                                       f"!=无效数{invalid}, 须交代差额"})
        strata = b.get("strata")
        if strata is not None and not isinstance(strata, dict):
            errors.append({"batch_id": bid, "kind": "bad_strata_type"})
            strata = None
        if isinstance(strata, dict) and not all(
                type(v) is int and v >= 0 for v in strata.values()):
            errors.append({"batch_id": bid, "kind": "bad_counts",
                           "detail": "strata 计数须为非负整数"})
            strata = None
        if isinstance(strata, dict) and sum(strata.values()) != total:
            errors.append({"batch_id": bid, "kind": "strata_mismatch",
                           "detail": f"分层合计{sum(strata.values())}"
                                     f"!=总量{total}"})
        rate = valid / total
        claimed = b.get("claimed_validity_rate")
        if claimed is not None and (type(claimed) not in (int, float)
                or not math.isfinite(claimed) or abs(claimed - rate) > 0.005):  # r32D NaN
            errors.append({"batch_id": bid, "kind": "rate_mismatch",
                           "detail": f"声称有效率{claimed:.3f} vs "
                                     f"复算{rate:.3f}, 有效率不许手写"})
        cum_total += total
        cum_valid += valid
        claimed_cum = b.get("claimed_cumulative")
        if claimed_cum is not None and claimed_cum != cum_total:
            errors.append({"batch_id": bid,
                           "kind": "cumulative_mismatch",
                           "detail": f"声称累计{claimed_cum} vs "
                                     f"逐批合计{cum_total}"})
        for _rk in ("new_only_rate", "cumulative_rate"):  # r32D 率须有限[0,1]
            _rv = b.get(_rk)
            if _rv is not None and (type(_rv) not in (int, float)
                    or not math.isfinite(_rv) or not 0 <= _rv <= 1):
                errors.append({"batch_id": bid, "kind": "bad_rate",
                               "detail": f"{_rk}={_rv!r}"})
        if b.get("cumulative_rate") is not None \
                and b.get("new_only_rate") is None:
            warnings.append({"batch_id": bid,
                             "kind": "cumulative_without_new_only",
                             "detail": "累计率须伴随本批单独率 "
                                       "(F155-F187 新批单独披露口径)"})
        rows.append({
            "batch_id": bid, "source": b.get("source"),
            "purpose": b.get("purpose"), "n_total": total,
            "n_valid": valid, "n_invalid": invalid,
            "validity_rate": rate, "validity_ci95": wilson(valid, total),
            "cumulative_total": cum_total,
            "cumulative_valid": cum_valid,
            "cumulative_validity_rate": cum_valid / cum_total,
        })
    return {"ok": not errors, "batches": rows, "errors": errors,
            "warnings": warnings,
            "totals": {"n_batches": len(rows),
                       "cumulative_total": cum_total,
                       "cumulative_valid": cum_valid}}


def _load(path, key):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError) as exc:
        print(f"eval_ledger 输入错误 {path}: {exc}", file=sys.stderr)
        sys.exit(2)
    rows = d.get(key) if isinstance(d, dict) else d
    if not isinstance(rows, list) or not rows:
        print(f"eval_ledger 输入为空或缺 {key} 列表: {path}",
              file=sys.stderr)
        sys.exit(2)
    return rows


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print(__doc__)
        return 2
    cmd, args = argv[0], argv[1:]
    if cmd == "overlap" and len(args) == 2:
        rep = overlap_report(_load(args[0], "samples"),
                             _load(args[1], "samples"))
        print(json.dumps(rep, ensure_ascii=False, indent=1))
        return 0 if rep["zero_overlap"] else 2
    if cmd == "ledger" and len(args) == 1:
        rep = dual_ledger(_load(args[0], "entries"))
        print(json.dumps(rep, ensure_ascii=False, indent=1))
        return 0 if rep["ok"] else 2
    if cmd == "bands" and len(args) == 1:
        rep = band_report(_load(args[0], "mines"))
        print(json.dumps(rep, ensure_ascii=False, indent=1))
        return 0 if rep["ok"] else 2
    if cmd == "batch" and len(args) == 1:
        rep = validate_batches(_load(args[0], "batches"))
        print(json.dumps(rep, ensure_ascii=False, indent=1))
        return 0 if rep["ok"] else 2
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
