#!/usr/bin/env python3
"""计数/定额确定性车道 (round18): 定额人数/份数/分配合计/比例配额/
每X配Y/不少于N人分项合计等, 数字一律脚本直算.

旧车道 (check_consistency 计数部分) 只查标书内部枚举合计与同名定额
粗对照, valid 计数雷 script 2/5 (round17 口径). 本脚本独立成车道:
内部: count_sum (句式/多行/表格/其中枚举 vs 声称合计), multiply
(班次/组别/点位 x 每组人数 vs 声称共计), ratio_claim (分项/总数 vs
声称占比), pct_sum (占比分项和 vs 100%).
招标对照 (--tender): quota_exact (同名定额少配), quota_min/max
(不少于/不超过), quota_min_parts (不少于N人而标书分项和<N),
copies (正本/副本/电子版份数), allocation (逐区/逐厅分配逐项对照,
总和相等也查), ratio_min (比例配额下限 vs 标书分项/总数),
per_unit (每X配Y: 基数总数 -> 应配数 vs 标书配数).
每条报警点名 subtype + 分项 label=value + 复算值 + 声称/要求值 + 差额,
供裁判/人工逐条对雷. 误报守卫: 阈值词 (每/不少于/至少) 不当分项,
无计数词的句式枚举只报近失算术, 招标对照同名多值任一满足即放行.

Usage: check_counts.py BID.txt [--tender TENDER.txt] [--json]
Exit 2 on any alarm, 0 clean."""
import argparse
import json
import math
import re
import sys

from _guard import read_input

UNITS = "人|名|台|组|套|件|场|项|个|份|根|只|辆|张|本|册|位|点"
_CN = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6,
       "七": 7, "八": 8, "九": 9, "十": 10, "壹": 1, "贰": 2, "叁": 3,
       "肆": 4, "伍": 5, "陆": 6, "柒": 7, "捌": 8, "玖": 9, "拾": 10}


def num(tok):
    tok = tok.strip()
    if re.fullmatch(r"\d+", tok):
        return int(tok)
    if tok in _CN:
        return _CN[tok]
    m = re.fullmatch(r"([一二两三四五六七八九壹贰叁肆伍陆柒捌玖]?)[十拾]"
                     r"([一二三四五六七八九壹贰叁肆伍陆柒捌玖]?)", tok)
    if m:
        return _CN.get(m.group(1), 1) * 10 + _CN.get(m.group(2), 0)
    return None


NUM = r"(\d+|[一二两三四五六七八九十壹贰叁肆伍陆柒捌玖拾]{1,3})"
COUNT = NUM + r"\s*(" + UNITS + r")"
MARKER = re.compile(r"\[\[(p\.\d+|¶\d+|L\d+)\]\]")
THRESH = re.compile(r"每|不少于|不低于|不得少于|至少|最多|不超过|不得超过|第$|不高于")
GENERIC = {"人员", "设备", "数量", "人数", "总数", "合计", "总计", "共计",
           "项目", "投标", "工作", "服务", "配置", "配备", "安排", "提供",
           "要求", "其中", "包括", "如下", "分别", "岗位", "团队"}


def sentences(lines):
    out = []
    for ln in lines:
        m = MARKER.search(ln)
        loc = m.group(1) if m else "?"
        for s in re.split(r"。", ln):
            if s.strip():
                out.append((s.strip(), loc))
    return out


def clean_label(raw):
    segs = [x for x in re.split(r"[，。；;、：:（）()【】\[\]|]", raw) if x.strip()]
    lab = segs[-1] if segs else ""
    lab = re.sub(r"(?:配置|配备|安排|设置|数量|人数|人员数量|共|合计|总计|"
                 r"不少于|不低于|不得少于|至少|不超过|不得超过|最多|为|是|须|应|需)$",
                 "", lab)
    lab = re.sub(r"^.*?(?:要求|其中|如下|包括|分别为|拟配置|拟配备)", "", lab)
    lab = re.sub(r"^(?:配置|配备|安排|设置|提供|投入|采用|列示|拟|应|须|"
                 r"需|将|共|合计|总计)+", "", lab)
    for _ in range(3):
        lab2 = re.sub(r"(?:配置|配备|安排|设置|数量|人数|共|合计|总计|拟|须|应)$",
                      "", lab)
        if lab2 == lab:
            break
        lab = lab2
    return lab.strip(" 的了和与及")


