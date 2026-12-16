#!/usr/bin/env python3
"""标书查重自查: paragraph-level similarity between two extracted texts.

Clean-room implementation of the paid tools' 两两比对查重 feature:
character 3-gram shingles + Jaccard/containment (v1.7.0: 5-gram对中文改写全盲, 改写段相似度<10%), reports paragraph pairs above
threshold with locations. Self-check only; not a plagiarism verdict.

Usage: dedup_check.py A.txt B.txt [--threshold 0.5]
Exit 2 when any pair is at/above threshold.
"""
import argparse
import math
import re
import sys
from pathlib import Path
from _guard import read_input

MARKER = re.compile(r"\[\[(p\.\d+|¶\d+|L\d+)\]\]")


def paragraphs(text: str) -> list[tuple[str, str]]:
    """Join wrapped lines into paragraphs (blank-line / marker
    separated) so identical text broken across short physical lines
    is still compared (audit recall group)."""
    out, loc, buf, buf_loc = [], "?", [], "?"
    def flush():
        s = "".join(buf)
        if len(s) >= 20 or (len(s) >= 8 and re.search(r'不得|禁止|无效|否决|废标|转包|分包|资格', s)):  # r32D 短红线段不丢
            out.append((buf_loc, s))
        buf.clear()
    for line in text.splitlines():
        # round30 D: split at every marker, keep segment locations
        _parts = MARKER.split(line)
        if len(_parts) > 1:
            if _parts[0].strip():
                if not buf: buf_loc = loc
                buf.append(re.sub(r"\s+", "", _parts[0]))
            for _i in range(1, len(_parts), 2):
                flush(); loc = _parts[_i]; buf_loc = loc
                _seg = re.sub(r"\s+", "", _parts[_i + 1])
                if _seg: buf.append(_seg)
            continue
        s = re.sub(r"\s+", "", line)
        if not s:
            flush()
            continue
        if not buf:
            buf_loc = loc
        buf.append(s)
        if s.endswith(("。", "；", ";")) and len("".join(buf)) >= 30:
            flush()
    flush()
    return out


def shingles(s: str, n: int = 3) -> set[str]:
    return {s[i:i + n] for i in range(len(s) - n + 1)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--threshold", type=float, default=0.5)
    args = ap.parse_args()
    if not math.isfinite(args.threshold) or not 0 <= args.threshold <= 1:
        ap.error("--threshold 须为[0,1]有限数值")
    pa = paragraphs(read_input(args.a))
    pb = paragraphs(read_input(args.b))
    sb = [(loc, s, shingles(s)) for loc, s in pb]
    found = 0
    for loc_a, text_a in pa:
        sh_a = shingles(text_a)
        for loc_b, text_b, sh_b in sb:
            union = sh_a | sh_b
            if not union:
                continue
            jac = len(sh_a & sh_b) / len(union)
            cont = len(sh_a & sh_b) / max(min(len(sh_a), len(sh_b)), 1)
            sim = max(jac, cont * 0.8)
            if sim >= args.threshold:
                found += 1
                print(f"{sim:.0%}  A@{loc_a} ~ B@{loc_b}  {text_a[:60]}...")
    print(f"{found} similar paragraph pairs >= {args.threshold:.0%} "
          f"(A {len(pa)} paras, B {len(pb)} paras)")
    return 2 if found else 0


if __name__ == "__main__":
    sys.exit(main())
