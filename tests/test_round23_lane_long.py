#!/usr/bin/env python3
"""Offline test: original chunked prompt size vs patched cap (no pool call)."""
import os,sys
sys.path.insert(0,os.path.join(os.path.dirname(os.path.abspath(__file__)),"..","scripts"))
import semantic_lane_long as L
base=L.base
tender="招标义务条款：投标人须提交材料并满足数值要求。"*1500  # ~30k chars
bid="\n".join(f"=== bid_tech ===\n投标响应段落{i}：配置展柜{i}组，人员{i}人。"*3 for i in range(400))
clauses=[{"id":f"T{i:03d}","text":f"投标人须配置展柜不少于{i+40}组并提交证明材料","grade":"P1"} for i in range(20)]
# original prompt construction (replicated arithmetic, no call)
chunks=base.split_chunks(bid,size=3000); picked={}
for c in clauses:
    for h in base.retrieve(c["text"],chunks,topk=3): picked[h["id"]]=h
orig=len(tender)+sum(len(h["text"]) for h in picked.values())+2000
print("tender_chars",len(tender),"bid_chars",len(bid),"original_prompt_chars~",orig)
assert orig>28000,"original should exceed pool ceiling on long doc"
# patched: monkeypatch _call_pool to capture prompt
captured={}
def fake(prompt,n_clauses=10,batch_token_ceiling=8000):
    captured["prompt"]=prompt; return [],0.1,{}
base._call_pool=fake
raw,sec,rmap,pc,shape=L.judge_batch_chunked_long(tender,bid,clauses)
print("patched_prompt_chars",pc,"rmap_clauses",len(rmap))
assert pc<20000
# 招标全文（同句重复1500次）不得整段塞入；只允许条款摘录+少量招标上下文
_rep = captured["prompt"].count("招标义务条款：投标人须提交材料并满足数值要求。")
assert _rep * 23 < len(tender) // 10, _rep  # 入模招标重复句 < 全文1/10
print("PASS")
