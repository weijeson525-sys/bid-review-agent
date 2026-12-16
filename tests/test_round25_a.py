#!/usr/bin/env python3
"""round25 A: validity tri-state guard, addendum typed guard,
structured gap + nitpick display grouping, partial deep recheck."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import semantic_lane as base
import semantic_lane_long as L

TENDER = ("=== tender_main ===\n投标截止日为2028-06-24。"
          "故障响应时限4小时。关键设备检验证书须在投标截止日有效。\n"
          "=== tender_addendum ===\n补遗更正：故障响应时限调整为2小时，"
          "与正文不一致以补遗为准。")
CLAUSE_CERT = "关键设备检验证书应在投标截止日有效"

# validity: only issue date -> UNKNOWN (r24 harmful type)
s, _ = L.validity_guard(CLAUSE_CERT,
                        "关键设备检验证书颁发日期为2023-06-04", "", TENDER)
assert s == "UNKNOWN", s
# explicit expiry covering deadline -> PASS
s, _ = L.validity_guard(CLAUSE_CERT,
                        "检验证书有效期至2029-01-01", "", TENDER)
assert s == "PASS", s
# explicit expiry before deadline -> FAIL
s, _ = L.validity_guard(CLAUSE_CERT,
                        "检验证书有效期至2028-06-03", "", TENDER)
assert s == "FAIL", s
# start + duration derivable covering -> PASS; expired -> FAIL
s, _ = L.validity_guard(CLAUSE_CERT,
                        "证书自2024-01-01起有效，有效期为5年", "", TENDER)
assert s == "PASS", s
s, _ = L.validity_guard(CLAUSE_CERT,
                        "证书颁发日期为2022-05-10，有效期为5年", "", TENDER)
assert s == "FAIL", s
# revoked / sample -> FAIL even with expiry wording
s, _ = L.validity_guard(CLAUSE_CERT,
                        "样例证书有效期至2029-01-01", "", TENDER)
assert s == "FAIL", s
# long-term valid -> PASS; NA clause -> NA
s, _ = L.validity_guard(CLAUSE_CERT, "该证书长期有效", "", TENDER)
assert s == "PASS", s
s, _ = L.validity_guard("展柜配置不少于60组", "展柜60组", "", TENDER)
assert s == "NA", s
# bid validity days typed compare
s, _ = L.validity_guard("投标有效期不得少于120天",
                        "投标有效期自截止日起90天", "", TENDER)
assert s == "FAIL", s
s, _ = L.validity_guard("投标有效期不得少于120天",
                        "投标有效期自截止日起150天", "", TENDER)
assert s == "PASS", s

# addendum: old value promise blocked; satisfying new value not
b, why = L.addendum_guard("故障响应时限4小时",
                          "投标人承诺故障响应时限为4小时", TENDER)
assert b, why
b, _ = L.addendum_guard("故障响应时限4小时",
                        "投标人承诺故障响应时限为1小时", TENDER)
assert not b
b, _ = L.addendum_guard("展柜配置不少于60组", "展柜配置60组", TENDER)
assert not b
b, why = L.addendum_guard("故障响应时限4小时",
                          "投标人承诺故障响应时限为4小时", "")
assert not b and "未检索" in why

# structured gap multi-axis
f = {"id": "T1", "grade": "P1", "verdict": "部分响应",
     "evidence": "已承诺按程序开展",
     "reason": "已回应总体安排；未明确提前7天提交书面申请；"
               "未明确由现场管理人员协调的责任主体"}
gaps = base.classify_gap(f, "变更须提前7天申请")
assert len(gaps) == 2, gaps
assert "numeric" in gaps[0]["content_types"]
assert gaps[0]["specificity"] == "specific"
assert base.classify_gap({"verdict": "响应", "reason": "未明确"}) == []

# nitpick eligibility: vague/process only + clause without concrete
nit = {"id": "T2", "grade": "P1", "verdict": "部分响应",
       "evidence": "已承诺衔接协调",
       "reason": "已体现衔接；未明确协调安排的具体措施"}
assert base._is_nitpick_partial(nit, "展品保护与作业保持衔接")
conc = dict(nit, reason="未明确提前7天提交申请")
assert not base._is_nitpick_partial(conc, "变更须提前7天申请")
p0 = dict(nit, grade="P0")
assert not base._is_nitpick_partial(p0, "展品保护与作业保持衔接")

# consolidate: nitpick display group, raw members retained
clauses = [{"id": "T%d" % i, "text": "展品保护与更新作业保持衔接",
            "grade": "P1"} for i in range(2, 6)]
findings = [dict(nit, id="T%d" % i) for i in range(2, 6)]
groups, demoted = base.consolidate_alarms(findings, clauses)
ng = [g for g in groups if g.get("kind") == "nitpick_partial_checklist"]
assert len(ng) == 1 and ng[0]["member_count"] == 4, groups
assert ng[0]["unresolved_count"] == 4
assert sum(g["member_count"] for g in groups) == 4  # raw unchanged

# partial deep recheck: concrete gap + new strong evidence flips,
# guard blocks cert flip with only issue date
bid = ("=== bid_tech ===\n故障响应时限为2小时，驻场工程师3人。"
       "关键设备检验证书颁发日期为2023-06-04，证书复印件附后。")
clauses2 = [
    {"id": "T1", "text": "故障响应时限2小时，驻场工程师3人",
     "grade": "P1"},
    {"id": "T2", "text": "关键设备检验证书须在投标截止日有效，"
     "证书复印件随投标文件提交", "grade": "P1"}]
findings2 = [
    {"id": "T1", "grade": "P1", "verdict": "部分响应",
     "evidence": "驻场工程师3人",
     "reason": "已明确驻场3人；未明确故障响应时限2小时"},
    {"id": "T2", "grade": "P1", "verdict": "未响应",
     "evidence": "", "reason": "未找到证书有效期证明"}]


def fake_pool(prompt, n_clauses=0, **kw):
    return ([{"id": "T1", "verdict": "响应",
              "evidence": "故障响应时限为2小时",
              "reason": "时限2小时与驻场3人均对应"},
             {"id": "T2", "verdict": "响应",
              "evidence": "关键设备检验证书颁发日期为2023-06-04",
              "reason": "已提供证书"}], 0, None)


out, stats = L.deep_recheck(findings2, clauses2, bid,
                            call_pool=fake_pool, tender=TENDER)
by = {x["id"]: x for x in out}
assert by["T1"]["verdict"] == "响应", by["T1"]
assert by["T1"].get("gap_items"), by["T1"]
assert by["T2"]["verdict"] == "未响应", by["T2"]  # guard blocked
assert stats["guard_blocked"] == 1, stats
assert stats["partial_flipped"] == 1, stats
print("test_round25_a OK")

# Astra code-review repros
assert L.validity_guard("投标有效期不少于90天",
    "投标有效期90天的样例已作废；正式投标有效期30天", "")[0] == "FAIL"
assert L.validity_guard("证书须在投标截止2025-06-30保持有效",
    "证书有效至2025-05-31", "招标要求：有效期至2026-12-31")[0] == "FAIL"
assert L.validity_guard("证书须在投标截止2025-06-30保持有效",
    "自2025-07-01生效，有效期1年", "")[0] == "FAIL"
assert L.validity_guard("证书颁发日为2020-01-01，截止时须有效",
    "证书有效期至2021-12-31", "")[0] == "UNKNOWN"
assert L.validity_guard("证书须在投标截止2025-03-01保持有效",
    "自2025-01-31生效，有效期1个月", "")[0] in ("PASS", "FAIL")
assert L.validity_guard("证书须在投标截止2025-06-30保持有效",
    "证书未被注销，有效期至2026-12-31", "")[0] == "PASS"
T2 = "=== tender_addendum ===\n补遗：现场应急响应人员调整为6人。"
assert L.addendum_guard("现场应急响应人员不少于5人",
                        "现场应急响应人员3人", T2)[0]
assert not L.addendum_guard("现场应急响应人员不少于5人",
                            "现场应急响应人员7人", T2)[0]
T3 = "=== tender_addendum ===\n补遗：应急响应时间调整为2小时。"
assert L.addendum_guard("应急响应时间不超过4小时",
                        "应急响应时间180分钟", T3)[0]
g = base.classify_gap({"grade": "P1", "verdict": "部分响应",
                       "reason": "盖章页未提供", "evidence": "已递交"},
                      "应提交完整响应文件")
assert "redline" in g[0]["content_types"], g
assert not base._is_nitpick_partial(
    {"grade": "P1", "verdict": "部分响应",
     "reason": "未说明安全管理流程",
     "evidence": "明确拒绝执行安全管理流程"}, "必须执行安全管理流程")
print("astra repros OK")