def labelled_counts(text, unit=None):
    """[(label, value, unit, start, end)] counts w/ Chinese label before."""
    out = []
    for m in re.finditer(COUNT, text):
        v, u = num(m.group(1)), m.group(2)
        if v is None or (unit and u != unit):
            continue
        pre = text[max(0, m.start() - 8):m.start()]
        if THRESH.search(pre):
            continue
        if re.search(r"\d\s*[-~至]\s*$", pre):
            continue
        lab = clean_label(text[max(0, m.start() - 24):m.start()])
        out.append((lab, v, u, m.start(), m.end()))
    return out


class Alarms:
    def __init__(self):
        self.items, self.seen = [], set()

    def flag(self, subtype, msg, key=None):
        k = key or (subtype, msg[:80])
        if k in self.seen:
            return
        self.seen.add(k)
        self.items.append({"subtype": subtype, "msg": msg})


def fmt_parts(parts):
    return ";".join(f"{lab or '分项'}={v}" for lab, v in parts)


CLAIM = re.compile(
    r"(?:总人数|总数量|总份数|汇总数量|人员合计|设备合计|分配总数|"
    r"合计|总计|共计|总数|汇总|共)"
    r"(?:声称)?(?:为|是)?[：:\s|]*" + COUNT)
CNTWORD = re.compile(r"([一二两三四五六七八九十]|\d+)\s*(?:个|项|类|名|种)?"
                     r"(?:分项|岗位|部分|类别|区域|展厅|班次|厅|区|项)")


