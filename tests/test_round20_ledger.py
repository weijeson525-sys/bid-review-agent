#!/usr/bin/env python3
"""round20-C 三借鉴机制合成单测 (无号池调用, 纯本地):
1) 零重叠+双账 eval_ledger.overlap_report/dual_ledger
   (借 F152 SHA+项目名去重、F185-F187 零重叠单独披露);
2) 难度带校准 band_report (借 F125/F185 裸模 25-55% 校准带、
   F184 落带内/F185 带外天花板);
3) 语料批次账 validate_batches (借 F152/F159/F167/F179/F181
   批次登记、F155-F187 新批单独披露)。
Run: python3 tests/test_round20_ledger.py"""
import json
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import eval_ledger as el  # noqa: E402

fails = 0


def check(name, cond):
    global fails
    print(("PASS " if cond else "FAIL ") + name)
    fails += 0 if cond else 1


# --- 1a 零重叠: 身份键命中 (id/sha/quote归一/project+subtype) ---
prior = [
    {"id": "R18-01", "sha": "AAA111", "quote": "分项合计 100 万元。",
     "project": "甲博物馆", "subtype": "amount_sum"},
    {"id": "R18-02", "quote": "质保期届满日为2027年1月1日",
     "project": "乙展馆", "subtype": "date_expiry"},
]
rep = el.overlap_report(
    [{"id": "R20-01", "sha": "aaa111", "quote": "完全不同的新雷文本内容",
      "project": "丙馆", "subtype": "quota"}], prior)
check("sha overlap caught (case-insensitive)",
      not rep["zero_overlap"]
      and rep["exact_overlaps"][0]["via"] == ["sha"])
rep = el.overlap_report(
    [{"id": "R20-02", "quote": "分项合计100万元",  # 标点空格差异
      "project": "丁馆", "subtype": "tax"}], prior)
check("quote normalized-hash overlap caught",
      not rep["zero_overlap"]
      and "quote_hash" in rep["exact_overlaps"][0]["via"])
rep = el.overlap_report(
    [{"id": "R20-03", "quote": "全新雷: 展厅分配数与总数不符的情形",
      "project": "甲博物馆", "subtype": "amount_sum"}], prior)
check("project+subtype overlap caught (F152口径)",
      not rep["zero_overlap"]
      and "project_subtype" in rep["exact_overlaps"][0]["via"])
rep = el.overlap_report(
    [{"id": "R20-04", "quote": "全新雷: 高级职称占比低于招标定额要求",
      "project": "戊馆", "subtype": "ratio_min"}], prior)
check("clean new sample zero overlap", rep["zero_overlap"])
rep = el.overlap_report([{"id": "R20-05"}], prior)
check("unkeyed sample cannot claim zero overlap",
      not rep["zero_overlap"] and rep["unkeyed_new_ids"] == ["R20-05"])

# --- 1b 近重复换皮 suspect ---
long_prior = [{"id": "P1", "project": "甲", "subtype": "x",
               "quote": "投标人须提供近三年同类业绩证明材料并加盖公章"
                        "否则按无效投标处理且不接受补正说明文件"}]
rep = el.overlap_report(
    [{"id": "N1", "project": "乙", "subtype": "y",
      "quote": "投标人须提供近三年同类业绩证明材料并加盖公章"
               "否则按无效投标处理且不接受补正说明材料"}], long_prior)
check("near-duplicate reword flagged suspect, not zero-overlap",
      not rep["zero_overlap"] and len(rep["near_suspects"]) == 1
      and rep["near_suspects"][0]["jaccard"] >= 0.8)

# --- 1c 双账: 样本内调优冒充复验拦截 + 两账分报不合并 ---
entries = [
    {"id": "T1", "purpose": "tuning", "hit": True, "sha": "s1",
     "project": "甲", "subtype": "a"},
    {"id": "T2", "purpose": "tuning", "hit": True, "sha": "s2",
     "project": "乙", "subtype": "b"},
    # T1 换 id 冒充新鲜复验 (sha 相同) -> 违规降级调优账
    {"id": "V-fake", "purpose": "verification", "hit": True,
     "sha": "s1", "project": "丙", "subtype": "c"},
    {"id": "V1", "purpose": "verification", "hit": False, "sha": "s9",
     "project": "丁", "subtype": "d"},
    {"id": "V2", "purpose": "verification", "hit": True, "sha": "s10",
     "project": "戊", "subtype": "e"},
]
led = el.dual_ledger(entries)
check("in-sample-as-fresh violation caught",
      not led["ok"] and len(led["violations"]) == 1
      and led["violations"][0]["kind"] == "in_sample_as_fresh")
check("books separate, merged rate refused",
      led["merged_rate"] is None
      and led["tuning_book"]["n"] == 3          # 含降级的 V-fake
      and led["verification_book"]["n"] == 2
      and led["verification_book"]["rate"] == 0.5)
# burned: 复验后改规则, 同样本再声称复验违规
led2 = el.dual_ledger([
    {"id": "V1", "purpose": "verification", "hit": True, "sha": "s1",
     "burned": True},
    {"id": "V1b", "purpose": "verification", "hit": True, "sha": "s1"},
])
check("burned verification sample cannot re-claim fresh",
      not led2["ok"]
      and "sha:burned" in str(led2["violations"][0]["clash"]))
led3 = el.dual_ledger([
    {"id": "V1", "purpose": "verification", "hit": True, "sha": "s1"},
    {"id": "T1", "purpose": "tuning", "hit": True, "sha": "s1"},
])
check("verify-then-tune is legitimate order", led3["ok"])

