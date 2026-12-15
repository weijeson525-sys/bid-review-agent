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
round20: ratio_min 句式扩展 (至少占/比例不小于/百分之/≥/之比/主语归一,
round19 新鲜 0/6) + per_unit 扩展 (每台配N人/每基数配N人/面积基数/
角色前置/a:b), 合成单测 tests/test_round20_counts.py, 新鲜样本复验另报.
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



# ---- round20 ratio_min / per_unit helpers ----
PCT = r"(?:(\d+(?:\.\d+)?)\s*%|百分之([一二两三四五六七八九十百]{1,5}|\d+(?:\.\d+)?))"  # round21: 百分之40 arabic
MINW = r"(?:不得低于|不低于|不得少于|不少于|不得小于|不小于|至少为|至少|最低为|最低|须达到|应达到|达到|≥|>=)"
TOTAL_RE = re.compile(
    r"(?:总人数|人员总数|团队总人数|拟派总人数|全体人员|团队人数|"
    r"拟派人员|项目团队|服务团队|团队|项目组|全体|共计|合计|共)"
    r"[^，。；\d一二两三四五六七八九十]{0,6}" + NUM + r"\s*[人名]")


def _pct(m, g1, g2):
    if m.group(g1):
        return float(m.group(g1))
    tok = m.group(g2)
    if tok is None:
        return None
    if re.fullmatch(r"\d+(?:\.\d+)?", tok):
        return float(tok)
    if tok == "百":
        return 100.0
    v = num(tok.replace("百", "十")) if "百" not in tok else None
    return float(v) if v is not None else None


def _norm_subject(raw):
    s = clean_label(raw)
    s = re.sub(r"^.*?(?:要求|规定|其中|：|:)", "", s)
    s = re.sub(r"^(?:投标人|供应商|拟派人员中|拟派团队中|团队中|项目组中|"
               r"全体人员中|服务团队中|人员中|拟派|本项目)+", "", s)
    s = re.sub(r"(?:人员|人数|者|的比例|比例|占比)$", "", s)
    return s.strip()


def subject_variants(lab):
    out = []
    cands = [lab]
    # round21: 施工管理人员中注册建造师 / 派人员中高级职称 -> tail after 中
    if "中" in lab:
        cands.append(lab.rsplit("中", 1)[-1])
    if "占" in lab:
        cands.append(lab.split("占", 1)[0])
    for base in list(cands):
        cands += [re.sub(r"^(?:具有|持有|具备|拥有)", "", base),
                  re.sub(r"^.*?(?:具有|持有|具备)", "", base),
                  re.sub(r"^(?:拟派|派|拟|本项目|项目|全体|服务|施工|现场)+",
                         "", base)]
    for cand in cands:
        cand = cand.strip()
        if len(cand) >= 2 and cand not in out and \
                not re.search(r"总人数|总数|团队|全体|比例|占比|分母", cand):
            out.append(cand)
    # attribute tail: 高级职称/中级以上职称/注册建造师资格 etc.
    m = re.search(r"([\u4e00-\u9fff]{2,8}(?:职称|资格|证书|学历|学位|"
                  r"经验|年限|专业|工程师|建造师|会计师|审计师))$", lab)
    if m and m.group(1) not in out:
        out.append(m.group(1))
    # known attribute cores anywhere in a long subject
    for core in re.findall(
            r"(?:高级|中级|初级)?(?:职称|工程师)|注册[\u4e00-\u9fff]{2,4}师|"
            r"(?:硕士|本科|博士)以上学历|专职安全员|持证上岗", lab):
        if core not in out:
            out.append(core)
    return out


