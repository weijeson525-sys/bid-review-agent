#!/usr/bin/env python3
"""round19 收尾两借鉴机制合成单测 (无号池调用):
1) lane token熔断+退化重复abort (degenerate_probe.shape_probe /
   semantic_lane lane_batch_token_cap/_call_pool/collect_findings),
   形态异常与内容判定分记;
2) paired_eval 不一致对/McNemar exact/同错率。
Run: python3 tests/test_round19_closeout.py"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import degenerate_probe as dp  # noqa: E402
import paired_eval as pe  # noqa: E402
import semantic_lane as sl  # noqa: E402

fails = 0


def check(name, cond):
    global fails
    print(("PASS " if cond else "FAIL ") + name)
    fails += 0 if cond else 1


# --- 1a shape_probe: repetition abort vs legitimate JSON ---
loop = "\n".join(["这是一段重复复读的退化输出内容用于测试"] * 20)
sh = dp.shape_probe(loop)
check("repetition loop aborts", sh["abort"]
      and sh["kind"] == "shape_repetition_abort"
      and sh["repetition_ratio"] > 0.9)
normal = json.dumps([{"id": "G%02d" % i, "verdict": "响应",
                      "evidence": "第%d条独立证据摘录内容各不相同" % i,
                      "reason": "第%d条理由逐项核对无误" % i}
                     for i in range(10)], ensure_ascii=False, indent=1)
sh2 = dp.shape_probe(normal)
check("normal findings JSON no shape abort", not sh2["abort"])
check("shape category separate from content",
      sh["category"] == "shape_anomaly" and "verdict" not in sh)

# --- 1b shape_probe: token cap leg (real usage only) ---
check("token over cap aborts",
      dp.shape_probe("正常文本内容足够长用于判定测试",
                     completion_tokens=9000, token_cap=8000)["kind"]
      == "shape_token_cap")
check("token at cap ok, missing usage never trips token leg",
      not dp.shape_probe("正常文本", completion_tokens=8000,
                         token_cap=8000)["abort"]
      and not dp.shape_probe("正常文本", completion_tokens=None,
                             token_cap=1)["abort"])

# --- 1c lane batch token cap scaling ---
check("batch token cap scales/floor/ceiling",
      sl.lane_batch_token_cap(1) == 1200
      and sl.lane_batch_token_cap(5) == 3500
      and sl.lane_batch_token_cap(10) == 7000
      and sl.lane_batch_token_cap(25) == 8000
      and sl.lane_batch_token_cap(25, ceiling=4000) == 4000)

# --- 1d _call_pool: cap passed to chat, repetition abort, usage ---
seen = {}


def fake_chat_factory(content, usage=None):
    def fake_chat(messages, max_tokens=8000, timeout=900):
        seen["max_tokens"] = max_tokens
        return {"content": content, "sec": 1.0, "usage": usage}
    return fake_chat


_orig_chat = sl.chat
try:
    good = json.dumps([{"id": "G01", "verdict": "矛盾",
                        "evidence": "总价100万元", "reason": "与分项不符"}],
                      ensure_ascii=False)
    sl.chat = fake_chat_factory(
        good, usage={"completion_tokens": 123})
    raw, sec, shape = sl._call_pool("prompt", n_clauses=1)
    check("_call_pool passes scaled cap + records usage",
          seen["max_tokens"] == 1200 and raw[0]["verdict"] == "矛盾"
          and shape["completion_tokens_used"] == 123
          and not shape["tokens_estimated"] and not shape["abort"])

    sl.chat = fake_chat_factory(loop, usage={"completion_tokens": 50})
    try:
        sl._call_pool("prompt", n_clauses=5)
        check("repetition batch raises shape abort", False)
    except sl.BatchDegenerate as e:
        check("repetition batch raises shape abort",
              e.kind == "shape_repetition_abort"
              and e.shape["category"] == "shape_anomaly")

    sl.chat = fake_chat_factory(
        good, usage={"completion_tokens": 99999})
    try:
        sl._call_pool("prompt", n_clauses=1)
        check("over-cap usage raises token fuse", False)
    except sl.BatchDegenerate as e:
        check("over-cap usage raises token fuse",
              e.kind == "shape_token_cap")
finally:
    sl.chat = _orig_chat

# --- 1e collect_findings cumulative lane token fuse ---
clauses = [{"id": "T%d" % i, "text": "条款%d" % i, "grade": "P1"}
           for i in range(6)]
plan = [clauses[:2], clauses[2:4], clauses[4:]]
calls = []


def judge_spendy(batch, note):
    calls.append([c["id"] for c in batch])
    raw = [{"id": c["id"], "verdict": "响应", "evidence": "证据",
            "reason": "理由"} for c in batch]
    return raw, 0.1, 100, {"abort": False, "kind": None,
                           "completion_tokens_used": 600,
                           "tokens_estimated": False}


by_id, audit, stats = sl.collect_findings(
    clauses, plan, judge_spendy, lane_token_cap=1000)
check("cumulative fuse stops new calls after breach",
      len(calls) == 2 and stats["token_budget_exhausted"]
      and stats["lane_tokens_used"] == 1200)
check("accepted verdicts kept, unjudged explicit (shape!=content)",
      sorted(by_id) == ["T0", "T1", "T2", "T3"]
      and all(f["verdict"] == "响应" for f in by_id.values())
      and stats["unresolved_ids"] == ["T4", "T5"])

# shape abort inside collect: split-retry, anomaly ledger separate
state = {"n": 0}


def judge_shape_then_ok(batch, note):
    state["n"] += 1
    if state["n"] == 1:
        raise sl.BatchDegenerate(
            "shape_repetition_abort", "复读",
            shape={"category": "shape_anomaly", "abort": True,
                   "kind": "shape_repetition_abort",
                   "completion_tokens_used": 300,
                   "tokens_estimated": False})
    raw = [{"id": c["id"], "verdict": "未响应", "evidence": "",
            "reason": "无对应内容"} for c in batch]
    return raw, 0.1, 100, {"abort": False, "kind": None,
                           "completion_tokens_used": 100,
                           "tokens_estimated": False}


by2, audit2, stats2 = sl.collect_findings(
    clauses[:2], [clauses[:2]], judge_shape_then_ok,
    lane_token_cap=100000)
check("shape abort split-retries and recovers content verdicts",
      sorted(by2) == ["T0", "T1"]
      and all(f["verdict"] == "未响应" for f in by2.values()))
check("shape anomaly ledger separate from verdicts",
      len(stats2["shape_anomalies"]) == 1
      and stats2["shape_anomalies"][0]["kind"]
      == "shape_repetition_abort"
      and audit2[0]["shape"]["abort"]
      and stats2["degenerate_kinds"].get("shape_repetition_abort") == 1)

# --- 2 paired_eval discordant / McNemar / same-error ---
check("mcnemar exact b=1 c=9 p=0.021484375",
      abs(pe.mcnemar_exact(1, 9) - 0.021484375) < 1e-12)
check("mcnemar symmetric/no-discordant p=1",
      pe.mcnemar_exact(5, 5) == 1.0 and pe.mcnemar_exact(0, 0) == 1.0)
rows = [("A", True, True, None), ("B", True, False, None),
        ("C", False, True, None), ("D", False, True, None),
        ("E", False, False, None), ("F", False, False, None)]
st = pe.paired_stats(rows)
check("discordant pairs counted with ids",
      st["discordant_pairs"] == 3 and st["bare_only_ids"] == ["B"]
      and st["enhanced_only_ids"] == ["C", "D"])
check("same-error rate/jaccard/agreement",
      st["same_error_count"] == 2
      and abs(st["same_error_rate"] - 2 / 6) < 1e-12
      and abs(st["error_overlap_jaccard"] - 2 / 5) < 1e-12
      and st["both_hit_count"] == 1
      and abs(st["agreement_rate"] - 3 / 6) < 1e-12)
st0 = pe.paired_stats([("X", True, True, None)])
check("no misses jaccard n/a not crash",
      st0["error_overlap_jaccard"] is None
      and st0["same_error_rate"] == 0.0)

print("round19 closeout fails=%d" % fails)
raise SystemExit(1 if fails else 0)
