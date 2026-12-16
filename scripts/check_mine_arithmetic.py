#!/usr/bin/env python3
"""造题算术自检门 (round16): 造雷后、盲审前脚本复算。

round15 造题有效率仅 58%: 计数雷被写自洽、口径未写进招标、
日期差算错。造题模型须为每雷给结构化 check 字段, 本门复算:
1. tender_basis / bid_quote 逐字命中 tender/bid (空白归一重试);
2. check 算术真错: 分项和 != 声称总数、届满 != 起算+期限-1天、
   证书到期 < 截止日、验收 < 竣工、含税/下浮/单价复算不符等;
3. check 关键数值/日期在 tender+bid 原文出现 (防造题自说自话);
4. correct 含复算正确值 (防 correct 本身算错)。
任一不过 = 该雷不得进盲审分母 (打回重造或剔除并计数)。
有效率口径须双报: 原始有效率=裁判valid/造题总数,
过门有效率=裁判valid/过门数; 只报后者是刷率。

check 类型与字段:
  count_sum/amount_sum {parts:[n..], claimed_total}
  quota {tender_qty, bid_qty}                (bid<tender)
  allocation {tender_parts:[..], bid_parts:[..]} (逐项有差)
  unit_price {qty, unit_price, claimed_line_total}
  tax {net, tax_rate_pct, claimed_tax, claimed_gross}
  discount {base, discount_rate_pct, claimed_after}  下浮率%
  date_expiry {start, period_months, claimed_expiry}
  date_interval/duration_span {start, end, claimed_days}
  date_order {first_date, second_date}       (second<first, 如验收<竣工)
  cert_deadline {deadline, cert_expiry}      (cert<deadline)
  delivery_effective {effective, delivery}   (delivery<effective)
日期 ISO YYYY-MM-DD。

Usage:
  check_mine_arithmetic.py SAMPLE_DIR...   # 每目录 tender/bid/mines.json
  check_mine_arithmetic.py --gen gen.json  # {tender,bid,mines}
  [--json-out report.json]
Exit 2 任一雷不过门。
"""
import argparse
import json
import os
import re
import sys
from calendar import monthrange
from datetime import date, timedelta


def d(s):
    # round31 D: strict full match; "2027-13-45junk" must not parse
    t = str(s).strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", t):
        raise ValueError(f"bad date: {s!r}")
    return date.fromisoformat(t)


def add_months(dt, months):
    y = dt.year + (dt.month - 1 + months) // 12
    m = (dt.month - 1 + months) % 12 + 1
    return date(y, m, min(dt.day, monthrange(y, m)[1]))


