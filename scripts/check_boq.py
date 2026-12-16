#!/usr/bin/env python3
"""工程量清单清标 v1.7.0: 合计行复算不再误报BAD; 限价口径显式
--limit-type price|amount (默认单价限价, 填错口径静默漏检是实测教训).
CSV: 名称,数量,单价,合价[,限价]  Usage: check_boq.py BOQ.csv  Exit 2."""
import argparse, csv, math, re, sys
def _num(x):
    v = float(str(x).replace(",", ""))
    if not math.isfinite(v):
        raise ValueError(f"非有限数 {x!r}")
    return v
from _guard import read_input
def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("file"); ap.add_argument("--limit-type", choices=["price", "amount"], default="price")
    a = ap.parse_args(); read_input(a.file, 10)
    with open(a.file, encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        fields = [f.strip() for f in (reader.fieldnames or [])]
        reader.fieldnames = fields  # round31 D: normalised headers
        rows = list(reader)
    bad = 0; total = 0.0; declared = None; detail = 0
    if len(fields) != len(set(fields)):
        print(f"BAD 重复表头: {fields}"); bad += 1
    missing = [c for c in ("名称", "数量", "单价", "合价") if c not in fields]
    if missing:
        print(f"BAD 缺失必需列: {missing} 表头={fields}")
        return 2  # round31 D: short-circuit, rows cannot be parsed
    for r in rows:
        name = (r.get("名称") or "?").strip()
        if re.fullmatch(r"(?:工程)?(?:合计|总计|总价|投标总价|报价合计)"
                        r"(?:金额)?[:：]?", name):  # 总价措施项目费 is a detail
            try: declared = _num(r.get("合价", ""))
            except Exception: print(f"BAD 合计行金额不可解析: {r}"); bad += 1
            continue
        try:
            qty = _num(r["数量"]); price = _num(r["单价"])
            amt = _num(r["合价"])
        except Exception:
            print(f"BAD 行数据不可解析: {name} {r}"); bad += 1; continue
        total += amt; detail += 1
        if price <= 0: print(f"RISK 零/负价: {name} 单价 {price}"); bad += 1
        if qty <= 0: print(f"RISK 零/负量: {name} 数量 {qty}"); bad += 1
        if abs(qty * price - amt) > 0.01:
            print(f"RISK 合价不符: {name} {qty}x{price}={qty*price:.2f} != {amt}"); bad += 1
        lim = r.get("限价")
        if lim not in (None, ""):
            try: limv = _num(lim)
            except Exception: print(f"BAD 限价不可解析: {name} {lim}"); bad += 1; continue
            cmpv = price if a.limit_type == "price" else amt
            if cmpv > limv: print(f"RISK 超限价({a.limit_type}): {name} {cmpv} > 限价 {limv}"); bad += 1
    if declared is not None and abs(declared - total) > 0.01:
        print(f"RISK 合计行不符: 分项和 {total:,.2f} != 合计行 {declared:,.2f}"); bad += 1
    if detail == 0:
        print("BAD 无有效明细行（空清单/仅合计行），拒绝报平安"); bad += 1
    print(f"rows {len(rows)} total {total:,.2f} declared {declared} issues {bad}")
    return 2 if bad else 0
if __name__ == "__main__": sys.exit(main())
