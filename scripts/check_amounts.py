#!/usr/bin/env python3
"""金额核查: 大写金额解析 + 与同行小写金额比对。

Parses Chinese uppercase amounts （壹佰万元整） and compares with a
numeric amount on the same line when present. Mismatch = red flag
（大小写不一致是常见废标/澄清点）.

Usage: check_amounts.py EXTRACTED.txt
Exit 2 on any mismatch.
"""
import re
import sys
from pathlib import Path
from _guard import read_input

DIGITS = {"零": 0, "壹": 1, "贰": 2, "叁": 3, "肆": 4, "伍": 5,
          "陆": 6, "柒": 7, "捌": 8, "玖": 9}
SMALL = {"拾": 10, "佰": 100, "仟": 1000}
BIG = {"万": 10**4, "亿": 10**8}
# 首字必须是数字/拾佰仟，排除裸单位「万元/亿元」（真实招标实测误报 70 条）
UPPER_RE = re.compile(r"[零壹贰叁肆伍陆柒捌玖拾佰仟][零壹贰叁肆伍陆柒捌玖拾佰仟万亿]*元(?:[零壹贰叁肆伍陆柒捌玖]角)?(?:[零壹贰叁肆伍陆柒捌玖]分)?整?")
NUM_RE = re.compile(r"(\d[\d,]*\.?\d*)\s*(万元|元)")
MARKER = re.compile(r"\[\[(p\.\d+|¶\d+|L\d+)\]\]")


def parse_upper(s: str) -> float:
    s = s.replace("整", "")
    jiao = fen = 0
    m = re.search(r"([零壹贰叁肆伍陆柒捌玖])角", s)
    if m:
        jiao = DIGITS[m.group(1)] / 10
    m = re.search(r"([零壹贰叁肆伍陆柒捌玖])分", s)
    if m:
        fen = DIGITS[m.group(1)] / 100
    s = s.split("元")[0]
    total, section, number = 0, 0, 0
    for ch in s:
        if ch in DIGITS:
            number = DIGITS[ch]
        elif ch in SMALL:
            section += (number or 1) * SMALL[ch]
            number = 0
        elif ch in BIG:
            section = (section + number) * BIG[ch]
            total += section
            section, number = 0, 0
    return total + section + number + jiao + fen


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] in ("-h", "--help"):
        print(__doc__)
        return 0 if len(sys.argv) == 2 else 1
    risks = 0
    loc = "?"
    lines = read_input(sys.argv[1]).splitlines()
    for idx, line in enumerate(lines):
        m = MARKER.search(line)
        if m:
            loc = m.group(1)
        for um in UPPER_RE.finditer(line):
            upper = parse_upper(um.group(0))
            # v1.7.0: PDF换行会把小写/大写拆到相邻行, 同行比对被击穿
            # (埋雷实测漏检废标级大小写不一致) -> 前后2行窗口内找小写
            lo = max(0, idx - 2)
            window = "\n".join(lines[lo:idx+3])
            upper_pos = sum(len(x) + 1 for x in lines[lo:idx]) + um.start()
            cands = [(abs(m.start() - upper_pos),
                      float(m.group(1).replace(",", ""))
                      * (10000 if m.group(2) == "万元" else 1),
                      bool(re.search(r"(?:小写|报价|总价|金额|合计)[^0-9]{0,8}$",
                                     window[max(0, m.start() - 16):m.start()])))
                     for m in NUM_RE.finditer(window)]
            nums = [n for _, n, _ in cands]
            status = ""
            # Nearest numeric amount pairs with the uppercase one; an
            # unrelated matching amount elsewhere in the window must
            # not mask a mismatch (audit).
            if cands:
                nearest = min(cands)[1]
                # round29: an explicitly labelled amount (小写报价200元) that
                # disagrees cannot be masked by a nearer unlabelled match
                labelled_bad = [n for _, n, lab in cands
                                if lab and abs(n - upper) > 0.01]
                if labelled_bad:
                    nearest = labelled_bad[0]
                if abs(nearest - upper) > 0.01:
                    status = (f"  <-- RISK 大小写不一致 最近小写={nearest:,.2f}"
                              f" 窗口小写={nums}")
                    risks += 1
            print(f"大写 {um.group(0)} = {upper:,.2f} @{loc}{status}")
    print(f"risks: {risks}")
    return 2 if risks else 0


if __name__ == "__main__":
    sys.exit(main())
