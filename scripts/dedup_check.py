#!/usr/bin/env python3
"""标书查重自查: paragraph-level similarity between two extracted texts.

Clean-room implementation of the paid tools' 两两比对查重 feature:
character 5-gram shingles + Jaccard, reports paragraph pairs above
threshold with locations. Self-check only; not a plagiarism verdict.

Usage: dedup_check.py A.txt B.txt [--threshold 0.5]
Exit 2 when any pair is at/above threshold.
"""
import argparse
import re
import sys
from pathlib import Path

MARKER = re.compile(r"\[\[(p\.\d+|¶\d+|L\d+)\]\]")


def paragraphs(text: str) -> list[tuple[str, str]]:
    out, loc = [], "?"
    for line in text.splitlines():
        m = MARKER.search(line)
        if m:
            loc = m.group(1)
            line = MARKER.sub("", line)
        s = re.sub(r"\s+", "", line)
        if len(s) >= 30:
            out.append((loc, s))
    return out


def shingles(s: str, n: int = 5) -> set[str]:
    return {s[i:i + n] for i in range(len(s) - n + 1)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("--threshold", type=float, default=0.5)
    args = ap.parse_args()
    pa = paragraphs(Path(args.a).read_text(encoding="utf-8", errors="replace"))
    pb = paragraphs(Path(args.b).read_text(encoding="utf-8", errors="replace"))
    sb = [(loc, s, shingles(s)) for loc, s in pb]
    found = 0
    for loc_a, text_a in pa:
        sh_a = shingles(text_a)
        for loc_b, text_b, sh_b in sb:
            union = sh_a | sh_b
            if not union:
                continue
            sim = len(sh_a & sh_b) / len(union)
            if sim >= args.threshold:
                found += 1
                print(f"{sim:.0%}  A@{loc_a} ~ B@{loc_b}  {text_a[:60]}...")
    print(f"{found} similar paragraph pairs >= {args.threshold:.0%} "
          f"(A {len(pa)} paras, B {len(pb)} paras)")
    return 2 if found else 0


if __name__ == "__main__":
    sys.exit(main())
