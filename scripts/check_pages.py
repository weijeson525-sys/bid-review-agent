#!/usr/bin/env python3
"""空白/缺页检测: pages with near-zero text in extracted bid.
Usage: check_pages.py EXTRACTED.txt [--min-chars 20]  Exit 2 on blank pages."""
import argparse, re, sys
from pathlib import Path
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("file"); ap.add_argument("--min-chars",type=int,default=20)
    a=ap.parse_args(); text=Path(a.file).read_text(encoding='utf-8',errors='replace')
    parts=re.split(r"\[\[(p\.\d+)\]\]",text); blank=[]
    for i in range(1,len(parts)-1,2):
        body=re.sub(r"\s+","",parts[i+1])
        if len(body)<a.min_chars: blank.append((parts[i],len(body)))
    for loc,n in blank: print(f"BLANK {loc}: 仅 {n} 字（空白页/扫描页/缺页，人工确认）")
    print(f"blank pages: {len(blank)}"); return 2 if blank else 0
if __name__=='__main__': sys.exit(main())
