#!/usr/bin/env python3
"""round18 coverage procedural-narration guards. No pool calls.
Run: python3 tests/test_round18_coverage.py"""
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


# project-specific procedure shapes: guard keeps regardless of judges
for name, text in [
        ("逾期拒收", "投标文件逾期送达的，招标人拒收"),
        ("具体截止日期", "投标截止时间为2026年1月5日9时00分"),
        ("密封份数", "投标文件密封提交，正本1份副本4份"),
        ("保证金到账", "投标保证金须在截止前到账"),
        ("投标有效期天数", "投标有效期为90天"),
        ("合同违约金", "承包人擅自更换项目经理，支付合同总价1%的违约金"),
        ("不得转包", "乙方应直接供应，不得转让他人供应"),
        ("付款义务", "甲方收到发票后5个工作日内付款"),
        ("政策资格要求标题", "落实政府采购政策需满足的资格要求：本项目执行节约能源")]:
    check("guard keeps " + name, cs.guard_keep(hit(text)))

# generic procedure narration: guard must not block downgrade
for name, text in [
        ("代理通知澄清", "采购代理机构将澄清内容通知所有已获取招标文件的投标人"),
        ("质疑期限通用", "对采购过程提出质疑的，质疑期限为各采购程序环节结束之日起计算"),
        ("专家抽取", "评审专家由采购人从专家库中随机抽取产生")]:
    check("guard passes " + name, not cs.guard_keep(hit(text)))

check("程序叙述 in false types", "程序叙述" in cs.FALSE_TYPES)
check("system has procedural three questions",
      "程序叙述专项判别" in cs.SYSTEM and "条件性救济" in cs.SYSTEM)
check("verify same calibre", "勿用更严的旧口径否决" in cs.VERIFY_SYSTEM)
print("fails=%d" % fails)
sys.exit(1 if fails else 0)
