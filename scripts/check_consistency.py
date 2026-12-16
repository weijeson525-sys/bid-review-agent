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
    d = Decimal(v.replace(",", "") or "0")  # round27: 非法金额不崩
    return d * 10000 if unit == "万元" else d


def collect2(lines, pat):
    """collect() variant returning (value, unit, loc, evidence)."""
    out, loc = [], "?"
    for l in lines:
        m = MARKER.search(l)
        if m: loc = m.group(1)
        for mm in re.finditer(pat, l):
            # round29: evidence window around the match; line-head
            # truncation must not feed classification
            _s = l.strip()
            _lo = max(0, mm.start() - 40)
            out.append((mm.group(1), mm.group(2), loc,
                        _s[_lo:mm.end() + 20]))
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
    ap.add_argument("--tender", help="招标文本: 定额/分配逐项对照 (round15)")
    a = ap.parse_args(); lines = [re.sub(r"\s+", " ", l) for l in read_input(a.file).splitlines()]; bad = 0
    _merged = []
    for _l in lines:  # round27: 总价标签与金额换行
        if _merged and re.search(r"(?:投标总报价|投标总价|总报价|投标报价|总价)[^\d]{0,6}[:：]\s*$", _merged[-1]) \
           and re.match(r"\s*(?:\[\[[^\]]+\]\]\s*)?\d[\d,]*(?:\.\d+)?\s*(?:万元|元)", _l):
            _merged[-1] += MARKER.sub("", _l).strip()
        else:
            _merged.append(_l)
    lines = _merged
    def flag(msg):
        nonlocal bad; print("RISK " + msg); bad += 1
    # All money normalized to yuan (Decimal) before any comparison:
    # 100万元 and 1000000元 are the same total; 100万元 vs --limit
    # 990000 must flag over-limit (audit H8).
    totals = collect2(lines, r"(?:投标总报价|投标总价|总报价|投标报价|总价)[^\d，。；]{0,12}(\d[\d,]*(?:\.\d+)?)\s*(万元|元)")
    # round13 FP: "投标报价中暂列金额为200,000元" grabbed 暂列金额 as a
    # second total. Drop matches whose label->amount span names a
    # component （暂列/暂估/保证金/优惠下浮）, not the total itself.
    def _is_component(t):
        v, u, loc, ev = t
        i = ev.find(v)
        span = ev[max(0,i-16):i] if i >= 0 else ev
        _lab = list(re.finditer(r"投标总报价|投标总价|总报价|投标报价|总价", span))
        if _lab: span = span[_lab[-1].end():]  # round27: 优惠后投标总价是最终总价
        span = re.sub(r"优惠后|下浮后", "", span)  # round29: 投标总价（优惠后）
        # round17: 税额/合价/单价/分项/基数 spans are components, not
        # totals (R1 税额50000 and R5 该项合价300000 were grabbed as
        # competing totals, drowning the real quote alarm in noise)
        return bool(re.search(
            r"暂列|暂估|保证金|下浮|优惠|税额|合价|单价|分项|基数|该项|"
            r"不含税|计税基础", span))
    totals = [t for t in totals if not _is_component(t)]
    for _l in lines:  # round27: 非法金额格式报警不崩溃不静默
        if re.search(r"(?:投标总报价|投标总价|总报价|总价)\s*[:：]\s*[,，]+\s*(?:万元|元)", _l):
            flag(f"总价金额格式异常待核: {_l.strip()[:60]}")
    for _l in lines:  # round29: total label with no parseable amount
        if re.search(r"(?:投标总报价|投标总价|总报价|总价)[^\d，。；]{0,6}[:：]\s*$", _l):
            flag(f"总价金额未解析待核: {_l.strip()[:60]}")
    vals = {money(v, u) for v, u, _, _ in totals}
    if len(vals) > 1: flag(f"总价不唯一（元）: {sorted(vals)} 证据 {totals}")
    if a.limit and vals and max(vals) > Decimal(str(a.limit)):
        flag(f"超最高限价: {max(vals):,.2f}元 > {a.limit:,.2f}元")
    # round17: a partial 分项合计 legitimately differs from 总价;
    # comparing them was a spurious alarm that also mis-named the
    # mine (R3/R9). Only 全部分项/分项报价合计 claims must equal
    # total; partial sums are checked against their enumerated
    # parts in the quote lane below.
    subs = collect2(lines, r"(?:全部分项|分项报价)(?:汇总|合计)[^\d，。；]{0,10}(\d[\d,]*(?:\.\d+)?)\s*(万元|元)")
    for v, u, loc, _e in subs:
        if vals and money(v, u) not in vals:
            flag(f"报价复算[amount_sum] 全部分项合计 {v}{u}（={money(v, u)}元） != 总价 {sorted(vals)}元 @{loc}")
    fee_parts = []
    _fee_re = re.compile(r"([\u4e00-\u9fff]{2,10}费)[：:]\s*(\d[\d,]*(?:\.\d+)?)\s*(万元|元)")
    for _ln in lines:
        for _fm in _fee_re.finditer(_ln):
            fee_parts.append((_fm.group(1), money(_fm.group(2), _fm.group(3))))
    part_vals = [v for _k, v in fee_parts]
    if len(part_vals) >= 2 and vals and abs(sum(part_vals) - min(vals)) > Decimal("1") and abs(sum(part_vals) - max(vals)) > Decimal("1"):
        _detail = ";".join(f"{k}={v:,.0f}元" for k, v in fee_parts)
        flag(f"报价复算[amount_sum] 分项[{_detail}] 复算合计{sum(part_vals):,.0f}元 != 总价 {sorted(vals)}元")
    # v1.14.0 round12: 分项表/枚举式万元分项 (旧版只认「X费：N元」,
    # 表格行 |1|名称|186| 与「名称186万元」枚举全漏, 合计雷脚本盲)
    def parts_sum_check(label, parts, min_n=3):
        if len(parts) >= min_n and vals and \
           all(abs(sum(parts) - v) > Decimal("0.01") for v in vals):
            flag(f"{label}合计 {sum(parts):,.2f} != 总价 {sorted(vals)} (分项 {parts})")
    tbl, in_tbl, tbl_unit = [], False, "元"
    for l in lines:
        if re.search(r"分项(?:报价|名称|工程)|报价金额", l):
            in_tbl = True
            if "万元" in l: tbl_unit = "万元"
        if in_tbl:
            if "万元" in l and not tbl: tbl_unit = "万元"
            m = re.match(r"\|\s*\d+\s*\|[^|]+\|\s*(\d[\d,]*(?:\.\d+)?)\s*\|", l)
            if m: tbl.append(money(m.group(1), tbl_unit))
            elif tbl and not l.strip().startswith("|"): in_tbl = False
    parts_sum_check("分项表", tbl, min_n=2)
    enum = [money(m.group(1), "万元") for _ln in lines
            for m in re.finditer(r"[\u4e00-\u9fff]{2,10}\s*(\d[\d,]*(?:\.\d+)?)\s*万元", _ln)
            if not re.search(r"投标总报价|投标总价|总报价|总价", m.group(0))]  # round27: 按匹配排除总价, 同额分项保留
    if any("分项" in l for l in lines):
        parts_sum_check("分项枚举(万元)", enum)
    durs = collect(lines, r"工期[^\d]{0,10}(\d+)\s*(?:日历天|天)")
    def _safe_int(v):
        return int(v) if len(v) <= 6 else None
    if any(_safe_int(v) is None for v, _, _ in durs):
        flag("工期数值异常待核: 工期数字过长不可核")
    dvals = {_safe_int(v) for v, _, _ in durs if _safe_int(v) is not None}
    if len(dvals) > 1: flag(f"工期多处不一致: {sorted(dvals)} 证据 {durs}")
    if a.duration and dvals and max(dvals) > a.duration:
        flag(f"工期超要求: {max(dvals)} > {a.duration} 日历天")
    vals_v = collect(lines, r"(?:投标有效期|响应有效期|有效期)[\s\S]{0,30}?(\d+)\s*(?:日历天|天)")
    if any(_safe_int(v) is None for v, _, _ in vals_v):
        flag("有效期数值异常待核: 有效期数字过长不可核")
    vvals = {_safe_int(v) for v, _, _ in vals_v if _safe_int(v) is not None}
    if any(v > 1000 for v in vvals): flag(f"有效期异常值待核: {sorted(v for v in vvals if v > 1000)}天")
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
    _consortium = any(re.search(r"联合体成员|组成联合体|联合体投标|联合体牵头", l)
                      and not re.search(r"不接受|未组成|非联合体|不存在|没有|不组成|不得.*联合体|不适用|不采用|无联合体", l)
                      for l in lines)
    if len(nvals) > 1 and not (len(nvals) == 2 and _consortium):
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
    _ctx = _dd(set)  # round27: 同人同字段编号前缀不同也冲突
    for _l in lines:
        for _m in re.finditer(r"([\u4e00-\u9fff]{2,14}?)(?:注册证书编号|证书编号|注册编号)[：:\s]*([A-Za-z0-9][A-Za-z0-9-]{5,})", _l):
            _ctx[_m.group(1)].add(_m.group(2).strip("-"))
    for _k, cvals in _ctx.items():
        if len(cvals) > 1 and not any(cvals <= set(x) for x in _groups.values()):
            flag(f"证书编号多处不一致(同上下文{_k}): {sorted(cvals)}")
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
        lines, r"(?:投标保证金|保证金)[^\d]{0,10}(\d[\d,]*(?:\.\d+)?)\s*(万元|元)")}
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

    # round14 counting lane: per-post/per-hall/per-zone item counts vs
    # claimed total (90-mine referee: counting combined 3/7 vs bare
    # 6/7; deterministic sum is exactly what the model lane misses).
    # Units are countable nouns only; money/percent/months excluded.
    _CU = r"(人|名|台|组|套|件|场|项|个|份|根|只)"
    _claimed = re.compile(
        r"(?:总人数|总数量|总清单[^，。；]{0,6}汇总数量|汇总数量|"
        r"设备合计|人员合计|班次[^，。；]{0,6}合计|培训共|共计|合计|总计)"
        r"[^0-9，。；]{0,8}(\d+)\s*" + _CU)
    _item = re.compile(r"(\d+)\s*" + _CU)
    def _count_items(text, unit, claimed_span=None):
        vals = []
        for mm in _item.finditer(text):
            if mm.group(2) != unit:
                continue
            if claimed_span and claimed_span[0] <= mm.start() < claimed_span[1]:
                continue
            # skip ranges/years/percent-like and 每X/不少于 thresholds
            pre = text[max(0, mm.start() - 6):mm.start()]
            if re.search(r"每|不少于|不低于|至少|最多|不超过|第$", pre):
                continue
            vals.append(int(mm.group(1)))
        return vals
    _seen_count = set()
    def _count_flag(items, claimed, unit, ev):
        if len(items) >= 2 and sum(items) != claimed:
            key = (tuple(items), claimed, unit)
            if key in _seen_count:
                return
            _seen_count.add(key)
            flag(f"计数合计不符: 分项{items}{unit}合计{sum(items)} != 声称总数{claimed}{unit} 证据 {ev[:90]}")
    # (a) inline enumeration in one sentence: A3人、B4人...共计10人
    for ln in lines:
        pos = 0
        for cm in _claimed.finditer(ln):
            seg = ln[pos:cm.start()]
            pos = cm.end()
            items = _count_items(seg, cm.group(2))
            if re.search(r"展厅|分区|区域", seg) and "总" not in seg \
                    and len(items) < 3 and not re.search(r"共计|总计", cm.group(0)):
                continue  # hall subtotal, handled as item in (b)
            _count_flag(items, int(cm.group(1)), cm.group(2), ln)
    # (b) multi-line enumeration then claimed total within next lines:
    # 序厅：3台 / 常设展厅：8台 / ... / 设备合计19台；
    # 第一展厅合计12组 ... 展柜总数量：49组
    for idx, ln in enumerate(lines):
        cm = _claimed.search(ln)
        if not cm or not re.search(r"总|合计|共计|汇总", ln[:cm.end()]):
            continue
        if re.search(r"展厅|分区", ln[:cm.start()]) and "总" not in ln:
            continue  # subtotal line itself
        unit = cm.group(2)
        items = []
        for prev in reversed(lines[max(0, idx - 14):idx]):
            im = re.search(r"(?:合计|共计)\s*(\d+)\s*" + unit, prev)
            _line_items = [int(im.group(1))] if im else \
                _count_items(prev, unit)  # round29: every item on the line
            if _line_items and re.search(r"[:：]|展厅|分区|班次|厅|区|岗|人员|培训", prev):
                if re.search(r"总人数|总数量|汇总", prev):
                    continue
                items.extend(reversed(_line_items))
            elif prev.strip() == "":
                continue
            elif items and re.search(r"清单|目录|如下|以下", prev):
                break  # round27: 清单标题为边界, 不跨段吸收
        items.reverse()
        # only the trailing run of item lines counts; require >=3 for
        # multi-line (2-item windows false-positive on prose)
        if len(items) >= 3:
            _count_flag(items, int(cm.group(1)), unit, ln)  # round27: 不截断
    # (c) claimed total before enumeration: 配置机组8台。古生物展厅配置
    # 2台，植物展厅2台，动物展厅2台，综合展厅1台 (sum 7 != 8)
    for idx, ln in enumerate(lines):
        cm = re.search(r"(?:配置|总计|总数量|总人数)[^0-9，。；]{0,10}(\d+)\s*" + _CU, ln)
        if not cm:
            continue
        rest = ln[cm.end():].lstrip("。；; ")
        if "。" not in rest and idx + 1 < len(lines):
            rest += lines[idx + 1]
        items = _count_items(rest.split("。")[0], cm.group(2))
        # enumeration must look like per-hall/per-zone allocation
        if len(items) >= 3 and re.search(r"展厅|分区|厅|区", rest):
            _count_flag(items, int(cm.group(1)), cm.group(2), ln)
    # (d) roster: numbered post lines (explicit 共N名 or person names
    # after colon) vs 项目团队总人数N人
    for idx, ln in enumerate(lines):
        tm = re.search(r"(?:项目团队|团队|项目组)总人数[：:\s]*(\d+)\s*人", ln)
        if not tm:
            continue
        counts = []
        for prev in lines[max(0, idx - 14):idx]:
            pm = re.match(r"\s*\d+[.、]\s*[^：:]{2,24}(?:人员|负责人|管理人员|工程师|员)[：:](.*)", prev)
            if not pm:
                continue
            body = pm.group(1)
            em = re.search(r"共\s*(\d+)\s*[名个人]", body)
            if em:
                counts.append(int(em.group(1)))
            else:
                head = re.split(r"[。；;]", body)[0]  # round27: 中文逗号是姓名分隔符
                names = [x for x in re.split(r"[、，,]", head)
                         if re.fullmatch(r"[\u4e00-\u9fff]{2,4}", x.strip())]
                counts.append(len(names) if names else 1)
        if len(counts) >= 4:
            _count_flag(counts, int(tm.group(1)), "人", ln)

    # round15 claimed-total-before enumeration: 共18件，其中A5件、B4件
    # / 共15台，其中主馆8台... (claimed first, items after in sentence)
    for ln in lines:
        for cm in re.finditer(r"(?:共|合计|总计)\s*(\d+)\s*" + _CU +
                              r"[^。；]{0,6}?(?:其中|具体包括|包括|：|:)", ln):
            rest = ln[cm.end():].split("。")[0]
            items = _count_items(rest, cm.group(2))
            if len(items) >= 2:
                _count_flag(items, int(cm.group(1)), cm.group(2), ln)
    # round15 tax triple: 不含税A + 税额B = 含税C per nearby group
    # (S5M10: 含税总价栏填了不含税金额, 漏税额104700). Nearest 税额
    # line anchors the group; 不含税/含税 searched within +-4 lines.
    def _amt(pat, ln):
        m = re.search(pat + r"[^\d，。；]{0,10}(\d[\d,]*(?:\.\d+)?)\s*(万元|元)", ln)
        return money(m.group(1), m.group(2)) if m else None
    for idx, ln in enumerate(lines):
        tax = _amt(r"税额", ln)
        if tax is None:  # round29: zero tax still must satisfy the triple
            continue
        pre = [x for x in (_amt(r"(?:优惠后)?不含税(?:金额)?", w)
                           for w in lines[max(0, idx - 4):idx + 1])
               if x is not None]
        post = [x for x in (_amt(r"(?<!不)含税(?:投标)?(?:总价|金额)", w)
                            for w in lines[idx:idx + 5]) if x is not None]
        if pre and post:
            # nearest group: last 不含税 at/before tax, first 含税 after
            a_val, c_val = pre[-1], post[0]
            if abs(a_val + tax - c_val) > Decimal("0.01"):
                flag(f"含税复算不符: 不含税{a_val:,.2f}+税额{tax:,.2f}"
                     f"={a_val + tax:,.2f} != 含税{c_val:,.2f} 证据 {ln[:80]}")
    # round15 discount arithmetic: 下浮金额=基数x率, 下浮后=基数-下浮金额
    # (S1M11: 基数10918000x5%=545900, 声称下浮500000/下浮后10400000)
    _rate = collect(lines, r"(?:优惠下浮率|下浮率)[：:\s]*(\d+(?:\.\d+)?)\s*%")
    _disc = collect2(lines, r"(?:优惠下浮金额|下浮金额)[^\d，。；]{0,8}(\d[\d,]*(?:\.\d+)?)\s*(万元|元)")
    _after = collect2(lines, r"下浮后[^，。；]{0,12}金额[^\d，。；]{0,8}(\d[\d,]*(?:\.\d+)?)\s*(万元|元)")
    _base = collect2(lines, r"(?:可竞争项目含税合计|下浮前[^，。；]{0,8}金额|优惠前[^，。；]{0,8}金额)[^\d，。；]{0,8}(\d[\d,]*(?:\.\d+)?)\s*(万元|元)")
    # round29: every discount group checked, not only the first
    for _gi in range(min(len(_rate), len(_disc), len(_base))):
        r = Decimal(_rate[_gi][0]) / 100
        base_v = money(_base[_gi][0], _base[_gi][1])
        disc_v = money(_disc[_gi][0], _disc[_gi][1])
        if abs(base_v * r - disc_v) > Decimal("0.01"):
            flag(f"优惠下浮金额不符: 基数{base_v:,.2f}x{_rate[_gi][0]}%"
                 f"={base_v * r:,.2f} != 声称下浮金额{disc_v:,.2f}")
        if _gi < len(_after):
            after_v = money(_after[_gi][0], _after[_gi][1])
            if abs(base_v - disc_v - after_v) > Decimal("0.01"):
                flag(f"下浮后金额不符: 基数{base_v:,.2f}-下浮{disc_v:,.2f}"
                     f"={base_v - disc_v:,.2f} != 声称下浮后{after_v:,.2f}")

    # round17 quote lane: sentence-form quote arithmetic. Round16
    # referee scored quote scripts 1/32 -- alarms did not name the
    # mine and candidate recall missed lines. Root causes measured
    # on R1-R9: parts are sentence enumerations (A费128000元，B费
    # 96500元，三项合计302000元), tax errors are rate errors (triple
    # sum self-consistent), discount bases wear many labels
    # （基数/基准报价/以X元作为优惠计算基数）, unit-price is prose
    # （数量24套，单价3850元，合价90000元）. Every alarm now names
    # subtype + each part label=value + recomputed vs claimed +
    # diff, so a judge/human can match it to the exact line.
    _AMT = r"(\d[\d,]*(?:\.\d+)?)\s*(万元|元)"
    _sentences = []
    for _ln in lines:
        _loc_m = MARKER.search(_ln)
        _loc = _loc_m.group(1) if _loc_m else "?"
        for _s in re.split(r"。", _ln):
            if _s.strip():
                _sentences.append((_s.strip(), _loc))
    _qseen = set()
    def _qflag(key, msg):
        if key in _qseen:
            return
        _qseen.add(key)
        flag(msg)
    def _fmt(d):
        return f"{d:,.2f}".rstrip("0").rstrip(".")
    # (q1) amount_sum: enumerated labelled parts vs claimed 合计/总计
    # in same or following sentence.
    _part_re = re.compile(
        r"([\u4e00-\u9fffA-Za-z0-9及与]{2,18}?(?:费|费用|加工|服务|施工|"
        r"采购|安装|调试|制作|金额|价款|款项|报价))"
        r"(?:为|是|：|:)?\s*" + _AMT)
    _claim_re = re.compile(
        r"(?:分项(?:金额|报价)?合计|三项合计|四项合计|五项合计|两项合计|"
        r"各项合计|费用合计|金额合计|合计金额|汇总金额|分项汇总|报价汇总|"
        r"合计|总计)(?:金额)?(?:为|是|：|:)?\s*" + _AMT)
    for _i, (_s, _loc) in enumerate(_sentences):
        _cm = _claim_re.search(_s)
        if not _cm:
            continue
        # count claims （合计30个巡更点） are not money claims; single
        # chars 台/套/人 in the window are not (配套施工费, round17 R7)
        if re.search(r"税额|含税|不含税|人数|数量", _s[:_cm.start()][-12:]) \
                or re.search(r"\d\s*(?:台|套|人|个|件|组)\s*$",
                             _s[:_cm.start()]):
            continue
        _claimed = money(_cm.group(1), _cm.group(2))
        _cnt_m = re.search(r"([一二三四五六七八九十两])(?:个)?(?:分项|项|部分)",
                           _s[:_cm.start() + 4])
        _cnt = {"一":1,"两":2,"二":2,"三":3,"四":4,"五":5,"六":6,
                "七":7,"八":8,"九":9,"十":10}.get(_cnt_m.group(1)) if _cnt_m else None
        _back = 4
        _window = "。".join(x[0] for x in
                            _sentences[max(0, _i - _back):_i])
        _window = (_window + "。" if _window else "") + _s[:_cm.start()]
        _parts = []
        for _pm in _part_re.finditer(_window):
            _lab = re.sub(r"^.*?(?:其中|包括|如下|为|：|:|，|；|、)", "",
                          _pm.group(1))
            if re.search(r"合计|总计|总价|税额|含税|不含税|基数|优惠|下浮|"
                         r"合价|单价|投标报价|总报价", _lab):
                continue
            _parts.append((_pm.start(), _lab,
                           money(_pm.group(2), _pm.group(3))))
        # parts stated as 合价 in a qty/unit enumeration
        for _hm in re.finditer(r"合价(?:为|是|：|:)?\s*" + _AMT, _window):
            _seg = _window[max(0, _hm.start() - 40):_hm.start()]
            _lab_m = re.search(r"([\u4e00-\u9fffA-Za-z0-9及与]{2,16})"
                               r"(?:\d+\s*(?:台|套|卷|个|件|组)|，|；|、|：|:)",
                               _seg)
            _parts.append((_hm.start(),
                           (_lab_m.group(1) if _lab_m else "合价分项"),
                           money(_hm.group(1), _hm.group(2))))
        _fen = re.search(r"分别为([^。；]+)", _window)
        if _fen:
            for _am in re.finditer(_AMT, _fen.group(1)):
                _parts.append((_fen.start(), "分项金额",
                               money(_am.group(1), _am.group(2))))
        # position order (round17: 合价 parts appended after labelled
        # parts broke last-N selection), dedupe label=value restated
        _parts.sort(key=lambda x: x[0])
        _seen_p, _uniq = set(), []
        for _pos, _lab, _v in _parts:
            if (_lab, _v) in _seen_p:
                continue
            _seen_p.add((_lab, _v))
            _uniq.append((_lab, _v))
        _parts = _uniq
        if _cnt and len(_parts) > _cnt:
            _sums = {sum(v for _, v in _parts[i:i + _cnt])
                     for i in range(len(_parts) - _cnt + 1)}
            if len(_sums) > 1 and _claimed in _sums:
                _qflag(("amount_sum_ambig", str(_claimed), _s),
                       f"报价复算[amount_sum] 候选分项{len(_parts)}项多于声称"
                       f"{_cnt}项且仅部分组合吻合合计{_fmt(_claimed)}元,待核"
                       f" 证据 {_s[:90]}")
                continue
            _parts = _parts[-_cnt:]
        if len(_parts) >= 2:
            _sum = sum(v for _, v in _parts)
            # no count word: window may hold unrelated amounts, so
            # only flag near-miss arithmetic (claimed within 20%)
            _near = True  # round27: 明确分项远差也是矛盾, 不设20%门
            if _near and abs(_sum - _claimed) > Decimal("1"):
                _detail = ";".join(f"{k}={_fmt(v)}元" for k, v in _parts)
                _qflag(("amount_sum", _detail, str(_claimed)),
                       f"报价复算[amount_sum] 分项[{_detail}] 复算合计"
                       f"{_fmt(_sum)}元 != 声称合计{_fmt(_claimed)}元 "
                       f"差额{_fmt(_sum - _claimed)}元 @{_loc} "
                       f"证据 {_s[:90]}")
    # (q1b) markdown table amount_sum: |名称|金额| rows + |合计|金额|
    _tbl_parts = []; _amt_col = None; _amt_col_unit = "元"
    for _ln in lines:
        _cells = [c.strip() for c in _ln.strip().strip("|").split("|")]
        if _ln.strip().startswith("|") and any(
                re.search(r"金额|合价", c) for c in _cells) and not any(
                re.fullmatch(r"\d[\d,]*(?:\.\d+)?\s*(万元|元)?", c) for c in _cells):
            _amt_col = next(i for i, c in enumerate(_cells)
                            if re.search(r"金额|合价", c))
            _amt_col_unit = "万元" if "万元" in _cells[_amt_col] else "元"
            continue
        if len(_cells) >= 2 and _ln.strip().startswith("|"):
            if len(_cells) > 2 and _amt_col is None:
                continue  # round27 无表头多列表不猜金额列
            _ci = _amt_col if (_amt_col is not None and _amt_col < len(_cells)) else 1
            _nm = re.fullmatch(r"(\d[\d,]*(?:\.\d+)?)\s*(万元|元)?",
                               _cells[_ci])
            if not _nm:
                continue
            _v = money(_nm.group(1), _nm.group(2) or _amt_col_unit)
            if re.search(r"合计|总计|总价", _cells[0]):
                if len(_tbl_parts) >= 2:
                    _sum = sum(v for _, v in _tbl_parts)
                    if abs(_sum - _v) > Decimal("1"):
                        _detail = ";".join(
                            f"{k}={_fmt(v)}元" for k, v in _tbl_parts)
                        _qflag(("amount_sum_tbl", _detail, str(_v)),
                               f"报价复算[amount_sum] 表格分项[{_detail}] "
                               f"复算合计{_fmt(_sum)}元 != 声称合计"
                               f"{_fmt(_v)}元 差额{_fmt(_sum - _v)}元 "
                               f"证据 {_ln[:90]}")
                _tbl_parts = []
            elif not re.fullmatch(r"名称|项目|分项|序号", _cells[0]):
                # round29: 甲项目/乙项目 data rows are parts, not headers
                _tbl_parts.append((_cells[0], _v))
        elif _ln.strip() and not _ln.strip().startswith("|"):
            _tbl_parts = []; _amt_col = None; _amt_col_unit = "元"
    # (q2) unit_price: prose qty x unit price vs claimed 合价， plus
    # markdown table rows |名称|数量|单价|合价|. Tolerance covers
    # unit-price rounding (qty x 0.005 + 0.5 yuan).
    _up_re = re.compile(
        r"(\d+(?:\.\d+)?)\s*(套|台|卷|个|件|组|项|平方米|米|人|份)"
        r"[^。；]{0,30}?单价(?:为|是|：|:)?\s*" + _AMT +
        r"(?:\s*/\s*[\u4e00-\u9fff]+)?[^。；]{0,30}?"
        r"(?:合价|总价|金额)(?:填写为|列示为|为|是|：|:)?\s*" + _AMT)
    for _s, _loc in _sentences:
        for _m in _up_re.finditer(_s):
            _qty = Decimal(_m.group(1))
            _unit = money(_m.group(3), _m.group(4))
            _claimed = money(_m.group(5), _m.group(6))
            _calc = _qty * _unit
            if abs(_calc - _claimed) > _qty * Decimal("0.005") + Decimal("0.5"):
                _qflag(("unit_price", str(_qty), str(_unit), str(_claimed)),
                       f"报价复算[unit_price] 数量{_fmt(_qty)}{_m.group(2)}"
                       f"x单价{_fmt(_unit)}元 复算合价{_fmt(_calc)}元 != "
                       f"声称合价{_fmt(_claimed)}元 "
                       f"差额{_fmt(_calc - _claimed)}元 @{_loc} "
                       f"证据 {_s[:90]}")
    for _ln in lines:
        _cells = [c.strip() for c in _ln.strip().strip("|").split("|")]
        if len(_cells) == 4 and _ln.strip().startswith("|"):  # round27: 多列无表头不猜
            _nums = []
            for _c in _cells[1:]:
                _nm = re.fullmatch(r"(\d[\d,]*(?:\.\d+)?)\s*(万元|元)?", _c)
                _nums.append(money(_nm.group(1), _nm.group(2) or "元")
                             if _nm else None)
            if len(_nums) >= 3 and all(v is not None for v in _nums[-3:]):
                _qty, _unit, _claimed = _nums[-3], _nums[-2], _nums[-1]
                if 0 < _qty <= 100000 and \
                        abs(_qty * _unit - _claimed) > \
                        _qty * Decimal("0.005") + Decimal("0.5"):
                    _qflag(("unit_price_tbl", _ln[:60]),
                           f"报价复算[unit_price] 表格行[{_cells[0]}] "
                           f"数量{_fmt(_qty)}x单价{_fmt(_unit)}元 "
                           f"复算合价{_fmt(_qty * _unit)}元 != 声称合价"
                           f"{_fmt(_claimed)}元 证据 {_ln[:90]}")
    # (q3) tax rate: net x rate vs claimed 税额 / 含税价. The old
    # triple check passes when 税额+不含税=含税 but rate is wrong
    # (round16 tax mines were exactly this shape).
    for _ti, (_s, _loc) in enumerate(_sentences):
        _rm = re.search(r"税率(?:为|是|：|:)?\s*(\d+(?:\.\d+)?)\s*%", _s)
        if not _rm:
            continue
        _net_m = re.search(r"(?:不含税(?:金额|报价|价)?|计税基础|计税金额)"
                           r"(?:为|是|：|:)?\s*" + _AMT, _s)
        if not _net_m:
            continue
        _net = money(_net_m.group(1), _net_m.group(2))
        _rate = Decimal(_rm.group(1)) / 100
        _tax_win = _s + ("。" + _sentences[_ti + 1][0]
                         if _ti + 1 < len(_sentences) else "")
        _tax_m = re.search(r"(?:应缴税额|税额)(?:为|是|：|:)?\s*" + _AMT, _tax_win)
        if _tax_m:
            _tax = money(_tax_m.group(1), _tax_m.group(2))
            if abs(_net * _rate - _tax) > Decimal("1"):
                _qflag(("tax", str(_net), _rm.group(1), str(_tax)),
                       f"报价复算[tax] 不含税{_fmt(_net)}元x税率"
                       f"{_rm.group(1)}% 复算税额{_fmt(_net * _rate)}元 "
                       f"!= 声称税额{_fmt(_tax)}元 "
                       f"差额{_fmt(_net * _rate - _tax)}元 @{_loc} "
                       f"证据 {_s[:90]}")
        _gross_m = re.search(r"(?<!不)含税(?:投标)?(?:总价|金额|报价|价)"
                             r"(?:为|是|：|:)?\s*" + _AMT, _tax_win)
        if _gross_m:
            _gross = money(_gross_m.group(1), _gross_m.group(2))
            if abs(_net * (1 + _rate) - _gross) > Decimal("1"):
                _qflag(("tax_gross", str(_net), _rm.group(1), str(_gross)),
                       f"报价复算[tax] 不含税{_fmt(_net)}元x(1+税率"
                       f"{_rm.group(1)}%) 复算含税价"
                       f"{_fmt(_net * (1 + _rate))}元 != 声称含税价"
                       f"{_fmt(_gross)}元 @{_loc} 证据 {_s[:90]}")
    # (q4) discount: base x (1-rate) vs claimed 优惠后/下浮后 price,
    # across same or adjacent sentence. Base labels vary widely.
    for _i, (_s, _loc) in enumerate(_sentences):
        _win = _s + ("。" + _sentences[_i + 1][0]
                     if _i + 1 < len(_sentences) else "")
        if not re.search(r"下浮|优惠", _win):
            continue
        _after_m = re.search(
            r"(?:优惠后|下浮后)(?:的)?(?:最终|合同)?(?:报价|价格|金额|投标报价)?"
            r"(?:填写为|为|是|：|:)?\s*" + _AMT, _win)
        _rate_m = re.search(
            r"(?:下浮率|优惠下浮率|下浮比例|优惠率|给予|统一下浮|下浮|优惠)"
            r"[^，。；%]{0,12}?(\d+(?:\.\d+)?)\s*%", _win)
        if not _after_m or not _rate_m:
            continue
        _base_m = re.search(
            r"(?:报价基数|计算基数|优惠计算基数|原报价基数|基准报价|基础报价|合同报价基数|"
            r"下浮前(?:金额|报价)?|优惠前(?:金额|报价)?)"
            r"(?:为|是|：|:)?\s*" + _AMT, _win) or re.search(
            r"以(?:人民币)?\s*" + _AMT + r"\s*(?:元)?作为[^，。；]{0,16}基数", _win) \
            or re.search(r"以\s*" + _AMT + r"\s*为(?:计算)?基数", _win) \
            or re.search(r"(?:基数|基准报价)[^，。；]{0,8}?" + _AMT, _win)
        if not _base_m:
            continue
        _base = money(_base_m.group(1), _base_m.group(2))
        _after = money(_after_m.group(1), _after_m.group(2))
        _rate = Decimal(_rate_m.group(1)) / 100
        _calc = _base * (1 - _rate)
        if abs(_calc - _after) > Decimal("1"):
            _qflag(("discount", str(_base), _rate_m.group(1), str(_after)),
                   f"报价复算[discount] 基数{_fmt(_base)}元x(1-下浮率"
                   f"{_rate_m.group(1)}%) 复算优惠后价{_fmt(_calc)}元 "
                   f"!= 声称优惠后价{_fmt(_after)}元 "
                   f"差额{_fmt(_calc - _after)}元 @{_loc} "
                   f"证据 {_s[:90]}")

    # round15 tender quota lane (--tender): same label+unit count in
    # tender vs bid differing = 定额少配 (S3M16展柜36 vs 35, S4M15
    # 动物标本展厅3 vs 2, S5M16夜间保障2 vs 1; bid-internal counting
    # cannot see these, no claimed total). Clean-bid FP checked 5/5.
    if a.tender:
        def _label_counts(text):
            out = {}
            for m in re.finditer(r"([\u4e00-\u9fff]{2,14}?)[：:\s]*(\d+)\s*"
                                 r"(人|名|台|组|套|件|只|场|项|个|份)", text):
                lab = m.group(1)
                lab = re.sub(r"(?:配置|安排|设置|配备|数量|人数)$", "", lab)
                lab = re.sub(r"^.{0,8}?(?:配置|提供|安排|采用|列示|包括|设置|配备)",
                             "", lab)
                if len(lab) < 2 or re.search(
                        r"合计|共计|总|不少于|不低于|至少|每|第|负责", lab):
                    continue
                if len(lab) == 2 and not re.search(r"班|厅|岗|区|组$", lab):
                    continue
                _unit = "人" if m.group(3) in ("人", "名") else m.group(3)
                out.setdefault((lab, _unit), set()).add(int(m.group(2)))
            return out
        _tq = _label_counts(read_input(a.tender))
        _bq = _label_counts("\n".join(lines))
        _bid_text = "\n".join(lines)
        for (lab, unit) in sorted(set(_tq) & set(_bq)):
            if _tq[(lab, unit)] != _bq[(lab, unit)]:
                flag(f"定额对照不符: {lab} 招标{sorted(_tq[(lab, unit)])}{unit} "
                     f"!= 标书{sorted(_bq[(lab, unit)])}{unit}")
        for (lab, unit) in sorted(set(_tq) - set(_bq)):
            if lab not in _bid_text:
                flag(f"定额对照未找到: {lab} 招标{sorted(_tq[(lab, unit)])}{unit} "
                     f"标书未见该定额项待核")

    # round33 subtraction safety net (deterministic, advisory 待核):
    # semantic per-clause lane removed -> these shapes have no script
    # alarm (repro S1/S2/S9). Keyword guards only, never a PASS claim.
    _bid_all = "\n".join(lines)
    for _l in lines:
        if re.search(r"另行协商|另行支付|厂家政策允许|超出部分[^。；]{0,8}收费|视情况|原则上|尽可能|按需另行", _l) and \
           re.search(r"质保|服务|承诺|响应|维修|保洁|范围|提供", _l):
            flag(f"附条件承诺待核: {_l.strip()[:70]}")
    if a.tender:
        _tender_all = read_input(a.tender)
        for _m in re.finditer(r"(?:须|应|需)(?:提供|提交|附上?)([^，。；\n]{2,24}?(?:检测报告|报告|证书|证明|截图|承诺函|声明函))", _tender_all):
            _mat = re.sub(r"^(?:第三方|有效|相关|相应)", "", _m.group(1).strip())
            _core = re.sub(r"^(?:的|一份|复印件)", "", _mat)
            if _core and _core not in _bid_all and _mat not in _bid_all:
                flag(f"证明材料未找到待核: 招标要求提供{_mat}，标书未见该材料名")
        def _pct_base(text):
            out = {}
            for _m in re.finditer(r"(质保金|履约保证金|保证金|预付款|进度款|验收款)(?:为|按|是)?\s*([\u4e00-\u9fff]{2,8}?)(?:的)?\s*(\d+(?:\.\d+)?)\s*%", text):
                out.setdefault(_m.group(1), set()).add((_m.group(2), _m.group(3)))
            return out
        _tb, _bb = _pct_base(_tender_all), _pct_base(_bid_all)
        for _k in sorted(set(_tb) & set(_bb)):
            for _base_t, _pct in _tb[_k]:
                for _base_b, _pct_b in _bb[_k]:
                    if _pct == _pct_b and _base_t != _base_b:
                        flag(f"百分比基数不一致待核: {_k} 招标为{_base_t}的{_pct}% != 标书为{_base_b}的{_pct_b}%")

    print(f"consistency issues: {bad}")
    return 2 if bad else 0
if __name__ == "__main__": sys.exit(main())
