#!/usr/bin/env python3
"""round21 release fixes (Astra adversarial review F01/F02/F04/F06/
F09/F10, locally reproduced before fixing). Synthetic only."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import semantic_lane as sl  # noqa: E402
import check_coverage as cc  # noqa: E402
import coverage_semantic as cs  # noqa: E402

fails = 0


def check(name, cond):
    global fails
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        fails += 1


# F01 P0: P0/矛盾/未响应 never demote; negation is scope-bound
check("F01 P0矛盾不适用豁免不降",
      sl._demote_reason({"grade": "P0", "verdict": "矛盾",
                         "reason": "不适用豁免条款，保证金账户错误。"}) is None)
check("F01 P1矛盾不降",
      sl._demote_reason({"grade": "P1", "verdict": "矛盾",
                         "reason": "本条款不适用，判定为响应。"}) is None)
check("F01 未响应不降",
      sl._demote_reason({"grade": "P1", "verdict": "未响应",
                         "reason": "不属于投标人义务，判定为响应。"}) is None)
check("F01 不能判定为响应不降",
      sl._demote_reason({"grade": "P1", "verdict": "部分响应",
                         "reason": "证据不足，不能判定为响应。"}) is None)
check("F01 豁免不适用不降",
      sl._demote_reason({"grade": "P1", "verdict": "未找到证据",
                         "reason": "豁免条款不适用，须按原条款响应。"}) is None)
check("F01 真NA仍降",
      sl._demote_reason({"grade": "P1", "verdict": "未找到证据",
                         "reason": "该条款不属于投标人义务，不适用响应性审查，"
                                   "判定为响应。"}) == "self_contradiction_na")

# F02: negated defect is compliant; 错误/过期/失效/伪造 keep alarms
check("F02 未发现冲突可降",
      sl._demote_reason({"grade": "P1", "verdict": "未找到证据",
                         "reason": "经核对未发现冲突，内容保持一致。"})
      == "self_contradiction_compliant")
for word in ("证书已过期", "证明已失效", "材料系伪造", "账户错误"):
    check("F02 缺陷词保留 " + word,
          sl._demote_reason({"grade": "P1", "verdict": "未找到证据",
                             "reason": "该条款不适用响应审查，" + word + "。"})
          is None)
check("F02 未满足要求不降",
      sl._demote_reason({"grade": "P1", "verdict": "未找到证据",
                         "reason": "培训次数未满足要求。"}) is None)

# F04: decimal point / percent are significant in normalisation
check("F04 小数不碰撞", sl._norm_txt("1.25万元") != sl._norm_txt("125万元"))
check("F04 百分号不碰撞", sl._norm_txt("10%") != sl._norm_txt("10"))
check("F04 全角百分统一", sl._norm_txt("质保金6％。") == "质保金6%")
check("F04 句读仍去", sl._norm_txt("金额：1.25万元；") == "金额1.25万元")

# F06: representative is grade-first; member grade/verdict retained
findings = [
    {"id": "A", "grade": "P1", "verdict": "矛盾",
     "evidence": "质保金按6%预留，培训3次。",
     "reason": "质保金比例矛盾招标要求8%标书承诺6%低于要求"},
    {"id": "B", "grade": "P0", "verdict": "未响应",
     "evidence": "质保金按6%预留，培训3次。",
     "reason": "质保金比例矛盾招标要求8%标书承诺6%低于要求未响应"}]
groups, demoted = sl.consolidate_alarms(
    findings, [{"id": "A", "text": "质保金比例"},
               {"id": "B", "text": "质保金比例"}])
check("F06 代表条P0优先",
      len(groups) == 1 and groups[0]["representative_id"] == "B"
      and groups[0]["grade"] == "P0"
      and groups[0]["verdict"] == "未响应")
check("F06 成员grade/verdict保留",
      {m["id"]: (m["grade"], m["verdict"]) for m in groups[0]["members"]}
      == {"A": ("P1", "矛盾"), "B": ("P0", "未响应")})

# F09: title-only / pointer-only / negated guarantee do not trigger
check("F09 标题不触发", cc.contract_shape_name("第八条 违约责任") is None)
check("F09 不收取保证金不触发",
      cc.contract_shape_name("本项目不收取履约保证金。") is None)
check("F09 指针不触发",
      cc.contract_shape_name("违约处理详见合同专用条款。") is None)
check("F09 指针带实质触发",
      cc.contract_shape_name(
          "违约处理详见合同专用条款，乙方违约应承担违约责任。") is not None)
check("F09 否定带实质触发",
      cc.contract_shape_name(
          "本项目不收取履约保证金，但乙方违约应承担违约责任。") is not None)

# F10: blank-field / force-majeure exception is segment-scoped
check("F10 空白同行实质触发",
      cc.contract_shape_name("乙方违约应承担违约责任，赔偿金额：____")
      is not None
      and cs.guard_keep({"text": "乙方违约应承担违约责任，赔偿金额：____"}))
check("F10 空白字段本身不触发",
      cc.contract_shape_name("违约责任：____") is None
      and not cs.guard_keep({"text": "违约责任：____"}))
check("F10 不可抗力同行实质触发",
      cc.contract_shape_name(
          "不可抗力致使不能实现合同目的，当事人可以解除合同；"
          "乙方逾期交付，甲方有权解除合同。") is not None)
check("F10 不可抗力本身不触发",
      cc.contract_shape_name(
          "不可抗力致使不能实现合同目的，当事人可以解除合同。") is None)

print("round21-release-fixes fails=%d" % fails)
sys.exit(1 if fails else 0)
