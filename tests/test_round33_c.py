#!/usr/bin/env python3
"""round33-C: inventory heading + visual markers + evidence backcheck."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import check_inventory as ci  # noqa: E402
import visual_check as vc  # noqa: E402
import evidence_backcheck as eb  # noqa: E402

fails = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name, detail if not cond else "")
    if not cond:
        fails.append(name)


# --- inventory: heading on same line before marker belongs to marked unit
_, u = ci.units_of("[[p.1]] 前言\n第一章 总则 [[p.2]]\n正文\n")
check("inv-heading-whole-line", "第一章" not in u.get(1, "")
      and "第一章 总则" in u.get(2, ""), str(u))
_, u = ci.units_of("[[p.1]] 前言结束。第二章 资格 [[p.2]] 正文\n")
check("inv-heading-suffix", u.get(1, "").strip() == "前言结束。"
      and "第二章 资格" in u.get(2, ""), str(u))
_, u = ci.units_of("[[p.1]] 普通行 [[p.2]] 正文\n")
check("inv-plain-line-stays", "普通行" in u.get(1, "")
      and "普通行" not in u.get(2, ""), str(u))
_, u = ci.units_of("[[p.1]]\n第一章 总则\n正文\n[[p.2]]\n第二页\n")
check("inv-normal-order", "第一章" in u.get(1, "")
      and "第二页" in u.get(2, ""), str(u))
_, u = ci.units_of("第一章 总则 [[p.1]]\n正文\n")
check("inv-heading-first-page", "第一章 总则" in u.get(1, ""), str(u))

# --- visual: marker variants, duplicate merge, loud failure
check("vc-variant-p", vc.page_texts("[[P. 2]] 甲盖章\n").keys() == {2})
check("vc-variant-cn", vc.page_texts("[[第3页]] 乙\n").keys() == {3})
check("vc-variant-page", vc.page_texts("[[page 4]] 丙\n").keys() == {4})
pt = vc.page_texts("[[p.1]] 甲\n[[p.1]] 乙盖章\n[[p.2]] 丙\n")
check("vc-duplicate-merged", "甲" in pt[1] and "乙盖章" in pt[1], str(pt))
for name, txt in [("vc-bare-page-loud", "第1页\n本页要求加盖公章\n"),
                  ("vc-bad-marker-loud", "[[p.x]] 甲盖章\n"),
                  ("vc-no-marker-loud", "本页要求加盖公章\n")]:
    try:
        vc.page_texts(txt)
        check(name, False, "no ValueError")
    except ValueError:
        check(name, True)
check("vc-empty-ok", vc.page_texts("") == {}
      and vc.page_marker_diagnostics("") == [])
d = vc.page_marker_diagnostics("[[p.1]] 甲\n[[p.1]] 乙\n[[p.3]] 丙\n")
check("vc-diag-dup-gap", any("重复" in x for x in d)
      and any("缺页" in x for x in d), str(d))
d = vc.page_marker_diagnostics("[[p.2]] 甲\n[[p.1]] 乙\n")
check("vc-diag-nonmonotonic", any("非单调" in x for x in d), str(d))
check("vc-diag-clean", vc.page_marker_diagnostics(
    "[[p.1]] 甲\n[[p.2]] 乙\n") == [])

# --- evidence backcheck （减法版）: verbatim in bid OR tender, else advisory
TENDER = "投标保证金为50万元。质保期不少于3年，须提供检测报告。"
BID = "我方缴纳投标保证金50万元。质保期3年。培训计划已附后。"
alarms = [
    {"id": "K1", "verdict": "部分响应", "evidence": "质保期3年"},
    {"id": "K2", "verdict": "矛盾",
     "evidence": "投标保证金为50万元；质保期3年"},  # tender+bid splice
    {"id": "K3", "verdict": "未响应", "evidence": ""},  # absence: keep
    {"id": "K4", "issue": "[脚本报警] 分项合计不符", "quote": ""},
    {"id": "A1", "verdict": "部分响应", "evidence": "质保期5年"},  # fabricated
    {"id": "K5", "verdict": "矛盾", "evidence": ""},  # empty: keep (r33)
    {"id": "K6", "verdict": "部分响应", "evidence": ""},
    {"id": "A4", "verdict": "未找到证据",
     "evidence": "已提供全部检测报告原件"},  # nowhere in source
]
res = eb.backcheck_all(alarms, TENDER, BID)
disp = {r["id"]: r["disposition"] for r in res["rows"]}
check("eb-keep-anchored", disp["K1"] == disp["K2"] == "keep", str(disp))
check("eb-keep-absence-script-empty",
      all(disp[k] == "keep" for k in ("K3", "K4", "K5", "K6")))
check("eb-advisory-baseless",
      all(disp[k] == "advisory" for k in ("A1", "A4")), str(disp))
check("eb-counts", res["total"] == 8 and res["keep"] == 6
      and res["advisory"] == 2, str(res))
# digit boundary: 质保期1 must not anchor inside 质保期10年
r = eb.backcheck_all(
    [{"id": "D1", "verdict": "部分响应", "evidence": "质保期1"}],
    "", "质保期10年")
check("eb-digit-boundary", r["rows"][0]["disposition"] == "advisory")

print("FAILURES", fails)
sys.exit(1 if fails else 0)