def lane_count_sum(lines, sents, al):
    def check(parts, claimed, unit, ev, loc, subtype="count_sum"):
        seen, uniq = set(), []
        for lab, v in parts:
            if (lab, v) in seen:
                continue
            seen.add((lab, v))
            uniq.append((lab, v))
        if len(uniq) >= 2 and sum(v for _, v in uniq) != claimed:
            al.flag(subtype,
                    f"计数复算[{subtype}] 分项[{fmt_parts(uniq)}]{unit} "
                    f"复算合计{sum(v for _, v in uniq)}{unit} != 声称总数"
                    f"{claimed}{unit} 差额{sum(v for _, v in uniq)-claimed}"
                    f" @{loc} 证据 {ev[:90]}",
                    key=(subtype, tuple(uniq), claimed, unit))

    for i, (s, loc) in enumerate(sents):
        for cm in CLAIM.finditer(s):
            claimed, unit = num(cm.group(1)), cm.group(2)
            if claimed is None:
                continue
            before, after = s[:cm.start()], s[cm.end():]
            if re.search(r"其中|具体包括|包括|如下|：|:", after[:8]):
                parts = [(lab, v) for lab, v, u, *_ in
                         labelled_counts(after.split("；")[0], unit)]
                cw = CNTWORD.search(before)
                if cw and num(cw.group(1)) and len(parts) > num(cw.group(1)):
                    parts = parts[:num(cw.group(1))]
                sub = ("allocation_sum" if re.search(r"区|厅|楼层|馆|层", after)
                       else "count_sum")
                check(parts, claimed, unit, s, loc, sub)
                continue
            seg = before
            parts = [(lab, v) for lab, v, u, *_ in labelled_counts(seg, unit)]
            if len(parts) < 2 and i > 0 and re.search(
                    r"其中|如下|包括|配置|配备|岗位", sents[i - 1][0]):
                prev = [(lab, v) for lab, v, u, *_ in
                        labelled_counts(sents[i - 1][0], unit)]
                parts = prev + parts
            cw = CNTWORD.search(seg)
            if cw and num(cw.group(1)) and len(parts) > num(cw.group(1)):
                parts = parts[-num(cw.group(1)):]
            elif len(parts) >= 2:
                total = sum(v for _, v in parts)
                if not (re.search(r"、|，|；", seg) and
                        abs(total - claimed) <= max(4, claimed * 0.35)):
                    continue
                parts = parts[-8:]
            sub = ("allocation_sum" if re.search(r"区|厅|楼层|馆|层", seg)
                   and re.search(r"分配|各区|各厅|各楼层", s)
                   else "count_sum")
            check(parts, claimed, unit, s, loc, sub)
    # multi-sentence enumeration: part per sentence, then claim
    # sentence (上述/以上...合计N). Look back <=6 sentences, stop at
    # another claim/heading; near-miss arithmetic only (FP guard).
    for i, (s, loc) in enumerate(sents):
        cm = CLAIM.search(s)
        if not cm or not re.search(r"上述|以上|合计|总计|共计|总数", s[:cm.end()]):
            continue
        claimed, unit = num(cm.group(1)), cm.group(2)
        if claimed is None:
            continue
        parts = []
        for j in range(i - 1, max(-1, i - 7), -1):
            ps = sents[j][0]
            if re.search(r"合计|总人数|占比|权重|比例", ps):
                break
            cs = [(lab, v) for lab, v, u, *_ in labelled_counts(ps, unit)
                  if lab and not re.search(r"总人数|总数|合计|共计", lab)]
            if not cs:
                if len(ps) < 30:
                    break
                continue
            if len(cs) >= 2:
                parts.extend(reversed(cs))
            elif re.search(r"：|:|负责|（\d）|\(\d\)|岗|区|厅|楼|组|班", ps):
                parts.append(cs[0])
            else:
                break
        parts.reverse()
        cw = CNTWORD.search(s)
        if cw and num(cw.group(1)) and len(parts) > num(cw.group(1)):
            parts = parts[-num(cw.group(1)):]
        if len(parts) >= 2:
            total = sum(v for _, v in parts)
            if abs(total - claimed) <= max(4, claimed * 0.35):
                check(parts, claimed, unit, s, loc)
    # multi-line / table enumeration then 合计 line
    run = []
    for ln in lines:
        s = ln.strip()
        cells = [c.strip() for c in s.strip("|").split("|")] if s.startswith("|") else []
        cm = CLAIM.search(s)
        is_claim = bool(cm and re.search(r"合计|总计|共计|总数|汇总", s[:cm.end()]))
        if is_claim and run:
            claimed, unit = num(cm.group(1)), cm.group(2)
            parts = [(lab, v) for lab, v, u in run if u == unit]
            if len(parts) < 2:
                parts = [(lab, v) for lab, v, u in run if u in (unit, "")]
            if claimed is not None and len(parts) >= 2:
                check(parts[-12:], claimed, unit, s, "?")
            run = []
            continue
        item = None
        if len(cells) >= 2:
            for cell in cells[1:]:
                nm = re.fullmatch(NUM + r"\s*(" + UNITS + r")?", cell)
                if nm and num(nm.group(1)) is not None and \
                        not re.search(r"名称|数量|序号|项目|合计|总计", cells[0]):
                    item = (cells[0][-14:], num(nm.group(1)), nm.group(2) or "")
                    break
        else:
            m = re.match(r"(?:\d+[.、)]\s*)?([\u4e00-\u9fffA-Za-z0-9]{2,20}?)"
                         r"[：:\s]\s*" + COUNT + r"\s*$", s)
            if m and not THRESH.search(s[:m.start(2)]):
                item = (clean_label(m.group(1)), num(m.group(2)), m.group(3))
        if item and item[1] is not None:
            run.append(item)
        elif s == "":
            continue
        elif not s.startswith("|"):
            run = []


