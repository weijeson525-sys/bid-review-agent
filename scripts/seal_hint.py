#!/usr/bin/env python3
"""疑似无章页提示: render PDF pages, count red pixels (seals are usually red),
cross-check pages whose text demands 盖章/签字. Hint only, never a verdict:
black seals and scanned copies will false-flag; human confirms each page.
Usage: seal_hint.py BID.pdf EXTRACTED.txt [--red-min 200]  Exit 2 on flagged pages."""
import argparse, re, subprocess, sys, tempfile
from pathlib import Path
from _guard import read_input
def red_pixels(ppm: Path) -> int:
    data=ppm.read_bytes(); parts=data.split(None,4)
    # P6 header: magic width height maxval, single whitespace before raster
    idx=0; tokens=[]
    while len(tokens)<4:
        while data[idx:idx+1].isspace(): idx+=1
        if data[idx:idx+1]==b'#':
            while data[idx:idx+1] not in (b'\n',b''): idx+=1
            continue
        start=idx
        while not data[idx:idx+1].isspace(): idx+=1
        tokens.append(data[start:idx])
    idx+=1; raster=data[idx:]; n=0
    for i in range(0,len(raster)-2,3):
        r,g,b=raster[i],raster[i+1],raster[i+2]
        if r>150 and r>g+60 and r>b+60: n+=1
    return n
def main():
    ap=argparse.ArgumentParser(); ap.add_argument("pdf"); ap.add_argument("txt")
    ap.add_argument("--red-min",type=int,default=200); a=ap.parse_args()
    if a.red_min <= 0:
        ap.error("--red-min must be > 0")  # round31 D
    text=read_input(a.txt)
    demand={}
    for m in re.finditer(r"\[\[p\.(\d+)\]\](.*?)(?=\[\[p\.\d+\]\]|\Z)",text,re.S):
        if any(k in m.group(2) for k in ("盖章","签字","签章","公章")):
            demand[int(m.group(1))]=True
    if not re.search(r"\[\[p\.\d+\]\]", text):
        print("抽取文本无 [[p.N]] 页码标记，签章需求无法映射到页，未核（先用 extract_doc 抽取）", file=sys.stderr)
        return 2
    flagged=0
    with tempfile.TemporaryDirectory() as td:
        r=subprocess.run(["pdftoppm","-r","60",a.pdf,f"{td}/pg"],capture_output=True)
        if r.returncode!=0:
            print(f"PDF渲染失败（损坏/加密/不存在）: {a.pdf}",file=sys.stderr); return 2
        pages=sorted(Path(td).glob("pg*.ppm"))
        over=[p for p in demand if p>len(pages)]
        if over:
            print(f"签章需求页{sorted(over)}超出PDF页数{len(pages)}，映射错误未核",file=sys.stderr)
            return 2  # round31 D
        for i,pg in enumerate(pages,1):
            red=red_pixels(pg)
            mark=""
            if i in demand and red<a.red_min:
                mark="  <-- 疑似无章/无签，人工确认"; flagged+=1
            print(f"p.{i} red={red}{' 需签章' if i in demand else ''}{mark}")
    print(f"flagged: {flagged}"); return 2 if flagged else 0
if __name__=='__main__': sys.exit(main())
