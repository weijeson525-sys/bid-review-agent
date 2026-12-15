#!/usr/bin/env python3
# round18 offline tests: batch degenerate governance.
# Synthetic mock judge only, no pool calls. Old policy simulated
# faithfully (initial batches; 2 rounds missing-retry batch5;
# degenerate in initial = whole lane abort; degenerate in retry =
# break all remaining retry) vs new collect_findings, same mock.
import json
import os
import random
import sys
from collections import Counter

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..",
    "scripts"))
import semantic_lane as sl
from degenerate_probe import batch_census, batch_flags

fails = 0


def check(name, cond, extra=""):
    global fails
    print(("PASS " if cond else "FAIL ") + name, extra)
    if not cond:
        fails += 1


def clauses(ids):
    return [{"id": i, "text": "条款" + i, "grade": "P0"} for i in ids]


def finding(i):
    return {"id": i, "verdict": "响应", "evidence": "证据" + i,
        "reason": "ok"}


def plan_of(cs, bs=10):
    return [cs[i:i + bs] for i in range(0, len(cs), bs)]


def old_policy(cs, plan, judge_raw):
    # v1.20.0 shape. Returns (got_ids, calls, aborted)
    got, calls = {}, 0
    try:
        for batch in plan:
            calls += 1
            for f in judge_raw([c["id"] for c in batch]):
                if isinstance(f, dict) and f.get("id"):
                    got[f["id"]] = f
    except sl.BatchDegenerate:
        return got, calls, True
    for _ in range(2):
        missing = [c for c in cs if c["id"] not in got]
        if not missing:
            break
        try:
            for i in range(0, len(missing), 5):
                calls += 1
                batch = missing[i:i + 5]
                for f in judge_raw([c["id"] for c in batch]):
                    if isinstance(f, dict) and f.get("id"):
                        got[f["id"]] = f
        except sl.BatchDegenerate:
            break
    return got, calls, False


def new_policy(cs, plan, judge_raw):
    calls = [0]
    def judge_one(batch, note):
        calls[0] += 1
        return judge_raw([c["id"] for c in batch]), 0.1, 1000
    by_id, audit, stats = sl.collect_findings(cs, plan, judge_one)
    return by_id, calls[0], audit, stats


# --- A: S3-like whole-batch empty incl G01-G03 ---
idsA = (["G%02d" % i for i in range(1, 11)]
    + ["T%02d" % i for i in range(1, 21)])
csA = clauses(idsA)
def judgeA(batch_ids):
    if "G01" in batch_ids and len(batch_ids) >= 5:
        return []
    if "G01" in batch_ids and len(batch_ids) >= 3:
        return [finding(i) for i in batch_ids if i != "G01"]
    return [finding(i) for i in batch_ids]
got_old, calls_old, _ = old_policy(csA, plan_of(csA), judgeA)
by_new, calls_new, auditA, statsA = new_policy(
    csA, plan_of(csA), judgeA)
miss_old = len(idsA) - len(got_old)
miss_new = len(statsA["unresolved_ids"])
print("A S3-like: old missing %d/%d calls=%d | new missing %d/%d "
    "calls=%d initial_missing=%d recovered=%d kinds=%s"
    % (miss_old, len(idsA), calls_old, miss_new, len(idsA),
        calls_new, len(statsA["initial_missing_ids"]),
        len(statsA["recovered_ids"]), statsA["degenerate_kinds"]))
check("A old loses G01-G05 (5)", miss_old == 5)
check("A new recovers all", miss_new == 0)
check("A audit records empty_return",
    any(a["kind"] == "empty_return" for a in auditA))

# --- B: dup/extra/non-dict/nested + short, then recovery ---
csB = clauses(["A1", "A2", "A3", "A4"])
stateB = {"n": 0}
def judgeB(batch_ids):
    stateB["n"] += 1
    if stateB["n"] == 1:
        return [finding("A1"), finding("A1"), finding("ZZ"), 7,
            [finding("A2")]]
    return [finding(i) for i in batch_ids]
byB, callsB, auditB, statsB = new_policy(csB, plan_of(csB), judgeB)
check("B recovers missing A3/A4", not statsB["unresolved_ids"])
check("B extra recorded", auditB[0]["extra_ids"] == ["ZZ"])
check("B dup recorded", auditB[0]["dup_ids"] == ["A1"])
check("B non-dict recorded", auditB[0]["dropped_non_dict"] == 1)
check("B unequal flagged", not auditB[0]["equal_length"])
cen = batch_census([], ["G01", "G02"])
check("B probe census empty", cen["kind"] == "empty_return"
    and batch_flags(cen))

