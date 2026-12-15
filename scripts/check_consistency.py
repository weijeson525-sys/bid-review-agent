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
    ap.add_argument("--tender", help="招标文本: 定额/分配逐项对照 (round15)")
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
                    and len(items) < 3:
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
        for prev in lines[max(0, idx - 10):idx]:
            # item line: label + count, or hall subtotal line
            im = re.search(r"(?:合计|共计)\s*(\d+)\s*" + unit, prev) or \
                re.search(r"(\d+)\s*" + unit, prev)
            if im and re.search(r"[:：]|展厅|分区|班次|厅|区|岗|人员|培训", prev):
                if re.search(r"总人数|总数量|汇总", prev):
                    continue
                items.append(int(im.group(1)))
            elif prev.strip() == "":
                continue
        # only the trailing run of item lines counts; require >=3 for
        # multi-line (2-item windows false-positive on prose)
        if len(items) >= 3:
            _count_flag(items[-8:], int(cm.group(1)), unit, ln)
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
                head = re.split(r"[，。；;]", body)[0]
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
        m = re.search(pat + r"[^\d，。；]{0,10}([\d,]+(?:\.\d+)?)\s*(万元|元)", ln)
        return money(m.group(1), m.group(2)) if m else None
    for idx, ln in enumerate(lines):
        tax = _amt(r"税额", ln)
        if tax is None or tax == 0:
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
    _disc = collect2(lines, r"(?:优惠下浮金额|下浮金额)[^\d，。；]{0,8}([\d,]+(?:\.\d+)?)\s*(万元|元)")
    _after = collect2(lines, r"下浮后[^，。；]{0,12}金额[^\d，。；]{0,8}([\d,]+(?:\.\d+)?)\s*(万元|元)")
    _base = collect2(lines, r"(?:可竞争项目含税合计|下浮前[^，。；]{0,8}金额|优惠前[^，。；]{0,8}金额)[^\d，。；]{0,8}([\d,]+(?:\.\d+)?)\s*(万元|元)")
    if _rate and _disc and _base:
        r = Decimal(_rate[0][0]) / 100
        base_v = money(_base[0][0], _base[0][1])
        disc_v = money(_disc[0][0], _disc[0][1])
        if abs(base_v * r - disc_v) > Decimal("0.01"):
            flag(f"优惠下浮金额不符: 基数{base_v:,.2f}x{_rate[0][0]}%"
                 f"={base_v * r:,.2f} != 声称下浮金额{disc_v:,.2f}")
        if _after:
            after_v = money(_after[0][0], _after[0][1])
            if abs(base_v - disc_v - after_v) > Decimal("0.01"):
                flag(f"下浮后金额不符: 基数{base_v:,.2f}-下浮{disc_v:,.2f}"
                     f"={base_v - disc_v:,.2f} != 声称下浮后{after_v:,.2f}")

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
                out.setdefault((lab, m.group(3)), set()).add(int(m.group(2)))
            return out
        _tq = _label_counts(read_input(a.tender))
        _bq = _label_counts("\n".join(lines))
        for (lab, unit) in sorted(set(_tq) & set(_bq)):
            if _tq[(lab, unit)] != _bq[(lab, unit)]:
                flag(f"定额对照不符: {lab} 招标{sorted(_tq[(lab, unit)])}{unit} "
                     f"!= 标书{sorted(_bq[(lab, unit)])}{unit}")

    print(f"consistency issues: {bad}")
    return 2 if bad else 0
if __name__ == "__main__": sys.exit(main())
