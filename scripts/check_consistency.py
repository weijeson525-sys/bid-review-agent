#!/usr/bin/env python3
"""标书一致性/限价/分项复算 (v1.7.0, 借鉴W02增强器确定性验证车道:
数字由脚本直算, 模型不亲自算数). 埋雷实测23/35雷无脚本能力, 其中
总价不唯一/超限价/分项合计/工期矛盾/有效期/项目编号/名称不一致/
证书编号不一致可确定性检出, 本脚本补上.
Usage: check_consistency.py BID.txt [--limit 8389200] [--duration 80]
       [--validity 90] [--project-no 豫财招标采购-2025-270]
Exit 2 on any inconsistency."""
import argparse, re, sys
from collections import defaultdict
from _guard import read_input
MARKER = re.compile(r"\[\[(p\.\d+|¶\d+|L\d+)\]\]")
def collect(lines, pat):
    out = []
    loc = "?"
    for l in lines:
        m = MARKER.search(l)
        if m: loc = m.group(1)
        for mm in re.finditer(pat, l):
            out.append((mm.group(1), loc, l.strip()[:80]))
    return out
def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("file"); ap.add_argument("--limit", type=float)
    ap.add_argument("--duration", type=int); ap.add_argument("--validity", type=int)
    ap.add_argument("--project-no")
    a = ap.parse_args(); lines = [re.sub(r"\s+", " ", l) for l in read_input(a.file).splitlines()]; bad = 0
    def flag(msg):
        nonlocal bad; print("RISK " + msg); bad += 1
    totals = collect(lines, r"(?:投标总报价|投标总价|总报价|投标报价|总价)[^\d]{0,12}([\d,]+(?:\.\d+)?)")
    vals = {float(v.replace(",", "")) for v, _, _ in totals}
    if len(vals) > 1: flag(f"总价不唯一: {sorted(vals)} 证据 {totals}")
    if a.limit and vals and max(vals) > a.limit:
        flag(f"超最高限价: {max(vals):,.2f} > {a.limit:,.2f}")
    fees = collect(lines, r"[\u4e00-\u9fff]{2,8}费[：:]\s*([\d,]+(?:\.\d+)?)\s*元")
    part_vals = [float(v.replace(",", "")) for v, _, _ in fees]
    if len(part_vals) >= 2 and vals and abs(sum(part_vals) - min(vals)) > 0.01 and abs(sum(part_vals) - max(vals)) > 0.01:
        flag(f"分项合计 {sum(part_vals):,.2f} != 总价 {sorted(vals)} (分项 {part_vals})")
    durs = collect(lines, r"工期[^\d]{0,10}(\d+)\s*(?:日历天|天)")
    dvals = {int(v) for v, _, _ in durs}
    if len(dvals) > 1: flag(f"工期多处不一致: {sorted(dvals)} 证据 {durs}")
    if a.duration and dvals and max(dvals) > a.duration:
        flag(f"工期超要求: {max(dvals)} > {a.duration} 日历天")
    vals_v = collect(lines, r"(?:投标有效期|响应有效期|有效期)[\s\S]{0,30}?(\d+)\s*(?:日历天|天)")
    vvals = {int(v) for v, _, _ in vals_v if int(v) <= 1000}
    if len(vvals) > 1: flag(f"有效期多处不一致: {sorted(vvals)}")
    if a.validity and vvals and min(vvals) < a.validity:
        flag(f"有效期不足: {min(vvals)} < 要求 {a.validity} 天")
    if a.project_no:
        nos = collect(lines, r"项目编号[^\w-]{0,4}([\w\u4e00-\u9fff-]+-\d{4}-\d+)")
        wrong = [(v, l) for v, l, _ in nos if v != a.project_no]
        if wrong: flag(f"项目编号不一致: 应为 {a.project_no}, 发现 {wrong}")
    names = collect(lines, r"投标人(?:名称)?(?:（盖章）)?[：:]\s*([\u4e00-\u9fff]{4,30}?(?:有限责任公司|有限公司|集团|研究院|设计院))")
    nvals = {v for v, _, _ in names}
    # v1.8.0: consortium of 2 is not a name inconsistency (round-2 FP)
    if len(nvals) > 1 and not (len(nvals) == 2 and "联合体" in "\n".join(lines)):
        flag(f"投标人名称不一致: {sorted(nvals)}")
    certs = collect(lines, r"(?:注册编号|证书编号)[：:\s]*([A-Za-z0-9\u4e00-\u9fff-]{6,})")
    cvals = {v.strip("-") for v, _, _ in certs}
    if len(cvals) > 1: flag(f"证书编号多处不一致: {sorted(cvals)} 证据 {certs}")
    # v1.8.0 round-2 buried mines: discount-rate uniqueness, validity
    # in appendix tables (wider window), near-duplicate credit codes
    rates = collect(lines, r"(?:优惠(?:（下浮）)?率|下浮率)[：:\s]*(\d+(?:\.\d+)?)\s*%")
    rvals = {float(v) for v, _, _ in rates}
    if len(rvals) > 1: flag(f"优惠率不唯一: {sorted(rvals)} 证据 {rates}")
    certnos = collect(lines, r"(\d{4}-\d{3,4})\s*号")
    cnvals = {v for v, _, _ in certnos}
    if len(cnvals) > 1: flag(f"证书编号(年份-序号)多处不一致: {sorted(cnvals)} 证据 {certnos}")
    codes = collect(lines, r"([0-9A-Z]{18})")
    cset = sorted({v for v, _, _ in codes})
    for i in range(len(cset)):
        for j in range(i + 1, len(cset)):
            diff = sum(1 for x, y in zip(cset[i], cset[j]) if x != y)
            if diff == 1:
                flag(f"统一社会信用代码一位之差: {cset[i]} vs {cset[j]}")
    print(f"consistency issues: {bad}")
    return 2 if bad else 0
if __name__ == "__main__": sys.exit(main())
