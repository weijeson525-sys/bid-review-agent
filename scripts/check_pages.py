#!/usr/bin/env python3
"""空白/缺页检测: pages with near-zero text in extracted bid.
Usage: check_pages.py EXTRACTED.txt [--min-chars 20]  Exit 2 on blank pages."""
import argparse, re, sys
from pathlib import Path
from _guard import read_input
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("file"); ap.add_argument("--min-chars",type=int,default=20)
    a=ap.parse_args()
    if a.min_chars < 1: ap.error("--min-chars 须 >=1（0/负数会关闭空白页检测）")
    text=read_input(a.file)
    parts=re.split(r"\[\[(p\.\d+)\]\]",text); blank=[]
    if len(parts)<3:
        print("无 [[p.N]] 页码标记（DOCX¶坐标或未抽取），空白页未核，拒绝报平安",file=sys.stderr); return 2
    # v1.8.0: running footer/header lines repeated on >=5 pages do not
    # count as content (dark-bid blank page with only footer passed)
    from collections import Counter
    line_pages=Counter()
    pages=[]
    for i in range(1,len(parts)-1,2):
        ls=[re.sub(r"\s+","",l) for l in parts[i+1].splitlines() if l.strip()]
        pages.append((parts[i],ls))
        for l in set(ls): line_pages[re.sub(r"\d+","#",l)]+=1
    repeated={l for l,c in line_pages.items() if c>=5 and len(l)<80}
    for loc,ls in pages:
        body="".join(l for l in ls if re.sub(r"\d+","#",l) not in repeated)
        # page-number-only footer variants: strip trailing digits match
        if len(body)>=a.min_chars and len(body)<80:
            stripped=re.sub(r"第\d+页|\d+$","",body)
            if any(re.sub(r"第\d+页|\d+$","",r)==stripped for r in repeated):
                body=stripped if len(stripped)<a.min_chars else body
        if len(body)<a.min_chars: blank.append((loc,len(body)))
    for loc,n in blank: print(f"BLANK {loc}: 仅 {n} 字（空白页/扫描页/缺页，人工确认）")
    # round29: page-number sequence gaps/duplicates = missing pages
    nums=[int(loc[2:]) for loc,_ in pages]; seq=[]
    for prev,cur in zip(nums,nums[1:]):
        if cur!=prev+1: seq.append((prev,cur))
    for prev,cur in seq: print(f"PAGESEQ 页码断档/重复: p.{prev} -> p.{cur}（缺页或抽取丢页，人工确认）")
    print(f"blank pages: {len(blank)}"); return 2 if (blank or seq) else 0
if __name__=='__main__': sys.exit(main())
