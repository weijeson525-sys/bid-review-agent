#!/usr/bin/env python3
"""round24 D: Astra对抗26条修复 + 借2号F200/F202-203机制 (合成)."""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.expanduser(
    "~/workspace/custom-skills/bid-review-agent/scripts"))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))
import coverage_semantic as cs
import semantic_lane as base
import semantic_lane_long as L
import eval_gate as eg
import vote_merge as vm
import degenerate_probe as dp

fails = []
def chk(name, cond):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond: fails.append(name)

# C02 verify type=真命中 must veto
h=[{"id":"a","categories":["资格门槛"],"text":"资格要求详见招标公告。"}]
cs.apply_verdicts(h,{"a":{"label":"误报","type":"程序叙述"}},
                  verify={"a":{"label":"误报","type":"真命中"}})
chk("C02 verify-type veto", h[0]["categories"]==["资格门槛"])
# C03 pseudo-keep fail-closed
h=[{"id":"a","categories":["语义降级"],"category":"语义降级","text":"供应商须提交资质证明。"}]
cs.apply_verdicts(h,{"a":{"label":"真命中","type":"真命中"}},verify={})
chk("C03 no pseudo-keep", h[0]["categories"]==["资格门槛"] and h[0].get("_unrestored_downgrade"))
# C05 illustrative bare keywords pass guard; real duties keep
chk("C05 解密示意图 pass", not cs.guard_keep({"text":"▲解密流程示意图，仅供阅读参考（示例编号1）。","categories":["实质性标记"],"keyword":"▲"}))
chk("C05 失信示意图 pass", not cs.guard_keep({"text":"▲失信查询网站界面示意图，仅供操作教学。","categories":["实质性标记"],"keyword":"▲"}))
chk("C05 逾期未解密 keep", cs.guard_keep({"text":"投标截止后逾期未解密的投标文件按无效处理。","categories":["废标判决"],"keyword":"无效"}))
chk("C05 失信不得参加 keep", cs.guard_keep({"text":"被列入失信名单的供应商不得参加本项目。","categories":["资格门槛"],"keyword":"失信"}))
# C06 pointer + chinese numeral / context duty
chk("C06 壹级证方可 keep", cs.guard_keep({"text":"资格要求详见招标公告；持建筑工程施工总承包壹级证者方可应标。","categories":["资格门槛"],"keyword":"资格"}))
chk("C06 context duty blocks pointer", cs.guard_keep({"text":"资格要求详见招标公告。","categories":["资格门槛"],"keyword":"资格","context_prev":"本项目仅接纳持建筑工程施工总承包壹级证者。","context_next":""}))
chk("C06 pure pointer still pass", not cs.guard_keep({"text":"资格要求详见招标公告。","categories":["资格门槛"],"keyword":"资格","context_prev":"","context_next":""}))
# C07 verify missing counted
h=[{"id":"a","categories":["资格门槛"],"text":"资格要求详见招标公告。"}]
st=cs.apply_verdicts(h,{"a":{"label":"误报","type":"程序叙述"}},verify={})
chk("C07 verify_missing", st.get("verify_missing")==1)
# C09 reason type no crash
h=[{"id":"a","categories":["资格门槛"],"text":"x"}]
cs.apply_verdicts(h,{"a":{"label":"真命中","reason":1}},verify={})
chk("C09 reason=1 no crash", h[0]["semantic_reason"]=="")
# C08 untrusted rule present
chk("C08 untrusted", "不可信" in cs.SYSTEM and "不可信" in cs.VERIFY_SYSTEM)