def lane_multiply(sents, al):
    grp = (r"(个[\u4e00-\u9fff]{0,6}?(?:班组|小组|工作组|组|班|队)|"
           r"班组|小组|工作组|班|组|队|个点位|个岗位|个展厅|个区域|"
           r"个楼层|个窗口|点位|岗位|展厅|区域|楼层|窗口)")
    per = (r"每\s*(?:个)?(?:班组|小组|工作组|点位|岗位|展厅|区域|楼层|"
           r"窗口|班|组|队)(?:配置|配备|安排|配|设)?\s*")
    tail = r"[^。；]{0,60}?(?:共计|合计|总计|总人数|共需|共|需)\s*" + COUNT
    p1 = re.compile(NUM + r"\s*" + grp + r"[^。；]{0,14}?" + per + COUNT + tail)
    p2 = re.compile(per + COUNT + r"[^。；]{0,14}?" + NUM + r"\s*" + grp + tail)
    for s, loc in sents:
        m = p1.search(s)
        if m:
            g, per_v, unit, claimed, cunit = (num(m.group(1)), num(m.group(3)),
                                              m.group(4), num(m.group(5)),
                                              m.group(6))
        else:
            m = p2.search(s)
            if not m:
                continue
            per_v, unit, g, claimed, cunit = (num(m.group(1)), m.group(2),
                                              num(m.group(3)), num(m.group(5)),
                                              m.group(6))
        if None in (g, per_v, claimed):
            continue
        if cunit != unit and {cunit, unit} != {"人", "名"}:
            continue
        if g * per_v != claimed:
            al.flag("multiply",
                    f"计数复算[multiply] {g}组/班x每组{per_v}{unit} "
                    f"复算共{g*per_v}{unit} != 声称共{claimed}{unit} "
                    f"差额{g*per_v-claimed} @{loc} 证据 {s[:90]}",
                    key=("multiply", g, per_v, claimed, unit))


def lane_ratio_claim(sents, al):
    for i, (s, loc) in enumerate(sents):
        if len(re.findall(r"\d+(?:\.\d+)?\s*%", s)) >= 3:
            continue  # pct enumeration is pct_sum lane, not ratio_claim
        for pm in re.finditer(
                r"(?:占比|比例|所占比例|占[^，。；%]{0,12}?总人数|占团队|占全体)"
                r"(?:的比例)?(?:为|是|达|：|:)?\s*(\d+(?:\.\d+)?)\s*%", s):
            claimed = float(pm.group(1))
            seg = s[:pm.start()]
            if len(labelled_counts(seg, "人")) < 2:
                back = "。".join(x[0] for x in sents[max(0, i - 3):i])
                seg = (back + "。" if back else "") + seg
            counts = labelled_counts(seg, "人")
            if not counts:
                continue
            totals = [v for lab, v, u, st, en in counts
                      if re.search(r"(?:总人数|总数|团队|全体|全员|共)$",
                                   seg[max(0, st - 6):st].strip())
                      or re.search(r"总|团队|全体", lab)]
            vals = [v for _, v, *_ in counts]
            total = totals[-1] if totals else max(vals)
            part_c = [(lab, v) for lab, v, *_ in counts if v != total]
            if not part_c or total <= 0:
                continue
            subj = s[:pm.start()]
            matched = [(lab, v) for lab, v in part_c
                       if len(lab) >= 2 and lab[-4:] in subj or
                       (len(lab) >= 4 and lab[:4] in subj)]
            lab, part = (matched or part_c)[-1]
            if part >= total:
                continue
            real = part / total * 100
            if abs(real - claimed) > 1.0:
                al.flag("ratio_claim",
                        f"计数复算[ratio_claim] {lab or '分项'}{part}人/总数"
                        f"{total}人 复算占比{real:.1f}% != 声称占比{claimed}% "
                        f"差额{real-claimed:.1f}个百分点 @{loc} 证据 {s[:90]}",
                        key=("ratio_claim", part, total, claimed))