# --- C: 503 hard stop, no split retry, partial preserved ---
csC = clauses(["C%02d" % i for i in range(1, 31)])
stateC = {"n": 0}
def judgeC(batch_ids):
    stateC["n"] += 1
    if stateC["n"] == 2:
        raise sl.PoolRateLimit("号池 503 立停")
    return [finding(i) for i in batch_ids]
try:
    new_policy(csC, plan_of(csC), judgeC)
    check("C 503 propagates", False)
except sl.PoolRateLimit as e:
        check("C 503 propagates", True)
        check("C partial preserved 10",
            len(e.partial_by_id) == 10)
        check("C no calls after 503", stateC["n"] == 2)

# --- D: budget exhaustion explicit ---
csD = clauses(["D%02d" % i for i in range(1, 21)])
def judgeD(batch_ids):
    return []
byD, auditD, statsD = sl.collect_findings(
    csD, plan_of(csD),
    lambda b, note: ([], 0.1, 100), max_calls=5)
check("D budget capped", statsD["batch_calls"] == 5
    and statsD["budget_exhausted"])
check("D unresolved explicit all",
    len(statsD["unresolved_ids"]) == 20)

# --- E: single clause always degenerate terminates ---
csE = clauses(["E1"])
byE, auditE, statsE = sl.collect_findings(
    csE, plan_of(csE),
    lambda b, note: (_ for _ in ()).throw(
        sl.BatchDegenerate("empty_text", "x")))
check("E unresolved single", statsE["unresolved_ids"] == ["E1"])
check("E attempts bounded", statsE["attempts"]["E1"] <= 4,
    str(statsE["attempts"]))

# --- F: parse/refusal classification ---
for txt, kind in [("", "empty_text"),
        ("抱歉，我无法回答，请提供可用的工具调用接口",
            "refusal_or_tool_ask"),
        ("这不是JSON", "parse_error")]:
    try:
        sl.parse_json_array(txt)
        check("F classify " + kind, False)
    except sl.BatchDegenerate as e:
        check("F classify " + kind, e.kind == kind)

# --- G: seeded random simulation old vs new ---
def sim(trials=300, n=60, seed=18):
    rng_master = random.Random(seed)
    agg = {"old_miss": 0, "new_miss": 0, "old_calls": 0,
        "new_calls": 0, "old_abort": 0, "total": 0}
    for t in range(trials):
        seed_t = rng_master.randrange(1 << 30)
        def make_judge():
            rng = random.Random(seed_t)
            def judge_raw(batch_ids):
                sz = len(batch_ids)
                p_empty = (0.18 if sz >= 10 else 0.12 if sz >= 5
                    else 0.07 if sz >= 3 else 0.04 if sz == 2 else 0.02)
                if rng.random() < p_empty:
                    if rng.random() < 0.9:
                        return []
                    raise sl.BatchDegenerate("parse_error", "sim")
                return [finding(i) for i in batch_ids
                    if rng.random() >= 0.04]
            return judge_raw
        cs = clauses(["S%03d" % i for i in range(n)])
        got, oc, aborted = old_policy(cs, plan_of(cs), make_judge())
        by_id, nc, audit, stats = new_policy(
            cs, plan_of(cs), make_judge())
        agg["old_miss"] += n - len(got)
        agg["new_miss"] += len(stats["unresolved_ids"])
        agg["old_calls"] += oc
        agg["new_calls"] += nc
        agg["old_abort"] += 1 if aborted else 0
        agg["total"] += n
    return agg
agg = sim()
metrics = {
    "trials": 300, "clauses_per_trial": 60,
    "old_missing_rate": agg["old_miss"] / agg["total"],
    "new_missing_rate": agg["new_miss"] / agg["total"],
    "old_calls_mean": agg["old_calls"] / 300,
    "new_calls_mean": agg["new_calls"] / 300,
    "old_abort_trials": agg["old_abort"]}
print("G sim " + json.dumps(metrics, ensure_ascii=False))
check("G new missing rate < old / 5",
    metrics["new_missing_rate"] * 5 < metrics["old_missing_rate"])

print("round18 batch tests fails=%d" % fails)
sys.exit(2 if fails else 0)
