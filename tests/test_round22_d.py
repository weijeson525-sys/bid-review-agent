#!/usr/bin/env python3
"""round22 D: Astra adversarial P0 batch, locally reproduced first.
Synthetic only, no pool calls."""
import json, os, random, subprocess, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import semantic_lane as sl, coverage_semantic as cs
import paired_eval as pe, eval_ledger as el
fails = 0
def check(name, cond):
    global fails
    print(("PASS " if cond else "FAIL ") + name)
    fails += 0 if cond else 1

# scrub must not delete factual defect then demote
check("scrub factual defect kept", sl._demote_reason(
    {"grade":"P1","verdict":"部分响应",
     "reason":"明确保证金未提交时，本项不适用本条款。"}) is None)
check("scrub generic rule still demotes", sl._demote_reason(
    {"grade":"P1","verdict":"未找到证据",
     "reason":"该条款不属于投标人义务，不适用响应性审查，判定为响应。"})
    == "self_contradiction_na")
# conflict bucket explicit
g, d = sl.consolidate_alarms(
    [{"id":"x","grade":"P0","verdict":"响应","reason":"未提交保证金投标无效"}],
    [{"id":"x","text":"保证金"}])
check("P0响应缺陷冲突显式", not g and d[0]["demote_bucket"]=="grade_verdict_conflict")
g, d = sl.consolidate_alarms(
    [{"id":"x","grade":"P2","verdict":"矛盾","reason":"报价矛盾"}],
    [{"id":"x","text":"报价"}])
check("P2矛盾冲突显式", d and d[0]["demote_bucket"]=="grade_verdict_conflict")
# F03 template reason diff obligations / same clause diff defects
cl=[{"id":"C1","text":"资格证书须提供原件核验"},{"id":"C2","text":"财务审计报告须提供原件核验"}]
fi=[{"id":"C1","grade":"P1","verdict":"未找到证据","reason":"未明确提供对应证明材料，须补充核验","evidence":"投标人简介第一章"},
    {"id":"C2","grade":"P1","verdict":"未找到证据","reason":"未明确提供对应证明材料，须补充核验","evidence":"财务报表附注第二章"}]
g,_=sl.consolidate_alarms(fi,cl); check("F03模板reason不同义务不合", len(g)==2)
cl2=[{"id":"C1","text":"投标人须提交有效资质证书及投标保证金证明"},
     {"id":"C2","text":"投标人须提交有效资质证书及投标保证金证明"}]
fi2=[{"id":"C1","grade":"P1","verdict":"矛盾","reason":"资质证书已过期失效","evidence":"证书有效期至去年"},
     {"id":"C2","grade":"P1","verdict":"矛盾","reason":"保证金金额不足差额大","evidence":"保证金仅缴纳一半"}]
g,_=sl.consolidate_alarms(fi2,cl2); check("F03同条款不同缺陷不合", len(g)==2)
# F05 determinism under permutation
cl=[{"id":f"C{i}","text":"须提供证明材料核验"} for i in range(13)]
fi=[{"id":f"C{i}","grade":"P1","verdict":"未找到证据",
     "reason":"未明确提供对应证明材料须补充核验处理",
     "evidence":f"证据段落编号{i}内容"} for i in range(13)]
parts=set()
for seed in range(20):
    f2=fi[:]; random.Random(seed).shuffle(f2)
    g,_=sl.consolidate_alarms(f2,cl)
    parts.add(tuple(sorted(tuple(sorted(x["member_ids"])) for x in g)))
check("F05置换分区稳定", len(parts)==1)
# coverage restore / guard pointer / fail-closed
h={"id":"x","text":"投标人提供虚假材料的，视为无效投标。",
   "categories":["语义降级"],"category":"语义降级",
   "downgraded_from":["资格门槛"],"keyword":"","context_prev":"","context_next":""}
cs.apply_verdicts([h],{"x":{"label":"真命中","type":"真命中","reason":"红线"}})
check("保留恢复类别", h["categories"]==["资格门槛"])
check("指针同行逾期护栏", cs.guard_keep(
    {"text":"资格要求详见前附表；投标人逾期递交的文件不予受理。",
     "keyword":"","context_prev":"","context_next":""}))
h={"id":"x","text":"采购人组织评审并公布结果。","categories":["资格门槛"],
   "category":"资格门槛","keyword":"","context_prev":"","context_next":""}
cs.apply_verdicts([h],{"x":{"label":"误报","type":"程序叙述","reason":"流程"}})
check("无复核fail-closed", h["categories"]==["资格门槛"])
check("clip头尾保留", "逾期不予受理" in cs._clip("背景说明。"*80+"逾期不予受理",400))
# paired integrity
def run_paired(obj):
    with tempfile.NamedTemporaryFile("w",suffix=".json",delete=False) as f:
        json.dump(obj,f); p=f.name
    r=subprocess.run([sys.executable,os.path.join(os.path.dirname(__file__),
        "..","scripts","paired_eval.py"),p],capture_output=True,text=True)
    return r
check("paired重复ID拒绝", run_paired({"mines":
    [{"id":"G","bare":False,"enhanced":True}]*2}).returncode==2)
check("paired未知ID拒绝", run_paired(
    {"all":["G"],"bare":["H"],"enhanced":["G"]}).returncode==2)
r=run_paired({"mines":[{"id":str(i),"bare":i<6,"enhanced":i>=6}
                       for i in range(100)]})
check("paired有害超线exit2", r.returncode==2 and "警示" in r.stdout)
r=run_paired({"mines":[{"id":"G","bare":False,"enhanced":True}]})
check("paired n1退化标注", "CI_DEGENERATE" in r.stdout)
check("chi2 b=c为0", pe.paired_stats(
    [(str(i),True,False,None) for i in range(5)]+
    [(str(i+5),False,True,None) for i in range(5)])["mcnemar_chi2_cc"]==0)
# ledger integrity
led=el.dual_ledger([{"id":"V","purpose":"verification","sha":"a"*64,"hit":True}]*100+
                   [{"id":"W","purpose":"verification","sha":"b"*64,"hit":False}])
check("ledger自重复不刷新鲜率", led["verification_book"]["rate"]==0.5
      and not led["ok"])
led=el.dual_ledger([{"id":str(i),"purpose":"verification","hit":True}
                    for i in range(3)])
check("ledger unkeyed违规", not led["ok"]
      and led["verification_book"]["n"]==0)
led=el.dual_ledger([{"id":"T","purpose":"tuning","sha":"A","quote":"Q"*50,"hit":True},
                    {"id":"V","purpose":"verification","sha":"B","file_sha":"A",
                     "quote":"完全不同文本","text":"Q"*50,"hit":True}])
check("ledger别名遮蔽拦截", not led["ok"]
      and led["verification_book"]["n"]==0)
print("round22-d fails=%d" % fails)
sys.exit(1 if fails else 0)