def lane_pct_sum(sents, al):
    for i, (s, loc) in enumerate(sents):
        cm0 = re.search(r"(?:权重|占比|比例)[^。；]{0,10}?(?:合计|总计)"
                        r"(?:为|是|：|:)?\s*(\d+(?:\.\d+)?)\s*%", s)
        if cm0:
            claimed0 = float(cm0.group(1))
            parts0 = []
            seg0 = s[:cm0.start()]
            for m in re.finditer(r"(\d+(?:\.\d+)?)\s*%", seg0):
                if not THRESH.search(seg0[max(0, m.start() - 6):m.start()]):
                    parts0.append((clean_label(seg0[max(0, m.start()-16):m.start()]),
                                   float(m.group(1))))
            if len(parts0) < 3:
                back = []
                for j in range(i - 1, max(-1, i - 7), -1):
                    ps = sents[j][0]
                    pms = list(re.finditer(r"(\d+(?:\.\d+)?)\s*%", ps))
                    if len(pms) == 1 and len(ps) < 40 and \
                            not re.search(r"团队|总人数|职称|资格", ps) and \
                            not THRESH.search(
                            ps[max(0, pms[0].start() - 6):pms[0].start()]):
                        back.append((clean_label(ps[:pms[0].start()]),
                                     float(pms[0].group(1))))
                    elif back:
                        break
                parts0 = list(reversed(back)) + parts0
            if len(parts0) >= 3:
                total0 = sum(v for _, v in parts0)
                if 50 <= total0 <= 150 and abs(total0 - claimed0) > 0.5:
                    detail = ";".join(f"{lab or '分项'}={v}%" for lab, v in parts0)
                    al.flag("pct_sum",
                            f"计数复算[pct_sum] 分项[{detail}] 复算合计{total0:.1f}% "
                            f"!= 声称合计{claimed0}% 差额{total0-claimed0:.1f}个百分点 "
                            f"@{loc} 证据 {s[:90]}",
                            key=("pct_sum", tuple(v for _, v in parts0), claimed0))
                continue
        if not re.search(r"占比|权重|比例构成|构成比例", s):
            continue
        cm = re.search(r"(?:合计|总计|共计)(?:为|是|：|:)?\s*(\d+(?:\.\d+)?)\s*%", s)
        seg = s[:cm.start()] if cm else s
        parts = [(clean_label(seg[max(0, m.start() - 16):m.start()]),
                  float(m.group(1)))
                 for m in re.finditer(r"(\d+(?:\.\d+)?)\s*%", seg)
                 if not THRESH.search(seg[max(0, m.start() - 6):m.start()])]
        if len(parts) < 3:
            continue
        claimed = float(cm.group(1)) if cm else 100.0
        if not cm and not re.search(r"构成|如下|分别为", s):
            continue
        total = sum(v for _, v in parts)
        if abs(total - claimed) > 0.5:
            detail = ";".join(f"{lab or '分项'}={v}%" for lab, v in parts)
            al.flag("pct_sum",
                    f"计数复算[pct_sum] 分项[{detail}] 复算合计{total:.1f}% "
                    f"!= 声称合计{claimed}% 差额{total-claimed:.1f}个百分点 "
                    f"@{loc} 证据 {s[:90]}",
                    key=("pct_sum", tuple(v for _, v in parts), claimed))


def label_variants(lab):
    out = {lab}
    for suf in ("人员", "人数", "岗位", "设备", "数量"):
        if lab.endswith(suf) and len(lab) > len(suf) + 1:
            out.add(lab[:-len(suf)])
    return out


def bid_values_for(label, unit, bid_counts):
    units = {unit, "名" if unit == "人" else "人" if unit == "名" else unit}
    vals = []
    for lab, v, u in bid_counts:
        if u not in units or not lab:
            continue
        core = re.sub(r"(服务人员|人员|岗位|员|师)$", "", label)
        bcore = re.sub(r"(服务人员|人员|岗位|员|师)$", "", lab)
        pref = 0
        for x, y in zip(lab, label):
            if x != y:
                break
            pref += 1
        if lab == label or lab in label_variants(label) or \
                label in label_variants(lab) or \
                (len(lab) >= 3 and (lab in label or label in lab)) or \
                (len(core) >= 3 and core in lab) or \
                (len(bcore) >= 3 and bcore in label) or pref >= 4 or \
                (len(label) >= 5 and label[-5:] in lab) or \
                (len(lab) >= 5 and lab[-5:] in label):
            vals.append(v)
    return vals