def extract_ratio_reqs(tender_sents):
    reqs, seen = [], set()

    def add(raw_subj, pct, ev, denom=""):
        lab = _norm_subject(raw_subj)
        # round21: X占<分母>总 captured whole -> split subject/denominator
        if "占" in lab:
            left, right = lab.split("占", 1)
            if len(left) >= 2:
                denom = denom or re.sub(r"(?:总人数|总数|总|的)$", "", right)
                lab = left
        if "中" in lab and len(lab.rsplit("中", 1)[-1]) >= 2:
            denom = denom or lab.rsplit("中", 1)[0]
        lab = re.sub(r"(?:人员|人数)$", "", lab) if len(lab) > 4 else lab
        denom = re.sub(r"(?:总人数|总数|总|的|队伍)$", "", (denom or "").strip())
        if denom in ("分母", "全体", "") or "分母" in denom:
            denom = ""
        if pct is None or not (0 < pct <= 100) or len(lab) < 2:
            return
        if re.search(r"总人数|总数|合计|投标报价|预算|金额|价格|得分|分值", lab):
            return
        if (lab, pct) not in seen:
            seen.add((lab, pct))
            reqs.append((lab, pct, ev, denom))

    for s, _loc in tender_sents:
        # X占比/比例/份额 + min-word + P%
        for m in re.finditer(r"([\u4e00-\u9fff]{2,24}?)(?:人员|人数|者)?"
                             r"(?:占比|所占比例|所占份额|比例|份额)"
                             r"(?:须|应)?" + MINW + r"\s*" + PCT, s):
            add(m.group(1), _pct(m, 2, 3), s)
        # X占<分母>(的比例) + min-word + P% ; X至少占<分母>P%
        for m in re.finditer(r"([\u4e00-\u9fff]{2,24}?)(?:人员|人数|者)?"
                             r"(?:至少|须|应)?占[^，。；%]{0,16}?"
                             r"(?:的比例|比例)?(?:须|应)?" + MINW +
                             r"?\s*" + PCT, s):
            seg = s[m.start():m.end()]
            if re.search(r"至少|不低于|不得低于|不少于|不得少于|不小于|"
                         r"不得小于|最低|达到|≥", seg):
                dm = re.search(r"占(?:至少)?([\u4e00-\u9fff]{2,14}?)(?:的比例|比例|总人数|的|\d|百分之|至少|不低于|不得)", seg)
                add(m.group(1), _pct(m, 2, 3), s,
                    denom=dm.group(1) if dm else "")
        # X占P%以上
        for m in re.finditer(r"([\u4e00-\u9fff]{2,24}?)(?:人员|人数|者)?"
                             r"占[^，。；%]{0,12}?" + PCT + r"\s*以上", s):
            add(m.group(1), _pct(m, 2, 3), s)
        # 至少P%的<分母>应/须具有X
        for m in re.finditer(r"至少\s*" + PCT +
                             r"\s*的?([\u4e00-\u9fff]{0,12}?)"
                             r"(?:应|须|必须)(?:具有|持有|具备|为|是)"
                             r"([\u4e00-\u9fff]{2,14})", s):
            add(m.group(4), _pct(m, 1, 2), s, denom=m.group(3))
        # X与<分母>之比 + min-word + P% or 0.x
        for m in re.finditer(r"([\u4e00-\u9fff]{2,20}?)(?:人数)?与"
                             r"([^，。；]{0,12}?)之比(?:须|应)?" + MINW +
                             r"\s*(?:(\d+(?:\.\d+)?)\s*%|(0\.\d+))", s):
            pct = float(m.group(3)) if m.group(3) else float(m.group(4)) * 100
            add(m.group(1), pct, s, denom=m.group(2))
    return reqs


def part_counts_in(sent, variants):
    vals = []
    for v in variants:
        for m in re.finditer(re.escape(v) +
                             r"[^，。；\d一二两三四五六七八九十]{0,8}"
                             + NUM + r"\s*[人名]", sent):
            if num(m.group(1)) is not None and \
                    not re.search(r"占比|比例|不少于|不低于|至少",
                                  sent[max(0, m.start() - 4):m.end()]):
                vals.append(num(m.group(1)))
        for m in re.finditer(NUM + r"\s*[人名][^，。；]{0,6}?" +
                             re.escape(v), sent):
            if num(m.group(1)) is not None:
                vals.append(num(m.group(1)))
    return vals


