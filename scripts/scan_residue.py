#!/usr/bin/env python3
"""模板残留/暗标净化巡检: placeholders, leftover marks, forbidden terms.
Usage: scan_residue.py EXTRACTED.txt [--forbid 公司全称,简称,人名,旧项目名] [--pages 23-31]
v1.8.0: --pages restricts forbidden-term scan to the dark-bid page
range (whole-file scan gave 60/71 false hits on 明标 pages);
feed 简称 and 人员姓名 too, not only full company names.
Exit 2 on any hit."""
import argparse, re, sys
from pathlib import Path
from _guard import read_input
# 【…】只报占位语义，排除文号【2011】/引用【技术说明书】（真实招标实测误报）
PATTERNS=[("占位符",r"【[^】]{0,20}(?:待|填|名称|公司|项目|日期|金额|地址|电话|姓名|编号|XXX)[^】]{0,10}】|【】|XXX+|待补|待填|TODO|TBD"),
          ("模板残留",r"删除本行|填写说明|示例|样例"),
          ("联系方式",r"(?<!\d)1[3-9]\d{9}(?!\d)|[\w.]+@[\w.]+\.\w+|(?<!\d)0\d{2,3}[- ]\d{7,8}(?!\d)|(?<!\d)\(0\d{2,3}\)\d{7,8}(?!\d)")]
MARKER=re.compile(r"\[\[(p\.\d+|¶\d+|L\d+)\]\]")
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("file"); ap.add_argument("--forbid",default=""); ap.add_argument("--pages",default="")
    a=ap.parse_args(); forb=[x for x in a.forbid.split(",") if x]
    loc="?"; hits=0
    prange=None
    if a.pages:
        m=re.fullmatch(r"(\d+)\s*[-—~]\s*(\d+)",a.pages.strip())
        if not m or not (1<=int(m.group(1))<=int(m.group(2))):
            ap.error(f"--pages 范围不合法: {a.pages!r}（须 起<=止，如 23-31；"
                     "倒序范围会关闭全部暗标检查）")
        prange=(int(m.group(1)),int(m.group(2)))
    for line in read_input(a.file).splitlines():
        m=MARKER.search(line)
        if m: loc=m.group(1)
        for kind,pat in PATTERNS:
            for mm in re.finditer(pat,line):
                print(f"HIT [{kind}] {mm.group(0)} @{loc}: {line.strip()[:70]}"); hits+=1
        for f in forb:
            if prange:
                if loc.startswith("p."):
                    try:
                        if not (prange[0]<=int(loc[2:])<=prange[1]): continue
                    except ValueError: pass
                else:
                    pass  # unlocatable: still report, loc shows why
            if f in line:
                print(f"HIT [暗标禁用词] {f} @{loc}: {line.strip()[:70]}"); hits+=1
    print(f"hits: {hits}"); return 2 if hits else 0
if __name__=='__main__': sys.exit(main())