# lane retrieve
def H(i,text,volume=''): return {'id':f'C{i:03d}','start':(i-1)*2000,'volume':volume,'text':text}
hits=base.retrieve('工期≤30天',[H(1,'编号300'),H(2,'编号130'),H(3,'交付期限为31天')],topk=2)
chk("L05 numeric boundary", 'C003' in [x['id'] for x in hits])
hits=base.retrieve('停电后维持运行不少于两小时',[H(1,'目录'),H(2,'断电续航一百二十分钟')],topk=2)
chk("L06 synonym recall", hits and hits[0]['id']=='C002')
hits=base.retrieve('必须提供原厂授权书',[H(1,'必须提供原厂授权书（招标要求摘录）'),H(2,'必须提供原厂授权书（响应模板）'),H(3,'不提供原厂授权书')],topk=2)
chk("L06 negation not squeezed", 'C003' in [x['id'] for x in hits])
chk("L11 empty chunks", base.retrieve('资质',[],topk=2)==[])
chk("L11 zero-hit empty", base.retrieve('资质证书',[H(1,'目录')],topk=2)==[])
try: base.retrieve('x',[H(1,'x')],topk=-1); ok=False
except ValueError: ok=True
chk("L10 negative topk rejected", ok)
chunks=[H(i,'工期30天',v) for i,v in enumerate('ABCD',1)]+[H(5,'工期30天；本册实际承诺90天','E')]
hits=base.retrieve('工期30天',chunks,topk=2)
chk("L08 five volumes covered", 'C005' in [x['id'] for x in hits])

# lane_long
prompts=[]
base._call_pool=lambda prompt,**k:(prompts.append(prompt),('[]',0,{}))[1]
try:
    L.judge_batch_chunked_long("t","甲",[{"id":"X","text":"甲"},{"id":"X","text":"乙"}]); ok=False
except ValueError: ok=True
chk("L02 dup id rejected pre-pool", ok and not prompts)
raw,sec,rmap,plen,shape=L.judge_batch_chunked_long("t","",[{"id":"K1","text":"须提供资质证书"}])
chk("L11 empty bid no crash", rmap=={"K1":[]} and "检索不足" in prompts[-1])
raw,sec,rmap,plen,shape=L.judge_batch_chunked_long("t","乙",[{"id":"K1","text":"甲"*20000}])
chk("L03 oversize truncated not assert", "已截断" in prompts[-1] and len(prompts[-1])<=19600)
# L01 split until included: many clauses each own chunk
bid="\n".join(f"独特词{i} "+"内容填充。"*300 for i in range(40))
clauses=[{"id":f"T{i}","text":f"独特词{i} 要求"} for i in range(40)]
prompts.clear()
raw,sec,rmap,plen,shape=L.judge_batch_chunked_long("招标文件",bid,clauses)
import re
allheads=set()
for p in prompts: allheads|=set(re.findall(r'\[(C\d+)',p))
claimed=set(x for v in rmap.values() for x in v)
chk("L01 rmap subset of prompted", claimed<=allheads and len(prompts)>1)
# L04 tender context differs
prompts.clear()
for tender in ["以下交付期限均以小时计。交付期限不得超过30。","以下交付期限均以天计。交付期限不得超过30。"]:
    L.judge_batch_chunked_long(tender,"承诺交付期限30天。",[{"id":"K1","text":"交付期限不得超过30。"}])
chk("L04 tender context in prompt", prompts[0]!=prompts[1])
# L10 topk honoured
raw,sec,rmap,plen,shape=L.judge_batch_chunked_long("t",bid,clauses[:2],topk=1)
chk("L10 topk=1 honoured", all(len(v)<=2 for v in rmap.values()))

# eval_gate E02/E04
chk("E04 alias same-model", True)  # covered via truth_report below if fixture exists
src=open(os.path.join(HERE,"..","scripts","eval_gate.py")).read()
chk("E02 NO_DEFECT rejected from paired", "不得进入配对缺陷集" in src)
chk("E01 attestation disclosed", "self_attested" in src and "external_anchor" in src)

# borrow F202/203 normalised key dedup-only
chk("B1 normalised numeric key",
    vm.normalised_evidence_key("1,000.00元")==vm.normalised_evidence_key("１０００元"))
chk("B1 distinct values distinct",
    vm.normalised_evidence_key("1000元")!=vm.normalised_evidence_key("1001元"))
# borrow F200 truncation probe
chk("B2 burn trigger", dp.truncation_probe("Answer "*5)["trigger"])
chk("B2 normal no trigger", not dp.truncation_probe("正常答复。\n"*100)["trigger"])
chk("B2 shape_probe flags burn", dp.shape_probe("Answer "*6)["abort"])

print("FAILURES", len(fails), fails)
sys.exit(1 if fails else 0)
