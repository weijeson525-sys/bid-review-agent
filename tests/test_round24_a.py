#!/usr/bin/env python3
"""Round24 A offline tests: 未响应深检索 (no pool call; fake rejudge).

Covers numeric variants (Arabic<->Chinese, %<->百分之, 万元<->元),
synonym/table-row/attachment/cross-volume deep search, strong-
evidence gating, and conservative merge rules (flip to 响应 only
with verbatim evidence; 矛盾/部分响应 first verdicts untouched).
"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
import semantic_lane_long as L  # noqa: E402

# --- numeric variants ---
assert L.cn_to_num("六十") == 60
assert L.cn_to_num("十五") == 15
assert L.cn_to_num("两百五十") == 250
assert L.cn_to_num("一万") == 10000
assert L.cn_to_num("abc") is None
assert L.num_to_cn(60) == "六十"
assert L.num_to_cn(15) == "十五"
assert L.num_to_cn(100) == "一百"
v = L.numeric_variants("配备不少于60名人员，合格率至少5%，总价721.19万元")
assert "六十" in v and "60名" in v
assert "百分之五" in v and "5%" in v
assert "7211900元" in v
v2 = L.numeric_variants("有效期不少于九十天，优惠百分之三")
assert "90天" in v2 and "3%" in v2

BID = """=== bid_tech ===
我方为低反射玻璃配备六十名专业作业人员，人员具备对应岗位技能及依法需要的作业资格，进场前提交岗位分工和资格核验资料。
培训考核首次合格率承诺值为百分之二十，考核对象经中庭确认，未通过人员补充辅导并再次考核。
=== bid_price ===
清单第3项：多媒体终端24台，单价1.2万元/台，合价28.8万元。
投标总价为人民币7211900元，报价口径见报价说明。
=== bid_proof ===
附件目录：营业执照复印件、资质证书、人员资格证明材料一览表随附提交。
"""

# Chinese-numeral response answers Arabic-numeral clause
cands = L.deep_search(
    "投标人应为低反射玻璃配备不少于60名专业作业人员，人员须具备"
    "对应岗位要求的技能及依法需要的作业资格，进场前提交岗位分工"
    "和资格核验资料", bid=BID)
assert cands and cands[0]["strong"], cands
assert "六十" in cands[0]["matched_nums"] or \
    "60" in str(cands[0]["matched_nums"])

# 百分之 variant
cands = L.deep_search(
    "投标人须组织培训考核，首次考核合格率应至少达到20%，考核对象"
    "须经中庭确认，对未通过人员提供补充辅导及再次考核", bid=BID)
assert cands and cands[0]["strong"], cands

# table row unit
cands = L.deep_search(
    "清单第3项多媒体终端数量24台单价1.2万元合价须逐项正确", bid=BID)
assert cands and cands[0]["kind"] == "table", cands

# 万元 clause vs 元 bid
cands = L.deep_search("投标总价不得超过721.19万元", bid=BID)
assert any("7211900元" in c["matched_nums"] for c in cands), cands

# attachment/catalog unit, cross-volume attribution
cands = L.deep_search(
    "投标人须提交营业执照、资质证书等证明材料并列明附件目录",
    bid=BID)
assert cands and cands[0]["volume"] == "bid_proof", cands

# unrelated clause: no strong candidate (alarm must stand)
cands = L.deep_search(
    "投标人须为恒温展柜建立人员替补安排，关键岗位离岗时5天内替补"
    "到岗并提交交接记录", bid=BID)
assert not any(c["strong"] for c in cands), cands

# --- deep_recheck merge rules with a fake pool ---
CLAUSES = [
    {"id": "T1", "grade": "P1",
     "text": "投标人应为低反射玻璃配备不少于60名专业作业人员，"
             "人员须具备对应岗位技能及依法需要的作业资格，"
             "进场前提交岗位分工和资格核验资料"},
    {"id": "T2", "grade": "P0",
     "text": "投标人须为恒温展柜建立人员替补安排，关键岗位离岗时"
             "5天内替补到岗并提交交接记录"},
    {"id": "T3", "grade": "P1",
     "text": "投标人须组织培训考核，首次考核合格率应至少达到20%，"
             "考核对象须经中庭确认"},
    {"id": "T4", "grade": "P1",
     "text": "投标总价不得超过721.19万元"},
]
FINDINGS = [
    {"id": "T1", "grade": "P1", "verdict": "未响应", "evidence": "",
     "reason": "未找到"},
    {"id": "T2", "grade": "P0", "verdict": "未响应", "evidence": "",
     "reason": "未找到替补安排"},
    {"id": "T3", "grade": "P1", "verdict": "矛盾",
     "evidence": "培训考核首次合格率承诺值为百分之二十",
     "reason": "与要求冲突"},  # first verdict 矛盾: never rechecked
    {"id": "T4", "grade": "P1", "verdict": "未找到证据",
     "evidence": "", "reason": "无法判断"},
]


def fake_pool(prompt, n_clauses=10, batch_token_ceiling=8000):
    assert len(prompt) < 20000
    assert "未响应" not in prompt.split("[深检索复核]")[0]
    out = []
    if "T1:" in prompt:
        out.append({"id": "T1", "verdict": "响应",
                    "evidence": "我方为低反射玻璃配备六十名专业作业人员",
                    "reason": "六十名=60名，完整响应"})
    if "T4:" in prompt:
        # 响应 without verbatim evidence must NOT flip
        out.append({"id": "T4", "verdict": "响应",
                    "evidence": "投标总价完全符合限价要求",
                    "reason": "符合"})
    return out, 0.1, {}


findings, stats = L.deep_recheck(
    [dict(f) for f in FINDINGS], CLAUSES, BID, call_pool=fake_pool)
by_id = {f["id"]: f for f in findings}
assert by_id["T1"]["verdict"] == "响应", by_id["T1"]
assert by_id["T1"]["verdict_before_deep"] == "未响应"
assert by_id["T2"]["verdict"] == "未响应"  # no strong evidence
assert by_id["T2"]["deep_search"]["outcome"] == \
    "no_strong_evidence_kept"
assert by_id["T3"]["verdict"] == "矛盾"  # untouched
assert "deep_search" not in by_id["T3"]
assert by_id["T4"]["verdict"] == "未找到证据"  # no-evidence flip denied
assert stats["targets"] == 3 and stats["flipped_to_response"] == 1
assert stats["calls"] == 1

# rejudge to 矛盾 updates but stays an alarm
def fake_pool2(prompt, n_clauses=10, batch_token_ceiling=8000):
    return [{"id": "T1", "verdict": "矛盾",
             "evidence": "我方为低反射玻璃配备六十名专业作业人员",
             "reason": "人数口径冲突"}], 0.1, {}


findings2, stats2 = L.deep_recheck(
    [dict(FINDINGS[0])], CLAUSES[:1], BID, call_pool=fake_pool2)
assert findings2[0]["verdict"] == "矛盾"
assert stats2["updated_alarm"] == 1

print("PASS test_round24_a")

# --- Astra review regressions (F06/F08/F03/F12) ---
assert L.cn_to_num("二零二六") == 2026
assert "60000元" in L.numeric_variants("保证金60,000元")
# numeric boundary: 60万元 must not match inside 160万元
cands = L.deep_search(
    "投标总报价不得超过60万元，报价口径含税",
    bid="投标总报价为160万元，报价口径含税，投标总报价唯一。")
assert not any("60万元" in c["matched_nums"] for c in cands), cands
# counter-evidence: same subject, different number / deviation
units = L.split_units(
    "=== bid_tech ===\n工期承诺为60日，验收合格后交付。\n"
    "=== bid_business ===\n合同偏离表：实际履约工期90日，以偏离表为准。\n")
counter = L.counter_evidence(
    "投标人须承诺工期不超过60日，验收合格后交付", units, set())
assert counter and counter[0]["volume"] == "bid_business", counter
print("PASS astra regressions")
