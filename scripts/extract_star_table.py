#!/usr/bin/env python3
"""★▲逐条响应表自动预填 (v1.8.0, round-2 prototype validated:
substantive clauses 3/3, 7/7, 31 rows on samples; definition/
reference sentences classified out, 证明材料总则 rule sentences
separated). Output CSV: 符号,位置,类型,条款原文,证明材料要求,
响应位置,偏离结论 (last two for human). Human still verifies:
table-column interleaving can garble clause text.
Usage: extract_star_table.py EXTRACTED.txt [-o star_table.csv]
"""
import argparse
import csv
import re
import sys
from _guard import read_input

MARKER = re.compile(r"\[\[(p\.\d+|¶\d+|L\d+|表:[^\]]+)\]\]")
PROOF = ["检测报告", "检验报告", "证书", "截图", "证明", "承诺函",
         "承诺书", "声明函", "复印件", "扫描件", "CMA", "合格证", "报告"]
DEFN = re.compile(r"标有|带[“\"].{0,3}[”\"]的|均系实质性|实质性要求条款|"
                  r"优先.*带|系指|是指")
RULE = re.compile(r"[★▲]号?(须|应|需)(提供|附|提交)|带[★▲].{0,12}(提供|证明)")


def extract_star(text):
    rows, loc, lines = [], "?", []
    for ln in text.splitlines():
        m = MARKER.search(ln)
        if m:
            loc = m.group(1)
            ln = MARKER.sub("", ln).strip()
            if not ln:
                continue
        lines.append((loc, ln))
    for i, (loc, ln) in enumerate(lines):
        for sym in "★▲":
            if sym not in ln:
                continue
            for part in ln.split(sym)[1:]:
                body = part.strip(" ：:、，,|")
                if i + 1 < len(lines) and len(body) < 30:
                    nxt = lines[i + 1][1].strip()
                    if nxt and "▲" not in nxt and "★" not in nxt \
                            and len(nxt) < 60 \
                            and not re.match(r"^\d+[、.．]", nxt):
                        body = body + nxt
                substantive = bool(re.search(
                    r"\d+\s*(个月|天|年|%|万元|元)|须|应|不得|必须", body))
                if (DEFN.search(ln) and not substantive) or len(body) < 4:
                    kind = "定义/引用"
                elif RULE.search(ln):
                    kind = "证明材料总则"
                else:
                    kind = "实质条款"
                proof = ",".join(w for w in PROOF if w in body)
                rows.append({"符号": sym, "位置": loc, "类型": kind,
                             "条款原文": body[:160], "证明材料要求": proof,
                             "响应位置": "", "偏离结论": ""})
    seen, out = set(), []
    for r in rows:
        k = (r["符号"], r["位置"], re.sub(r"\s", "", r["条款原文"]))
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("file")
    ap.add_argument("-o", "--out")
    a = ap.parse_args()
    rows = extract_star(read_input(a.file))
    real = [r for r in rows if r["类型"] == "实质条款"]
    fields = ["符号", "位置", "类型", "条款原文", "证明材料要求",
              "响应位置", "偏离结论"]
    fh = open(a.out, "w", newline="", encoding="utf-8-sig") if a.out \
        else sys.stdout
    w = csv.DictWriter(fh, fieldnames=fields)
    w.writeheader()
    w.writerows(rows)
    if a.out:
        fh.close()
        print(f"★▲ 共{len(rows)}行（实质条款{len(real)}，定义/引用"
              f"{sum(1 for r in rows if r['类型']=='定义/引用')}，"
              f"证明材料总则{sum(1 for r in rows if r['类型']=='证明材料总则')}）"
              f" -> {a.out}；响应位置/偏离结论人工填，条款原文回看原文核错位")
    return 0


if __name__ == "__main__":
    sys.exit(main())
