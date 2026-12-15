#!/usr/bin/env python3
"""Candidate v2 (round24 C): relational-inference deterministic lane.
Cross-volume relations a keyword scan cannot see:
 alias short->full legal person vs bidder / tax-excl quote x rate vs tax-incl cap /
 partitioned counts summed vs merged-scope requirement / addendum override vs bid old value /
 cert issue+validity-years (or stated expiry) vs bid deadline.
Round24 sentence-form fixes over round22/23 isolated version, tuned ONLY on
round23 diagnostic set: ISO/slash/dot dates + stated-expiry compare; addendum
segment cut by volume marker + generic item extraction (事项为X原值a改为b etc);
alias quoted full name / 以下简称 reverse form / 投标人记为 / bidder frequency
fallback; scope requirement with intervening text, wider partition names.
Usage: check_relations.py TENDER.txt BID.txt  (volumes separated by === name ===)
Exit 2 if alarms, 0 if none, 2+stderr on empty input. Never guesses missing links.
"""
import re, sys, datetime, collections

def num(s): return float(s.replace(",", ""))

DATE = r"(\d{4})\s*(?:年|[-/.])\s*(\d{1,2})\s*(?:月|[-/.])\s*(\d{1,2})\s*日?"
def mkdate(m, base=1):
    try: return datetime.date(int(m.group(base)), int(m.group(base+1)), int(m.group(base+2)))
    except ValueError: return None

COMPANY = r"([\u4e00-\u9fa5A-Za-z0-9]{4,30}?(?:有限公司|公司))"
VAL = r"([^\s,，。；、：:「」“”]{1,14})"

def _val_ok(v):
    return bool(re.search(r"\d", v)) or v.endswith(("职称", "级"))

def _norm_val(v):
    v = re.sub(r"^(?:原值|原为|原定|所列|原列)", "", v)
    return re.sub(r"\s+", "", v).translate(str.maketrans("０１２３４５６７８９", "0123456789"))

