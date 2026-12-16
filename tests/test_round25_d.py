#!/usr/bin/env python3
"""round25 D: Astra对抗36条本地复现修复回归 + W02 F204/F205 canon_guard借鉴。
合成用例, 无真实标书。运行: python3 test_round25_d.py (patch/scripts优先)"""
import os, subprocess, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import check_relations as R
import semantic_lane as L
import vote_merge as V

fails = 0
def check(name, cond):
    global fails
    print(("PASS " if cond else "FAIL ") + name)
    if not cond: fails += 1

# relations
check("R01 neg-new alarms", len(R.alarms("=== tender_addendum ===\n事项为服务期限 原值10天改为30天。", "服务期限仍为10天；服务期限不采用30天。")) == 1)
check("R02 multi-addendum final", len(R.alarms("=== tender_addendum ===\n事项为服务期限 原值10天改为20天。\n=== tender_addendum ===\n事项为服务期限 原值20天改为30天。", "服务期限20天。")) == 1)
check("R03 pair-dedup two items", len(R.alarms("=== tender_addendum ===\n事项为服务期限 原值10天改为20天。事项为质保期限 原值10天改为20天。", "服务期限10天。质保期限10天。")) == 2)
check("R04 alias redefine", len(R.alarms("", "投标人：华星科技有限公司。“华星”指华星科技有限公司。前述简称定义作废，更正为：“华星”指远航建设有限公司。业绩合同由华星签署。")) == 1)
check("R05 cert mask", len(R.alarms("安全证书须在投标截止2025-06-30时有效。", "营业执照有效期至2030-01-01。安全证书有效期至2024-01-01。")) == 1)
check("R06 zero rate", len(R.alarms("含税最高限价100万元。", "不含税投标总价101万元。税率0%。")) == 1)
check("R06b zero cap", len(R.alarms("含税最高限价0万元。", "含税总价1万元。")) == 1)
check("R07 huge yrs no crash keeps tax", len(R.alarms("含税最高限价100万元。投标截止2025-01-01。", "含税总价101万元。颁发日期2020-01-01。有效期10000年。")) == 2)
check("R08 scope object", len(R.alarms("合计须20台消防泵。", "东区消防泵9台。西区消防泵9台。生活区空调5台。")) == 1)
check("R10 huawei name", R.alarms("", "投标人：华为技术有限公司。“华为”指华为技术有限公司。业绩合同由华为签署。") == [])
check("R11 client not alarm", R.alarms("", "投标人：华星科技有限公司。“远航”指远航建设有限公司。业绩合同甲方为远航，乙方为华星科技有限公司。") == [])
check("R12 cn numeral", len(R.alarms("=== tender_addendum ===\n事项为服务期限 原值一年改为二年。", "服务期限一年。")) == 1)
check("R12b equiv 12mo=1y no alarm", R.alarms("=== tender_addendum ===\n事项为服务期限 原值12个月改为1年。", "服务期限12个月。") == [])

# date_chain CLI
def dc(bid, tender="招标", args=()):
    with tempfile.TemporaryDirectory() as d:
        open(d + "/t.txt", "w").write(tender + "\n" + "填充说明文字。" * 10)
        open(d + "/b.txt", "w").write(bid + "\n" + "填充说明文字。" * 10)
        r = subprocess.run([sys.executable, os.path.join(os.path.dirname(__file__), "..", "scripts", "check_date_chain.py"),
                            d + "/b.txt", "--tender", d + "/t.txt", *args], capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr
check("D01 no cartesian", dc("投标有效期90天，投标有效期至2026-04-01。\n证书有效期至2027-01-01。", args=["--deadline", "2026-01-01"])[0] == 0)
check("D02 inverted alarms", dc("质保期1年，起算日为2026-01-01，届满日期为2025-12-31。")[0] == 2)
check("D03 negated业绩 no shield", dc("不引用业绩。开工日期为2026-02-02，竣工日期为2026-02-01。")[0] == 2)
check("D05 addendum deadline", dc("证书有效期至2026-02-15。", "原投标截止日期为2026-02-01。补遗：原日期作废，投标截止日期改为2026-03-01。")[0] == 2)
check("D06 cert range end", dc("证书有效期为2025-01-01至2027-12-31。", args=["--deadline", "2026-01-01"])[0] == 0)
check("D08 fullwidth date", dc("证书有效期至２０２５－１２－３１。", args=["--deadline", "2026-01-01"])[0] == 2)
check("D08b cn date", dc("证书有效期至二〇二五年十二月三十一日。", args=["--deadline", "2026-01-01"])[0] == 2)
check("D04 huge months no crash", dc("1000000个月免费质保，起算日为2026-01-01，届满日期为2027-01-01。")[0] in (0, 2))

# lane
g, dem = L.consolidate_alarms([{"id": "C1", "grade": "P2", "verdict": "部分响应", "reason": "未提交投标保证金。", "evidence": "保证金金额：0元。"}], [{"id": "C1", "text": "须提交投标保证金。"}])
check("L02 P2 partial to conflict", len(dem) == 1 and not g)
try:
    L.parse_json_array('[{"id":"C1","verdict":"响应"}]\n最终更正：[{"id":"C1","verdict":"未响应"}]')
    check("L03 dual array rejected", False)
except L.BatchDegenerate:
    check("L03 dual array rejected", True)
g, dem = L.consolidate_alarms([{"id": "C1", "grade": "P1", "verdict": "未找到证据", "reason": "不能认定满足要求；实缴1万元，招标要求2万元。", "evidence": "实缴保证金1万元。"}], [{"id": "C1", "text": "保证金须为2万元。"}])
check("L04 negated compliant stays", len(g) == 1 and not dem)
g, dem = L.consolidate_alarms([{"id": "C1", "grade": "P1", "verdict": "未找到证据", "reason": "未发现问题，满足要求。", "evidence": "投标保证金未提交。"}], [{"id": "C1", "text": "须提交投标保证金。"}])
check("L05 evidence defect stays", len(g) == 1 and not dem)
check("L12 usage negative estimated", L._completion_tokens({"usage": {"completion_tokens": -100}}, "[]") == (2, True))
check("L12 usage inf estimated", L._completion_tokens({"usage": {"completion_tokens": float("inf")}}, "[]") == (2, True))
try:
    L.collect_findings([{"id": "C1", "text": "a"}, {"id": "C1", "text": "b"}], [[{"id": "C1", "text": "a"}]], lambda b, n: ([], 0, 0))
    check("L01 dup id rejected", False)
except ValueError:
    check("L01 dup id rejected", True)
g, dem = L.consolidate_alarms([{"id": "C1", "grade": "Ｐ０", "verdict": "未响应", "reason": "未提交保证金。", "evidence": "保证金：0元。"}], [{"id": "C1", "text": "须提交保证金。"}])
check("L06 fullwidth grade normalised", len(g) == 1)

# W02 F204/F205 canon_guard borrow
v, rec = V.canon_guard("响应", "未响应", "k1", "k1", recompute_ran=True)
check("guard allow on recompute match", v == "未响应" and rec["allowed"])
v, rec = V.canon_guard("响应", "未响应", "k1", "k2", recompute_ran=True)
check("guard fail-closed mismatch", v == "响应" and not rec["allowed"])
v, rec = V.canon_guard("响应", "未响应", "k1", "k1", recompute_ran=False)
check("guard fail-closed not ran", v == "响应" and not rec["allowed"])

print(f"fails={fails}")
sys.exit(1 if fails else 0)
