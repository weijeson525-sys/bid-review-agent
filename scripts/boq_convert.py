#!/usr/bin/env python3
"""XLSX工程量清单 -> CSV (v1.8.0; previously XLSX had no path into
the pipeline and manual conversion dropped formula prices / unnumbered
rows / cross-sheet amounts). One CSV per sheet; formula cells keep
cached value and are listed on stderr; hidden sheets/rows flagged.
Merged-cell repeats are NOT reconstructed - check 合计 against the
source workbook total before trusting check_boq output.
Usage: boq_convert.py BOQ.xlsx [-o OUTDIR]
"""
import argparse
import csv
import sys
from pathlib import Path
from extract_doc import _xlsx_sheets


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("file")
    ap.add_argument("-o", "--outdir", default=".")
    a = ap.parse_args()
    if not Path(a.file).is_file():
        print(f"文件不存在: {a.file}", file=sys.stderr)
        return 2
    outdir = Path(a.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    stem = Path(a.file).stem
    used = set()
    for name, state, rows in _xlsx_sheets(Path(a.file)):
        safe = "".join(c if c not in '/\\:*?"<>|' else "_" for c in name)
        out = outdir / f"{stem}_{safe}.csv"
        n = 2
        # A/B 与 A_B 清洗后同名不得互相覆盖；磁盘上已有的同名 CSV
        # 同样不得截断覆盖（可能是上一轮/人工文件），改用未占用名
        while out.name in used or out.exists():
            out = outdir / f"{stem}_{safe}_{n}.csv"; n += 1
        used.add(out.name)
        formulas = hidden_rows = 0
        with open(out, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.writer(fh)
            for _rno, hidden, cells in rows:
                hidden_rows += hidden
                clean = []
                for c in cells:
                    if c.startswith("[公式:="):
                        formulas += 1
                        c = c.split("缓存值=")[-1].rstrip("]")
                        if c == "无":
                            c = ""
                    clean.append(c)
                w.writerow(clean)
        print(f"{out} rows={len(rows)} state={state} "
              f"formula_cells={formulas} hidden_rows={hidden_rows}")
        if state != "visible":
            print(f"WARN 隐藏表「{name}」已转出，确认是否计入总价",
                  file=sys.stderr)
        if formulas:
            print(f"WARN 表「{name}」{formulas}个公式单元格取缓存值，"
                  "无缓存值者已置空须人工补", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
