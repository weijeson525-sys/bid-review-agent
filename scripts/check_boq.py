#!/usr/bin/env python3
"""工程量清单清标: CSV columns 名称,数量,单价,合价[,限价]
Checks 合价=数量x单价、零/负价、超限价。Usage: check_boq.py BOQ.csv  Exit 2 on issues."""
import csv, sys
def main():
    if len(sys.argv)<2 or sys.argv[1] in ('-h','--help'):
        print(__doc__); return 0 if len(sys.argv)>1 else 1
    rows=list(csv.DictReader(open(sys.argv[1],encoding='utf-8-sig'))); bad=0; total=0.0
    for r in rows:
        name=r.get('名称','?')
        try: qty,price,amt=float(r['数量']),float(r['单价']),float(r['合价'])
        except Exception: print(f"BAD 行数据不可解析: {r}"); bad+=1; continue
        total+=amt
        if price<=0: print(f"RISK 零/负价: {name} 单价 {price}"); bad+=1
        if abs(qty*price-amt)>0.01: print(f"RISK 合价不符: {name} {qty}x{price}={qty*price:.2f} != {amt}"); bad+=1
        lim=r.get('限价')
        if lim and price>float(lim): print(f"RISK 超限价: {name} 单价 {price} > 限价 {lim}"); bad+=1
    print(f"rows {len(rows)} total {total:,.2f} issues {bad}")
    return 2 if bad else 0
if __name__=='__main__': sys.exit(main())
