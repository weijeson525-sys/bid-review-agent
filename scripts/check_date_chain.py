#!/usr/bin/env python3
"""日期链硬校验 (v1.13.0 F145 + round15 治理): deterministic date-chain
arithmetic, model never computes.

Checks in extracted bid text (tender/deadline/effective optional):
1. 质保/保修/缺陷责任/质量保证/有效期 N年|N个月|N天 + 起算日 + 声称届满日,
   paired LOCALLY (start/end within 500 chars of the period statement):
   expiry = start + period - 1 day. Global cross-pairing is banned
   (round15: 业绩竣工日/证书有效期至2027年被当期限跨文配对, 单份标书
   刷出差数十万天的假 RISK). Period numbers that are calendar years
   (有效期至2027年 / 质保期届满日期为2030年) are not periods.
2. 有效期区间复算: 自DATE起至DATE止 + 有效期N日历天 in one sentence:
   (end-start).days must equal N (日期差口径); mismatch = RISK with
   both口径 printed for人工确认.
3. 工期跨度: 开工DATE + 声称工期N日历天 + 计划竣工/完成DATE in one
   paragraph: span vs N (次日起算 span==N; 当日起算 span==N-1 also
   accepted); otherwise RISK 待人工确认. 验收DATE < 竣工/完成DATE in
   same paragraph = 倒置.
4. 交付不得早于合同生效: with --effective DATE (or tender stating
   合同生效日期为DATE) compare bid 交付日期; rule present but date
   unknown -> 未核, never guessed.
5. Labelled chain order within one paragraph only (签订<=开工<=竣工<=
   验收): cross-paragraph min-date pairing banned (业绩日期污染);
   planned final-acceptance vs planned completion also compared
   across paragraphs (计划/拟于段, 业绩段除外, 分期验收人工确认).
6. 证书覆盖截止日 (round16): bid 证书/授权/资质有效期至/为DATE
   vs 投标截止日 (--deadline 或招标原文抽取); 到期<截止日=RISK,
   无截止日=未核不猜。投标有效期不算证书。
7. 届满变体 (round16): N个月免费质保/质保期为自..起N个月期限
   表述; 招标示例届满日对照 (同起算日招标示例 vs 标书届满不同);
   减一天/对应日前一日规则下届满恰为周年对应日=RISK。
   交付<生效的生效日表述扩: 于DATE生效/生效日期约定为DATE等。
Only fires when all pieces are explicit; missing pieces = 未核.
Usage: check_date_chain.py BID.txt [--tender TENDER.txt]
       [--deadline YYYY-MM-DD] [--effective YYYY-MM-DD]
Exit 2 on RISK.
"""
import argparse
import re
import unicodedata
from calendar import monthrange
from datetime import date, timedelta

from _guard import read_input

DATE = r"(20\d{2})\s*[年\-/.]\s*(\d{1,2})\s*[月\-/.]\s*(\d{1,2})\s*[日号]?"  # r32D 号
PERIOD_LABELS = ["质量保证期", "质保期", "保修期", "缺陷责任期", "有效期"]
START_LABELS = ["起算", "竣工", "验收", "签订", "生效", "交付", "开工"]


def mk(y, m, d):
    try:
        return date(int(y), int(m), int(d))
    except ValueError:
        return None


def add_months(dt, months):
    y = dt.year + (dt.month - 1 + months) // 12
    m = (dt.month - 1 + months) % 12 + 1
    return date(y, m, min(dt.day, monthrange(y, m)[1]))


def labelled_dates(text, labels):
    out = []
    for lab in labels:
        for m in re.finditer(re.escape(lab) +
                             r"(?:(?!届满|到期)[^。；\n]){0,20}?" + DATE, text):
            dt = mk(*m.groups())
            if dt:
                out.append((lab, dt, m.start(), m.group(0)[:60]))
        for m in re.finditer(DATE + r"\s*(?:为|是|的)?\s*" + re.escape(lab), text):
            dt = mk(*m.groups())
            if dt:
                out.append((lab, dt, m.start(), m.group(0)[:60]))
    return out