def extract_requirements(tender_sents):
    reqs, seen = [], set()

    def add(kind, lab, v, unit, ev):
        lab = clean_label(lab)
        if v is None or len(lab) < 2 or lab in GENERIC:
            return
        if re.search(r"合计|总计|共计|比例|占比|每|第|投标人|采购人|招标人", lab):
            return
        if len(re.findall(r"[\u4e00-\u9fff]", lab)) < 2:
            return
        if kind == "exact" and re.search(r"总数|总人数|总数量", lab):
            return
        lab = re.sub(r"总$", "", lab)
        key = (kind, lab, v, unit)
        if key not in seen:
            seen.add(key)
            reqs.append((kind, lab, v, unit, ev))

    for s, _loc in tender_sents:
        for m in re.finditer(r"(正本|副本|电子版|电子文件|纸质版|纸质文件)"
                             r"[^，。；\d一二两三四五六七八九十]{0,6}" + NUM +
                             r"\s*份", s):
            add("exact", m.group(1), num(m.group(2)), "份", s)
        for m in re.finditer(
                r"([\u4e00-\u9fff]{2,16}?)(?:数量|人数)?"
                r"(不少于|不低于|不得少于|至少|不超过|不得超过|至多|最多|不高于)"
                r"\s*" + COUNT, s):
            kind = "min" if m.group(2) in ("不少于", "不低于", "不得少于", "至少") else "max"
            add(kind, m.group(1), num(m.group(3)), m.group(4), s)
        counts_here = labelled_counts(s)
        enum_req = len(counts_here) >= 2 and not re.search(
            r"现有|目前|原有|已建|现状", s)
        if re.search(r"须|应|要求|配置|配备|安排|设置|提供|投入|定额|分配", s) \
                or enum_req:
            for lab, v, u, st, en in counts_here:
                if u == "份" and re.search(r"正本|副本|电子", lab):
                    continue
                if re.search(r"负责完成|进行|开展|确保|满足", lab):
                    continue
                add("exact", lab, v, u, s)
    return reqs


