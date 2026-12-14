#!/usr/bin/env python3
"""漏项目录比对: required sections vs bid headings + empty sections.
Usage: check_outline.py REQUIRED.txt BID_EXTRACTED.txt
REQUIRED: one required section name per line. Exit 2 on missing/empty."""
import re, sys
from pathlib import Path
def main():
    if len(sys.argv)<2 or sys.argv[1] in ('-h','--help'):
        print(__doc__); return 0 if len(sys.argv)>1 else 1
    req=[l.strip() for l in Path(sys.argv[1]).read_text(encoding='utf-8').splitlines() if l.strip()]
    bid=Path(sys.argv[2]).read_text(encoding='utf-8',errors='replace')
    lines=bid.splitlines(); bad=0
    for r in req:
        idx=[i for i,l in enumerate(lines) if r in l]
        if not idx:
            print(f"MISSING 目录缺项: {r}"); bad+=1; continue
        i=idx[0]; body=''.join(lines[i:i+6]).replace(r,'',1)
        body=re.sub(r'\[\[[^\]]+\]\]','',body).strip()
        if len(body)<20:
            print(f"EMPTY 有标题无内容: {r}"); bad+=1
        else:
            print(f"OK {r}")
    print(f"missing/empty: {bad}/{len(req)}")
    return 2 if bad else 0
if __name__=='__main__': sys.exit(main())
