#!/usr/bin/env python3
"""全量清点护栏: chapters / ★▲ / numbers / attachments / contradictions.

Born from the 2026-12-14 leak audit: two real tenders were "reviewed"
while whole chapters (contract ~145pp, procurement needs 29pp) went
unmentioned, ▲ proof-material items were never listed, and key
numbers (payment ratios, penalty rates, relative deadlines) were
missed. This script inventories what MUST be accounted for:

1. Chapters (第X章 headings + page spans) — with --report, any chapter
   whose page range is never cited in the report is flagged.
2. ★/▲ every occurrence with context (proof-material demands).
3. Numbers with units: money / % / ‰ / days / workdays / minutes / 分.
4. Attachment references (详见附件/附件X) — missing-attachment check.
5. Contradiction patterns: 以…为准 / 副本…份 / …日内签订 (parallel list).

Usage: check_inventory.py EXTRACTED.txt [--report REPORT.md] [-o out.md]
Exit 2 if --report given and some chapter is uncited.
"""
import argparse
import re
import sys
from pathlib import Path
from _guard import read_input

MARKER = re.compile(r"\[\[p\.(\d+)\]\]")
CHAPTER = re.compile(r"第([一二三四五六七八九十\d]+)章\s*([^\n。．.]{2,30})")
# real headings are standalone short lines; cross-references
# (按第七章“投标文件格式”的要求填写…) must not become chapters
HEADING = re.compile(
    r"^第([一二三四五六七八九十\d]+)章\s*([^\s，。；：、“”《》]{2,20})"
    r"(?:（[^）]{0,15}）)?\s*$")
NUM = re.compile(
    r"(\d+(?:\.\d+)?\s*(?:万元|亿元|元|%|‰|个?工作日|日历天|天|个月|年|"
    r"分钟|小时|分|份|项|米|平方米|㎡))")
ATTACH = re.compile(r"(详见附件[^\s，。；]*|附件[一二三四五六七八九十\d]+[^\s，。；]*)")
CONTRA = [re.compile(r"以[^，。；]{2,20}为准"),
          re.compile(r"(?:副本|正本)[^，。；]{0,10}[一二三四五六七八九十\d]+份"),
          re.compile(r"\d+\s*(?:个?工作日|天)内(?:签订|签署|提交|答复)")]


def pages_of(text):
    pages, cur, buf = {}, 0, []
    for line in text.splitlines():
        m = MARKER.search(line)
        if m:
            if cur:
                pages[cur] = "\n".join(buf)
            cur, buf = int(m.group(1)), []
        else:
            buf.append(line)
    if cur:
        pages[cur] = "\n".join(buf)
    return pages


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("file")
    ap.add_argument("--report")
    ap.add_argument("-o", "--out")
    args = ap.parse_args()
    text = read_input(args.file)
    pages = pages_of(text)
    maxp = max(pages) if pages else 0
    out = [f"# 清点清单 {args.file}（{maxp} 页，{len(text)} 字）", ""]

    # 1 chapters: first occurrence page per chapter title (skip TOC page:
    # TOC lists all chapters on one page; take occurrences after it)
    toc_page = None
    for p in sorted(pages):
        if "目" in pages[p] and "录" in pages[p] and \
                len(CHAPTER.findall(pages[p])) >= 3:
            toc_page = p
            break
    chapters = {}
    for p in sorted(pages):
        if toc_page and p <= toc_page:
            continue
        for line in pages[p].splitlines():
            m = HEADING.match(line.strip())
            if m:
                key = f"第{m.group(1)}章 {m.group(2).strip()}"
                chapters.setdefault(key, p)
    ordered = sorted(chapters.items(), key=lambda kv: kv[1])
    # v1.7.0: 嵌套/重复章标题(合同内第一章总则等)会造成p.23-p.22零页跨度;
    # 同页多章只保留首个, 跨度<=0的丢弃并计数
    seen_pages, deduped, dropped = set(), [], 0
    for title, start in ordered:
        if start in seen_pages:
            dropped += 1; continue
        seen_pages.add(start); deduped.append((title, start))
    ordered = deduped
    if dropped: out.append(f"（同页重复/嵌套章标题已合并 {dropped} 个）")
    out.append("## 章节覆盖")
    report = Path(args.report).read_text(encoding="utf-8",
                                         errors="replace") \
        if args.report else ""
    cited = set(int(x) for x in re.findall(r"p\.(\d+)", report))
    uncited = []
    for i, (title, start) in enumerate(ordered):
        end = ordered[i + 1][1] - 1 if i + 1 < len(ordered) else maxp
        span = range(start, end + 1)
        hits = [p for p in span if p in cited]
        flag = ""
        if args.report and not hits and end - start >= 2:
            flag = " ⚠️ 报告未引用本章任何页"
            uncited.append(title)
        elif args.report and end - start + 1 >= 10 and \
                len(hits) / (end - start + 1) < 0.1:
            flag = " ⚠️ 本章引用密度<10%，疑似整章跳过"
            uncited.append(title)
        out.append(f"- {title}：p.{start}-p.{end}（{end-start+1} 页）"
                   f"报告引用 {len(hits)} 页{flag}")
    out.append("")

    # 2 star/triangle
    out.append("## ★▲ 逐条清点")
    for sym in "★▲":
        occ = []
        for p in sorted(pages):
            for line in pages[p].splitlines():
                if sym in line and len(line.strip()) > 2:
                    occ.append((p, line.strip()[:120]))
        out.append(f"- {sym} 共 {len(occ)} 处")
        for p, line in occ[:60]:
            out.append(f"  - p.{p}: {line}")
    out.append("")

    # 3 numbers
    out.append("## 数字清点（带单位，top 频次）")
    from collections import Counter
    nums = Counter()
    for p in sorted(pages):
        for m in NUM.findall(pages[p]):
            nums[re.sub(r"\s+", "", m)] += 1
    out.append(f"- 不同数字 {len(nums)} 个，总出现 {sum(nums.values())} 次")
    for n, c in nums.most_common(50):
        out.append(f"  - {n} ×{c}")
    out.append("")

    # 4 attachments
    out.append("## 附件指向")
    att = Counter()
    for p in sorted(pages):
        for m in ATTACH.findall(pages[p]):
            att[m] += 1
    for a, c in att.most_common(30):
        out.append(f"- {a} ×{c}")
    out.append("")

    # 5 contradictions
    out.append("## 矛盾点候选（同义规则多处表述，人工并列核对）")
    for pat in CONTRA:
        seen = {}
        for p in sorted(pages):
            for m in pat.findall(pages[p]):
                seen.setdefault(re.sub(r"\s+", "", m), []).append(p)
        for phrase, ps in sorted(seen.items()):
            out.append(f"- 「{phrase}」p.{','.join(map(str, ps[:8]))}")
    result = "\n".join(out)
    if args.out:
        Path(args.out).write_text(result, encoding="utf-8")
        print(f"inventory -> {args.out}")
    else:
        print(result)
    if uncited:
        print(f"UNCITED CHAPTERS: {uncited}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