_BASE_UNIT = r"(?:个|台|套|间|张|辆|名|人|处|座|栋|层|平方米|平米|亩)?"
_PER_VERB = r"(?:至少|应|须|必须)?(?:配置|配备|安排|设置|投入|配|设)"


def extract_per_unit_reqs(tender_sents):
    reqs, seen = [], set()

    def add(per_base, base_word, per_qty, unit_b, role, ev):
        base_word = re.sub(r"^(?:个|台|套|间|张|辆|处|座|名|人)", "", base_word or "")
        base_word = re.sub(r"(?:应|须|至少)$", "", base_word).strip()
        role = clean_label(role or "")
        role = re.sub(r"^(?:专职|兼职)?(.*?)(?:，|。|；).*$", r"\1", role)
        if per_base is None or per_qty is None or per_base <= 0 or \
                per_qty <= 0 or len(base_word) < 1 or len(role) < 2:
            return
        if re.search(r"投标人|供应商|采购人|招标", base_word + role):
            return
        key = (per_base, base_word, per_qty, unit_b, role)
        if key not in seen:
            seen.add(key)
            reqs.append((per_base, base_word, per_qty, unit_b, role, ev))

    for s, _loc in tender_sents:
        # 每X<基数>配Y<角色> (X numeric, incl. 每20张床位/每500平方米)
        for m in re.finditer(
                r"每\s*(?:个)?" + NUM + r"\s*" + _BASE_UNIT +
                r"([\u4e00-\u9fff]{1,8}?)" + _PER_VERB + r"\s*" +
                NUM + r"\s*(人|名|台|套|组|件|辆)([\u4e00-\u9fff]{2,14})", s):
            base = m.group(2)
            # 每个400平方米至少配备: unit eats 平方米, base captures 至少
            if (not base or base in ("至少", "应", "须", "必须")) and \
                    re.search(r"平方米|平米|亩", s[m.start():m.end()]):
                base = re.search(r"(平方米|平米|亩)", s[m.start():m.end()]).group(1)
            add(num(m.group(1)), base, num(m.group(3)), m.group(4),
                m.group(5), s)
        # 每<基数>配Y<角色> (X=1: 每展厅/每台设备/每个窗口)
        for m in re.finditer(
                r"每\s*(?:个|台|套|间|辆|处|座|名|人)?"
                r"([\u4e00-\u9fff]{2,8}?)" + _PER_VERB + r"\s*" +
                NUM + r"\s*(人|名|台|套|组|件|辆)([\u4e00-\u9fff]{2,14})", s):
            if re.search(r"每\s*\d|每\s*[一二两三四五六七八九十]", s[m.start():m.start() + 4]):
                continue
            add(1, m.group(1), num(m.group(2)), m.group(3), m.group(4), s)
        # <角色>按每X<基数>配Y人
        for m in re.finditer(
                r"([\u4e00-\u9fff]{2,14}?)(?:人员)?按每\s*" + NUM +
                r"\s*" + _BASE_UNIT + r"([\u4e00-\u9fff]{1,8}?)" +
                _PER_VERB + r"\s*" + NUM +
                r"\s*(人|名|台|套|组|件|辆)", s):
            add(num(m.group(2)), m.group(3), num(m.group(4)), m.group(5),
                m.group(1), s)
        # <角色>与<基数>按a:b配置 / <基数>与<角色>按a:b配置
        for m in re.finditer(
                r"([\u4e00-\u9fff]{2,12}?)与([\u4e00-\u9fff]{2,12}?)"
                r"(?:的)?(?:比例)?按\s*(\d+)\s*[:：]\s*(\d+)"
                r"\s*(?:配置|配备|安排)", s):
            a, b = int(m.group(3)), int(m.group(4))
            # role side usually ends 员/师/人员/工; base side 厅/台/床/室...
            if re.search(r"员|师|人员|工|手$", m.group(1)):
                add(b, m.group(2), a, "名", m.group(1), s)
            elif re.search(r"员|师|人员|工|手$", m.group(2)):
                add(a, m.group(1), b, "名", m.group(2), s)
    return reqs


