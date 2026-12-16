#!/usr/bin/env python3
"""Round28 C: addendum/alias弱型默认正式处置, tax/scope/date维持shadow。Candidate v5 (round27 C shadow): round26 weak forms rebased onto current
skill check_relations (v1.29.0, round25 fixes preserved: CN-numeral values,
addendum chain final-wins + coexist alarm, multi-addendum merge, scope object
filter, alias later-wins + negation guard, per-cert expiry, bidder name keeps
华为/由). Weak increments only: item-prefix addendum forms, comma 原值/更正值
+ period values, bidder full-name direct form, frequency fallback excludes
alias-definition/signing parties, full-name signing chain. Default-off shadow
candidate; not landed in skill trunk.
Candidate v2 (round24 C): relational-inference deterministic lane.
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

def num(s):
    s=s.replace(",","")
    return float(s) if s and s not in (".","-") else 0.0

DATE = r"(\d{4})\s*(?:年|[-/.])\s*(\d{1,2})\s*(?:月|[-/.])\s*(\d{1,2})\s*日?"
def mkdate(m, base=1):
    try: return datetime.date(int(m.group(base)), int(m.group(base+1)), int(m.group(base+2)))
    except ValueError: return None

COMPANY = r"([\u4e00-\u9fa5A-Za-z0-9]{4,30}?(?:有限公司|公司))"
VAL = r"([^\s,，。；、：:「」“”]{1,14})"

_CN={"零":0,"一":1,"二":2,"两":2,"三":3,"四":4,"五":5,"六":6,"七":7,"八":8,"九":9,"十":10,"壹":1,"贰":2,"叁":3}
def _cn_num(tok):
    # round30 D: compound CN numerals (十二/二十四/一百二十), not just single digit
    if tok in _CN: return _CN[tok]
    total, last = 0, None
    for ch in tok:
        if ch in "十拾":
            total += (last if last is not None else 1) * 10; last = None
        elif ch in "百佰":
            total += (last if last is not None else 1) * 100; last = None
        elif ch in _CN:
            last = _CN[ch]
        else:
            return None
    return total + (last or 0)
def _val_ok(v):
    return bool(re.search(r"\d", v)) or v.endswith(("职称", "级")) or bool(re.match(r"[零一二两三四五六七八九十壹贰叁]+(?:年|个月|月|天|日|小时|份|人|次|套)", v))

def _norm_val(v):
    v = re.sub(r"^(?:原值|原为|原定|所列|原列)", "", v)
    v = re.sub(r"\s+", "", v).translate(str.maketrans("０１２３４５６７８９", "0123456789"))
    v = re.sub(r"^([零一二两三四五六七八九十壹贰叁]+)(年|个月|月|天|日|小时|份|人|次|套)",
               lambda m: str(_cn_num(m.group(1)) if _cn_num(m.group(1)) is not None else m.group(1)) + m.group(2), v)
    m = re.fullmatch(r"(\d+)个月", v)
    if m and int(m.group(1)) % 12 == 0 and int(m.group(1)) > 0:
        v = f"{int(m.group(1))//12}年"
    return v

def _item_from_look(look):
    """Extract addendum item name from text before a correction pair.
    Round26 forms: 关于X的补遗更正 / 调整对象为X / 涉及事项为X /
    此次调整事项为X / 本次补遗更正事项为X; capture stops at punctuation
    or 原值 so the value phrase is never swallowed into the item."""
    tail = re.split(r"[。；\n：:]", look)[-1].strip("，, ")
    if re.fullmatch(r"[\u4e00-\u9fa5]{2,8}", tail) and not re.search(
            r"原值|原为|事项|更正|调整|补遗|如下|明确", tail):
        return tail
    pats = [
        r"关于\s*([\u4e00-\u9fa5]{2,10}?)(?:的补遗|的更正|的调整|补遗更正|更正|调整)",
        r"(?:调整对象|涉及事项|更正事项|调整事项|变更事项|事项)\s*为\s*([\u4e00-\u9fa5]{2,10}?)(?=\s*(?:[，,：:。；]|原值|原为|$))",
        r"(?:现将|将)([\u4e00-\u9fa5]{2,10}?)(?=[，,：:]|$)",
        r"([\u4e00-\u9fa5]{2,10}?)(?:原值|原为|原定)(?:为)?\s*[“「]?[\w\u4e00-\u9fa5]{0,14}?\s*[，,]?\s*(?:本次|现)?\s*$",
        r"(?:现就|就|关于|对)\s*([\u4e00-\u9fa5]{2,10}?)(?:作出|进行|发布|的|，|,|$)",
    ]
    for pat in pats:
        ms = re.findall(pat, look)
        if ms:
            item = re.sub(r"^(?:本次|本册|现|将|该|对|就|关于|此次)+", "", ms[-1])
            item = re.sub(r"(?:原值|原为|原定)$", "", item)
            if "的" in item and len(item) > 6:
                item = item.rsplit("的", 1)[-1]
            if len(item) >= 2:
                return item
    m = re.search(r"([\u4e00-\u9fa5]{2,10}?)(?:原值|原为|原定|为|是)?\s*$", look.rstrip("，,：: "))
    if m:
        item = re.sub(r"^(?:本次|本册|现|将|该|原招标文件|招标正文|正文|采购文件|相关条款|条款)+", "", m.group(1))
        # last clause segment only: drop leading sentence fragments
        item = re.split(r"[。；]", item)[-1]
        if len(item) >= 2:
            return item[-10:]
    return None


def alarms(tender, bid):
    out = []
    # --- tax: incl cap vs excl total x rate (or stated incl total) ---
    cap = None; _caps = []
    for m in re.finditer(r"(最高限价|控制价|限价|预算)[^。；\n]{0,30}?([\d,]+(?:\.\d+)?)\s*(万元|元)", tender):
        seg = tender[max(0, m.start()-20):m.end()+20]
        if "含税" in seg:
            _prio = {"最高限价": 0, "控制价": 0, "限价": 1, "预算": 2}[m.group(1)]
            _caps.append((_prio, num(m.group(2)) * (1 if m.group(3) == "万元" else 1e-4)))
    if _caps:
        cap = min(_caps)[1]  # explicit cap beats budget; ties -> stricter
    # round28 D: first-rate-wins let an unrelated 6% mask the
    # applicable 13%. Prefer a rate bound to 投标/报价/适用 context;
    # distinct unbound rates are explicit 待核, never silent first.
    rate = None; rate_ambiguous = []
    _rates = [(float(m.group(1)),
               bid[max(0, m.start()-16):m.start()])
              for m in re.finditer(
                  r"(?:增值税)?税率[^%\d]{0,8}(\d+(?:\.\d+)?)\s*%", bid)]
    if not _rates:
        _rates = [(float(m.group(1)), "")
                  for m in re.finditer(
                      r"(?:增值税)?税率[^%\d]{0,8}(\d+(?:\.\d+)?)\s*%",
                      tender)]
    _bound = [v for v, ctx in _rates
              if re.search(r"投标|报价|适用|本项目", ctx)]
    _distinct = sorted({v for v, _ in _rates})
    # round30 D s01-2: tender-stated applicable rate must not be masked
    # by an unrelated bid rate; bound-vs-bound conflict is 待核.
    _tender_rates = [(float(m.group(1)), tender[max(0, m.start()-16):m.start()])
                     for m in re.finditer(
                         r"(?:增值税)?税率[^%\d]{0,8}(\d+(?:\.\d+)?)\s*%", tender)]
    _tbound = sorted({v for v, ctx in _tender_rates
                      if re.search(r"适用|本项目|投标|报价", ctx)})
    if len(_tbound) == 1 and (not _bound or set(_bound) == set(_tbound)):
        rate = _tbound[0]
    elif len(_tbound) == 1 and _bound:
        rate_ambiguous = sorted(set(_tbound) | set(_bound))
    elif len(set(_bound)) == 1:
        rate = _bound[0]
    elif len(_distinct) == 1 and not _tbound:
        rate = _distinct[0]
    elif _distinct:
        rate_ambiguous = _distinct
    # round31 D: tender-stated rate conflicting with bid rate = 待核,
    # never silently take the bid's
    _tdistinct = sorted({v for v, _ in _tender_rates})
    if rate is not None and _tdistinct and set(_tdistinct) != {rate}:
        rate_ambiguous = sorted(set(_tdistinct) | {rate}); rate = None
    if cap is not None:
        tax_alarm = None
        for m in re.finditer(r"(?:投标总价|总报价|报价总价|投标报价|报价合计|总价)[^。；\n]{0,25}?([\d,]+(?:\.\d+)?)\s*(万元|元)", bid):
            prefix = bid[max(0, m.start()-6):m.start()]
            suffix = re.split(r"[。；\n]", bid[m.end():m.end()+15])[0]
            seg = bid[max(0, m.start()-15):m.end()+40]
            val = num(m.group(1)) * (1 if m.group(2) == "万元" else 1e-4)
            is_excl = "不含税" in suffix or "不含税" in prefix or "不含税" in m.group(0) or ("不含税" in seg and "含税" not in prefix and "含税" not in suffix)
            is_incl = not is_excl and ("含税" in prefix or "含税" in suffix or "含税" in m.group(0))
            if is_excl and rate is not None:
                incl = val * (1 + rate/100)
                if incl > cap + 1e-9:
                    tax_alarm = f"TAX 超限价: 不含税总价{val}万元×(1+{rate}%)={incl:.2f}万元 > 含税限价{cap}万元"
                    break
            elif is_incl and val > cap + 1e-9:
                tax_alarm = f"TAX 超限价: 含税总价{val}万元 > 含税限价{cap}万元"
                break
        if tax_alarm: out.append(tax_alarm)
        elif rate is None and not rate_ambiguous and re.search(
                r"(?:不含税[^。；\n]{0,20}(?:总价|总报价|报价)|(?:总价|总报价|报价)[^。；\n]{0,10}不含税)", bid):
            out.append("TAX 税率缺失待核: 含税限价存在且投标总价不含税,"
                       "未检出适用税率,含税总价未核")
        elif rate_ambiguous and re.search(
                r"(?:不含税[^。；\n]{0,20}(?:总价|总报价|报价)|(?:总价|总报价|报价)[^。；\n]{0,10}不含税)", bid):
            out.append(f"TAX 税率不唯一待核: 检出税率{rate_ambiguous}%,"
                       "无法绑定投标总报价适用税率,含税限价未核")

    # --- scope merge: partitioned counts vs merged requirement ---
    req = None; req_obj = ""
    for m in re.finditer(r"(?:合并|合计|总计)[^。；\n]{0,40}?(?:须|应|不得少于|不少于|达到|达|≥|>=)[^。；\n0-9]{0,25}?(\d+)\s*(组|套|台|人|个|间|处)([\u4e00-\u9fa5]{2,8})?", tender):
        req = (int(m.group(1)), m.group(2)); req_obj = (m.group(3) or "").strip("，。；"); break
    if req:
        parts = {}
        for m in re.finditer(r"([\u4e00-\u9fa5]{1,5}?(?:展厅|厅|区|层|馆|楼|室))[^。；\n]{0,20}?(\d+)\s*" + req[1], bid):
            if req_obj and req_obj not in m.group(0) and \
                    req_obj not in bid[m.end():m.end() + 8]:
                continue  # round25/31: object may follow the quantity
            name = m.group(1)
            if name.startswith(("两", "合并", "合计", "总计", "各", "每")) or "合并" in name:
                continue
            parts.setdefault(name, int(m.group(2)))
        if len(parts) >= 2 and sum(parts.values()) < req[0]:
            out.append(f"SCOPE 范围合并不足: {'+'.join(f'{k}{v}' for k, v in parts.items())}={sum(parts.values())}{req[1]} < 合并要求{req[0]}{req[1]}")

    # --- addendum override ---
    add = ""
    blocks = re.findall(r"===\s*tender_addendum\s*===(.*?)(?====|\Z)", tender, re.S)
    if blocks: add = "\n".join(blocks)  # round25: all addenda, chain resolved below
    elif "补遗" in tender: add = tender[tender.index("补遗"):]
    main = tender.split("tender_addendum")[0]
    corrections = []  # (pos, item, old, new) round28 D: document order
    pair_pats = [
        r"(?:由|原值|原为|原定|从)\s*[“「]?" + VAL + r"[”」]?\s*(?:现)?(?:改为|更正为|调整为|变更为|调整至|更正至|修订为)\s*[“「]?" + VAL,
        r"(?:为|是)\s*[“「]?" + VAL + r"[”」]?\s*[，,]\s*现(?:将[^，。；\n]{0,10}?)?(?:调整为|更正为|改为|变更为)\s*[“「]?" + VAL,
        r"(?:所列|原列|原载)\s*[“「]?" + VAL + r"[”」]?\s*(?:改为|更正为|调整为|变更为)\s*[“「]?" + VAL,
    ]
    for pat in pair_pats:
        for m in re.finditer(pat, add):
            old, new = _norm_val(m.group(1)), _norm_val(m.group(2))
            if old == new or not (_val_ok(old) and _val_ok(new)): continue
            look = add[max(0, m.start()-80):m.start()]
            item = _item_from_look(look)
            if item and len(item) >= 2:
                corrections.append((m.start(), item, old, new))
    # round25 comma pass: 原值为(item)old，更正值为(item)new / 原值old，更正为new
    for m in re.finditer(r"原值(?:为)?\s*[“「]?([^\s,，。；、：:「」“”]{1,16})[”」]?\s*[，,]\s*更正值?(?:为)?\s*[“「]?([^\s,，。；、：:「」“”]{1,16})", add):
        raw_old, raw_new = m.group(1), m.group(2)
        def _split_item_val(raw):
            if raw.startswith("每"): return (None, raw)
            mm = re.match(r"^([\u4e00-\u9fa5]{2,10}?)(每[^\s]{1,8}?\d+次)$", raw)
            if mm: return (mm.group(1), mm.group(2))
            mm = re.match(r"^([\u4e00-\u9fa5]{2,10}?)(\d.*|[高中低]级职称)$", raw)
            return (mm.group(1), mm.group(2)) if mm else (None, raw)
        item_o, old_v = _split_item_val(raw_old)
        item_n, new_v = _split_item_val(raw_new)
        old_v, new_v = _norm_val(old_v), _norm_val(new_v)
        if old_v == new_v or not (_val_ok(old_v) and _val_ok(new_v)): continue
        item = item_o or item_n
        if not item:
            item = _item_from_look(add[max(0, m.start()-80):m.start()])
        if item and len(item) >= 2:
            corrections.append((m.start(), item, old_v, new_v))
    # noun pass: item更正为new in addendum, old value in main (generic item scan)
    for m in re.finditer(r"([\u4e00-\u9fa5]{2,10}?)(?:更正为|调整为|变更为)\s*[“「]?" + VAL, add):
        item, new = m.group(1), _norm_val(m.group(2))
        item = re.sub(r"^(?:本次|本册|现|将|该事项|事项)+", "", item)
        if not _val_ok(new) or any(c[1] == item for c in corrections): continue
        om = re.search(re.escape(item) + r"[^。；\n]{0,16}?(\d+(?:\.\d+)?(?:年|小时|份|人|课时|日|天|套|次|个月)|每月\d+次|[高中低]级职称)", main)
        if om and _norm_val(om.group(1)) != new:
            corrections.append((m.start(), item, _norm_val(om.group(1)), new))
    # round25: dedup by (item,old,new) only -- same pair on different
    # items are independent; same item chain: final new wins, any
    # superseded value in bid alarms; negated new mention != commit;
    # old+new coexisting = conflict, never auto-compliant.
    # round28 D: chain order = document position, not regex-pass
    # order (comma pass after pair pass inverted 2->3->4 chains).
    corrections.sort(key=lambda c: c[0])
    dedup = list(dict.fromkeys(
        (item, old, new) for _pos, item, old, new in corrections))
    by_item = {}
    for item, old, new in dedup: by_item.setdefault(item, []).append((old, new))
    for item, chain in by_item.items():
        final_new = chain[-1][1]
        superseded = [o for o, n in chain if o != final_new] + \
                     [n for o, n in chain[:-1] if n != final_new]
        key = item[-6:] if len(item) > 6 else item
        bid_n = re.sub(r"([零一二两三四五六七八九十壹贰叁]+)(年|个月|月|天|日|小时|份|人|次|套)",
                       lambda m: str(_cn_num(m.group(1)) if _cn_num(m.group(1)) is not None else m.group(1)) + m.group(2), bid)
        # round27 rebase fix: _norm_val folds 12个月->1年, so bid side must
        # fold too or old-value hit search misses (U12 regression).
        bid_n = re.sub(r"(\d+)个月",
                       lambda m: (f"{int(m.group(1))//12}年" if int(m.group(1)) % 12 == 0 and int(m.group(1)) > 0 else m.group(0)), bid_n)
        def _hit(val):
            return re.search(re.escape(key) + r"[^。；\n]{0,25}" + re.escape(val), bid_n) or \
                   re.search(re.escape(val) + r"[^。；\n]{0,12}" + re.escape(key), bid_n)
        hit_old = next((v for v in dict.fromkeys(superseded) if _hit(v)), None)
        if not hit_old: continue
        new_hits = [m for m in re.finditer(re.escape(key) + r"[^。；\n]{0,25}" + re.escape(final_new), bid_n)]
        committed = any(not re.search(r"不采用|不予采用|不执行|拒绝|未采用|不按|并非|不得采用",
                                      bid[max(0, m.start()-30):m.end()+30]) for m in new_hits)
        if committed and not hit_old: continue
        out.append(f"ADDENDUM 补遗覆盖未响应: {item}已改为{final_new},投标仍见旧值{hit_old}" + ("(新旧并存/否定新值,待核)" if new_hits else ""))

    # --- alias legal person ---
    bidder = None
    for pat in [r"投标人全称\s*(?:登记为|记为|载明为|为|是|即|：|:)?\s*[「“]?" + COMPANY,
                r"投标人名称\s*(?:登记为|记为|载明为|为|是|即|：|:)?\s*[「“]?" + COMPANY,
                r"投标人\s*(?:为|：|:)\s*" + COMPANY,
                r"(?:文件|响应|投标文件)由\s*" + COMPANY + r"(?:提交|出具|递交)",
                r"由\s*" + COMPANY + r"(?:递交|提交)(?:投标)?文件",
                COMPANY + r"(?:递交|提交)投标文件",
                COMPANY + r"(?:提交|出具)(?:本|该)?(?:商务|投标)?文件",
                COMPANY + r"(?:提交|出具)"]:
        m = re.search(pat, bid)
        if m:
            bidder = re.sub(r"^(?:为|由)", "", m.group(1))  # round25: keep 华为/由 inside name
            break
    if not bidder:
        # round26 weak form: alias-definition / signing party must not win
        # the frequency fallback (round25 fullsign trap root cause).
        excluded = set(re.findall(COMPANY + r"[（(]以下简称", bid))
        excluded |= set(re.findall(r"(?:业绩|合同)[^。；\n]{0,40}?由\s*[「“]?" + COMPANY + r"[」”]?\s*(?:签署|签订)", bid))
        excluded |= set(re.findall(r"签署(?:主体|方)\s*(?:为|：|:)\s*[「“]?" + COMPANY, bid))
        cnt = collections.Counter(c for c in re.findall(COMPANY, bid) if c not in excluded)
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
            alias[short] = full  # round25: later correction wins
            alias_spans.append(m.span())
    if bidder and alias:
        rest = bid
        for s, e in sorted(alias_spans, reverse=True):
            rest = rest[:s] + " " + rest[e:]
        for short, full in alias.items():
            if full == bidder: continue
            _neg = re.search(r"(?:未由|并非|不是|未由)" + re.escape(short) + r"(?:签署|签订)", rest) or \
                   re.search(r"(?:甲方|客户|业主)(?:为|是)" + re.escape(short), rest)
            if not _neg and (re.search(r"(?:业绩|合同)[^。；\n]{0,40}" + re.escape(short), rest) or \
               re.search(re.escape(short) + r"[^。；\n]{0,20}(?:签署|签订)", rest) or \
               re.search(r"签署主体[^。；\n]{0,12}" + re.escape(short), rest)):
                out.append(f"ALIAS 简称法人不符: 业绩合同方简称「{short}」={full} ≠ 投标人{bidder}")

    # round26 weak form: full-name signing chain (业绩合同由另一法人全称签署)
    if bidder and not any(a.startswith("ALIAS") for a in out):
        for pat in [r"(?:业绩|合同)[^。；\n]{0,40}?由\s*[「“]?" + COMPANY + r"[」”]?\s*(?:签署|签订)",
                    r"签署主体\s*(?:为|：|:)\s*[「“]?" + COMPANY,
                    r"(?:合同)?签署方\s*(?:为|：|:)\s*[「“]?" + COMPANY]:
            m = re.search(pat, bid)
            if m:
                full = re.sub(r"^(?:为|由)", "", m.group(1))
                _neg = re.search(r"(?:未由|并非|不是)" + re.escape(full) + r"(?:签署|签订)", bid) or \
                       re.search(r"(?:甲方|客户|业主)(?:为|是)" + re.escape(full), bid)
                if full != bidder and not _neg:
                    out.append(f"ALIAS 业绩签署法人不符: 业绩合同签署方{full} ≠ 投标人{bidder}")
                break

    # --- date chain cert ---
    dl = None
    m = re.search(r"(?:投标截止|递交截止|截止日期|截止时间)[^。；\n]{0,25}?" + DATE, tender) or \
        re.search(DATE + r"[^。；\n]{0,12}(?:投标截止|递交截止)", tender)
    if m: dl = mkdate(m)
    if dl:
        expiry = None; how = ""
        expiries = []
        for m in re.finditer(r"(?:有效期届满|届满日|有效截止|到期日|失效日期|有效期至)[^。；\n]{0,12}?" + DATE, bid):
            d = mkdate(m)
            if d and d not in expiries: expiries.append(d)
        for d in expiries:  # round25: every cert checked, none masks another
            if d < dl: out.append(f"DATE 证书届满早于截止: 证书届满{d} < 投标截止{dl}")
        if expiries: expiry = min(expiries); how = f"证书届满{expiry}"
        # round28 D: an explicit expiry on cert A must not mask a
        # derived expiry (issue+years) on cert B. Always derive.
        if True:
            yrs = None
            m = re.search(r"有效期(?:限)?(?:为|：|:)?\s*(\d+)\s*年", bid) or \
                re.search(r"有效期(?:限)?(?:为|：|:)?\s*(\d+)\s*年", tender)
            if m: yrs = int(m.group(1))
            issue = None
            m = re.search(r"(?:颁发|签发|发证|颁证|生效)(?:日期|日)?(?:为|：|:)?[^。；\n]{0,8}?" + DATE, bid) or \
                re.search(DATE + r"[^。；\n]{0,8}(?:颁发|签发|发证)", bid)
            if m: issue = mkdate(m)
            if yrs and yrs > 200:
                out.append(f"DATE 有效期年数异常不可核: {yrs}年"); yrs = None
            if yrs and issue:
                try: expiry = issue.replace(year=issue.year + yrs) - datetime.timedelta(days=1)
                except ValueError:
                    try: expiry = issue.replace(year=issue.year + yrs, day=28) - datetime.timedelta(days=1)
                    except ValueError: expiry = None; out.append("DATE 届满推导溢出不可核")
                how = f"颁发{issue}+{yrs}年届满{expiry}"
        if expiry and expiry < dl and expiry not in expiries:
            out.append(f"DATE 证书届满早于截止: {how} < 投标截止{dl}")
    # round29 candidate: stated-expiry and derived-expiry alarms for the
    # same cert (expiry dates within 2 days, same deadline) are one
    # finding, not two. Keep the first (stated) alarm.
    deduped, seen_date = [], []
    for a in out:
        if a.startswith("DATE"):
            ds = [datetime.date.fromisoformat(x) for x in
                  re.findall(r"\d{4}-\d{2}-\d{2}", a)]
            exp = ds[-2] if len(ds) >= 2 else (ds[0] if ds else None)
            _derived = "颁发" in a
            if exp and any(abs((exp-prev).days) <= 2 and prev_derived != _derived
                           for prev, prev_derived in seen_date):
                continue
            if exp: seen_date.append((exp, _derived))
        deduped.append(a)
    return deduped

FORMAL_PREFIXES = ("ADDENDUM", "ALIAS", "TAX", "SCOPE", "DATE")  # round30: date promoted (fresh 23/24, precision 100%, clean 0/12)
def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    mode = "formal-weak"
    if "--shadow" in argv: mode = "shadow"; argv.remove("--shadow")
    if "--all-formal" in argv: mode = "all-formal"; argv.remove("--all-formal")
    if len(argv) != 2: print(__doc__); return 2
    tender = open(argv[0]).read(); bid = open(argv[1]).read()
    if len(tender.strip()) < 50 or len(bid.strip()) < 50:
        print("输入过短/为空，未核"); return 2
    a = alarms(tender, bid)
    formal = []
    for x in a:
        is_formal = mode == "all-formal" or (mode == "formal-weak" and x.startswith(FORMAL_PREFIXES))
        print(x if is_formal else f"[SHADOW] {x}")
        if is_formal: formal.append(x)
    print(f"关系车道报警 {len(a)} 条（正式处置 {len(formal)} 条，shadow {len(a)-len(formal)} 条）")
    return 2 if formal else 0

if __name__ == "__main__":
    sys.exit(main())
