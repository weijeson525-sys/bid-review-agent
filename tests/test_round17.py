#!/usr/bin/env python3
"""round17 offline tests: coverage semantic guard veto, P2 priority
selection. No pool calls. Run: python3 tests/test_round17.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import coverage_semantic as cs  # noqa: E402
import semantic_lane as sl  # noqa: E402

fails = 0


def check(name, cond):
    global fails
    print(("PASS " if cond else "FAIL ") + name)
    fails += 0 if cond else 1


# model says 误报 but deterministic guard shape -> keep
hits = [{"id": "H1", "category": "资格门槛", "categories": ["资格门槛"],
         "keyword": "联合体", "location": "p.3",
         "text": "本项目不接受联合体投标", "context_prev": "",
         "context_next": ""},
        {"id": "H2", "category": "资格门槛", "categories": ["资格门槛"],
         "keyword": "资质", "location": "p.9",
         "text": "资质等级 项目负责人", "context_prev": "附件格式",
         "context_next": ""},
        {"id": "H3", "category": "废标判决", "categories": ["废标判决"],
         "keyword": "无效", "location": "p.5",
         "text": "出现下列情形之一的投标无效：虚假材料",
         "context_prev": "", "context_next": ""}]
verdicts = {"H1": {"id": "H1", "label": "误报", "type": "程序叙述",
                   "reason": "x"},
            "H2": {"id": "H2", "label": "误报", "type": "表单残留",
                   "reason": "x"}}
# H3 missing verdict -> keep
stats = cs.apply_verdicts(hits, verdicts, allow_single_judge=True)
check("guard veto keeps 联合体禁令", hits[0]["category"] == "资格门槛"
      and stats["kept_guard_veto"] == 1)
check("clear false alarm downgraded, original preserved",
      hits[1]["category"] == "语义降级"
      and hits[1]["downgraded_from"] == ["资格门槛"])
check("missing verdict kept", hits[2]["category"] == "废标判决"
      and stats["missing_kept"] == 1)

# P2 priority: contract-party/payment outranks scoring text;
# selection deterministic and deferred explicit
clauses = [{"id": "T%02d" % i, "grade": "P2", "disposition": "p2",
            "disposition_reason": "宽型噪声(旧过滤)",
            "text": t} for i, t in enumerate([
                "乙方应在验收后30天内完成整改，逾期按合同价1%支付违约金",
                "施工组织主观分0-6分，方案完整得4-6分",
                "甲方应在收到发票后15日内支付合同款项",
                "目录第一章投标人须知第二章评标办法"])]
judge, deferred = sl.select_p2([dict(c) for c in clauses],
                               fraction=0.5, sample_rate=0)
check("p2 top fraction judged", len(judge) == 2 and len(deferred) == 2)
check("p2 contract duties ranked first",
      {c["id"] for c in judge} == {"T00", "T02"})
judge2, deferred2 = sl.select_p2([dict(c) for c in clauses],
                                 fraction=0.5, sample_rate=0)
check("p2 selection deterministic",
      [c["id"] for c in judge] == [c["id"] for c in judge2])
check("p2 deferred carry priority score",
      all("p2_priority" in c for c in deferred))

print("fails=%d" % fails)
sys.exit(1 if fails else 0)
