#!/usr/bin/env python3
"""Deterministic tests for generic-clause pruning (spiral12).

No pool calls: prune_generic is pure signal matching.
Usage: python3 tests/test_semantic_lane_prune.py ; exit 2 on failure.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from semantic_lane import prune_generic, generic_all  # noqa: E402

SMALL_TENDER = ("博物馆展陈项目。★资格：具备展陈工程相关资质，近五年完成"
                "不少于2项同类项目。最高限价680万元。投标截止2026年12月20日。"
                "★须加盖公章及法定代表人签章。")
SMALL_BID = ("投标人：甲公司。投标总价668万元，大写陆佰陆拾捌万元整。"
             "报价表：设计费98万元，施工费570万元。业绩3项，详见附件12。"
             "项目负责人李明。信用查询截图生成日期2026年12月11日。")
CONTRACT_TENDER = ("17.2 预付款30%，进度付款至60%，质保金3%，履约保函"
                   "一个月内提供，逾期违约金0.1%/天，保密条款终止后仍有效，"
                   "税率9%。")
CONTRACT_BID = "投标总价9800万元。预付款20%，质保金5%，税率6%。"

fails = []


def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        fails.append(name)


kept, rec = prune_generic(SMALL_TENDER, SMALL_BID)
ids = {c["id"]: c["grade"] for c in kept}
skipped = {r["id"] for r in rec["skipped"]}
down = {r["id"] for r in rec["downgraded"]}
narrow = {r["id"] for r in rec["narrowed"]}
check("small tender skips G03/G05/G19", {"G03", "G05", "G19"} <= skipped)
check("volunteered credit screenshot downgrades G18 not skip",
      ids.get("G18") == "P2" and "G18" in down)
check("itemised bid keeps G02 full grade", ids.get("G02") == "P0")
check("narrowing recorded G04/G06/G08", {"G04", "G06", "G08"} <= narrow)
check("every prune decision has a reason",
      all(r["reason"] for r in
          rec["skipped"] + rec["downgraded"] + rec["narrowed"]))
check("kept+skipped = 19", len(kept) + len(skipped) == 19)

kept, rec = prune_generic(CONTRACT_TENDER, CONTRACT_BID)
ids = {c["id"]: c["grade"] for c in kept}
skipped = {r["id"] for r in rec["skipped"]}
check("contract chapter keeps G19 P0", ids.get("G19") == "P0")
check("contract excerpt skips G02/G03/G05/G10/G12/G13/G18",
      {"G02", "G03", "G05", "G10", "G12", "G13", "G18"} <= skipped)
check("single volunteered total downgrades G01", ids.get("G01") == "P2")
check("tax signal keeps G04 alarm grade", ids.get("G04") in ("P0", "P1"))

# Bid volunteering a discount the tender never asked for: still checked.
kept, rec = prune_generic(SMALL_TENDER, SMALL_BID + "优惠率下浮5%。")
ids = {c["id"]: c["grade"] for c in kept}
check("volunteered discount keeps G05", ids.get("G05") == "P1")

allc, rec = generic_all()
check("--generic-all keeps all 19, no pruning",
      len(allc) == 19 and not rec["skipped"] and not rec["downgraded"])

print("prune tests %d fail" % len(fails))
sys.exit(2 if fails else 0)
