#!/usr/bin/env python3
"""日期核查: extract dates with context, flag expiry/inconsistency risks.

Finds YYYY年M月D日 / YYYY-MM-DD / YYYY/M/D dates in extracted text,
classifies by nearby keywords （有效期/截止/开标/签发/到期/工期）,
and with --deadline flags validity dates that expire before it.
Deterministic aid only; the reviewer still reads context.

Usage: check_dates.py EXTRACTED.txt [--deadline 2027-01-10] [--since 2022-01-01]
v1.8.0: --since flags 合同签订 dates before the qualification window;
survey/踏勘 dates after deadline flagged (time-travel evidence).
Exit 2 when a flagged risk is found.
"""
import argparse
import re
import sys
from datetime import date
from pathlib import Path
from _guard import read_input

# (?<![\w-]) 排除招标编号里的 2026-6-01 这类编号片段被误读成日期
DATE_RE = re.compile(
    r"(?<![0-9A-Za-z_-])(20\d{2})\s*[年\-/.]\s*(\d{1,2})\s*[月\-/.]\s*(\d{1,2})\s*日?(?![\d\-/.])")
MARKER = re.compile(r"\[\[(p\.\d+|¶\d+|L\d+)\]\]")
KINDS = [
    ("有效期至", ["有效期至", "有效期限", "有效期", "到期", "届满", "失效"]),
    ("截止/开标", ["投标截止", "递交截止", "开标", "截止时间", "截止日期",
                   "澄清", "提问", "答疑", "异议"]),
    ("签发/落款", ["签发", "发证", "落款", "签署日期", "签订日期"]),
    ("保证金", ["保证金"]),
]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("file")
    ap.add_argument("--deadline", help="投标截止日 YYYY-MM-DD")
    ap.add_argument("--since", help="业绩/资格起始日 YYYY-MM-DD")
    ap.add_argument("--fresh-days", type=int, help="截图/查询日期须在投标截止日前N日内（round33减法安全网）")
    args = ap.parse_args()
    try:
        deadline = date.fromisoformat(args.deadline) if args.deadline else None
        since = date.fromisoformat(args.since) if args.since else None
    except ValueError as e:
        ap.error(f"日期参数不合法（须 YYYY-MM-DD 且真实存在）: {e}")
    risks = 0
    loc = "?"
    # 标题常与日期分行，表格里甚至在日期下一行（真实招标实测：
    # 澄清截止的「投标人要求澄清」在日期行之后），上下文取前后各数行
    lines = read_input(args.file).splitlines()
    for idx, line in enumerate(lines):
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
            ctx = " ".join(lines[max(0, idx - 3):idx + 3])
            # round29: same-line label wins over neighbouring lines (a
            # 有效期 line next to a 截止 line must stay 有效期至); context
            # is only a fallback when the line itself carries no label
            kind = next((k for k, words in KINDS if any(w in line for w in words)),
                        next((k for k, words in KINDS
                              if any(w in ctx for w in words)), "其他"))
            flag = ""
            if deadline and kind == "有效期至" and dt < deadline:
                flag = f"  <-- RISK 有效期早于投标截止 {deadline}"
                risks += 1
            if deadline and dt > deadline and any(
                    w in ctx for w in ("踏勘", "现场勘查")):
                flag += f"  <-- RISK 调查/踏勘日期晚于投标截止 {deadline}"
                risks += 1
            if deadline and args.fresh_days is not None and any(
                    w in ctx for w in ("截图", "查询", "检索")) and (
                    dt < deadline.fromordinal(deadline.toordinal() - args.fresh_days)
                    or dt > deadline):
                flag += f"  <-- RISK 截图/查询日期不在截止前{args.fresh_days}日窗口内（截止 {deadline}）"
                risks += 1
            if since and dt < since and "合同签订" in line:
                flag += f"  <-- RISK 合同签订早于资格起始 {since}"
                risks += 1
            print(f"{dt} [{kind}] @{loc}: {line.strip()[:70]}{flag}")
    print(f"risks: {risks}")
    return 2 if risks else 0


if __name__ == "__main__":
    sys.exit(main())