def lane_tender(tender_text, bid_text, bid_sents, al):
    tender_sents = sentences([re.sub(r"\s+", " ", l)
                              for l in tender_text.splitlines()])
    reqs = extract_requirements(tender_sents)
    bid_counts = []
    for s, _ in bid_sents:
        for lab, v, u, *_ in labelled_counts(s):
            if lab:
                bid_counts.append((lab, v, u))
    for s, _ in bid_sents:
        for m in re.finditer(r"(正本|副本|电子版|电子文件|纸质版|纸质文件)"
                             r"[^，。；\d一二两三四五六七八九十]{0,6}" + NUM +
                             r"\s*份", s):
            if num(m.group(2)) is not None:
                bid_counts.append((m.group(1), num(m.group(2)), "份"))

    alloc_labels = re.compile(r"区|厅|楼层|层|馆|楼|室|窗口")
    for kind, lab, v, unit, ev in reqs:
        vals = bid_values_for(lab, unit, bid_counts)
        if not vals:
            continue
        sub = ("copies" if unit == "份" and lab in
               ("正本", "副本", "电子版", "电子文件", "纸质版", "纸质文件")
               else "allocation" if alloc_labels.search(lab)
               else "quota_exact" if kind == "exact" else f"quota_{kind}")
        if kind == "exact" and v not in vals:
            al.flag(sub, f"计数复算[{sub}] {lab} 招标定额{v}{unit} != "
                    f"标书{sorted(set(vals))}{unit} 差额{min(vals)-v} "
                    f"招标证据 {ev[:70]}",
                    key=(sub, lab, v, tuple(sorted(set(vals)))))
        elif kind == "min" and max(vals) < v:
            al.flag(sub, f"计数复算[{sub}] {lab} 招标要求不少于{v}{unit} "
                    f"标书{sorted(set(vals))}{unit} 差额{max(vals)-v} "
                    f"招标证据 {ev[:70]}",
                    key=(sub, lab, v, tuple(sorted(set(vals)))))
        elif kind == "max" and min(vals) > v:
            al.flag(sub, f"计数复算[{sub}] {lab} 招标要求不超过{v}{unit} "
                    f"标书{sorted(set(vals))}{unit} 差额{min(vals)-v} "
                    f"招标证据 {ev[:70]}",
                    key=(sub, lab, v, tuple(sorted(set(vals)))))

    for kind, lab, v, unit, ev in reqs:
        if kind != "min" or unit not in ("人", "名", "台", "套", "组", "件"):
            continue
        core = re.sub(r"(人员|人数|岗位|总数|总人数|团队)$", "", lab)
        for idx, (s, loc) in enumerate(bid_sents):
            prev = bid_sents[idx - 1][0] if idx > 0 else ""
            if core and core not in s and lab not in s and core not in prev:
                continue
            cm = CLAIM.search(s)
            seg = s[:cm.start()] if cm else s
            if core and core in seg:
                seg = seg[seg.find(core):]
            parts = [(l, x) for l, x, u, *_ in labelled_counts(seg, unit)
                     if l != lab and not re.search(r"总人数|总数|合计|共计", l)]
            if len(parts) >= 2 and sum(x for _, x in parts) < v:
                al.flag("quota_min_parts",
                        f"计数复算[quota_min_parts] {lab}招标要求不少于{v}{unit} "
                        f"标书分项[{fmt_parts(parts)}]{unit} 复算合计"
                        f"{sum(x for _, x in parts)}{unit} 差额"
                        f"{sum(x for _, x in parts)-v} @{loc} 证据 {s[:90]}",
                        key=("quota_min_parts", lab, v,
                             tuple(x for _, x in parts)))
                break

    bid_total = None
    for s, _ in bid_sents:
        m = re.search(r"(?:团队|项目组|全体人员|总人数|人员总数)"
                      r"[^，。；\d]{0,8}(\d+)\s*[人名]", s)
        if m:
            bid_total = int(m.group(1))
    ratio_reqs = []
    for s, _ in tender_sents:
        for m in re.finditer(
                r"([\u4e00-\u9fff]{2,14}?)(?:人员)?(?:占比|比例|所占比例)"
                r"(?:不低于|不少于|至少|不得低于)\s*(\d+(?:\.\d+)?)\s*%", s):
            ratio_reqs.append((clean_label(m.group(1)), float(m.group(2))))
        for m in re.finditer(
                r"([\u4e00-\u9fff]{2,20}?)占[^，。；%]{0,16}?的比例"
                r"(?:不低于|不少于|至少|不得低于)\s*(\d+(?:\.\d+)?)\s*%", s):
            lab0 = clean_label(m.group(1))
            lab0 = re.sub(r"^.*?(?:要求|：|:)", "", lab0)
            ratio_reqs.append((lab0, float(m.group(2))))
    for lab, min_pct in ratio_reqs:
        if True:
            if len(lab) < 2:
                continue
            for bs, bloc in bid_sents:
                if lab not in bs and not any(x in bs for x in label_variants(lab)):
                    continue
                pm = re.search(r"(?:占比|比例)(?:为|是|达|：|:)?\s*"
                               r"(\d+(?:\.\d+)?)\s*%", bs)
                if pm and float(pm.group(1)) < min_pct - 0.5:
                    al.flag("ratio_min",
                            f"计数复算[ratio_min] {lab}招标要求比例不低于"
                            f"{min_pct}% 标书声称占比{pm.group(1)}% "
                            f"差额{float(pm.group(1))-min_pct:.1f}个百分点 "
                            f"@{bloc} 证据 {bs[:90]}",
                            key=("ratio_min", lab, min_pct, pm.group(1)))
                    break
                vals = bid_values_for(lab, "人", bid_counts)
                total = bid_total
                tm = re.search(r"(?:共|总人数|团队)[^，。；\d]{0,6}(\d+)\s*[人名]", bs)
                if tm:
                    total = int(tm.group(1))
                if vals and total and min(vals) < total:
                    real = min(vals) / total * 100
                    if real < min_pct - 0.5:
                        al.flag("ratio_min",
                                f"计数复算[ratio_min] {lab}{min(vals)}人(标书多值{sorted(set(vals))})/总数"
                                f"{total}人 复算占比{real:.1f}% < 招标要求不低于"
                                f"{min_pct}% 差额{real-min_pct:.1f}个百分点 "
                                f"@{bloc} 证据 {bs[:90]}",
                                key=("ratio_min", lab, min_pct, min(vals), total))
                        break

    # per_unit: 每X<基数>配Y<单位><岗位> / <岗位>按每X<基数>配Y人
    for s, _ in tender_sents:
        for m in re.finditer(
                r"每\s*(\d+)\s*(?:张|个|台|套|间)?"
                r"([\u4e00-\u9fff]{2,8}?)(?:至少|应)?"
                r"(?:配置|配备|安排|配|设)\s*"
                r"(\d+)\s*(人|名|台|套|组|件)([\u4e00-\u9fff]{0,12})", s):
            per_base, base_word = int(m.group(1)), m.group(2)
            per_qty, unit_b = int(m.group(3)), m.group(4)
            lab_b = clean_label(m.group(5))
            lab_before = clean_label(s[:m.start()])
            base_tail = base_word[-2:]
            base_total = None
            for text in (tender_text, bid_text):
                pats = [
                    r"(\d+)\s*(?:张|个|间|台)?[^，。；\d]{0,4}" +
                    re.escape(base_tail),
                    re.escape(base_tail) +
                    r"[^，。；\d]{0,8}(\d+)\s*(?:张|个|间|台)",
                    r"(?:共|总计|合计|现有|共有|共设置|总数为|总数)"
                    r"[^，。；\d]{0,8}(\d+)",
                ]
                for pat in pats:
                    for bm in re.finditer(pat, text):
                        v = int(bm.group(1))
                        if v != per_base and v > per_base:
                            base_total = v
                            break
                    if base_total:
                        break
                if base_total:
                    break
            if not base_total:
                continue
            expected = math.ceil(base_total / per_base) * per_qty
            vals = []
            for cand in (lab_b, lab_before):
                if len(cand) >= 2:
                    vals += bid_values_for(cand, unit_b, bid_counts)
            cores = []
            for x in (lab_b, lab_before):
                cx = re.sub(r"(服务人员|人员|员|师|岗位)$", "", x)
                cores += [cx, cx[-4:], cx[-3:], x[-5:], x[-4:]]
            cores = [c for c in dict.fromkeys(cores) if len(c) >= 2]
            if not vals:
                for core in cores:
                    vals += [v for lab, v, u in bid_counts
                             if u in (unit_b, "名", "人") and core in lab]
            if True:
                # count-before-label: 配置5名专职现场管理人员
                for bm in re.finditer(
                        r"(\d+)\s*(?:人|名)([\u4e00-\u9fff]{2,12})", bid_text):
                    blab = clean_label(bm.group(2))
                    if any(c in blab or blab[-4:] in c for c in cores):
                        vals.append(int(bm.group(1)))
            if vals and max(vals) < expected:
                al.flag("per_unit",
                        f"计数复算[per_unit] 每{per_base}{base_word}配"
                        f"{per_qty}{unit_b}{lab_b or lab_before} 基数总数{base_total} "
                        f"复算应配{expected}{unit_b} 标书配{sorted(set(vals))}"
                        f"{unit_b} 差额{max(vals)-expected} 招标证据 {s[:70]}",
                        key=("per_unit", per_base, per_qty, base_total,
                             tuple(sorted(set(vals)))))

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("file")
    ap.add_argument("--tender", help="招标文本: 定额/分配/比例/每X配Y对照")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    bid_text = read_input(a.file)
    lines = [re.sub(r"\s+", " ", l) for l in bid_text.splitlines()]
    sents = sentences(lines)
    al = Alarms()
    lane_count_sum(lines, sents, al)
    lane_multiply(sents, al)
    lane_ratio_claim(sents, al)
    lane_pct_sum(sents, al)
    if a.tender:
        lane_tender(read_input(a.tender), bid_text, sents, al)
    if a.json:
        print(json.dumps({"alarms": al.items, "count": len(al.items)},
                         ensure_ascii=False, indent=1))
    else:
        for it in al.items:
            print("RISK " + it["msg"])
        print(f"count issues: {len(al.items)}")
    return 2 if al.items else 0


if __name__ == "__main__":
    sys.exit(main())
