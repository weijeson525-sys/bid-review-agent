#!/usr/bin/env python3
"""Deterministic tests for round13 T-clause granularity governance:
parent/enumeration merge, heading strip, form/score/info grading.
No pool calls. Run: python3 tests/test_semantic_lane_derive.py"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent
                       / "scripts"))
import semantic_lane as sl  # noqa: E402

FAIL = []


def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        FAIL.append(name)


TENDER = """# 某项目招标文件
**项目编号：XM-2027-001**
**采购人：某局**
**项目预算：人民币500万元**
## 第二章 资格要求
投标人须具备以下条件：
（1）具有独立承担民事责任的能力，提供营业执照复印件；
（2）具有良好的商业信誉和健全的财务会计制度；
（3）参加采购活动前三年内无重大违法记录。
每个业绩须同时提供以下三项证明材料：
（1）项目合同复印件，体现项目名称与金额；
（2）项目验收报告，须有验收主体签章；
（3）与该项目对应的发票复印件。
## 第三章 服务要求
（1）提供日常巡检服务，每日一次；
（2）提供故障响应服务，2小时内响应；
（3）提供月度服务报告。
（1）提供安全配置核查服务；
（2）提供漏洞扫描服务，每季度一次；
（3）提供安全事件应急响应服务。
付款方式按照以下节点支付：
（1）合同签订后支付合同价的30%；
（2）服务满6个月支付合同价的40%；
（3）服务期满验收合格支付合同价的30%。
本项目采用综合评分法，评分构成如下：投标报价30分，技术方案40分，业绩30分。
投标文件应按照规定顺序编制、装订并密封。
正本与副本内容应保持一致。
投标人须提交正本1份、副本4份、电子版1份。
投标文件须加盖单位公章及法定代表人签章。
工期延误违约金为每日合同价款的0.05%，累计不超过合同价款的10%。
1.投标人须提供项目负责人无其他在建项目兼任承诺书。
2.投标人须保证服务人员相对稳定，不得随意更换主要岗位人员。
"""
clauses = sl.derive_clauses(TENDER)
texts = [c["text"] for c in clauses]
by_text = {c["text"]: c for c in clauses}

check("no heading-glued clause", not any("#" in t for t in texts))
check("parent intro absorbs enum into one clause",
      sum(1 for t in texts if "以下条件" in t) == 1
      and any("以下条件" in t and "（1）" in t and "（3）" in t
              for t in texts))
check("three-piece parent merged with subitems preserved",
      any("三项证明材料" in t and "发票" in t and "验收报告" in t
          for t in texts))
check("bare enum runs merge but reset does not join sections",
      any("日常巡检" in t and "月度服务报告" in t
          and "漏洞扫描" not in t for t in texts)
      and any("漏洞扫描" in t and "日常巡检" not in t for t in texts))
check("payment nodes merged under parent, ratios preserved",
      any("付款方式" in t and "30%" in t and "40%" in t
          for t in texts))
check("numbered clauses never merge",
      sum(1 for t in texts if "兼任承诺书" in t) == 1
      and not any("兼任承诺书" in t and "随意更换" in t for t in texts))
check("info labels grade P2",
      all(c["grade"] == "P2" for c in clauses
          if c["text"].startswith(("项目编号：", "采购人：", "项目预算："))))
check("scoring method filtered or P2 (round14 subject filter)",
      not any("综合评分法" in t for t in texts)
      or any("综合评分法" in t and by_text[t]["grade"] == "P2"
             for t in texts))
check("form-only clauses grade P2",
      any("装订并密封" in t and by_text[t]["grade"] == "P2"
          for t in texts)
      and any("正本与副本内容" in t and by_text[t]["grade"] == "P2"
              for t in texts))
check("countable copies stay alarm-grade",
      any("副本4份" in t and by_text[t]["grade"] != "P2"
          for t in texts))
check("seal duty stays alarm-grade",
      any("加盖单位公章" in t and by_text[t]["grade"] == "P0"
          for t in texts))
check("违约金 stays P0",
      any("违约金" in t and by_text[t]["grade"] == "P0" for t in texts))

print("derive tests %d fail" % len(FAIL))
sys.exit(1 if FAIL else 0)
