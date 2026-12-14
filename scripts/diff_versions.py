#!/usr/bin/env python3
"""多版本比对留痕: paragraph diff between two extracted bid versions.

Usage: diff_versions.py OLD.txt NEW.txt
Prints added / removed / changed paragraphs (by exact-text set diff
plus a similarity pass for edited paragraphs).
"""
import difflib
import re
import sys
from pathlib import Path
from _guard import read_input

MARKER = re.compile(r"\[\[(p\.\d+|¶\d+|L\d+)\]\]")


def paragraphs(text: str) -> list[tuple[str, str]]:
    out, loc = [], "?"
    for line in text.splitlines():
        m = MARKER.search(line)
        if m:
            loc = m.group(1)
            line = MARKER.sub("", line)
        s = line.strip()
        # Short quote/number lines （报价100万） are exactly what version
        # diff must not drop (audit recall group).
        if len(s) >= 10 or (len(s) >= 4 and re.search(
                r"\d.*(万元|元|天|%|分)|报价|总价", s)):
            out.append((loc, s))
    return out


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 1
    old = paragraphs(read_input(sys.argv[1]))
    new = paragraphs(read_input(sys.argv[2]))
    old_texts = [t for _, t in old]
    new_texts = [t for _, t in new]
    sm = difflib.SequenceMatcher(a=old_texts, b=new_texts, autojunk=False)
    added = removed = changed = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        if tag == "replace":
            for k in range(max(i2 - i1, j2 - j1)):
                o = old[i1 + k] if i1 + k < i2 else None
                n = new[j1 + k] if j1 + k < j2 else None
                if o and n:
                    changed += 1
                    print(f"改 @{o[0]}->{n[0]}\n  旧: {o[1][:80]}\n  新: {n[1][:80]}")
                elif o:
                    removed += 1
                    print(f"删 @{o[0]}: {o[1][:80]}")
                elif n:
                    added += 1
                    print(f"增 @{n[0]}: {n[1][:80]}")
        elif tag == "delete":
            for loc, t in old[i1:i2]:
                removed += 1
                print(f"删 @{loc}: {t[:80]}")
        elif tag == "insert":
            for loc, t in new[j1:j2]:
                added += 1
                print(f"增 @{loc}: {t[:80]}")
    print(f"新增 {added} / 删除 {removed} / 修改 {changed} 段")
    return 0


if __name__ == "__main__":
    sys.exit(main())