def find_base_total(base_word, per_base, tender_text, bid_text):
    from collections import Counter
    cands = []
    tail = base_word[-3:] if len(base_word) > 3 else base_word
    for text in (tender_text, bid_text):
        for sent in re.split(r"[。；\n]", text):
            if "每" in sent and re.search(r"配|配置|配备", sent):
                continue  # requirement sentence, not a total statement
            pats = [
                r"(?:共|共有|总计|合计|总共|设置|设有|现有)\s*(\d+)\s*"
                r"(?:个|台|套|间|张|辆|名|人|处|座|栋|层)?[^，。；\d]{0,4}"
                + re.escape(tail),
                r"(\d+)\s*(?:个|台|套|间|张|辆|名|人|处|座|栋|层)\s*"
                + re.escape(tail),
                re.escape(tail) +
                r"[^，。；\d]{0,8}?(?:共|总计|合计|总数为|总数|为|：|:)\s*"
                r"(\d+)\s*(?:个|台|套|间|张|辆|名|人|处|座|栋|层)",
                re.escape(tail) + r"(?:总数|数量)\s*(?:为|：|:)?\s*(\d+)",
                re.escape(tail) + r"\s*(\d+)\s*(?:个|台|套|间|张|辆|名|人|处|座|栋|层)",
            ]
            if base_word in ("平方米", "平米", "亩"):
                pats = [r"(?:面积|建筑面积|服务面积|总面积)[^，。；\d]{0,6}"
                        r"(\d+(?:\.\d+)?)\s*" + base_word,
                        r"(\d+(?:\.\d+)?)\s*" + base_word]
            for pat in pats:
                for m in re.finditer(pat, sent):
                    v = float(m.group(1))
                    v = int(v) if v == int(v) else v
                    if v >= per_base and v > 1:
                        cands.append(v)
    if not cands:
        return None
    return Counter(cands).most_common(1)[0][0]


def role_counts_in(role, unit_b, bid_text, bid_sents, bid_counts):
    # round21 strict: fuzzy bid_values_for let 管理员 inherit a 45-person
    # team total and suppress a real per_unit alarm. Only exact/suffix
    # label matches, never total/team labels, sentence-scoped counts.
    vals = []
    cores = [role, re.sub(r"^(?:专职|兼职)", "", role),
             re.sub(r"(?:服务人员|人员|员|师|工)$", "", role)]
    # generic stripped cores （管理员->管理） match 管理人员 totals: drop
    cores = [c for c in dict.fromkeys(cores) if len(c) >= 2
             and c not in ("管理", "技术", "服务", "工作", "项目", "人员")]
    for lab, v, u in bid_counts:
        if u not in (unit_b, "名", "人") or not lab:
            continue
        if re.search(r"总人数|总数|队伍|团队|全体|合计", lab):
            continue
        if any(lab == c or lab.endswith(c) or
               (len(lab) >= 3 and c.endswith(lab)) for c in cores):
            vals.append(v)
    for core in cores:
        for bs, _loc in bid_sents:
            if core not in bs:
                continue
            for m in re.finditer(r"(\d+)\s*(?:人|名|台|套|组|件|辆)"
                                 r"[^，。；\n\d]{0,4}?" + re.escape(core), bs):
                vals.append(int(m.group(1)))
            for m in re.finditer(re.escape(core) +
                                 r"[^，。；\n\d]{0,6}(\d+)\s*(?:人|名|台|套|组|件|辆)",
                                 bs):
                gap = bs[m.start():m.end()]
                if not re.search(r"每|不少于|不低于|至少|总人数|队伍|团队", gap):
                    vals.append(int(m.group(1)))
            for m in re.finditer(r"\|[^\n|]*" + re.escape(core) +
                                 r"[^\n|]*\|\s*(\d+)\s*(?:人|名|台|套)?\s*\|", bs):
                vals.append(int(m.group(1)))
    return vals


