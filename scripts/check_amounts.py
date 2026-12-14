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
            window = "\n".join(lines[max(0, idx-2):idx+3])
            nums = [(float(n.replace(",", "")) * (10000 if u == "万元" else 1))
                    for n, u in NUM_RE.findall(window)]
            status = ""
            if nums and all(abs(n - upper) > 0.01 for n in nums):
                status = f"  <-- RISK 大小写不一致 小写={nums}"
                risks += 1
            print(f"大写 {um.group(0)} = {upper:,.2f} @{loc}{status}")
    print(f"risks: {risks}")
    return 2 if risks else 0


if __name__ == "__main__":
    sys.exit(main())
