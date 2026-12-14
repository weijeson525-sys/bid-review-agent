#!/usr/bin/env python3
"""退化探针 (v1.13.0, 借鉴 W02 增强器 F150 退化探针 A+B):
A 空/拒答/工具索要型退化: output empty, refusal, or asking for tools
  instead of answering (F151 factual lane on a bid-review prompt
  returned exactly this shape in our 2026-12-14 comparison).
B 重复/计数退化: repeated-line ratio high, or claimed 问题总数/条数
  disagrees with enumerated items (首行冻结).
Degenerate output must never be scored as a review result.
Usage: degenerate_probe.py OUTPUT.txt ; exit 2 when degenerate.
"""
import re
import sys


REFUSAL = ["无法回答", "不能提供", "抱歉，我", "请提供可用的", "工具调用接口",
           "重新启用", "as an ai", "i cannot", "i can't"]


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    text = open(sys.argv[1], encoding="utf-8", errors="replace").read()
    flags = []
    if text and text.count("\ufffd") / len(text) > 0.02:
        flags.append(f"A 乱码率过高({text.count(chr(0xfffd))}/{len(text)}), "
                     "非UTF-8或损坏输出不得当审标结果")
    body = text.strip()
    if len(body) < 50:
        flags.append(f"A 输出过短({len(body)}字), 疑似退化/空答")
    low = body.lower()
    for w in REFUSAL:
        if w in low:
            flags.append(f"A 拒答/索要工具型退化: 含「{w}」")
            break
    lines = [ln.strip() for ln in body.splitlines() if len(ln.strip()) > 10]
    if len(lines) >= 10:
        dup = 1 - len(set(lines)) / len(lines)
        if dup > 0.3:
            flags.append(f"B 重复行占比{dup:.0%}, 疑似复读退化")
    m = re.search(r"(?:问题总数|共发现问题|问题合计)\s*[:：]?\s*(\d+)\s*(?:条|项|个)", body)
    items = len(re.findall(r"(?m)^\s*(?:\d+[.、)]|[-*]\s|问题\s*\d+)", body))
    if m and abs(int(m.group(1)) - items) > 2:
        flags.append(f"B 计数不符: 声称{m.group(1)} 枚举{items} (首行冻结嫌疑)")
    for fl in flags:
        print("DEGENERATE", fl)
    print(f"degenerate_probe flags={len(flags)} chars={len(body)}")
    return 2 if flags else 0


if __name__ == "__main__":
    raise SystemExit(main())
