#!/usr/bin/env python3
"""全量清点护栏: chapters / ★▲ / numbers / attachments / contradictions.

v1.8.0 fixes (round-2 tests): DOCX [[¶N]] coordinates now inventoried
(previously all-zero fake pass on every DOCX); 第X部分/篇/卷 chapter
forms recognized (陕西磋商 0 chapters); zero chapters exits 2 (guard
blind, manual chapter check required) instead of silent pass; TOC
chapter titles reconciled against body headings; heading repeated on
>5 pages flagged as running header; ★▲ truncation stated; year/clause
number noise filtered.
Usage: check_inventory.py EXTRACTED.txt [--report REPORT.md] [-o out.md]
Exit 2: --report chapter uncited, or 0 chapters recognized.
"""
import argparse
import re
import sys
from collections import Counter
from pathlib import Path
from _guard import read_input

MARKER = re.compile(r"\[\[(p\.(\d+)|¶(\d+)|L(\d+)|表:[^\]]+)\]\]")
CHAP_WORD = r"(?:章|部分|篇|卷)"
CHAPTER_ANY = re.compile(rf"第([一二三四五六七八九十\d]+){CHAP_WORD}\s*([^\n。．.]{{2,30}})")
HEADING = re.compile(
    rf"^第([一二三四五六七八九十\d]+)({CHAP_WORD})\s*"
    rf"([^\s，。；：、“”《》]{{2,20}})(?:（[^）]{{0,15}}）)?\s*$")
NUM = re.compile(
    r"(\d+(?:\.\d+)?\s*(?:万元|亿元|元|%|‰|个?工作日|日历天|天|个月|"
    r"分钟|小时|分|份|项|米|平方米|㎡))")
ATTACH = re.compile(r"(详见附件[^\s，。；]*|附件[一二三四五六七八九十\d]+[^\s，。；]*)")
CONTRA = [re.compile(r"以[^，。；]{2,20}为准"),
          re.compile(r"(?:副本|正本)[^，。；]{0,10}[一二三四五六七八九十\d]+份"),
          re.compile(r"\d+\s*(?:个?工作日|天)内(?:签订|签署|提交|答复)")]


