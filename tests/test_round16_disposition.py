#!/usr/bin/env python3
"""Round16 disposition tests: wide noise -> P2 retained (never
discarded), hard discard only pure procedure/scoring/definition/
form behind guardrails; coverage P0a background downgrade to
降级背景 with context window, gate semantics unchanged.
No pool calls. Run: python3 tests/test_round16_disposition.py"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent
                       / "scripts"))
import semantic_lane as sl  # noqa: E402
import scan_keywords as sk  # noqa: E402
import check_coverage as cc  # noqa: E402

FAIL = []


def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        FAIL.append(name)


# --- clause disposition ---
check("contract other-party duty retained P2, not dropped",
      sl._clause_disposition("甲方应向乙方支付合同价款的30%")[0] == "p2")
check("contract bidder duty stays alarm-grade keep",
      sl._clause_disposition(
          "乙方应按合同约定提供维修服务并承担违约责任")[0] == "keep")
check("pure committee procedure hard-dropped",
      sl._clause_disposition(
          "磋商小组由采购人代表和评审专家组成，专家人数不少于三分之二"
      )[0] == "drop")
check("pure scoring tier hard-dropped",
      sl._clause_disposition("方案完整合理的得8-10分，满分10分")[0]
      == "drop")
check("pure definition hard-dropped",
      sl._clause_disposition(
          "不可抗力是指不能预见、不能避免且不能克服的客观情况")[0]
      == "drop")
check("form signature blank hard-dropped",
      sl._clause_disposition("法定代表人（签字或盖章）：")[0] == "drop")
check("star duty never hard-dropped",
      sl._clause_disposition("★须提供检测报告复印件")[0] == "keep")
check("material duty in scoring shape kept",
      sl._clause_disposition(
          "须提供证书复印件，不提供不得分")[0] == "keep")
check("redline consortium ban kept",
      sl._clause_disposition(
          "本项目不接受联合体投标，不允许转包和分包")[0] == "keep")
check("invalid consequence not hard-dropped",
      sl._clause_disposition(
          "磋商小组审查后未实质性响应的响应文件按无效响应处理")[0]
      != "drop")
check("policy background retained P2",
      sl._clause_disposition(
          "各级政府部门在购置计算机设备时必须采购预装正版软件产品"
      )[0] == "p2")

TENDER = """第二章 资格要求
投标人须提供营业执照复印件并加盖公章。
甲方应在验收合格后30日内向乙方支付合同价款的90%。
磋商小组应当按照评审标准对响应文件进行评审并推荐成交候选人。
评分标准：方案完整合理的得8-10分，满分10分。
工期延误违约金为每日合同价款的0.05%。
"""
clauses, hard = sl.derive_clause_pool(TENDER)
by_disp = {}
for c in clauses:
    by_disp.setdefault(c["disposition"], []).append(c)
check("derive retains wide noise at P2 with reason",
      any(c["grade"] == "P2" and c["disposition_reason"]
          for c in by_disp.get("p2", [])))
check("derive hard_dropped recorded with reasons",
      len(hard) >= 2
      and all(h["disposition_reason"] in
              ("程序", "评分", "定义", "表单", "表单标题")
              for h in hard))
check("alarm-grade clauses are keep disposition",
      all(c["disposition"] == "keep" for c in clauses
          if c["grade"] in ("P0", "P1")))
check("derive_clauses wrapper unchanged shape",
      sl.derive_clauses(TENDER) == clauses)

# --- coverage downgrade + context window ---
check("scoring业绩 downgrades",
      sk.downgrade_reason("资格门槛", "业绩",
                          "业绩每有一项得5分，最高得15分") is not None)
check("consortium ban never downgrades",
      sk.downgrade_reason("资格门槛", "联合体",
                          "本项目不接受联合体投标") is None)
check("material duty never downgrades",
      sk.downgrade_reason("资格门槛", "业绩",
                          "须提供类似业绩证明材料") is None)
check("context scoring section downgrades",
      sk.downgrade_reason("资格门槛", "资质", "企业资质等级",
                          prev_line="评分标准如下",
                          nxt_line="得3分") is not None)
check("bare heading with duty next line stays P0a",
      sk.downgrade_reason("资格门槛", "资格要求", "3.本项目的特定资格要求：",
                          prev_line="第二章",
                          nxt_line="（1）具有独立承担民事责任的能力")
      is None)
check("bare heading at form tail downgrades by context",
      sk.downgrade_reason("资格门槛", "资格要求", "3-2 其他特定资格要求",
                          prev_line="附件格式",
                          nxt_line="") is not None)
# round15 labelled true drops fixed
for kw, line in [("资格要求", "2.本项目的特定资格要求（如有）：需提供相应的证明材料。"),
                 ("资质", "3、不向政府采购招标代理机构和采购人提供虚假资质文件"),
                 ("串通", "投标人遵循公平竞争的原则，不存在恶意串通"),
                 ("分包", "（1）可以分包履行的具体内容：_______；")]:
    check("labelled true hit not dropped: " + kw,
          sk.drop_reason("资格门槛", kw, line, "") is None)

TXT = """[[p.3]]
评分标准如下
业绩每有一项得5分，最高得15分
本项目不接受联合体投标
"""
hits = sk.scan(TXT)
dg = [h for h in hits if h["category"] == "降级背景"]
check("scan downgrades with original category preserved",
      len(dg) == 1 and dg[0]["downgraded_from"] == ["资格门槛"]
      and dg[0]["context_prev"] == "评分标准如下")
check("downgraded hit retained, not dropped",
      any("业绩每有一项" in h["text"] for h in hits))
check("gate: no summary -> downgraded still uncovered",
      len(cc.uncovered_hits(hits, "")) == len(hits))
unc = cc.uncovered_hits(
    hits, "汇总处置：降级背景 p.1-p.40 已汇总交代，见汇总表\n"
          "汇总处置：评分 p.1-p.40 已汇总交代，见汇总表")
check("gate: summary clears downgraded, P0a still per-hit",
      len(unc) == 1 and unc[0]["category"] == "资格门槛")
check("P0A set unchanged",
      cc.P0A == {"废标判决", "资格门槛", "实质性标记"})

print("round16 tests %d fail" % len(FAIL))
sys.exit(1 if FAIL else 0)
