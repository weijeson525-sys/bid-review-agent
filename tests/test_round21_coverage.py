#!/usr/bin/env python3
"""round21 coverage 合同执行形态误丢专项单测: 合同乙方实质义务
护栏形状 + 纯套话/空白字段放行 + check_coverage 汇总不可清 +
护栏行使账 + paired_eval 有害警示线/分亚型 (借 W02 F191).
合成样本只验形状, 不作新鲜误报率证据. No pool calls."""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
import coverage_semantic as cs  # noqa: E402
import check_coverage as cc  # noqa: E402

fails = 0


def check(name, cond):
    global fails
    print(("PASS " if cond else "FAIL ") + name)
    fails += 0 if cond else 1


def hit(text, cat="资格门槛"):
    return {"id": "H1", "category": cat, "categories": [cat],
            "keyword": "x", "text": text,
            "context_prev": "", "context_next": "", "location": "p.10"}


check("system has round21 contract calibre",
      "合同执行专项判别（round21" in cs.SYSTEM
      and "不得以\"合同执行阶段/非投标阶段" in cs.SYSTEM
      and "合同纯套话" in cs.SYSTEM)
check("verify same round21 contract calibre",
      "合同执行复核口径（round21" in cs.VERIFY_SYSTEM)

# contract substantive shapes: guard keeps (round20 true-loss families,
# reworded synthetics, not the labelled lines themselves)
for name, text in [
        ("违约解除", "乙方擅自中止履行的，甲方可解除合同并追究乙方的违约责任。"),
        ("转让分包违约", "未经甲方书面同意，乙方不得将合同义务转让或分包给第三方，违者承担违约责任。"),
        ("连带责任", "分包不免除承包人的责任，承包人应与分包人承担连带责任。"),
        ("验收整改费用", "验收不合格的，由供应商负责整改，整改费用由供应商承担。"),
        ("拒收换货费用", "货物质量不符合要求的，甲方有权拒收，换货产生的费用和损失均由乙方承担。"),
        ("履约检查配合", "甲方有权对乙方服务情况进行履约检查，乙方应予积极配合。"),
        ("定期提交报告", "乙方应定期提交服务报告，甲方按合同约定组织验收。"),
        ("安全事故责任", "因承包人安全措施不力造成安全事故的，承包人承担全部责任和费用。"),
        ("共同签订合同", "联合体成交的，联合体各方应当共同与采购人签订合同。"),
        ("授予第二候选人", "中标人放弃中标的，采购人可将合同授予排名第二的中标候选人。"),
        ("保证金不予退还", "投标人有下列情形之一的，投标保证金不予退还。"),
        ("必须保证安全", "展示设计必须保证房屋的整体性、抗震性和结构的安全性。"),
        ("否决所有投标", "经评标委员会评审后否决所有投标的，采购人重新组织招标。"),
        ("指针带违约", "违约处理详见合同专用条款，乙方违约应承担违约责任。")]:
    check("guard keeps " + name, cs.guard_keep(hit(text)))
    check("shape named " + name, bool(cc.contract_shape_name(text)))

# pure boilerplate / blank fields: guard must not block downgrade
for name, text in [
        ("合同份数", "本合同一式四份，甲乙双方各执两份，具有同等法律效力。"),
        ("生效方式", "本合同自双方签字盖章之日起生效。"),
        ("未尽事宜", "本合同未尽事宜，由双方协商解决。"),
        ("解释顺序", "合同文件解释顺序为：协议书、中标通知书、投标文件。"),
        ("详见合同指针", "其他未尽事项详见合同文本。"),
        ("空白字段", "违约责任：____"),
        ("空白引用", "预付款扣回方式详见 / ；")]:
    check("guard passes " + name, not cs.guard_keep(hit(text)))

# check_coverage: summary declaration cannot clear contract shapes,
# per-hit disposition still can; boilerplate summary-clears as before
report = "汇总处置：语义降级 p.1-p.40 已汇总交代，见汇总表"
h_contract = hit("乙方违约的，甲方有权解除合同并追究违约责任。", "语义降级")
h_boiler = hit("本合同一式四份，甲乙双方各执两份。", "语义降级")
unc = cc.uncovered_hits([h_contract, h_boiler], report)
check("summary cannot clear contract shape",
      [h["id"] for h in unc] == ["H1"] and h_contract in unc)
report2 = report + "\nH1 已核合同违约条款，见合同章对照表 p.10"
check("per-hit disposition clears contract shape",
      cc.uncovered_hits([h_contract], report2) == [])

# guard-exercise census in apply_verdicts stats
hits = [hit("乙方违约的，甲方有权解除合同并追究违约责任。"),
        hit("本合同一式四份，甲乙双方各执两份。")]
hits[1]["id"] = "H2"
verdicts = {h["id"]: {"label": "误报", "type": "合同执行",
                      "reason": "x"} for h in hits}
stats = cs.apply_verdicts(hits, verdicts, allow_single_judge=True)
check("census counts contract veto",
      stats.get("guard_veto:违约解除赔偿") == 1
      and stats.get("downgraded") == 1
      and hits[0].get("guard_shape") == "违约解除赔偿")

# paired_eval F191 alert line + subgroup disclosure
mines = ([{"id": "A%d" % i, "group": "A1", "bare": False,
           "enhanced": True} for i in range(14)]
         + [{"id": "B%d" % i, "group": "A4", "bare": True,
             "enhanced": False} for i in range(4)]
         + [{"id": "C%d" % i, "group": "A4", "bare": True,
             "enhanced": True} for i in range(3)])
with tempfile.NamedTemporaryFile("w", suffix=".json",
                                 delete=False) as f:
    json.dump({"mines": mines}, f)
    path = f.name
out = subprocess.run([sys.executable, str(SCRIPTS / "paired_eval.py"),
                      path], capture_output=True, text=True)
check("paired_eval harmful alert fires",
      "harmful_flip_rate=4/21" in out.stdout and "警示" in out.stdout)
check("paired_eval subgroup disclosed",
      "group A4:" in out.stdout and "group A1:" in out.stdout)

print("fails=%d" % fails)
sys.exit(1 if fails else 0)