def alarms(tender, bid):
    out = []
    # --- tax: incl cap vs excl total x rate (or stated incl total) ---
    cap = None
    for m in re.finditer(r"(?:最高限价|限价|预算|控制价)[^。；\n]{0,30}?([\d,]+(?:\.\d+)?)\s*(万元|元)", tender):
        seg = tender[max(0, m.start()-20):m.end()+20]
        if "含税" in seg:
            cap = num(m.group(1)) * (1 if m.group(2) == "万元" else 1e-4); break
    rate = None
    m = re.search(r"(?:增值税)?税率[^%\d]{0,8}(\d+(?:\.\d+)?)\s*%", bid) or \
        re.search(r"(?:增值税)?税率[^%\d]{0,8}(\d+(?:\.\d+)?)\s*%", tender)
    if m: rate = float(m.group(1))
    if cap:
        tax_alarm = None
        for m in re.finditer(r"(?:投标总价|总报价|报价总价|投标报价|报价合计|总价)[^。；\n]{0,25}?([\d,]+(?:\.\d+)?)\s*(万元|元)", bid):
            prefix = bid[max(0, m.start()-6):m.start()]
            suffix = re.split(r"[。；\n]", bid[m.end():m.end()+15])[0]
            seg = bid[max(0, m.start()-15):m.end()+40]
            val = num(m.group(1)) * (1 if m.group(2) == "万元" else 1e-4)
            is_excl = "不含税" in suffix or "不含税" in prefix or ("不含税" in seg and "含税" not in prefix and "含税" not in suffix)
            is_incl = not is_excl and ("含税" in prefix or "含税" in suffix)
            if is_excl and rate:
                incl = val * (1 + rate/100)
                if incl > cap + 1e-9:
                    tax_alarm = f"TAX 超限价: 不含税总价{val}万元×(1+{rate}%)={incl:.2f}万元 > 含税限价{cap}万元"
                    break
            elif is_incl and val > cap + 1e-9:
                tax_alarm = f"TAX 超限价: 含税总价{val}万元 > 含税限价{cap}万元"
                break
        if tax_alarm: out.append(tax_alarm)

    # --- scope merge: partitioned counts vs merged requirement ---
    req = None
    for m in re.finditer(r"(?:合并|合计|总计)[^。；\n]{0,40}?(?:须|应|不得少于|不少于|达到|达|≥|>=)[^。；\n0-9]{0,25}?(\d+)\s*(组|套|台|人|个|间|处)", tender):
        req = (int(m.group(1)), m.group(2)); break
    if req:
        parts = {}
        for m in re.finditer(r"([\u4e00-\u9fa5]{1,5}?(?:展厅|厅|区|层|馆|楼|室))[^。；\n]{0,20}?(\d+)\s*" + req[1], bid):
            name = m.group(1)
            if name.startswith(("两", "合并", "合计", "总计", "各", "每")) or "合并" in name:
                continue
            parts.setdefault(name, int(m.group(2)))
        if len(parts) >= 2 and sum(parts.values()) < req[0]:
            out.append(f"SCOPE 范围合并不足: {'+'.join(f'{k}{v}' for k, v in parts.items())}={sum(parts.values())}{req[1]} < 合并要求{req[0]}{req[1]}")

    # --- addendum override ---
    add = ""
    mm = re.search(r"===\s*tender_addendum\s*===(.*?)(?====|\Z)", tender, re.S)
    if mm: add = mm.group(1)
    elif "补遗" in tender: add = tender[tender.index("补遗"):]
    main = tender.split("tender_addendum")[0]
    corrections = []  # (item, old, new)
    pair_pats = [
        r"(?:由|原值|原为|原定|从)\s*[“「]?" + VAL + r"[”」]?\s*(?:现)?(?:改为|更正为|调整为|变更为|调整至|更正至|修订为)\s*[“「]?" + VAL,
        r"(?:为|是)\s*[“「]?" + VAL + r"[”」]?\s*[，,]\s*现(?:将[^，。；\n]{0,10}?)?(?:调整为|更正为|改为|变更为)\s*[“「]?" + VAL,
        r"(?:所列|原列|原载)\s*[“「]?" + VAL + r"[”」]?\s*(?:改为|更正为|调整为|变更为)\s*[“「]?" + VAL,
    ]
    for pat in pair_pats:
        for m in re.finditer(pat, add):
            old, new = _norm_val(m.group(1)), _norm_val(m.group(2))
            if old == new or not (_val_ok(old) and _val_ok(new)): continue
            look = add[max(0, m.start()-60):m.start()]
            item = None
            ims = re.findall(r"(?:更正|调整|变更)?事项为\s*([\u4e00-\u9fa5]{2,10})", look)
            im = None
            if ims:
                class _M:
                    def group(self, i): return ims[-1]
                im = _M()
            im = im or re.search(r"([\u4e00-\u9fa5]{2,10}?)(?:原值|原为|原定)(?:为)?\s*[“「]?[\w\u4e00-\u9fa5]{0,14}?\s*[，,]?\s*(?:本次|现)?\s*$", look) or \
                 re.search(r"(?:现就|就|关于|对)\s*([\u4e00-\u9fa5]{2,10}?)(?:作出|进行|发布|的|，|,|$)", look)
            if im: item = im.group(1)
            if not item:
                im = re.search(r"([\u4e00-\u9fa5]{2,10}?)(?:原值|原为|原定|为|是)?\s*$", look.rstrip("，,：: "))
                if im:
                    item = re.sub(r"^(?:本次|本册|现|将|该|原招标文件|招标正文|正文|采购文件|相关条款|条款)+", "", im.group(1))
            if item and len(item) >= 2:
                corrections.append((item, old, new))
    # noun pass: item更正为new in addendum, old value in main (generic item scan)
    for m in re.finditer(r"([\u4e00-\u9fa5]{2,10}?)(?:更正为|调整为|变更为)\s*[“「]?" + VAL, add):
        item, new = m.group(1), _norm_val(m.group(2))
        item = re.sub(r"^(?:本次|本册|现|将|该事项|事项)+", "", item)
        if not _val_ok(new) or any(c[0] == item for c in corrections): continue
        om = re.search(re.escape(item) + r"[^。；\n]{0,16}?(\d+(?:\.\d+)?(?:年|小时|份|人|课时|日|天|套|次|个月)|每月\d+次|[高中低]级职称)", main)
        if om and _norm_val(om.group(1)) != new:
            corrections.append((item, _norm_val(om.group(1)), new))
    seen_items = set(); seen_pairs = set()
    for item, old, new in corrections:
        if item in seen_items or (old, new) in seen_pairs: continue
        key = item[-6:] if len(item) > 6 else item
        bid_hit = re.search(re.escape(key) + r"[^。；\n]{0,25}" + re.escape(old), bid) or \
                  re.search(re.escape(old) + r"[^。；\n]{0,12}" + re.escape(key), bid)
        if not bid_hit: continue
        if re.search(re.escape(key) + r"[^。；\n]{0,25}" + re.escape(new), bid):
            continue  # bid commits new value: compliant
        seen_items.add(item); seen_pairs.add((old, new))
        out.append(f"ADDENDUM 补遗覆盖未响应: {item}已由{old}改为{new},投标仍为{old}")

    # --- alias legal person ---
    bidder = None
    for pat in [r"投标人全称\s*(?:登记为|记为|载明为|为|：|:)\s*" + COMPANY,
                r"投标人\s*(?:为|：|:)\s*" + COMPANY,
                r"(?:文件|响应|投标文件)由\s*" + COMPANY + r"(?:提交|出具)",
                COMPANY + r"(?:提交|出具)(?:本|该)?(?:商务|投标)?文件",
                COMPANY + r"(?:提交|出具)"]:
        m = re.search(pat, bid)
        if m:
            bidder = re.split(r"[为由]", m.group(1))[-1]
            break
    if not bidder:
        cnt = collections.Counter(re.findall(COMPANY, bid))
        if cnt:
            top, n = cnt.most_common(1)[0]
            if n >= 2 and (len(cnt) == 1 or n > cnt.most_common(2)[1][1]):
                bidder = top
    alias = {}
    alias_spans = []
    for pat in [r"[「“]([\u4e00-\u9fa5]{2,10})[」”]\s*(?:系|为|指|对应)\s*[「“]?" + COMPANY + r"[」”]?(?:的简称|简称)?",
                COMPANY + r"[（(]以下简称\s*[「“]?([\u4e00-\u9fa5]{2,10})[」”]?[）)]",
                r"简称\s*[「“]?([\u4e00-\u9fa5]{2,10})[」”]?\s*(?:对应|系|为|指)\s*[「“]?" + COMPANY,
                r"([\u4e00-\u9fa5]{2,6})系\s*[「“]?" + COMPANY + r"[」”]?的简称"]:
        for m in re.finditer(pat, bid):
            if "以下简称" in pat:
                full, short = m.group(1), m.group(2)
            else:
                short, full = m.group(1), m.group(2)
            alias.setdefault(short, full)
            alias_spans.append(m.span())
    if bidder and alias:
        rest = bid
        for s, e in sorted(alias_spans, reverse=True):
            rest = rest[:s] + " " + rest[e:]
        for short, full in alias.items():
            if full == bidder: continue
            if re.search(r"(?:业绩|合同)[^。；\n]{0,40}" + re.escape(short), rest) or \
               re.search(re.escape(short) + r"[^。；\n]{0,20}(?:签署|签订)", rest) or \
               re.search(r"签署主体[^。；\n]{0,12}" + re.escape(short), rest):
                out.append(f"ALIAS 简称法人不符: 业绩合同方简称「{short}」={full} ≠ 投标人{bidder}")

    # --- date chain cert ---
    dl = None
    m = re.search(r"(?:投标截止|递交截止|截止日期|截止时间)[^。；\n]{0,25}?" + DATE, tender) or \
        re.search(DATE + r"[^。；\n]{0,12}(?:投标截止|递交截止)", tender)
    if m: dl = mkdate(m)
    if dl:
        expiry = None; how = ""
        m = re.search(r"(?:有效期届满|届满日|有效截止|到期日|失效日期|有效期至)[^。；\n]{0,12}?" + DATE, bid)
        if m:
            expiry = mkdate(m); how = f"证书届满{expiry}"
        if not expiry:
            yrs = None
            m = re.search(r"有效期(?:限)?(?:为|：|:)?\s*(\d+)\s*年", bid) or \
                re.search(r"有效期(?:限)?(?:为|：|:)?\s*(\d+)\s*年", tender)
            if m: yrs = int(m.group(1))
            issue = None
            m = re.search(r"(?:颁发|签发|发证|颁证|生效)(?:日期|日)?(?:为|：|:)?[^。；\n]{0,8}?" + DATE, bid) or \
                re.search(DATE + r"[^。；\n]{0,8}(?:颁发|签发|发证)", bid)
            if m: issue = mkdate(m)
            if yrs and issue:
                try: expiry = issue.replace(year=issue.year + yrs) - datetime.timedelta(days=1)
                except ValueError: expiry = issue.replace(year=issue.year + yrs, day=28) - datetime.timedelta(days=1)
                how = f"颁发{issue}+{yrs}年届满{expiry}"
        if expiry and expiry < dl:
            out.append(f"DATE 证书届满早于截止: {how} < 投标截止{dl}")
    return out

def main():
    if len(sys.argv) != 3: print(__doc__); return 2
    tender = open(sys.argv[1]).read(); bid = open(sys.argv[2]).read()
    if len(tender.strip()) < 50 or len(bid.strip()) < 50:
        print("EMPTY_INPUT 未核", file=sys.stderr); return 2
    a = alarms(tender, bid)
    for x in a: print(x)
    print(f"关系车道报警 {len(a)} 条")
    return 2 if a else 0

if __name__ == "__main__": sys.exit(main())