def units_of(text):
    """Return (unit_label, {int: text}). Mixed coordinate systems:
    keep first-seen label's units, later other-label units get offset
    keys instead of overwriting (round27). Round30 D: a line carrying
    several markers is split at each marker, never silently merged
    into the first coordinate."""
    label, units, cur, buf = None, {}, None, []
    def flush():
        if cur is not None:
            units[cur] = units.get(cur, "") + ("\n" if cur in units else "") + "\n".join(buf)
    for line in text.splitlines():
        parts = MARKER.split(line)
        # split groups: text, full, pnum, paranum, Lnum, text, ...
        if len(parts) == 1:
            buf.append(line); continue
        # round33: a chapter heading immediately before a coordinate
        # marker on the same line ("第一章 总则 [[p.2]]") belongs to
        # the marked unit, not the previous one -- otherwise the
        # chapter span starts a page early and the previous chapter
        # absorbs the heading.  Only the heading itself moves; any
        # preceding prose stays with the previous unit.
        pending_heading = None
        pre = parts[0].strip()
        if pre:
            hm = HEADING.match(pre.strip("|").strip())
            if hm:
                pending_heading, pre = pre, ""
            else:
                hm = re.search(
                    rf"(?<=[。；;])\s*(第[一二三四五六七八九十\d]+{CHAP_WORD}"
                    rf"\s*[^\s，。；：、“”《》]{{2,20}})\s*$", pre)
                if hm and HEADING.match(hm.group(1).strip()):
                    pending_heading = hm.group(1).strip()
                    pre = pre[:hm.start()].strip()
            if pre:
                buf.append(pre)
        for i in range(1, len(parts), 5):
            _full, _p, _para, _l = parts[i:i+4]
            seg = parts[i+4] if i + 4 < len(parts) else ""
            if pending_heading is not None and (_p or _para or _l):
                seg = pending_heading + ("\n" + seg.strip()
                                         if seg.strip() else "")
                pending_heading = None
            # same shape inside a segment: "[[p.1]] 前言。第二章 资格
            # [[p.2]]" -- trailing heading moves to the next unit.
            if (_p or _para or _l) and any(
                    parts[j + 1] or parts[j + 2] or parts[j + 3]
                    for j in range(i + 5, len(parts), 5)):
                s = seg.strip()
                hm = HEADING.match(s.strip("|").strip())
                if hm:
                    pending_heading, seg = s, ""
                else:
                    hm = re.search(
                        rf"(?<=[。；;\n])\s*(第[一二三四五六七八九十\d]+"
                        rf"{CHAP_WORD}\s*[^\s，。；：、“”《》]{{2,20}})\s*$", s)
                    if hm and HEADING.match(hm.group(1).strip()):
                        pending_heading = hm.group(1).strip()
                        seg = s[:hm.start()].strip()
            if _p: _lab, num = "p.", int(_p)
            elif _para: _lab, num = "¶", int(_para)
            elif _l: _lab, num = "L", int(_l)
            else: _lab, num = None, None  # 表: marker, no coordinate
            if num is None:
                if seg.strip(): buf.append(seg.strip())
                continue
            if label is None: label = _lab
            elif _lab != label:
                num += 1000000
                while num in units or num == cur: num += 1  # r32D 坐标碰撞不静默合并
            flush(); cur, buf = num, [seg.strip()]
        if pending_heading is not None:
            buf.append(pending_heading)  # no coordinate marker consumed it
    flush()
    return label or "p.", units

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("file")
    ap.add_argument("--report")
    ap.add_argument("-o", "--out")
    args = ap.parse_args()
    text = read_input(args.file)
    label, units = units_of(text)
    maxu = max(units) if units else 0
    unit_name = {"p.": "页", "¶": "段", "L": "行"}[label]
    out = [f"# 清点清单 {args.file}（{maxu} {unit_name}，{len(text)} 字）", ""]
    if not units:
        out.append("⚠️ 无 p./¶/L 坐标标记，清点护栏失效，须人工逐章核")
        print("\n".join(out))
        print("INVENTORY BLIND: no location markers", file=sys.stderr)
        return 2

    # TOC page/unit: lists >=3 chapters
    toc_unit, toc_titles = None, []
    for u in sorted(units):
        if "目" in units[u] and "录" in units[u] and \
                len(CHAPTER_ANY.findall(units[u])) >= 3:
            toc_unit = u
            toc_titles = [f"第{a}{b}" for a, b in
                          re.findall(rf"第([一二三四五六七八九十\d]+)"
                                     rf"({CHAP_WORD})", units[u])]
            break
    chapters, occurrences = {}, Counter()
    occ_list = []
    for u in sorted(units):
        if toc_unit is not None and u <= toc_unit:
            continue
        for line in units[u].splitlines():
            m = HEADING.match(line.strip().strip("|").strip())
            if m:
                key = f"第{m.group(1)}{m.group(2)} {m.group(3).strip()}"
                occ_list.append((key, u))
                occurrences[key] += 1
    # DOCX TOC: >=3 chapter headings clustered within 15 paragraphs are
    # table-of-contents entries, not chapter starts; drop those firsts.
    if label in ("¶", "L") and len(occ_list) >= 3:
        starts = [u for _, u in occ_list]
        drop = set()
        run = [0]
        for i in range(1, len(occ_list) + 1):
            if i < len(occ_list) and starts[i] - starts[i - 1] <= 2:
                run.append(i)
            else:
                if len(run) >= 3:
                    drop.update(run)
                    break
                run = [i] if i < len(occ_list) else []
        if drop:
            # a heading repeated inside the cluster: later one is body
            last = {}
            for j in sorted(drop):
                last[occ_list[j][0]] = j
            keep = {j for k, j in last.items()
                    if sum(1 for jj in drop if occ_list[jj][0] == k) > 1}
            occ_list = [o for j, o in enumerate(occ_list)
                        if j not in drop or j in keep]
    for key, u in occ_list:
        chapters.setdefault(key, u)
    ordered = sorted(chapters.items(), key=lambda kv: kv[1])
    seen, deduped, dropped = set(), [], 0
    for title, start in ordered:
        if (start, title) in seen:  # round27 同页不同章保留
            dropped += 1
            continue
        seen.add((start, title))
        deduped.append((title, start))
    ordered = deduped
    if dropped:
        out.append(f"（同{unit_name}重复/嵌套章标题已合并 {dropped} 个）")
    for title, c in occurrences.items():
        if c > 5:
            out.append(f"⚠️ 章标题「{title}」出现{c}次（疑页眉逐页重复，"
                       "跨度以首次出现计，须人工核真实章首）")
    # TOC reconciliation
    body_keys = {re.match(rf"(第[一二三四五六七八九十\d]+{CHAP_WORD})",
                          t).group(1) for t in chapters}
    missing_toc = sorted(set(toc_titles) - body_keys)
    if missing_toc:
        out.append(f"⚠️ 目录有、正文未认到章首: {missing_toc}（须人工定位）")
    out.append("## 章节覆盖")
    report = Path(args.report).read_text(encoding="utf-8", errors="replace") \
        if args.report else ""
    if label == "p.":
        cited = set(int(x) for x in re.findall(r"p\.(\d+)", report))
        for a, b in re.findall(r"p\.(\d+)\s*[-—~]\s*p?\.?(\d+)", report):
            if int(b) - int(a) <= 200:
                cited.update(range(int(a), int(b) + 1))
    elif label == "L":
        cited = set(int(x) for x in re.findall(r"(?<![A-Za-z])L(\d+)", report))
        for a, b in re.findall(r"(?<![A-Za-z])L(\d+)\s*[-—~]\s*L?(\d+)", report):
            if int(b) - int(a) <= 2000:
                cited.update(range(int(a), int(b) + 1))
    else:
        cited = set(int(x) for x in re.findall(r"¶(\d+)", report))
    uncited = []
    for i, (title, start) in enumerate(ordered):
        end = max(start, ordered[i + 1][1] - 1) if i + 1 < len(ordered) else maxu
        # round30 D: density over units that actually exist, not the
        # integer interval (sparse/mixed coordinates fabricated spans)
        span = [u for u in units if start <= u <= end]
        hits = [u for u in span if u in cited]
        flag = ""
        if args.report and not hits and end - start >= 0:  # round27 短章也查
            flag = f" ⚠️ 报告未引用本章任何{unit_name}"
            uncited.append(title)
        elif args.report and len(span) >= 10 and \
                len(hits) / len(span) < 0.1:
            flag = " ⚠️ 本章引用密度<10%，疑似整章跳过"
            uncited.append(title)
        out.append(f"- {title}：{label}{start}-{label}{end}"
                   f"（{len(span)} {unit_name}）报告引用 {len(hits)} "
                   f"{unit_name}{flag}")
    if not ordered:
        out.append("⚠️ 0 章节识别：清点护栏对本文件失效（分章形式未认/"
                   "无章标题），须人工逐章列目录核对，不许报护栏通过")
    out.append("")

    out.append("## ★▲ 逐条清点")
    for sym in "★▲":
        occ = []
        for u in sorted(units):
            for line in units[u].splitlines():
                if sym in line and len(line.strip()) > 2:
                    occ.append((u, line.strip()[:120]))
        trunc = f"（仅列前60，共{len(occ)}）" if len(occ) > 60 else ""
        out.append(f"- {sym} 共 {len(occ)} 处{trunc}")
        for u, line in occ[:60]:
            out.append(f"  - {label}{u}: {line}")
    out.append("")

    out.append("## 数字清点（带单位，top 频次）")
    nums = Counter()
    for u in sorted(units):
        for m in NUM.findall(units[u]):
            key = re.sub(r"\s+", "", m)
            if re.fullmatch(r"\d+\.\d+(项|分)", key):  # clause numbers
                continue
            if re.fullmatch(r"(19|20)\d\d分", key):  # clock/year noise
                continue
            nums[key] += 1
    out.append(f"- 不同数字 {len(nums)} 个，总出现 {sum(nums.values())} 次")
    for n, c in nums.most_common(50):
        out.append(f"  - {n} ×{c}")
    out.append("")

    out.append("## 附件指向")
    att = Counter()
    for u in sorted(units):
        for m in ATTACH.findall(units[u]):
            att[m] += 1
    for a, c in att.most_common(30):
        out.append(f"- {a} ×{c}")
    out.append("")

    out.append("## 矛盾点候选（同义规则多处表述，人工并列核对）")
    for pat in CONTRA:
        seen2 = {}
        for u in sorted(units):
            for m in pat.findall(units[u]):
                seen2.setdefault(re.sub(r"\s+", "", m), []).append(u)
        for phrase, us in sorted(seen2.items()):
            out.append(f"- 「{phrase}」{label}"
                       f"{','.join(map(str, us[:8]))}")
    result = "\n".join(out)
    if args.out:
        Path(args.out).write_text(result, encoding="utf-8")
        print(f"inventory -> {args.out}")
    else:
        print(result)
    if uncited:
        print(f"UNCITED CHAPTERS: {uncited}", file=sys.stderr)
        return 2
    if not ordered:
        print("ZERO CHAPTERS: inventory guard blind, manual check required",
              file=sys.stderr)
        return 2
    if missing_toc:
        print(f"TOC CHAPTERS NOT FOUND IN BODY: {missing_toc}",
              file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
