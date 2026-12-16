#!/usr/bin/env python3
"""漏项目录比对 v1.7.0 anti-TOC-gaming: 目录页/目录行出现不算正文；
仅目录有判MISSING，有正文标题无内容判EMPTY，任一正文出现有内容判OK。
(旧版取首次出现: EMPTY误报6/7且目录糊弄可过关, 2026-12-14埋雷实测)
Usage: check_outline.py REQUIRED.txt BID_EXTRACTED.txt  Exit 2 on bad."""
import re, sys
from _guard import read_input
TOC_LINE = re.compile(r"(\.{3,}|…{2,}|·{3,})\s*\d*\s*$|\s\d{1,4}\s*$")
def main():
    if len(sys.argv) < 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__); return 0 if len(sys.argv) > 1 else 1
    if len(sys.argv) < 3:
        print("用法: check_outline.py REQUIRED.txt BID_EXTRACTED.txt", file=sys.stderr); return 1
    req = [l.strip() for l in read_input(sys.argv[1], 1).splitlines() if l.strip()]
    lines = read_input(sys.argv[2]).splitlines()
    toc_pages, cur, page_of = set(), None, []
    for l in lines:
        m = re.search(r"\[\[p\.(\d+)\]\]", l)
        if m: cur = int(m.group(1))
        page_of.append(cur)
        if re.sub(r"\s", "", l) in ("目录", "目次") and cur: toc_pages.add(cur)
    bad = 0
    for r in req:
        occ = [i for i, l in enumerate(lines) if r in l]
        # round29: "本文件不含资格证明章节" is a negation mention, not a heading
        neg = re.compile(r"(?:不含|未含|缺少|缺失|没有|无|不是|并非)[^。；]{0,8}" + re.escape(r)
                         + r"|" + re.escape(r) + r"[^。；]{0,10}(?:仅为|只是)[^。；]{0,10}说明")
        # round31 D: a body mention inside a sentence is not a heading;
        # heading = short line or line starting (after numbering) with r
        def _is_heading(l):
            t = l.strip()
            t2 = re.sub(r"^(?:第[一二三四五六七八九十\d]+[章节部分]|[一二三四五六七八九十]+、|\d+(?:\.\d+)*[.、]?\s*)", "", t)
            return t2.startswith(r) or len(t) <= len(r) + 6
        body_occ = [i for i in occ if page_of[i] not in toc_pages and not neg.search(lines[i])
                    and _is_heading(lines[i])
                    and not (TOC_LINE.search(lines[i].strip()) and len(lines[i].strip()) < len(r) + 12)]
        if not occ:
            print(f"MISSING 目录缺项: {r}"); bad += 1; continue
        if not body_occ:
            print(f"MISSING 仅目录有、正文缺失: {r}"); bad += 1; continue
        ok = False
        for i in body_occ:
            # body stops at next required heading (empty section followed
            # by next chapter must not borrow its content)
            seg = []
            for l in lines[i+1:i+40]:
                if any(r2 in l for r2 in req if r2 != r) and len(l.strip()) < 40:
                    break
                seg.append(l)
            body = "".join(seg)
            body = re.sub(r"\[\[[^\]]+\]\]", "", body)
            for r2 in req: body = body.replace(r2, "")
            if len(re.sub(r"\s", "", body)) >= 20: ok = True; break
        print(f"{'OK' if ok else 'EMPTY 有标题无内容:'} {r}" if ok else f"EMPTY 有标题无内容: {r}")
        if not ok: bad += 1
    print(f"missing/empty: {bad}/{len(req)}")
    return 2 if bad else 0
if __name__ == "__main__": sys.exit(main())
