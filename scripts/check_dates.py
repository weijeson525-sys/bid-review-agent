#!/usr/bin/env python3
"""日期核查: extract dates with context, flag expiry/inconsistency risks.

Finds YYYY年M月D日 / YYYY-MM-DD / YYYY/M/D dates in extracted text,
classifies by nearby keywords （有效期/截止/开标/签发/到期/工期）,
and with --deadline flags validity dates that expire before it.
Deterministic aid only; the reviewer still reads context.

Usage: check_dates.py EXTRACTED.txt [--deadline 2027-01-10]
Exit 2 when a flagged risk is found.
"""
import argparse
import re
import sys
from datetime import date
from pathlib import Path

DATE_RE = re.compile(
    r"(20\d{2})\s*[年\-/.]\s*(\d{1,2})\s*[月\-/.]\s*(\d{1,2})\s*日?")
MARKER = re.compile(r"\[\[(p\.\d+|¶\d+|L\d+)\]\]")
KINDS = [
    ("有效期至", ["有效期至", "有效期限", "到期", "届满", "失效"]),
    ("截止/开标", ["投标截止", "递交截止", "开标", "截止时间", "截止日期"]),
    ("签发/落款", ["签发", "发证", "落款", "签署日期", "签订日期"]),
    ("保证金", ["保证金"]),
]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("file")
    ap.add_argument("--deadline", help="投标截止日 YYYY-MM-DD")
    args = ap.parse_args()
    deadline = date.fromisoformat(args.deadline) if args.deadline else None
    risks = 0
    loc = "?"
    prev = []  # 标题常在日期上一行（真实招标实测：投标截止时间标题与日期分行）
    for line in Path(args.file).read_text(encoding="utf-8", errors="replace").splitlines():
        m = MARKER.search(line)
        if m:
            loc = m.group(1)
        for dm in DATE_RE.finditer(line):
            y, mo, d = (int(dm.group(i)) for i in (1, 2, 3))
            try:
                dt = date(y, mo, d)
            except ValueError:
                print(f"RISK 日期不存在 @{loc}: {dm.group(0)} | {line.strip()[:70]}")
                risks += 1
                continue
            ctx = " ".join(prev[-3:] + [line])
            kind = next((k for k, words in KINDS if any(w in ctx for w in words)), "其他")
            flag = ""
            if deadline and kind == "有效期至" and dt < deadline:
                flag = f"  <-- RISK 有效期早于投标截止 {deadline}"
                risks += 1
            print(f"{dt} [{kind}] @{loc}: {line.strip()[:70]}{flag}")
        prev.append(line)
    print(f"risks: {risks}")
    return 2 if risks else 0


if __name__ == "__main__":
    sys.exit(main())
