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

Usage: check_coverage.py hits.json REPORT.md [MORE.md ...] [--legacy]
       [--categories 废标判决,资格门槛]   # only gate these categories
"""
import json
import sys
from pathlib import Path

DISPOSITION = ["已拆", "已核", "不适用", "未找到", "红线", "材料", "合同",
               "评分", "日期", "金额", "风险", "矛盾", "人工", "通过",
               "未通过", "缺失", "附件", "签章", "资格"]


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
                if h["keyword"] in ln and h["location"] in ln:
                    ok = True
                    break
            if ok:
                continue
        uncovered.append(h)
    total = len(hits)
    print(f"covered {total - len(uncovered)}/{total}"
          + (" (legacy)" if legacy else ""))
    for h in uncovered[:200]:
        print(f"UNCOVERED {h['id']} [{h['category']}] {h['keyword']} "
              f"@ {h['location']}: {h['text'][:80]}")
    if len(uncovered) > 200:
        print(f"... and {len(uncovered) - 200} more uncovered")
    return 2 if uncovered else 0


if __name__ == "__main__":
    sys.exit(main())
