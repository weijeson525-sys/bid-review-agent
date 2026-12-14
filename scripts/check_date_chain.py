#!/usr/bin/env python3
"""日期链硬校验 (v1.13.0, 借鉴 W02 增强器 F145 质保期届满减一天 +
日期链模板): deterministic date-chain arithmetic, model never computes.

Checks in extracted bid/tender text:
1. 质保期/保修期/缺陷责任期/有效期 N年|N个月 + 起算日(竣工/验收/签订/
   生效/交付日期) + 文中声称的届满/到期日: expiry = start + period - 1 day
   (inclusive-exclusive: period starting on day X ends day before the
   same calendar day N years/months later). Mismatch = RISK.
2. 有效期 N天 from a stated start date vs stated end date (same -1 rule).
3. Labelled chain order: 合同签订 <= 开工 <= 竣工 <= 验收 <= 质保届满,
   any inversion = RISK.
Only fires when start, period and claimed end are all explicit in text;
missing pieces are reported as 未核, never guessed.
Usage: check_date_chain.py EXTRACTED.txt ; exit 2 on RISK.
"""
import re
import sys
from calendar import monthrange
from datetime import date, timedelta

from _guard import read_input

DATE = r"(20\d{2})\s*[年\-/.]\s*(\d{1,2})\s*[月\-/.]\s*(\d{1,2})\s*日?"
PERIOD_LABELS = ["质保期", "保修期", "缺陷责任期", "质量保证期", "有效期"]
START_LABELS = ["起算", "竣工", "验收", "签订", "生效", "交付", "开工"]
END_LABELS = ["届满", "到期", "截止", "至"]
CHAIN = ["合同签订", "开工", "竣工", "验收", "质保届满"]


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
        for m in re.finditer(re.escape(lab) + r"[^。；\n]{0,20}?" + DATE, text):
            dt = mk(*m.groups())
            if dt:
                out.append((lab, dt, m.group(0)[:60]))
        for m in re.finditer(DATE + r"\s*(?:为|是|的)?\s*" + re.escape(lab), text):
            dt = mk(*m.groups())
            if dt:
                out.append((lab, dt, m.group(0)[:60]))
    return out


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    text = read_input(sys.argv[1])
    risks = 0
    starts = labelled_dates(text, START_LABELS)
    # dedup same date under several labels; warranty-type periods only
    # start from 竣工/验收/交付, validity from 签订/生效/签发
    seen, dedup = set(), []
    for lab, dt, ctx in starts:
        if dt not in seen:
            seen.add(dt); dedup.append((lab, dt, ctx))
    starts = dedup
    ends = labelled_dates(text, ["届满", "到期"])
    periods = []
    for lab in PERIOD_LABELS:
        for m in re.finditer(
                re.escape(lab) + r"[^。；\n]{0,12}?(\d+)\s*(年|个月|月|天|日)", text):
            n, unit = int(m.group(1)), m.group(2)
            months = n * 12 if unit == "年" else n if unit in ("个月", "月") else 0
            periods.append((lab, months, n if unit in ("天", "日") else 0,
                            m.group(0)[:60]))
    if periods and starts and ends:
        reported = set()
        for lab, months, days, ctx in periods:
            want = (["竣工", "验收", "交付"] if lab != "有效期"
                    else ["签订", "生效", "签发", "起算"])
            cand = [x for x in starts if x[0] in want] or starts
            for slab, sdt, _ in cand:
                expect = (add_months(sdt, months) if months
                          else sdt + timedelta(days=days)) - timedelta(days=1)
                # Pair with the NEAREST claimed end only, so multiple
                # periods do not cross-fire; but report any mismatch
                # however large (audit H9: >366d used to pass silently).
                elab, edt, ectx = min(ends, key=lambda e: abs((e[1] - expect).days))
                if edt == expect:
                    print(f"OK {lab} 起算{slab}{sdt} 届满{edt} "
                          f"(减一天规则吻合)")
                elif (lab, expect, edt) not in reported:
                    reported.add((lab, expect, edt))
                    print(f"RISK {lab}届满日不符: 起算{slab}{sdt} + "
                          f"{ctx} 应届满{expect}(减一天), 文中{elab}{edt} "
                          f"差{(edt - expect).days}天 | {ectx}")
                    risks += 1
    elif periods:
        print(f"未核 日期链三件不全: 期限{len(periods)} 起算日{len(starts)} "
              f"届满日{len(ends)} (缺件不猜, 人工核)")
    chain = {}
    for lab in CHAIN:
        ds = labelled_dates(text, [lab])
        if ds:
            chain[lab] = min(d for _, d, _ in ds)
    seq = [(lab, chain[lab]) for lab in CHAIN if lab in chain]
    for (l1, d1), (l2, d2) in zip(seq, seq[1:]):
        if d2 < d1:
            print(f"RISK 日期链倒置: {l1}{d1} > {l2}{d2}")
            risks += 1
    print(f"date_chain risks={risks} periods={len(periods)} "
          f"starts={len(starts)} ends={len(ends)} chain={len(seq)}")
    return 2 if risks else 0


if __name__ == "__main__":
    raise SystemExit(main())
