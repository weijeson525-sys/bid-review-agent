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
RULE = re.compile(r"[★▲]号?(须|应当|应|需)(提供|附|提交)|带[★▲].{0,12}(提供|证明)")


def extract_star(text):
    rows, loc, lines = [], "?", []
    for ln in text.splitlines():
        # round30 D: split at every location marker on the line
        parts = MARKER.split(ln)
        if len(parts) == 1:
            if ln.strip():
                lines.append((loc, ln.strip()))
            continue
        if parts[0].strip():
            lines.append((loc, parts[0].strip()))
        for i in range(1, len(parts), 2):
            loc = parts[i]
            seg = parts[i + 1] if i + 1 < len(parts) else ""
            if seg.strip():
                lines.append((loc, seg.strip()))
    for i, (loc, ln) in enumerate(lines):
        # round30 D: slice at every ★▲ so clauses never swallow each other
        marks = [(m.start(), m.group()) for m in re.finditer(r"[★▲]", ln)]
        for mi, (pos, sym) in enumerate(marks):
            end = marks[mi + 1][0] if mi + 1 < len(marks) else len(ln)
            body = ln[pos + 1:end].strip(" ：:、，,|")
            if i + 1 < len(lines) and len(body) < 30 and \
                    not body.endswith(("。", "；", "：", ":")):
                nxt = lines[i + 1][1].strip()
                # continuation only: no independent sentence of its own
                if nxt and "▲" not in nxt and "★" not in nxt \
                        and len(nxt) < 60 and "。" not in nxt \
                        and not re.match(r"^\d+[、.．]", nxt):
                    body = body + nxt
            substantive = bool(re.search(
                r"\d+\s*(个月|天|年|%|万元|元)|须|应|不得|必须", body))
            if (DEFN.search(ln) and not substantive) or len(body) < 4:
                kind = "定义/引用"
            elif RULE.search(sym + body):
                kind = "证明材料总则"
            else:
                kind = "实质条款"
            proof = ",".join(w for w in PROOF if w in body)
            rows.append({"符号": sym, "位置": loc, "类型": kind,
                         "条款原文": body, "_full": body,  # round31 D: full text
                         "证明材料要求": proof,
                         "响应位置": "", "偏离结论": ""})
    seen, out = set(), []
    for r in rows:
        # round30 D: dedupe on full text, not the 160-char display cut
        k = (r["符号"], r["位置"], re.sub(r"\s", "", r.pop("_full")))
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
