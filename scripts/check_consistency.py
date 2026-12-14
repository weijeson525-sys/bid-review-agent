#!/usr/bin/env python3
"""标书一致性/限价/分项复算 (v1.7.0, 借鉴W02增强器确定性验证车道:
数字由脚本直算, 模型不亲自算数). 埋雷实测23/35雷无脚本能力, 其中
总价不唯一/超限价/分项合计/工期矛盾/有效期/项目编号/名称不一致/
证书编号不一致可确定性检出, 本脚本补上.
Usage: check_consistency.py BID.txt [--limit 8389200] [--duration 80]
       [--validity 90] [--project-no 豫财招标采购-2025-270]
Exit 2 on any inconsistency."""
import argparse, re, sys
from decimal import Decimal
from collections import defaultdict
from _guard import read_input
MARKER = re.compile(r"\[\[(p\.\d+|¶\d+|L\d+)\]\]")
def money(v, unit):
    """Normalize an amount to yuan as Decimal （万元 x10000)."""
    d = Decimal(v.replace(",", ""))
    return d * 10000 if unit == "万元" else d


def collect2(lines, pat):
    """collect() variant returning (value, unit, loc, evidence)."""
    out, loc = [], "?"
    for l in lines:
        m = MARKER.search(l)
        if m: loc = m.group(1)
        for mm in re.finditer(pat, l):
            out.append((mm.group(1), mm.group(2), loc, l.strip()[:80]))
    return out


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
    # All money normalized to yuan (Decimal) before any comparison:
    # 100万元 and 1000000元 are the same total; 100万元 vs --limit
    # 990000 must flag over-limit (audit H8).
    totals = collect2(lines, r"(?:投标总报价|投标总价|总报价|投标报价|总价)[^\d，。；]{0,12}([\d,]+(?:\.\d+)?)\s*(万元|元)")
    # round13 FP: "投标报价中暂列金额为200,000元" grabbed 暂列金额 as a
    # second total. Drop matches whose label->amount span names a
    # component （暂列/暂估/保证金/优惠下浮）, not the total itself.
    def _is_component(t):
        v, u, loc, ev = t
        i = ev.find(v)
        span = ev[:i] if i >= 0 else ev
        return bool(re.search(r"暂列|暂估|保证金|下浮|优惠", span))
    totals = [t for t in totals if not _is_component(t)]
    vals = {money(v, u) for v, u, _, _ in totals}
    if len(vals) > 1: flag(f"总价不唯一（元）: {sorted(vals)} 证据 {totals}")
    if a.limit and vals and max(vals) > Decimal(str(a.limit)):
        flag(f"超最高限价: {max(vals):,.2f}元 > {a.limit:,.2f}元")
    subs = collect2(lines, r"分项(?:报价)?(?:汇总|合计)[^\d，。；]{0,10}([\d,]+(?:\.\d+)?)\s*(万元|元)")
    for v, u, loc, _e in subs:
        if vals and money(v, u) not in vals:
            flag(f"分项汇总 {v}{u}（={money(v, u)}元） != 总价 {sorted(vals)}元")
    fees = collect2(lines, r"[\u4e00-\u9fff]{2,8}费[：:]\s*([\d,]+(?:\.\d+)?)\s*(万元|元)")
    part_vals = [money(v, u) for v, u, _, _ in fees]
    if len(part_vals) >= 2 and vals and abs(sum(part_vals) - min(vals)) > Decimal("0.01") and abs(sum(part_vals) - max(vals)) > Decimal("0.01"):
        flag(f"分项合计 {sum(part_vals):,.2f} != 总价 {sorted(vals)} (分项 {part_vals})")
    # v1.14.0 round12: 分项表/枚举式万元分项 (旧版只认「X费：N元」,
    # 表格行 |1|名称|186| 与「名称186万元」枚举全漏, 合计雷脚本盲)
    def parts_sum_check(label, parts):
        if len(parts) >= 3 and vals and \
           all(abs(sum(parts) - v) > Decimal("0.01") for v in vals):
            flag(f"{label}合计 {sum(parts):,.2f} != 总价 {sorted(vals)} (分项 {parts})")
    tbl, in_tbl, tbl_unit = [], False, "元"
    for l in lines:
        if re.search(r"分项(?:报价|名称|工程)|报价金额", l):
            in_tbl = True
            if "万元" in l: tbl_unit = "万元"
        if in_tbl:
            if "万元" in l and not tbl: tbl_unit = "万元"
            m = re.match(r"\|\s*\d+\s*\|[^|]+\|\s*([\d,]+(?:\.\d+)?)\s*\|", l)
            if m: tbl.append(money(m.group(1), tbl_unit))
            elif tbl and not l.strip().startswith("|"): in_tbl = False
    parts_sum_check("分项表", tbl)
    enum = [money(v, "万元") for v, _, _ in collect(
        lines, r"[\u4e00-\u9fff]{2,10}\s*([\d,]+(?:\.\d+)?)\s*万元")]
    # enumeration only when a 分项报价 lead-in exists (avoid random 万元)
    if any("分项" in l for l in lines):
        enum = [v for v in enum if v not in vals]
        parts_sum_check("分项枚举(万元)", enum)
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
    # only compare same-shape numbers (different cert types are not a conflict)
    from collections import defaultdict as _dd
    _groups = _dd(set)
    for v, _, _ in certs:
        v = v.strip("-")
        # round13 FP: 云施/云质/云资 different cert types, same length,
        # grouped as one conflict. Group by 2-char prefix too.
        _groups[(len(v), v[:2])].add(v)
    for _k, cvals in _groups.items():
        if len(cvals) > 1: flag(f"证书编号多处不一致: {sorted(cvals)}")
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
    # v1.9.0 spiral round-3 (pool-mined 口径互核, script 1/12):
    # generic multi-value cross-section checks
    def multi(label, pat, conv=str):
        hits = collect(lines, pat)
        vs = {conv(v) for v, _, _ in hits}
        if len(vs) > 1:
            flag(f"{label}多处不一致: {sorted(vs, key=str)} 证据 {hits[:6]}")
        return vs
    # round12 FP: 质保届满日期为2029年 was grabbed as 质保期2029年
    multi("质保期(年)", r"质保期(?:为|：|:)?\s*(\d{1,2})\s*年", int)
    # round13 FP: "2小时内响应，24小时内到场" grabbed both as 响应
    multi("故障响应(小时)",
          r"(?:故障响应|响应时间|响应时限|响应)[^\d到场修复]{0,8}(\d+)\s*小时(?!\s*内到场|\s*到场)", int)
    multi("团队人数", r"(?:项目团队|团队配置|投入人员|项目组)[^\d]{0,10}(\d+)\s*人", int)
    _dep = {money(v, u) for v, u, _, _ in collect2(
        lines, r"(?:投标保证金|保证金)[^\d]{0,10}([\d,]+(?:\.\d+)?)\s*(万元|元)")}
    if len(_dep) > 1:
        flag(f"保证金（元）多处不一致: {sorted(_dep)}")
    multi("资质等级", r"(?:专业承包|施工总承包|设计资质|资质等级)[^\u4e00-\u9fff]{0,4}([一二三四五六]级|甲级|乙级|丙级|壹级|贰级)")
    multi("法定代表人", r"法定代表人(?:姓名)?[：:]\s*([\u4e00-\u9fff]{2,4})(?:\s|，|。|（|$)")
    multi("项目负责人", r"项目负责人(?:姓名)?[：:\s]*([\u4e00-\u9fff]{2,4})(?:\s|，|。|（|$)")
    # placeholder credit code / masked identifiers
    ph = collect(lines, r"([0-9A-Z]*X{3,}[0-9A-Z]*)")
    if ph: flag(f"标识占位符未填: {[v for v,_,_ in ph]}")
    # near-duplicate long numbers (cert/contract numbers one digit off)
    longs = sorted({v for v, _, _ in collect(lines, r"(\d{12,18})")})
    for i in range(len(longs)):
        for j in range(i + 1, len(longs)):
            if len(longs[i]) == len(longs[j]) and \
               sum(1 for x, y in zip(longs[i], longs[j]) if x != y) == 1:
                flag(f"长编号一位之差: {longs[i]} vs {longs[j]}")
    print(f"consistency issues: {bad}")
    return 2 if bad else 0
if __name__ == "__main__": sys.exit(main())
