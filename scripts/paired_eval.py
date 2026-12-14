#!/usr/bin/env python3
"""formal 配对增益口径 (v1.13.0, 借鉴 W02 增强器 D8 formal):
paired bare-vs-enhanced evaluation on the same planted-error set.
Reports per-arm hit rate, paired gain (pp), unique hits, harmful
flips (bare hit -> enhanced miss, always listed separately, never
netted away), and a bootstrap 95% CI over items (seed fixed).
Input JSON: {"mines":[{"id":"M1","bare":true,"enhanced":false},...]}
or two hit-id lists: {"all":[...],"bare":[...],"enhanced":[...]}
Usage: paired_eval.py RESULT.json ; exit 0.
"""
import json
import random
import sys


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    with open(sys.argv[1], encoding="utf-8") as f:
        d = json.load(f)
    if "mines" in d:
        rows = []
        for m in d["mines"]:
            if type(m.get("bare")) is not bool or \
                    type(m.get("enhanced")) is not bool:
                print(f"paired_eval 字段类型错误 {m.get('id')}: "
                      "bare/enhanced 须为 JSON bool（字符串'false'会被"
                      "bool()误判为命中）", file=sys.stderr)
                return 2
            rows.append((m["id"], m["bare"], m["enhanced"]))
    else:
        bare, enh = set(d.get("bare", [])), set(d.get("enhanced", []))
        rows = [(i, i in bare, i in enh) for i in d["all"]]
    n = len(rows)
    if not n:
        print("paired_eval n=0 无样本")
        return 2
    b = sum(r[1] for r in rows)
    e = sum(r[2] for r in rows)
    unique = [r[0] for r in rows if r[2] and not r[1]]
    harmful = [r[0] for r in rows if r[1] and not r[2]]
    rng = random.Random(151)
    gains = []
    for _ in range(10000):
        sample = [rows[rng.randrange(n)] for _ in range(n)]
        gains.append((sum(r[2] for r in sample)
                      - sum(r[1] for r in sample)) / n * 100)
    gains.sort()
    print(f"paired n={n} bare={b}/{n} ({b/n:.1%}) "
          f"enhanced={e}/{n} ({e/n:.1%}) gain={(e-b)/n*100:+.1f}pp "
          f"CI95[{gains[250]:+.1f},{gains[9750]:+.1f}]")
    print(f"unique_hits={unique} harmful_flips={harmful}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
