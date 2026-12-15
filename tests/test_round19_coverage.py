#!/usr/bin/env python3
"""round19-B coverage definition + form-residue guards. No pool calls.
Run: python3 tests/test_round19_coverage.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import coverage_semantic as cs  # noqa: E402
import check_coverage as cc  # noqa: E402

fails = 0


def check(name, cond):
    global fails
    print(("PASS " if cond else "FAIL ") + name)
    fails += 0 if cond else 1


def hit(text):
    return {"id": "H", "category": "资格门槛",
            "categories": ["资格门槛"], "keyword": "x",
            "text": text, "context_prev": "", "context_next": ""}


# definition: alarm != problem, remaining-false-rate calibre in help
check("check_coverage help defines alarm!=problem",
      "报警 ≠ 问题" in cc.__doc__ and "剩余误报率" in cc.__doc__)
check("coverage_semantic help defines alarm!=problem",
      "报警 ≠ 问题" in cs.__doc__ and "剩余误报率" in cs.__doc__)
check("form residue in false types", "表单残留" in cs.FALSE_TYPES)
check("system has form three questions",
      "表单/表格残留专项判别" in cs.SYSTEM and "字段名≠义务" in cs.SYSTEM)
check("verify same form calibre",
      "表单残留复核口径" in cs.VERIFY_SYSTEM
      and "不要仅因红线词" in cs.VERIFY_SYSTEM)

# substantive form-shaped lines: guard keeps regardless of judges
for name, text in [
        ("已填保证金金额", "投标保证金金额：人民币50万元，须在截止前缴纳"),
        ("已填限价", "最高投标限价：1200万元，超过限价的投标无效"),
        ("郑重声明成句", "本公司（联合体）郑重声明，服务全部由符合政策要求的中小企业承接"),
        ("成句不存在声明", "我公司声明不存在串通投标或弄虚作假情形"),
        ("开标一览表", "开标一览表须单独密封提交"),
        ("逾期利息", "甲方迟延支付乙方款项的，向乙方支付逾期利息"),
        ("乙方履约保证", "乙方应保证履行合同的人员数量和素质满足全面履行合同的要求"),
        ("验收后方可", "隐蔽工程经甲方验收合格后方可进入下道工序施工"),
        ("有权拒收", "乙方所供货物质量不符合合同约定标准，甲方有权拒收"),
        ("材料清单项", "2.2.16培训计划（如有）；")]:
    check("guard keeps " + name, cs.guard_keep(hit(text)))

# pure form residue: guard must not block downgrade
for name, text in [
        ("资质字段", "资质类别和等级：                           ；"),
        ("联合体成员字段", "联合体成员名称：                           （盖单位章）"),
        ("分包表头", "拟分包的工程项目      主要工程内容      预计造价（万元）         备 注"),
        ("斜线填空", "1.5.2预付款的扣回方式详见      /         ；"),
        ("质疑表单字段", "质疑供应商："),
        ("业绩填空", "提供的投标人类似项目业绩为                    （项目名称、标段）"),
        ("勾选填写说明", "注：不存在串通投标情形的标注为“√”，在结论汇总处勾选“通过”")]:
    check("guard passes " + name, not cs.guard_keep(hit(text)))

print("fails=%d" % fails)
sys.exit(1 if fails else 0)
