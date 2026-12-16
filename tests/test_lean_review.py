#!/usr/bin/env python3
"""减法版 lean_review 单测 (round33): 脚本车道/证据回查/归并/检索分窗.
合成样本, 无号池调用 (chat_fn 注入假模型)."""
import json
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
from lean_review import (lean_review, merge_items, parse_script_alarms,
                         plan_calls, retrieval_tender_excerpt, run_bare_read)

TENDER = """某市博物馆展陈服务招标文件（合成）
1. 投标人须提供营业执照复印件、近三年类似业绩合同复印件。
2. ★投标有效期不少于90日历天，投标保证金5万元。
3. 项目团队不少于6人，其中项目经理1人、高级职称人员不少于2人。
4. 质保期不少于2年，自验收合格之日起算。
5. 投标文件正本1份、副本2份，须盖公章并由法定代表人签字。
6. 评分办法：技术方案40分，业绩20分，人员配置20分，报价20分，总分100分。
7. 最高限价100万元，报价超过限价为无效投标。
8. 工期60日历天。
"""
BID = """投标文件（合成）投标人：华章文化科技有限公司
投标有效期89日历天。投标保证金5万元已缴纳，凭证见附件。
项目团队共6人：项目经理1人、高级职称人员1人、设计师2人、工程师1人。
质保期2年，自2026年3月1日验收合格起，质保届满日为2028年3月1日。
投标文件正本1份、副本1份，已盖公章，法定代表人已签字。
报价：设计费30万元、制作费40万元、安装费20万元，合计95万元。总报价大写玖拾伍万元整（小写950000元）。
工期60日历天。营业执照复印件已附。类似业绩合同复印件已附一份。
技术方案：展陈设计、施工组织、进度计划完整。
"""


def _write(tmp):
    t, b = os.path.join(tmp, "tender.txt"), os.path.join(tmp, "bid.txt")
    open(t, "w").write(TENDER)
    open(b, "w").write(BID)
    return t, b


def test_parse_script_alarms_skips_summary():
    out = ("RISK 计数复算[count_sum] 合计5人 != 声称6人\n"
           "count issues: 1\n证书补遗车道报警 0 条\n")
    assert parse_script_alarms("counts", out) == [
        "RISK 计数复算[count_sum] 合计5人 != 声称6人"]


def test_no_model_script_lanes_catch_planted():
    with tempfile.TemporaryDirectory() as tmp:
        t, b = _write(tmp)
        r = lean_review(t, b, no_model=True)
    text = json.dumps(r["alarm_groups"], ensure_ascii=False)
    # 计数合计/高级职称少配/副本少配/报价合计/质保届满差一天
    for needle in ["合计5", "高级职称", "副本", "900,000", "2028-02-29"]:
        assert needle in text, needle
    lanes = {ln["lane"]: ln for ln in r["script_lanes"]}
    assert set(lanes) == {"counts", "amounts", "consistency", "date_chain",
                          "cert_addendum", "relations", "score_matrix"}
    assert r["summary"]["model_calls"] == 0
    # counts 与 consistency 同根因计数报警归并, 组数 < 原始报警数
    assert r["summary"]["alarm_groups"] < r["summary"]["script_alarms_raw"]


def test_bare_read_evidence_guard_and_basis():
    def fake_chat(messages, max_tokens=8000, timeout=900):
        findings = [
            {"title": "有效期不足", "reason": "投标有效期89天<90天少1天",
             "evidence": "投标有效期89日历天",
             "tender_basis": "投标有效期不少于90日历天"},
            {"title": "编造证据", "reason": "保证金未缴纳",
             "evidence": "投标保证金未缴纳且无凭证",
             "tender_basis": "投标保证金5万元"},
            {"title": "依据编造", "reason": "工期表述问题",
             "evidence": "工期60日历天",
             "tender_basis": "工期不得超过30日历天"},
        ]
        return {"content": json.dumps(findings, ensure_ascii=False),
                "usage": {"total_tokens": 123}}
    kept, invalid, meta = run_bare_read(TENDER, BID, chat_fn=fake_chat)
    assert meta["calls"] == 1 and meta["usage_total_tokens"] == 123
    assert len(invalid) == 1 and invalid[0]["title"] == "编造证据"
    by_title = {f["title"]: f for f in kept}
    assert by_title["有效期不足"]["evidence_valid"] is True
    assert by_title["有效期不足"]["basis_unverified"] is False
    assert by_title["依据编造"]["basis_unverified"] is True


def test_merge_bare_script_both_source():
    bare = [{"id": "FR01", "title": "团队人数合计不符",
             "reason": "分项合计5人 != 声称总数6人 差额-1",
             "evidence": "项目团队共6人：项目经理1人、高级职称人员1人、"
                         "设计师2人、工程师1人",
             "evidence_type": "verbatim", "evidence_valid": True,
             "tender_basis": "项目团队不少于6人",
             "basis_unverified": False}]
    script = [{"source": "script", "lane": "counts", "id": "counts-1",
               "title": "RISK 计数", "evidence_type": "script_recalc",
               "evidence_valid": True, "tender_basis": "",
               "reason": "RISK 计数复算 分项合计5人 != 声称总数6人 差额-1 "
                         "证据 项目团队共6人：项目经理1人、高级职称人员1人、"
                         "设计师2人、工程师1人",
               "evidence": "项目团队共6人：项目经理1人、高级职称人员1人、"
                           "设计师2人、工程师1人"}]
    groups = merge_items(bare, script)
    assert len(groups) == 1 and groups[0]["source"] == "both"
    assert len(groups[0]["members"]) == 2


def test_plan_calls_whole_and_windowed_retrieval():
    assert plan_calls(TENDER, BID)[0][2] == "whole"
    long_tender = "\n".join(
        [f"背景说明第{i}行无义务内容填充文字若干" for i in range(600)]
        + ["★投标有效期不少于90日历天，保证金5万元，逾期无效。"])
    long_bid = "投标有效期89日历天。\n" + "技术方案内容填充。\n" * 1500
    calls = plan_calls(long_tender, long_bid)
    assert len(calls) >= 2
    assert any("retrieval" in note for _, _, note in calls)
    assert any("有效期不少于90" in part for part, _, _ in calls)
    excerpt, truncated = retrieval_tender_excerpt(long_tender, long_bid[:8000])
    assert truncated and "有效期不少于90" in excerpt


def test_cli_no_model_exit2_and_md():
    with tempfile.TemporaryDirectory() as tmp:
        t, b = _write(tmp)
        out, md = os.path.join(tmp, "o.json"), os.path.join(tmp, "o.md")
        script = os.path.join(os.path.dirname(__file__), "..", "scripts",
                              "lean_review.py")
        r = subprocess.run([sys.executable, script, t, b, "--no-model",
                            "-o", out, "--md", md],
                           capture_output=True, timeout=180)
        assert r.returncode == 2, r.stderr.decode()
        summary = json.loads(r.stdout.decode())
        assert summary["alarm_groups"] >= 5
        assert "减法版审标报告" in open(md).read()


def test_empty_input_rejected():
    with tempfile.TemporaryDirectory() as tmp:
        t, b = os.path.join(tmp, "t.txt"), os.path.join(tmp, "b.txt")
        open(t, "w").write("招标")
        open(b, "w").write("短")
        try:
            lean_review(t, b, no_model=True)
        except ValueError:
            return
        raise AssertionError("近空输入应拒绝")


if __name__ == "__main__":
    for name, fn in sorted(dict(globals()).items()):
        if name.startswith("test_"):
            fn()
            print("PASS", name)
    print("ALL PASS")