def find_periods(text):
    periods = []
    for lab in PERIOD_LABELS:
        for m in re.finditer(
                re.escape(lab) + r"([^。；\n]{0,26}?)(\d+(?:\.\d+)?)\s*(年|个月|月|日历天|天|日)",
                text):
            mid, unit = m.group(1), m.group(3)
            # round29: mid swallowing digits/dot truncated 1.5年 to 5年
            if re.search(r"\d|\.", mid):
                continue
            _val = float(m.group(2)); n = int(_val)
            if _val <= 0 or mid.rstrip().endswith(("-", "－", "负")):
                continue  # round25: negative/zero period never read as positive
            if "." in m.group(2):
                _months = _val * 12 if unit == "年" else _val if unit in ("个月", "月") else 0
                if unit in ("日历天", "天", "日") or _months != int(_months):
                    continue  # non-integral month period: 未核, never truncate
                periods.append((lab, int(_months), 0, m.start(), m.group(0)[:60]))
                continue
            if re.search(r"届满|到期|至\s*$", mid):
                continue
            if unit == "年" and n > 50:
                continue
            if unit in ("个月", "月") and n > 600:
                continue
            if unit in ("日历天", "天", "日") and n > 3650:
                continue
            tail = text[m.end():m.end() + 4]
            if unit == "年" and re.match(r"\s*\d{1,2}\s*月", tail):
                continue
            months = n * 12 if unit == "年" else n if unit in ("个月", "月") else 0
            periods.append((lab, months,
                            n if unit in ("日历天", "天", "日") else 0,
                            m.start(), m.group(0)[:60]))
    for m in re.finditer(r"(?<![\d.])(\d+)\s*(年|个月|月)\s*(?:免费)?(?:质保|保修|质量保证)",
                         text):
        n, unit = int(m.group(1)), m.group(2)
        if n <= 0 or (unit == "年" and n > 50) or (unit in ("个月", "月") and n > 600):
            continue  # round25: suffix form same caps
        periods.append(("质保期", n * 12 if unit == "年" else n, 0,
                        m.start(), m.group(0)[:60]))
    out = []
    for p in sorted(periods, key=lambda x: x[3]):
        if any(p[0] == q[0] and p[1] == q[1] and p[2] == q[2]
               and abs(p[3] - q[3]) < 30 for q in out):
            continue
        out.append(p)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("file")
    ap.add_argument("--tender")
    ap.add_argument("--deadline")
    ap.add_argument("--effective")
    a = ap.parse_args()
    for _v in (a.deadline, a.effective):  # r32D 日期参数校验
        if _v:
            _p = _v.split("-")
            if len(_p) != 3 or mk(*_p) is None:
                ap.error(f"日期须为合法 YYYY-MM-DD: {_v}")
    text = unicodedata.normalize("NFKC", read_input(a.file))
    tender = unicodedata.normalize("NFKC", read_input(a.tender)) if a.tender else ""
    def _cn_date(s):
        cn = {"零":0,"〇":0,"一":1,"二":2,"三":3,"四":4,"五":5,"六":6,"七":7,"八":8,"九":9}
        def yr(m):
            y = "".join(str(cn[c]) for c in m.group(1))
            mo = m.group(2); d = m.group(3)
            def num(x):
                if x.startswith("十"): return 10 + (cn[x[1]] if len(x) > 1 else 0)
                if "十" in x:
                    a_, b_ = x.split("十"); return cn[a_]*10 + (cn[b_] if b_ else 0)
                return cn[x]
            return f"{y}-{num(mo):02d}-{num(d):02d}"
        return re.sub(r"([零〇一二三四五六七八九]{4})年([一二三四五六七八九十]{1,3})月([一二三四五六七八九十]{1,3})日", yr, s)
    text, tender = _cn_date(text), _cn_date(tender)
    risks = 0

    def flag(msg):
        nonlocal risks
        print("RISK " + msg)
        risks += 1

    starts = labelled_dates(text, START_LABELS)
    for m in re.finditer(r"自\s*" + DATE + r"\s*起", text):
        dt = mk(*m.groups())
        if dt:
            starts.append(("起算", dt, m.start(), m.group(0)[:60]))
    for m in re.finditer(r"起算日(?:为|：|:)\s*" + DATE, text):
        dt = mk(*m.groups())
        if dt:
            starts.append(("起算", dt, m.start(), m.group(0)[:60]))
    ends = labelled_dates(text, ["届满", "到期"])
    periods = find_periods(text)
    _used_ends = set()
    reported = set()
    flagged_ends = set()
    for lab, months, days, pos, ctx in periods:
        want = (["竣工", "验收", "交付", "起算"] if lab != "有效期"
                else ["签订", "生效", "签发", "起算"])
        _am = re.search(r"自(验收|竣工|交付|签订|生效|开工)之日起算", text[max(0,pos-30):pos+80])
        if _am: want = [_am.group(1), "起算"]
        cand = [x for x in starts if x[0] in want and abs(x[2] - pos) <= 500]
        local_ends = [x for x in ends if abs(x[2] - pos) <= 500]
        if not cand or not local_ends:
            continue
        # round29: prefer an end in the same sentence as the period and
        # never reuse another clause's expiry date
        def _end_key(e):
            lo, hi = min(pos, e[2]), max(pos, e[2])
            same_sent = not re.search(r"[。；\n]", text[lo:hi])
            return (e[2] in _used_ends, not same_sent, abs(e[2] - pos))
        elab, edt, _epos, ectx = min(local_ends, key=_end_key)
        _used_ends.add(_epos)
        # round25: inverted start/end is a finding, not a filter
        _near = min(cand, key=lambda x: abs(x[2] - pos))
        if _near[1] > edt:
            if (edt, _near[1]) not in reported:
                reported.add((edt, _near[1])); flagged_ends.add(edt)
                flag(f"{lab}起止倒置: 起算{_near[0]}{_near[1]} 晚于届满{edt}")
            continue
        cand = [x for x in cand if x[1] <= edt]
        if not cand:
            continue
        slab, sdt, _, _ = min(cand, key=lambda x: abs(x[2] - pos))
        expect = (add_months(sdt, months) if months
                  else sdt + timedelta(days=days)) - timedelta(days=1)
        if edt == expect:
            print(f"OK {lab} 起算{slab}{sdt} 届满{edt} (减一天规则吻合)")
        elif (sdt, expect, edt) not in reported:
            reported.add((sdt, expect, edt))
            flagged_ends.add(edt)
            flag(f"{lab}届满日不符: 起算{slab}{sdt} + {ctx} "
                 f"应届满{expect}(减一天), 文中{elab}{edt} "
                 f"差{(edt - expect).days}天 | {ectx}")
    if periods and not reported and not any(
            abs(x[2] - p[3]) <= 500 for p in periods for x in ends):
        print(f"未核 日期链三件不全(局部配对): 期限{len(periods)} "
              f"起算日{len(starts)} 届满日{len(ends)} (缺件不猜, 人工核)")

    for m in re.finditer(
            r"自\s*" + DATE + r"\s*起\s*至\s*" + DATE +
            r"\s*止[^。；\n]{0,30}?有效期[^。；\n]{0,8}?(\d+)\s*(?:个)?(?:日历天|天|日)",
            text):
        sdt, edt = mk(*m.groups()[:3]), mk(*m.groups()[3:6])
        n = int(m.group(7))
        if n > 3650:
            flag(f"有效期天数异常不可核: 声称{n}日历天超出可核范围, 人工确认")
            continue
        _incl = "含起止" in m.group(0) or "含起算日" in text[m.end():m.end()+20]
        if sdt and edt and (edt - sdt).days != n and not (_incl and (edt - sdt).days == n - 1):
            flag(f"有效期天数与起止日期不符: 自{sdt}起至{edt}止日期差"
                 f"{(edt - sdt).days}天 != 声称{n}日历天 "
                 f"(日期差口径期满应为{sdt + timedelta(days=n)}; "
                 f"含起算日口径为{(edt - sdt).days + 1}天, 人工确认口径)")
    _dl_src = a.deadline
    if not _dl_src and tender:
        _am = list(re.finditer(r"(?:补遗|改为|更正为|调整为|延至)[^。；\n]{0,30}?投标截止[^。；\n]{0,20}?" + DATE, tender)) or \
              [m for m in re.finditer(r"投标截止[^。；\n]{0,14}?" + DATE, tender)
               if not re.search(r"作废|废止|取消", tender[max(0, m.start()-12):m.start()])]
        if _am:
            _d = mk(*_am[-1].groups())
            if _d: _dl_src = _d.isoformat()
    if _dl_src:
        dl = mk(*_dl_src.split("-"))
        _seen = set()
        for m in re.finditer(r"投标(?:文件)?有效期[^。；\n]{0,12}?(\d+)\s*(?:日历天|天)", text):
            n = int(m.group(1))
            if n > 3650 or n <= 0: continue
            for em in re.finditer(r"投标(?:文件)?有效期(?:截止|至|到期)[^。；\n]{0,10}?" + DATE, text):
                if abs(em.start() - m.start()) > 300: continue
                edt = mk(*em.groups())
                if edt and dl and edt != dl + timedelta(days=n) and edt != dl + timedelta(days=n - 1) and (n, edt) not in _seen:
                    _seen.add((n, edt))
                    flag(f"有效期截止日不符: 截止{dl}+{n}天应至{dl + timedelta(days=n)}(含起算日{dl + timedelta(days=n - 1)}), 文中{edt}")

    for para in [p for p in re.split(r"\n\s*\n|\n", text) if p.strip()]:
        # round25: drop only history sentences; negated mention keeps para
        para = "。".join(s for s in re.split(r"。", para)
                         if not (("业绩" in s or "证明材料" in s)
                                 and not re.search(r"不引用|不涉及|无业绩|未引用", s)
                                 and not re.search(r"本项目|开工|工期|计划竣工|拟于", s)))
        chain = {}
        for lab in ["合同签订", "开工", "竣工", "验收"]:
            ds = [d for l, d, p, c in labelled_dates(para, [lab])
                  if not (lab == "验收" and "竣工验收" in c)]
            if ds:
                chain[lab] = min(ds)
        seq = [(l, chain[l]) for l in ["合同签订", "开工", "竣工", "验收"]
               if l in chain]
        for (l1, d1), (l2, d2) in zip(seq, seq[1:]):
            if d2 < d1:
                flag(f"日期链倒置: {l1}{d1} > {l2}{d2} | {para.strip()[:80]}")
        done = [mk(*m.groups()) for m in re.finditer(
            r"(?:竣工|完成)(?:日期)?(?:为|：|:)\s*" + DATE, para)]
        done += [mk(*m.groups()) for m in re.finditer(
            DATE + r"\s*(?:前)?(?:完成|竣工)", para)]
        done += [mk(*m.groups()) for m in re.finditer(
            r"计划于\s*" + DATE + r"\s*(?:完成|竣工)", para)]
        acc = [mk(*m.groups()) for m in re.finditer(
            r"验收(?:日期)?(?:为|：|:)\s*" + DATE, para)]
        acc += [mk(*m.groups()) for m in re.finditer(
            DATE + r"\s*(?:组织)?(?:竣工)?验收", para)]
        acc += [mk(*m.groups()) for m in re.finditer(
            r"(?:于|在)\s*" + DATE +
            r"[^。；\n]{0,16}?验收(?!合格)", para)]
        acc += [mk(*m.groups()) for m in re.finditer(
            DATE + r"[^。；\n]{0,16}?(?:组织|进行)[^。；\n]{0,8}?验收(?!合格)",
            para)]
        acc += [mk(*m.groups()) for m in re.finditer(
            r"(?:最终验收|竣工验收|项目验收)[^。；\n]{0,14}?" + DATE, para)]
        done = [d for d in done if d]
        acc = [d for d in acc if d]
        if done and acc and min(acc) < min(done):
            flag(f"日期链倒置: 验收{min(acc)} 早于竣工/完成{min(done)} "
                 f"| {para.strip()[:80]}")
        start_m = re.search(r"开工(?:日期)?(?:为|：|:)\s*" + DATE, para) or \
            re.search(r"(?:拟于|计划于|于)\s*" + DATE +
                      r"\s*(?:正式|进场)?开工", para) or \
            re.search(DATE + r"\s*(?:正式|进场)?开工", para)
        if start_m and done:
            sdt = mk(*start_m.groups())
            durs = [int(x) for x in re.findall(
                r"(?:总工期|工期|合同工期)[^。；\n]{0,12}?(\d+)\s*(?:个)?(?:日历天|天)",
                para)]
            if not durs:
                all_durs = {int(x) for x in re.findall(
                    r"(?:项目工期|总工期|合同工期)[：:\s为]*(\d+)\s*(?:个)?(?:日历天|天)",
                    text)}
                durs = sorted(all_durs) if len(all_durs) == 1 else []
            if len(set(durs)) > 1:
                flag(f"工期声明冲突: 同段多个工期{sorted(set(durs))}日历天, 待人工确认 | {para.strip()[:80]}")
            if sdt and durs:
                span = (min(done) - sdt).days
                if all(span not in (n, n - 1) for n in durs):
                    flag(f"工期跨度与声称工期不符: 开工{sdt}至竣工/完成"
                         f"{min(done)}跨度{span}天 != 声称工期{durs}日历天 "
                         f"(提前/延后须有据, 人工确认) | {para.strip()[:80]}")

    if re.search(r"工期[^。；\n]{0,12}\d+\s*个?工作日", text):
        print("未核 工期为工作日口径: 无地区/年份节假日日历输入, 不按日历天校验")
    eff = mk(*a.effective.split("-")) if a.effective else None
    if eff is None:
        for src in (tender, text):
            if not src:
                continue
            m = (re.search(r"(?:合同)?(?:约定)?生效日(?:期)?"
                           r"(?:约定为|为|：|:)\s*" + DATE, src)
                 or re.search(r"(?:合同)?(?:计划)?于\s*" + DATE +
                              r"\s*生效", src)
                 or re.search(r"合同[^。；\n]{0,30}?" + DATE +
                              r"\s*生效", src))
            if m:
                eff = mk(*m.groups())
                break
    deliveries = [mk(*m.groups()) for m in re.finditer(
        r"(?:交付(?:计划)?日期|设备进场日期|进场日期)"
        r"[^。；\n]{0,10}?" + DATE, text)]
    deliveries += [mk(*m.groups()) for m in re.finditer(
        r"(?:于|在)\s*" + DATE + r"[^。；\n]{0,20}?交付", text)]
    deliveries += [mk(*m.groups()) for m in re.finditer(
        DATE + r"\s*(?:前)?(?:完成[^。；\n]{0,10}?)?交付", text)]
    deliveries = sorted({d for d in deliveries if d})
    rule = bool(re.search(r"不得早于合同生效", tender))
    if deliveries and eff:
        for d in deliveries:
            if d < eff:
                flag(f"设备交付日期{d}早于合同生效日期{eff} "
                     f"({(eff - d).days}天)")
    elif deliveries and rule:
        print(f"未核 交付日期{deliveries} vs 合同生效日期: 招标只规定"
              f"不得早于生效日但未给生效日期, 须喂--effective后复算")

    # --- round16 lane: 证书/授权有效期覆盖投标截止日 ---
    deadline = mk(*a.deadline.split("-")) if a.deadline else None
    if deadline is None and tender:
        _ms = list(re.finditer(r"(?:补遗|改为|更正为|调整为|延至)[^。；\n]{0,30}?投标截止[^。；\n]{0,20}?" + DATE, tender)) or \
              [m for m in re.finditer(r"投标截止(?:时间|日期|日)?[^。；\n]{0,14}?" + DATE, tender)
               if not re.search(r"作废|废止|取消", tender[max(0, m.start()-12):m.start()])] or \
              list(re.finditer(DATE + r"[^。；\n]{0,10}?投标截止", tender))
        if _ms:
            deadline = mk(*_ms[-1].groups())
    cert_ends = {}
    for m in re.finditer(r"(?:证书|授权|资质|许可证)[^。；\n]{0,40}?有效期(?:为|自|：|:)?\s*" + DATE + r"\s*(?:至|到|-)\s*" + DATE, text):
        dt = mk(*m.groups()[3:6])
        if dt: cert_ends.setdefault(dt, m.group(0)[:80])
    for m in re.finditer(r"有效期(?:至|到|为)\s*" + DATE, text):
        if mk(*m.groups()) is None:
            print(f"未核 有效期日期非法不可解析: {m.group(0)[:60]}")
    for m in re.finditer(
            r"(证书|授权|资质|许可证|资格证)[^。；\n]{0,70}?"
            r"有效期(?:截止)?(?:至|到|为|：|:)?\s*" + DATE, text):
        dt = mk(*m.groups()[1:4])
        if re.match(r"\s*(?:至|到|-)", text[m.end():m.end()+4]):
            continue  # range start, end captured by range lane
        if dt and "投标" not in m.group(0):
            cert_ends.setdefault(dt, m.group(0)[:80])
    for m in re.finditer(r"有效期(?:截止)?(?:至|到)\s*" + DATE, text):
        dt = mk(*m.groups())
        ctx = text[max(0, m.start() - 70):m.end()]
        if dt and re.search(r"证书|授权|资质|许可证|资格证", ctx) \
                and "投标有效期" not in ctx and "投标文件有效" not in ctx:
            cert_ends.setdefault(dt, ctx.strip()[-80:])
    if cert_ends and deadline:
        for dt, ctx in sorted(cert_ends.items()):
            if dt < deadline:
                flag(f"证书/授权有效期未覆盖投标截止日: 有效期至{dt} "
                     f"< 截止日{deadline} 早{(deadline - dt).days}天 | {ctx}")
    elif cert_ends:
        print(f"未核 证书/授权有效期{sorted(cert_ends)} vs 投标截止日: "
              f"未喂--deadline且招标未抽到截止日, 不猜")

    # --- round16 lane: 招标示例届满对照 + 周年对应日未减一天 ---
    def sentence_pairs(src):
        pairs = []
        for sent in re.split(r"[。；\n]", src):
            if "届满" not in sent or not re.search(r"质保|保修|缺陷责任|质量保证", sent):
                continue  # round25: unrelated expiry sentences are not warranty pairs
            ds = [mk(*m.groups()) for m in re.finditer(DATE, sent)]
            ds = [x for x in ds if x]
            if len(ds) >= 2:
                pairs.append((ds[0], ds[-1], sent.strip()[:90]))
        return pairs

    bid_pairs = sentence_pairs(text)
    for tstart, texp, _ in sentence_pairs(tender):
        for bstart, bexp, bctx in bid_pairs:
            if bstart == tstart and bexp != texp \
                    and bexp not in flagged_ends:
                flagged_ends.add(bexp)
                flag(f"质保届满日与招标示例不符: 起算{bstart} 招标示例"
                     f"届满{texp}, 标书届满{bexp} "
                     f"差{(bexp - texp).days}天 | {bctx}")
    if re.search(r"(?:质保|保修|届满)[^。；\n]{0,40}(?:前一日|减一\s*天|对应日前)|(?:前一日|减一\s*天)[^。；\n]{0,40}(?:质保|保修|届满)", tender + text):
        for bstart, bexp, bctx in bid_pairs:
            if bexp in flagged_ends:
                continue
            for months in (6, 12, 18, 24, 30, 36, 48, 60):
                if bexp == add_months(bstart, months):
                    flagged_ends.add(bexp)
                    flag(f"质保届满日未减一天: 起算{bstart} +{months}个月"
                         f"对应日{bexp}, 按前一日规则应届满"
                         f"{bexp - timedelta(days=1)} | {bctx}")
                    break

    # --- round16 lane: 跨段计划验收 < 计划竣工 (业绩段除外) ---
    plan_done, plan_acc = [], []
    for para in [p for p in re.split(r"\n\s*\n|\n", text) if p.strip()]:
        para = "。".join(s for s in re.split(r"。", para)
                         if not (("业绩" in s or "证明材料" in s)
                                 and not re.search(r"不引用|不涉及|无业绩|未引用", s)
                                 and not re.search(r"本项目|开工|工期|计划竣工|拟于", s)))
        if not re.search(r"计划|拟于|承诺|我公司", para):
            continue
        for m in re.finditer(
                DATE + r"\s*(?:前)?(?:完成全部|完成项目竣工|竣工交付|"
                r"完成[^。；\n]{0,10}?竣工)", para):
            dt = mk(*m.groups())
            if dt:
                plan_done.append(dt)
        for m in re.finditer(
                r"(?:竣工|完成)(?:日期)?(?:为|：|:)\s*" + DATE, para):
            dt = mk(*m.groups())
            if dt:
                plan_done.append(dt)
        for m in re.finditer(
                DATE + r"[^。；\n]{0,16}?(?:最终验收|竣工验收|项目验收)"
                r"(?!合格)", para):
            dt = mk(*m.groups())
            if dt:
                plan_acc.append(dt)
        for m in re.finditer(
                r"(?:最终验收|竣工验收|项目验收)[^。；\n]{0,14}?" + DATE,
                para):
            dt = mk(*m.groups())
            if dt:
                plan_acc.append(dt)
    if plan_done and plan_acc and min(plan_acc) < max(plan_done):
        flag(f"日期链倒置(跨段计划): 验收{min(plan_acc)} 早于计划"
             f"竣工/完成{max(plan_done)} (分期验收须人工确认)")

    print(f"date_chain risks={risks} periods={len(periods)} "
          f"starts={len(starts)} ends={len(ends)}")
    return 2 if risks else 0


if __name__ == "__main__":
    raise SystemExit(main())