def _total_candidates(bid_sents, denom):
    """[(sent_idx, value, sent, denom_match)] denominator totals.
    round21: totals hide as 由45人组成的X队伍 / X共30人 / 拟投入X36人 /
    现场管理人员24人, none in old TOTAL_RE vocabulary."""
    out = []
    denom_words = [denom] if denom else []
    generic = ["总人数", "人员总数", "全体人员", "拟派人员", "项目团队",
               "服务团队", "研发团队", "审计团队", "施工管理人员",
               "现场管理人员", "技术人员", "项目组", "团队"]
    for idx, (bs, _loc) in enumerate(bid_sents):
        vals = set()
        for m in TOTAL_RE.finditer(bs):
            if num(m.group(1)) is not None:
                vals.add(num(m.group(1)))
        for pat in (r"由\s*(\d+)\s*[人名](?:组成|构成)",
                    r"(\d+)\s*[人名]组成的",
                    r"(?:共|合计|总计|共计)\s*(\d+)\s*[人名]",
                    r"总人数(?:为|是|：|:)?\s*(\d+)\s*[人名]"):
            for m in re.finditer(pat, bs):
                vals.add(int(m.group(1)))
        words = denom_words + [w for w in generic if w in bs]
        for w in words:
            if w not in bs:
                continue
            for m in re.finditer(re.escape(w) +
                                 r"[^，。；\d]{0,8}?(\d+)\s*[人名]", bs):
                # skip requirement restatements / part counts after 其中
                pre = bs[max(0, m.start() - 6):m.start()]
                if re.search(r"其中|占比|比例|不低于|至少", pre):
                    continue
                vals.add(int(m.group(1)))
            for m in re.finditer(r"(?:拟投入|投入|计划配置|配置|安排|拟配置|组建|建立)"
                                 r"[^，。；\d]{0,10}?" + re.escape(w) +
                                 r"[^，。；\d]{0,4}?(\d+)\s*[人名]", bs):
                vals.add(int(m.group(1)))
        for v in vals:
            if v and v > 1:
                out.append((idx, v, bs, bool(denom and denom in bs)))
    return out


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

    # ---- ratio_min (round20 扩展) ----
    # 句式: X占比/比例不低于|不得低于|不少于|不小于|不得小于|至少 P% /
    # X占<分母>(的比例)不低于P% / X至少占<分母>P% / 至少P%的<分母>应具有X /
    # X占P%以上 / X与总人数之比不低于P%(或0.x) / 百分之X / ≥P%.
    # round19 新鲜复验 0/6 主因: 招标主语长句(拟派人员中具有高级职称者)
    # 与标书短主语(具有高级职称者8人)对不上 -> 主语归一+变体匹配;
    # 分子分母同句配对优先, 跨句仅在分子/分母各唯一时判(防误报拼凑).
    for lab, min_pct, ev, denom in extract_ratio_reqs(tender_sents):
        variants = subject_variants(lab)
        if not variants:
            continue
        flagged = False
        # claimed-pct lane (skip restated requirement 不低于P%)
        for bs, bloc in bid_sents:
            if not any(v in bs for v in variants):
                continue
            for pm in re.finditer(r"(?:占比|比例|占[^，。；%]{0,14}?|为|达)"
                                  r"\s*(\d+(?:\.\d+)?)\s*%", bs):
                pre = bs[max(0, pm.start() - 8):pm.start()]
                if re.search(r"不低于|不得低于|不少于|至少|不小于",
                             pre + bs[pm.start():pm.start() + 4]):
                    continue
                if float(pm.group(1)) < min_pct - 0.5 and not flagged:
                    al.flag("ratio_min",
                            f"计数复算[ratio_min] {lab}招标要求比例不低于"
                            f"{min_pct}% 标书声称占比{pm.group(1)}% "
                            f"差额{float(pm.group(1))-min_pct:.1f}个百分点 "
                            f"@{bloc} 证据 {bs[:90]}",
                            key=("ratio_min", lab, min_pct, pm.group(1)))
                    flagged = True
        if flagged:
            continue
        # round21 denominator-aware pairing: round20 fresh misses were
        # cross-sentence part/total with many totals in the document
        # (unique-global guard blocked) and totals outside TOTAL_RE
        # vocabulary. Score pairings: same sentence > denominator-word
        # total nearby > 其中-part right after its total > unique total.
        # Flag only the best pairing; a satisfying total scoring within
        # 15 of best makes it ambiguous -> no flag (anti-拼凑 guard).
        parts = []
        for idx, (bs, bloc) in enumerate(bid_sents):
            if any(v in bs for v in variants):
                for v in part_counts_in(bs, variants):
                    parts.append((idx, v, bs, bloc))
        totals = _total_candidates(bid_sents, denom)
        uniq_totals = {t[1] for t in totals}
        for pidx, part, pbs, bloc in parts:
            scored = []
            for tidx, total, tbs, dmatch in totals:
                if not (0 < part < total):
                    continue
                dist = abs(tidx - pidx)
                if dist == 0:
                    score = 100
                elif dmatch and dist <= 4:
                    score = 85 - dist * 5
                elif dist == 1 and re.search(r"其中|含|包括", pbs[:12]):
                    score = 75
                elif dist <= 2:
                    score = 55 - dist * 5
                elif len(uniq_totals) == 1:
                    score = 30
                else:
                    continue
                scored.append((score, total, tbs))
            if not scored:
                continue
            scored.sort(reverse=True)
            best_score, best_total, best_sent = scored[0]
            real = part / best_total * 100
            if real >= min_pct - 0.5:
                continue
            ambiguous = any(
                sc >= best_score - 15 and part / tot * 100 >= min_pct - 0.5
                for sc, tot, _ in scored[1:])
            if ambiguous:
                continue
            al.flag("ratio_min",
                    f"计数复算[ratio_min] {lab}{part}人/总数{best_total}人 "
                    f"复算占比{real:.1f}% < 招标要求不低于{min_pct}% "
                    f"差额{real-min_pct:.1f}个百分点 @{bloc} "
                    f"证据 {pbs[:70]} 分母证据 {best_sent[:60]} "
                    f"招标证据 {ev[:60]}",
                    key=("ratio_min", lab, min_pct, part, best_total))
            break

    # ---- per_unit (round20 扩展) ----
    # 句式: 每X<基数>配Y<角色> / 每台<设备>配N人 / 每<基数>配N人(X=1) /
    # 每个<基数>至少配备N名<角色> / <角色>按每X<基数>配Y人 /
    # 每X平方米配Y名<角色> / <角色>与<基数>按a:b配置.
    # 基数总数多形态抽取(共N个X/X共N个/N张床位/面积N平方米),
    # 角色数多形态(角色N人/配置N名角色/表格行), 任一满足即放行.
    for req in extract_per_unit_reqs(tender_sents):
        per_base, base_word, per_qty, unit_b, role, ev = req
        base_total = find_base_total(base_word, per_base,
                                     tender_text, bid_text)
        if not base_total:
            continue
        expected = math.ceil(base_total / per_base) * per_qty
        vals = role_counts_in(role, unit_b, bid_text, bid_sents, bid_counts)
        if vals and max(vals) < expected:
            al.flag("per_unit",
                    f"计数复算[per_unit] 每{per_base}{base_word}配"
                    f"{per_qty}{unit_b}{role} 基数总数{base_total} "
                    f"复算应配{expected}{unit_b} 标书配{sorted(set(vals))}"
                    f"{unit_b} 差额{max(vals)-expected} 招标证据 {ev[:70]}",
                    key=("per_unit", per_base, base_word, per_qty,
                         base_total, tuple(sorted(set(vals)))))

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
