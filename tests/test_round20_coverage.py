#!/usr/bin/env python3
"""round20 coverage 程序叙述治理单测: 指针/否定窄例外 + 实质内容永不降级.
合成样本只验护栏形状, 不作新鲜误报率证据. No pool calls."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import coverage_semantic as cs  # noqa: E402

fails = 0


def check(name, cond):
    global fails
    print(("PASS " if cond else "FAIL ") + name)
    fails += 0 if cond else 1


def hit(text):
    return {"id": "H", "category": "资格门槛",
            "categories": ["资格门槛"], "keyword": "x",
            "text": text, "context_prev": "", "context_next": ""}


check("system has round20 procedural governance",
      "指针/引用行判误报程序叙述" in cs.SYSTEM
      and "否定/排除式判误报程序叙述" in cs.SYSTEM
      and "法定通用参数≠本项目特有" in cs.SYSTEM)
check("verify same round20 calibre",
      "程序叙述剩余治理复核口径（round20" in cs.VERIFY_SYSTEM)

# pure pointer / negation lines: guard must not block downgrade
for name, text in [
        ("联合体指针", "6.2 如接受联合体投标，联合体投标要求详见“投标人须知前附表”。"),
        ("是否接受联合体指针", "1.5.2 是否接受联合体：见供应商须知前附表。"),
        ("资格要求指针", "1.投标人的资格要求详见招标公告。"),
        ("失信查询指针", "失信情况查询详见磋商须知前附表；"),
        ("否定不作为无效", "投标文件格式中的投标函格式不一致不作为无效投标条件。"),
        ("否定不作为废标项", "目名称（此项不作为废标项）。"),
        ("否定不导致无效", "件有其他不符合招标文件要求的均作为评标时的考虑因素，而不导致投标无效。"),
        ("否定不得认定重大偏差", "除否决投标情况一览表列明的情形外，评标委员会不得认定其他情形为重大偏差。")]:
    check("guard passes " + name, not cs.guard_keep(hit(text)))

# substantive content never downgrades, pointer/negation shape or not
for name, text in [
        ("指针带数值门槛", "资格要求详见招标公告，投标人注册资本不少于500万元。"),
        ("指针带材料义务", "证明材料要求详见前附表，投标人须提供检测报告原件。"),
        ("指针带成句承诺", "承诺函格式详见附件，本公司郑重声明不存在串通投标情形。"),
        ("指针带签章义务", "联合体协议书详见附件，须由联合体各方签字盖章。"),
        ("否定带正面后果", "格式不一致不作为无效投标条件，但★条款不响应按无效投标处理。"),
        ("已填数值门槛", "拟派项目团队人员不少于20人，其中高级职称不少于6人。"),
        ("材料提交义务", "投标人应提交近三年类似项目业绩证明材料。"),
        ("正面无效后果", "投标人未按要求提供全部资料的，按无效投标处理。"),
        ("不接受联合体", "本项目不接受联合体投标，详见投标人须知前附表。"),
        ("保证金已填", "投标保证金金额为人民币30万元，须在截止前到账。")]:
    check("guard keeps " + name, cs.guard_keep(hit(text)))

print("fails=%d" % fails)
sys.exit(1 if fails else 0)
