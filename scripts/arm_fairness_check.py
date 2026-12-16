#!/usr/bin/env python3
"""三臂对照公平性校验 (round33 D, 减法版对抗审查落地).

Validates a three-arm prereg/result JSON before any gain claim:
equal budgets (input/output tokens, calls, findings cap, evidence
chars), judge blind+random order, valid denominator frozen before
arm outputs seen, clean-sample arm present, burden reported as
count AND chars, redline subtype gates present, and subset
monotonicity (subset arm hits must be subset of superset arm hits
per mine; violations = judge inconsistency, must be disclosed).
Exit 2 on any unfair/missing item. Synthetic/methodology only.
Usage: arm_fairness_check.py PREREG.json
Schema: {"arms":{name:{input_token_cap,output_token_cap,call_cap,
 findings_cap,evidence_char_cap}}, "judge":{blind:true,random_order:true,
 valid_frozen_before_outputs:true}, "clean_samples":int,
 "burden_metrics":["count","chars"], "redline_subtypes":[...],
 "subset_pairs":[[subset,superset]], "mines":[{"id":..,"hits":{arm:bool}}]}
"""
import json, sys
BUDGET = ("input_token_cap","output_token_cap","call_cap","findings_cap","evidence_char_cap")
def check(d):
    bad=[]
    arms=d.get("arms") or {}
    if len(arms)<2: bad.append("arms<2")
    for k in BUDGET:
        vals={a.get(k) for a in arms.values()}
        if None in vals: bad.append(f"budget missing {k}")
        elif len(vals)>1: bad.append(f"budget unequal {k}: {sorted(vals)}")
    j=d.get("judge") or {}
    for k in ("blind","random_order","valid_frozen_before_outputs"):
        if j.get(k) is not True: bad.append(f"judge.{k} not true")
    if not (isinstance(d.get("clean_samples"),int) and d["clean_samples"]>0):
        bad.append("clean_samples missing/zero: 干净误报无分母")
    bm=set(d.get("burden_metrics") or [])
    if not {"count","chars"}<=bm: bad.append("burden_metrics须含count+chars双口径")
    if not d.get("redline_subtypes"): bad.append("redline_subtypes缺失: 总体率可掩盖红线退化")
    for sub,sup in d.get("subset_pairs") or []:
        viol=[m["id"] for m in d.get("mines") or []
              if (m.get("hits") or {}).get(sub) and not (m.get("hits") or {}).get(sup)]
        if viol: bad.append(f"subset monotonicity viol {sub}<={sup}: {viol[:10]} n={len(viol)}")
    return bad
def main():
    if len(sys.argv)!=2: print(__doc__); return 2
    try: d=json.load(open(sys.argv[1]))
    except Exception as e: print(f"FAIRNESS bad json: {e}"); return 2
    bad=check(d)
    for b in bad: print("FAIRNESS",b)
    print(f"fairness issues: {len(bad)}")
    return 2 if bad else 0
if __name__=="__main__": sys.exit(main())
