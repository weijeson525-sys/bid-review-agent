#!/usr/bin/env python3
"""覆盖护栏: every scan hit must be accounted for in the review output.

v1.6.0 anti-gaming (real-file leak audit): the old rule counted a hit
covered if its id appeared anywhere, so appending "H0001 ... H0142"
to an appendix scored 142/142 with zero substantive coverage. Now a
hit is covered only when ONE report line contains the id AND a
disposition (已拆/已核/不适用/未找到/红线/材料/合同/评分/日期/金额/
风险/矛盾/人工) and is at least 20 chars, OR one line contains both
the keyword and its location. Appendix id dumps no longer pass.
Use --legacy for the old rule (not for delivery).
v1.8.0: hits=0 exits 2 (0/0 fake full marks when scan found nothing);
page-range citations p.a-p.b (width<=15) count as location; P0a
（废标判决/资格门槛/实质性标记）must be cleared per-hit, other
categories may be cleared by an explicit summary-declaration line
"汇总处置：<类别> p.a-p.b 已汇总交代，见<表/节>" (range<=40 pages,
named table required - author attestation, spot-checkable);
uncovered alarms summarized by category x location cluster.

Usage: check_coverage.py hits.json REPORT.md [MORE.md ...] [--legacy]
       [--categories 废标判决,资格门槛]   # only gate these categories
"""
import json
import re
import sys
from pathlib import Path

DISPOSITION = ["已拆", "已核", "不适用", "未找到", "红线", "材料", "合同",
               "评分", "日期", "金额", "风险", "矛盾", "人工", "通过",
               "未通过", "缺失", "附件", "签章", "资格", "响应", "部分响应"]


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    legacy = "--legacy" in sys.argv
    cats = None
    for a in sys.argv[1:]:
        if a.startswith("--categories="):
            cats = set(a.split("=", 1)[1].split(","))
    if any(a in ('-h','--help') for a in sys.argv[1:]):
        print(__doc__); return 0
    if len(args) < 2:
        print(__doc__)
        return 1
    for p in args:
        if not Path(p).is_file():
            print(f'文件不存在: {p}', file=sys.stderr); return 2
    data = json.loads(Path(args[0]).read_text(encoding="utf-8"))
    report = "\n".join(
        Path(p).read_text(encoding="utf-8", errors="replace")
        for p in args[1:]
    )
    lines = report.splitlines()
    if not data.get("hits"):
        print("covered 0/0 -- hits为空: 扫描漏检或确无判决词须人工确认，"
              "拒绝0/0假满分", file=sys.stderr)
        return 2
    P0A = {"废标判决", "资格门槛", "实质性标记"}
    summary = []  # (category, lo, hi)
    for ln in lines:
        m = re.search(r"汇总处置[:：]\s*(\S+)\s*p\.(\d+)\s*[-—~]\s*p?\.(\d+)"
                      r"[^\n]*已汇总交代[^\n]*见\S+", ln)
        if m and int(m.group(3)) - int(m.group(2)) <= 40:
            summary.append((m.group(1), int(m.group(2)), int(m.group(3))))
    def loc_page(h):
        m = re.match(r"p\.(\d+)$", h.get("location", ""))
        return int(m.group(1)) if m else None
    def range_cited(ln, page):
        if page is None:
            return False
        for a, b in re.findall(r"p\.(\d+)\s*[-—~]\s*p?\.(\d+)", ln):
            if int(b) - int(a) <= 15 and int(a) <= page <= int(b):
                return True
        return False
    uncovered = []
    hits = [h for h in data["hits"] if cats is None or h["category"] in cats]
    for h in hits:
        if legacy:
            if h["id"] in report:
                continue
            if h["keyword"] in report and h["location"] in report:
                continue
        else:
            ok = False
            for ln in lines:
                if h["id"] in ln and len(ln.strip()) >= 20 and \
                        any(d in ln for d in DISPOSITION):
                    ok = True
                    break
                if h["keyword"] in ln and (h["location"] in ln
                                           or range_cited(ln, loc_page(h))):
                    ok = True
                    break
            if ok:
                continue
            if h["category"] not in P0A:
                pg = loc_page(h)
                if pg is not None and any(
                        c == h["category"] and lo <= pg <= hi
                        for c, lo, hi in summary):
                    continue
        uncovered.append(h)
    total = len(hits)
    print(f"covered {total - len(uncovered)}/{total}"
          + (" (legacy)" if legacy else ""))
    if uncovered:
        from collections import Counter
        clusters = Counter((h["category"], h["location"]) for h in uncovered)
        p0a = sum(1 for h in uncovered if h["category"] in P0A)
        print(f"uncovered clusters （类别x位置）: {len(clusters)} 簇, "
              f"其中P0a逐条必清 {p0a} 条")
        for (cat, loc), c in clusters.most_common(20):
            print(f"  CLUSTER [{cat}] @ {loc}: {c} 条")
    for h in uncovered[:200]:
        print(f"UNCOVERED {h['id']} [{h['category']}] {h['keyword']} "
              f"@ {h['location']}: {h['text'][:80]}")
    if len(uncovered) > 200:
        print(f"... and {len(uncovered) - 200} more uncovered")
    return 2 if uncovered else 0


if __name__ == "__main__":
    sys.exit(main())