def num_variants(n):
    out = set()
    if isinstance(n, float) and n == int(n):
        n = int(n)
    out.add(str(n))
    if isinstance(n, (int, float)):
        out.add(f"{n:,.2f}".rstrip("0").rstrip("."))
        out.add(f"{n:,.0f}" if float(n) == int(n) else f"{n:.2f}")
        if abs(n) >= 10000 and float(n) % 10000 == 0:
            out.add(str(int(n) // 10000) + "万")  # unit required
    return {x for x in out if x}


def date_variants(dt):
    return {dt.isoformat(), f"{dt.year}年{dt.month}月{dt.day}日",
            f"{dt.year}年{dt.month:02d}月{dt.day:02d}日",
            f"{dt.year}/{dt.month}/{dt.day}"}


def present(variants, text):
    # round31 D: numeric variants need digit boundaries (25 in 250)
    for v in variants:
        if re.search(r"\d", v):
            if re.search(r"(?<![\d,.])" + re.escape(v) + r"(?![\d,.])",
                         text):
                return True
        elif v in text:
            return True
    return False


def recompute(chk):
    """Return (error_exists, correct_value_variants, detail, key_variants_list)"""
    t = chk.get("type")
    if t in ("count_sum", "amount_sum"):
        s = sum(chk["parts"])
        return (abs(s - chk["claimed_total"]) > 0.005, num_variants(s),
                f"parts和={s} claimed={chk['claimed_total']}",
                [num_variants(x) for x in chk["parts"]] +
                [num_variants(chk["claimed_total"])])
    if t == "quota":
        return (chk["bid_qty"] < chk["tender_qty"],
                num_variants(chk["tender_qty"]),
                f"tender={chk['tender_qty']} bid={chk['bid_qty']}",
                [num_variants(chk["tender_qty"]),
                 num_variants(chk["bid_qty"])])
    if t == "allocation":
        tp, bp = chk["tender_parts"], chk["bid_parts"]
        diff = len(tp) == len(bp) and any(x != y for x, y in zip(tp, bp))
        # round18: correct须含不符位置的招标正确值, 任一分项值不算
        correct_vars = set()
        for x, y in zip(tp, bp):
            if x != y:
                correct_vars |= num_variants(x)
        return (diff, correct_vars,
                f"tender={tp} bid={bp}",
                [num_variants(x) for x in tp + bp])
    if t == "unit_price":
        s = chk["qty"] * chk["unit_price"]
        return (abs(s - chk["claimed_line_total"]) > 0.005,
                num_variants(s),
                f"{chk['qty']}x{chk['unit_price']}={s} "
                f"claimed={chk['claimed_line_total']}",
                [num_variants(chk["qty"]), num_variants(chk["unit_price"]),
                 num_variants(chk["claimed_line_total"])])
    if t == "tax":
        tax = round(chk["net"] * chk["tax_rate_pct"] / 100, 2)
        gross = round(chk["net"] + tax, 2)
        bad = (abs(tax - chk["claimed_tax"]) > 0.01 or
               abs(gross - chk["claimed_gross"]) > 0.01)
        return (bad, num_variants(gross) | num_variants(tax),
                f"net={chk['net']} rate={chk['tax_rate_pct']}% "
                f"tax应={tax} gross应={gross} claimed_tax="
                f"{chk['claimed_tax']} claimed_gross={chk['claimed_gross']}",
                [num_variants(chk["net"]),
                 num_variants(chk["tax_rate_pct"]) |
                 {f"{chk['tax_rate_pct']}%"},
                 num_variants(chk["claimed_tax"]),
                 num_variants(chk["claimed_gross"])])
    if t == "discount":
        after = round(chk["base"] * (1 - chk["discount_rate_pct"] / 100), 2)
        return (abs(after - chk["claimed_after"]) > 0.01,
                num_variants(after),
                f"base={chk['base']} 下浮{chk['discount_rate_pct']}% "
                f"应={after} claimed={chk['claimed_after']}",
                [num_variants(chk["base"]),
                 num_variants(chk["discount_rate_pct"]) |
                 {f"{chk['discount_rate_pct']}%"},
                 num_variants(chk["claimed_after"])])
    if t == "date_expiry":
        start, claimed = d(chk["start"]), d(chk["claimed_expiry"])
        expect = add_months(start, int(chk["period_months"])) - timedelta(1)
        return (claimed != expect, date_variants(expect),
                f"start={start} +{chk['period_months']}月-1天应={expect} "
                f"claimed={claimed} 差{(claimed-expect).days}天",
                [date_variants(start),
                 num_variants(chk["period_months"]) |
                 {f"{chk['period_months']}个月",
                  f"{chk['period_months']}月"},
                 date_variants(claimed)])
    if t in ("date_interval", "duration_span"):
        start, end = d(chk["start"]), d(chk["end"])
        span = (end - start).days
        return (span != int(chk["claimed_days"]) and
                span + 1 != int(chk["claimed_days"]),
                num_variants(span) | num_variants(span + 1),
                f"{start}->{end} 差={span}天(含首尾{span+1}) "
                f"claimed={chk['claimed_days']}",
                [date_variants(start), date_variants(end),
                 num_variants(chk["claimed_days"])])
    if t == "date_order":
        f, s = d(chk["first_date"]), d(chk["second_date"])
        return (s < f, date_variants(f),
                f"first={f} second={s} second早{(f-s).days}天",
                [date_variants(f), date_variants(s)])
    if t == "cert_deadline":
        dl, cert = d(chk["deadline"]), d(chk["cert_expiry"])
        return (cert < dl, date_variants(dl),
                f"deadline={dl} cert_expiry={cert} 早{(dl-cert).days}天",
                [date_variants(dl), date_variants(cert)])
    if t == "delivery_effective":
        eff, dlv = d(chk["effective"]), d(chk["delivery"])
        return (dlv < eff, date_variants(eff),
                f"effective={eff} delivery={dlv} 早{(eff-dlv).days}天",
                [date_variants(eff), date_variants(dlv)])
    raise ValueError(f"unknown check type {t!r}")


def check_sample(name, tender, bid, mines):
    rows = []
    seen_checks = set()
    both = tender + "\n" + bid
    for m in mines:
        fails = []
        for field, doc in (("tender_basis", tender), ("bid_quote", bid)):
            q = m.get(field, "")
            if not str(q).strip():
                fails.append(f"{field}为空")
            elif q not in doc and re.sub(r"\s+", "", q) not in \
                    re.sub(r"\s+", "", doc):
                fails.append(f"{field}未逐字命中")
        chk = m.get("check")
        if chk:
            key = json.dumps(chk, sort_keys=True, ensure_ascii=False)
            if key in seen_checks:
                fails.append("同一样本check重复(重复雷)")
            seen_checks.add(key)
        detail = ""
        if not chk:
            fails.append("缺check字段")
        else:
            try:
                bad, correct_vars, detail, key_vars = recompute(chk)
                if not bad:
                    fails.append(f"算术其实自洽({detail})")
                missing = [sorted(v)[0] for v in key_vars
                           if not present(v, both)]
                if missing:
                    fails.append(f"check关键值不在原文:{missing}")
                if not present(correct_vars, m.get("correct", "")):
                    fails.append(f"correct未含复算正确值({detail})")
            except Exception as e:  # noqa: BLE001
                fails.append(f"check复算异常:{e}")
        rows.append({"sample": name, "id": m.get("id"),
                     "cat": m.get("cat", ""), "pass": not fails,
                     "fails": fails, "detail": detail})
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("samples", nargs="*")
    ap.add_argument("--gen")
    ap.add_argument("--json-out")
    a = ap.parse_args()
    rows = []
    if a.gen:
        g = json.load(open(a.gen))
        rows += check_sample(os.path.basename(a.gen), g["tender"],
                             g["bid"], g["mines"])
    for s in a.samples:
        mines = json.load(open(os.path.join(s, "mines.json")))
        rows += check_sample(os.path.basename(s.rstrip("/")),
                             open(os.path.join(s, "tender.txt")).read(),
                             open(os.path.join(s, "bid.txt")).read(), mines)
    if not rows:
        print("未核 无样本输入", file=sys.stderr)
        return 2
    for r in rows:
        print(f"{'PASS' if r['pass'] else 'FAIL'} {r['sample']}{r['id']} "
              f"{r['cat']} {r['detail']}"
              + (f" | {'; '.join(r['fails'])}" if r["fails"] else ""))
    npass = sum(r["pass"] for r in rows)
    print(f"mine_gate pass={npass}/{len(rows)}={npass/len(rows):.1%}")
    if a.json_out:
        json.dump({"rows": rows, "pass": npass, "total": len(rows)},
                  open(a.json_out, "w"), ensure_ascii=False, indent=1)
    return 0 if npass == len(rows) else 2


if __name__ == "__main__":
    sys.exit(main())
