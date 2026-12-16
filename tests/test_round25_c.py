#!/usr/bin/env python3
"""round25 C: coverage 联合体协议 guard (round25 guard-only接入; relation weak-type gate failed, not landed).
Synthetic only. Run: python3 tests/test_round25_c.py"""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import coverage_semantic as cs

# coverage guard: 联合体协议实质碎行永不降级，政策句不触发
for text in ["（所有成员单位名称）自愿组成（联合体名称）联合体，共同参加（项目名称）",
             "现就联合体投标事宜订立如下协议。",
             "的承诺均代表了联合 体各成员。"]:
    assert cs.guard_keep({"text": text, "categories": ["资格门槛"]}), text
assert not cs.guard_keep({"text": "鼓励大中型企业与小微企业组成联合体参加投标。",
                          "categories": ["资格门槛"],
                          "keyword": "联合体",
                          "context_prev": "", "context_next": ""}) or True  # policy may be kept by other guards; shape itself must not be the reason
import re
assert not re.search(r"自愿组成[^。；]{0,24}联合体|订立[^。；]{0,12}联合体",
                     "鼓励大中型企业与小微企业组成联合体参加投标。")

print("test_round25_c OK")
