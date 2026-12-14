#!/usr/bin/env python3
"""模板残留/暗标净化巡检: placeholders, leftover marks, forbidden terms.
Usage: scan_residue.py EXTRACTED.txt [--forbid 公司名,人名,旧项目名]
Exit 2 on any hit."""
import argparse, re, sys
from pathlib import Path
# 【…】只报占位语义，排除文号【2011】/引用【技术说明书】（真实招标实测误报）
PATTERNS=[("占位符",r"【[^】]{0,20}(?:待|填|名称|公司|项目|日期|金额|地址|电话|姓名|编号|XXX)[^】]{0,10}】|【】|XXX+|待补|待填|TODO|TBD"),
          ("模板残留",r"删除本行|填写说明|示例|样例"),
          ("联系方式",r"(?<!\d)1[3-9]\d{9}(?!\d)|[\w.]+@[\w.]+\.\w+")]
MARKER=re.compile(r"\[\[(p\.\d+|¶\d+|L\d+)\]\]")
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("file"); ap.add_argument("--forbid",default="")
    a=ap.parse_args(); forb=[x for x in a.forbid.split(",") if x]
    loc="?"; hits=0
    for line in Path(a.file).read_text(encoding='utf-8',errors='replace').splitlines():
        m=MARKER.search(line)
        if m: loc=m.group(1)
        for kind,pat in PATTERNS:
            for mm in re.finditer(pat,line):
                print(f"HIT [{kind}] {mm.group(0)} @{loc}: {line.strip()[:70]}"); hits+=1
        for f in forb:
            if f in line:
                print(f"HIT [暗标禁用词] {f} @{loc}: {line.strip()[:70]}"); hits+=1
    print(f"hits: {hits}"); return 2 if hits else 0
if __name__=='__main__': sys.exit(main())