# --- 2 难度带: 分带报率/天花板识别/校准失败 ---
mines = (
    # 校准带声明 (特征分2) 但裸模全对 -> 校准失败+天花板 (F185型)
    [{"id": f"C{i}", "bare": True, "enhanced": True,
      "features": ["cross_chapter"]} for i in range(4)]
    # 过难带 (特征分>=4): 裸模 1/4=25% 落校准实测, 声明过难偏保守
    + [{"id": f"H{i}", "bare": i == 0, "enhanced": i < 3,
        "features": ["implicit_rule", "three_party"]}
       for i in range(4)]
    # 天花板倾向 (规则明写): 裸模 4/4
    + [{"id": f"E{i}", "bare": True, "enhanced": True,
        "features": ["explicit_rule", "single_doc"]} for i in range(4)]
)
br = el.band_report(mines)
check("band rates reported per band",
      br["bands"]["hard"]["bare_rate"] == 0.25
      and br["bands"]["hard"]["gain_pp"] == 50.0
      and br["bands"]["calibrated"]["n"] == 4)
check("ceiling band identified, gain flagged non-informative",
      br["bands"]["ceiling"]["ceiling"]
      and "不构成无增益证据" in br["bands"]["ceiling"]["gain_note"])
check("declared-calibrated but bare 100% = calibration failure",
      br["bands"]["calibrated"]["calibration"]
      == "above_band_too_easy"
      and any("校准失败" in w for w in br["warnings"]))
check("ceiling share >=50% warns discrimination insufficient",
      br["ceiling_share"] >= 0.5
      and any("区分度不足" in w for w in br["warnings"]))
check("band_of_rate boundaries (25-55校准带)",
      el.band_of_rate(0.24) == "hard"
      and el.band_of_rate(0.25) == "calibrated"
      and el.band_of_rate(0.55) == "easy"
      and el.band_of_rate(0.90) == "ceiling")
check("unknown feature surfaced, bool type enforced",
      el.band_report([{"id": "X", "bare": True, "enhanced": True,
                       "features": ["nope"]}])["unknown_features"]
      == ["nope"]
      and not el.band_report([{"id": "X", "bare": "false",
                               "enhanced": True}])["ok"])

# --- 3 语料批次账: 复算/对账/单独披露 ---
batches = [
    {"batch_id": "B1", "source": "Astra造题", "purpose": "tuning",
     "n_total": 120, "n_valid": 76, "n_invalid": 44,
     "excluded": {"算术自洽": 30, "quote不逐字": 14},
     "strata": {"计数": 60, "报价": 60},
     "claimed_validity_rate": 76 / 120, "claimed_cumulative": 120},
    {"batch_id": "B2", "source": "Astra严提示造题",
     "purpose": "verification", "n_total": 90, "n_valid": 82,
     "claimed_cumulative": 210, "cumulative_rate": 0.75},
]
vb = el.validate_batches(batches)
check("batch ledger reconciles, validity recomputed+CI",
      vb["ok"] and vb["totals"]["cumulative_total"] == 210
      and abs(vb["batches"][1]["validity_rate"] - 82 / 90) < 1e-9
      and vb["batches"][1]["validity_ci95"][0] < 82 / 90)
check("cumulative without new-only warns (新批单独披露)",
      any(w["kind"] == "cumulative_without_new_only"
          for w in vb["warnings"]))
bad = el.validate_batches([
    {"batch_id": "B1", "purpose": "tuning", "n_total": 100,
     "n_valid": 90, "n_invalid": 5,               # 90+5!=100
     "claimed_validity_rate": 0.99,               # 手写虚高
     "claimed_cumulative": 999,                   # 累计对不上
     "strata": {"甲": 60}},                       # 分层!=总量, 无来源
    {"batch_id": "B1", "source": "x", "purpose": "bogus",
     "n_total": 10, "n_valid": 10},
])
kinds = {e["kind"] for e in bad["errors"]}
check("batch errors all caught",
      not bad["ok"] and {"counts_mismatch", "rate_mismatch",
                         "cumulative_mismatch", "strata_mismatch",
                         "missing_source", "dup_or_missing_id",
                         "bad_purpose"} <= kinds)

# --- CLI 冒烟: 违规退出码2, 干净退出码0 ---
script = os.path.join(os.path.dirname(__file__), "..", "scripts",
                      "eval_ledger.py")
with tempfile.TemporaryDirectory() as td:
    p = os.path.join(td, "entries.json")
    json.dump({"entries": entries}, open(p, "w"))
    r = subprocess.run([sys.executable, script, "ledger", p],
                       capture_output=True, text=True)
    check("CLI ledger violation exit2", r.returncode == 2
          and "in_sample_as_fresh" in r.stdout)
    p2 = os.path.join(td, "batches.json")
    json.dump({"batches": batches}, open(p2, "w"))
    r = subprocess.run([sys.executable, script, "batch", p2],
                       capture_output=True, text=True)
    check("CLI batch clean exit0", r.returncode == 0)
    r = subprocess.run([sys.executable, script, "bands",
                        os.path.join(td, "missing.json")],
                       capture_output=True, text=True)
    check("CLI missing input not silent-pass", r.returncode != 0)

print(f"\n{'ALL PASS' if not fails else str(fails) + ' FAIL'}")
sys.exit(1 if fails else 0)
