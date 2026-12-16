#!/usr/bin/env python3
"""round26 B: cert/addendum recall lane (deterministic, candidate, not in skill).
Fixes round25 masking: every cert judged independently; stated expiry of one
cert never suppresses issue+validity derivation of another. Per-cert grouping
by cert name/number; CN-numeral & month validity; holder/number chain;
addendum front-forms, period values, no-old-value three-way compare,
multi-addendum chain incl. revocation, addendum deadline override.
Usage: check_cert_addendum.py TENDER.txt BID.txt  (volumes === name ===)
Exit 2 if alarms else 0; 2+stderr EMPTY_INPUT. Uncertain pairing -> 待核 alarm
(counted, never silently compliant)."""
import re, sys, datetime, collections

DATE = r"(\d{4})\s*(?:年|[-/.])\s*(\d{1,2})\s*(?:月|[-/.])\s*(\d{1,2})\s*日?"
def mkdate(m, base=1):
    try: return datetime.date(int(m.group(base)), int(m.group(base+1)), int(m.group(base+2)))
    except ValueError: return None

_CN = {"零":0,"一":1,"二":2,"两":2,"三":3,"四":4,"五":5,"六":6,"七":7,"八":8,"九":9,"十":10,
       "壹":1,"贰":2,"叁":3,"肆":4,"伍":5,"陆":6,"柒":7,"捌":8,"玖":9,"拾":10,"半":0.5}
def cn_num(s):
    if s.isdigit(): return int(s)
    if re.search(r"[百佰千仟万萬]", s):  # round27: 一百二十/壹佰贰拾
        total, cur = 0, 0
        for ch in s:
            if ch in _CN and _CN[ch] < 10: cur = _CN[ch]
            elif ch in "十拾": total += (cur or 1) * 10; cur = 0
            elif ch in "百佰": total += (cur or 1) * 100; cur = 0
            elif ch in "千仟": total += (cur or 1) * 1000; cur = 0
            elif ch in "万萬": total = (total + cur) * 10000; cur = 0
            else: return None
        return total + cur
    if s in _CN: return _CN[s]
    if s.startswith("十") and len(s) == 2: return 10 + _CN.get(s[1], 0)
    if s.endswith("十") and len(s) == 2: return _CN.get(s[0], 0) * 10
    if len(s) == 3 and s[1] in ("十","拾"): return _CN.get(s[0],0)*10 + _CN.get(s[2],0)
    if len(s) == 2 and s[1] == "拾": return _CN.get(s[0],0)*10
    if len(s) == 2 and s[0] == "拾": return 10 + _CN.get(s[1],0)
    return None
NUM = r"(\d+|[零一二两三四五六七八九十百千万壹贰叁肆伍陆柒捌玖拾佰仟萬]+)"

def add_months(d, months):
    y = d.year + (d.month - 1 + months) // 12
    m = (d.month - 1 + months) % 12 + 1
    import calendar
    day = min(d.day, calendar.monthrange(y, m)[1])
    return datetime.date(y, m, day)

def validity_months(text):
    """validity duration in months from a clause, or None."""
    m = re.search(r"有效期(?:限)?(?:为|：|:|是)?\s*" + NUM + r"\s*年半", text)
    if m:
        y = cn_num(m.group(1))
        if y is not None: return y * 12 + 6
    m = re.search(r"有效期(?:限)?(?:为|：|:|是)?\s*" + NUM + r"\s*年(?:\s*" + NUM + r"\s*个?月)?", text)
    if m:
        y = cn_num(m.group(1)); mo = cn_num(m.group(2)) if m.group(2) else 0
        if y is not None and y <= 50: return y * 12 + (mo or 0)
    m = re.search(r"有效期(?:限)?(?:为|：|:|是)?\s*" + NUM + r"\s*个?月", text)
    if m:
        v = cn_num(m.group(1))
        if v is not None: return v
    m = re.search(r"自(?:颁发|签发|发证|核发)(?:之)?(?:日|次日)?起[^。；\n]{0,8}?(?:有效)?\s*" + NUM + r"\s*(年|个?月)", text)
    if m:
        v = cn_num(m.group(1))
        if v is not None: return v * 12 if m.group(2) == "年" else v
    m = re.search(NUM + r"\s*(年|个?月)(?:有效期|有效)", text)
    if m:
        v = cn_num(m.group(1))
        if v is not None: return v * 12 if m.group(2) == "年" else v
    m = re.search(r"有效期(?:限)?(?:为|：|:)?\s*半年", text)
    if m: return 6
    return None

COMPANY = r"([\u4e00-\u9fa5A-Za-z0-9]{4,30}?(?:有限公司|公司))"
CERTNAME = r"([\u4e00-\u9fa5A-Za-z0-9]{2,14}?(?:证书|许可证明|许可证|资质证明))"
CERTNO = r"(?:证书编号|证书号|证号|注册编号|注册号|编号)\s*(?:记载为|填写为|登记为|为|：|:)?\s*([\u4e00-\u9fa5A-Za-z0-9Ａ-Ｚａ-ｚ０-９][\u4e00-\u9fa5A-Za-z0-9Ａ-Ｚａ-ｚ０-９\-/ ]{3,30})"
def norm_no(s):
    s = s.translate(str.maketrans("ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺａｂｃｄｅｆｇｈｉｊｋｌｍｎｏｐｑｒｓｔｕｖｗｘｙｚ０１２３４５６７８９－／",
                                  "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-/"))
    return re.sub(r"[\s\-/]", "", s).upper().rstrip("，。；、")

def sentences(text):
    return [s for s in re.split(r"(?<=[。；\n])", text) if s.strip()]

def deadline_of(tender):
    """Effective bid deadline: addendum overrides in order; revocation restores main."""
    main = re.sub(r"===\s*tender_addendum\s*===.*?(?====|\Z)", "",
                  tender, flags=re.S)
    dl = None
    m = re.search(r"(?:投标截止|递交截止|截标)[^。；\n]{0,25}?" + DATE, main) or \
        re.search(DATE + r"[^。；\n]{0,12}(?:投标截止|递交截止)", main) or \
        re.search(r"(?:截止日期|截止时间)[^。；\n]{0,25}?" + DATE, main)
    if m: dl = mkdate(m)
    blocks = re.findall(r"===\s*tender_addendum\s*===(.*?)(?====|\Z)", tender, re.S)
    add = "\n".join(blocks) if blocks else (tender[tender.index("补遗"):] if "补遗" in tender else "")
    main_dl = dl
    for sent in sentences(add):
        # a new date stated after 调整为/现 wins even in a 取消旧值 sentence;
        # parenthetical （原为…） dates are the old value, never the new one
        nm = re.search(r"(?:调整为|延至|改为|变更为|更正为|顺延至|现为|现调整为)"
                       r"[^。；\n]{0,16}?" + DATE, sent)
        if nm and re.search(r"截止|截标", sent):
            d = mkdate(nm)
            if d: dl = d; continue
        if re.search(r"撤销|取消|恢复原", sent) and re.search(r"截止|延期|改期", sent):
            dl = main_dl; continue
        if re.search(r"投标截止|递交截止|截标|截止时间|截止日期", sent) and \
           re.search(r"延至|调整为|变更为|改为|顺延|现为|更正为", sent):
            sent2 = re.sub(r"[（(]原[^）)]*[）)]", "", sent)
            ds = [mkdate(x) for x in re.finditer(DATE, sent2)]
            ds = [d for d in ds if d]
            if ds: dl = ds[-1]
    return dl

def bidder_of(bid):
    for pat in [r"投标人(?:全称|名称)\s*(?:登记为|记为|载明为|为|：|:)\s*" + COMPANY,
                r"投标人\s*(?:为|：|:)\s*" + COMPANY,
                r"(?:文件|响应|投标文件)由\s*" + COMPANY + r"(?:提交|出具)",
                COMPANY + r"(?:提交|出具)(?:本|该)?(?:商务|投标)?文件"]:
        m = re.search(pat, bid)
        if m: return re.sub(r"^(?:为|由)", "", m.group(1))
    cnt = collections.Counter(re.findall(COMPANY, bid))
    if cnt:
        top, n = cnt.most_common(1)[0]
        if n >= 2 and (len(cnt) == 1 or n > cnt.most_common(2)[1][1]): return top
    return None

def cert_alarms(tender, bid, dl):
    out = []
    if not dl:
        if re.search(r"证书|许可证|资质证明", bid + tender):
            out.append("CERT 投标截止日期未识别待核: 证书有效性无法核定")
        return out
    # tender validity rules: per cert-name and generic
    rule_by_name, generic_rule = {}, None
    for sent in sentences(tender):
        vm = validity_months(sent)
        if vm:
            _nms = list(re.finditer(CERTNAME, sent))
            _vp = sent.find("有效期")
            _before = [x for x in _nms if _vp < 0 or x.start() < _vp]
            nm = _before[-1] if _before else (_nms[-1] if _nms else None)
            if nm: rule_by_name[nm.group(1)] = vm  # addendum overrides main
            if generic_rule is None: generic_rule = vm
    bidder = bidder_of(bid)
    consortium = set()
    for _sent in sentences(bid):
        if "联合体" in _sent and not re.search(r"未组成|未由|非联合体|不组成|不存在|没有", _sent):
            consortium.update(re.findall(COMPANY, _sent))
    consortium |= set(re.findall(r"联合体成员\s*(?:为|：|:)?\s*" + COMPANY, bid)) | \
                 set(re.findall(r"持有人为联合体成员\s*" + COMPANY, bid)) | \
                 set(re.findall(COMPANY + r"\s*(?:为|系)?\s*联合体成员", bid))
    renamed = set()
    for m in re.finditer(COMPANY + r"\s*(?:现)?更名为\s*" + COMPANY, bid):
        renamed.add(m.group(1)); renamed.add(m.group(2))
    # group bid sentences by cert name (fallback: number, fallback: generic bucket per sentence)
    groups = collections.OrderedDict()
    last_name = None
    clauses = [c for c in re.split(r"(?<=[。；，、\n])", bid) if c.strip()]
    for sent in clauses:
        # round29: an unrelated subject's validity （项目服务有效期至…)
        # must not inherit the previous cert group via last_name
        if last_name and not re.search(r"证书|证号|持有人|获证|许可证明|许可证|资质证明", sent) \
           and re.search(r"(?:项目服务|服务期|合同|工期|质保|保修|投标有效期|响应有效期)[^。；]{0,10}有效期", sent):
            continue
        if not re.search(r"证书|证号|持有人|获证|许可证明|许可证|资质证明", sent) and \
           not (last_name and re.search(r"颁发|签发|有效期|届满|到期|编号|持有人", sent)):
            continue
        nm = re.search(CERTNAME, sent)
        no = re.search(CERTNO, sent)
        if nm:
            key = ("name", re.sub(r"^(?:原|新|另一|该|须提供|需提供|提供|提交|须提交|应提供|我司|本公司|我方|持有的|持有)", "", nm.group(1))); last_name = key
        elif last_name: key = last_name
        elif no: key = ("no", norm_no(no.group(1)))
        else: key = ("sent", sent[:40])
        groups.setdefault(key, []).append(sent)
    # merge number-only groups into name groups sharing the number
    name_numbers = {}
    for (kind, key), sents in list(groups.items()):
        if kind == "name":
            for s in sents:
                no = re.search(CERTNO, s)
                if no: name_numbers.setdefault(norm_no(no.group(1)), key)
    for (kind, key) in list(groups):
        if kind == "no" and key in name_numbers:
            groups[("name", name_numbers[key])].extend(groups.pop((kind, key)))
    # merge suffix-name groups （检验证书 into 关键设备检验证书）
    names = [k for (kind, k) in groups if kind == "name"]
    for n in names:
        longer = [m for m in names if m != n and m.endswith(n)]
        if len(longer) == 1 and ("name", n) in groups:
            groups[("name", longer[0])].extend(groups.pop(("name", n)))
    tender_numbers = {}; _last_tname = None
    for sent in sentences(tender):
        nm, no = re.search(CERTNAME, sent), re.search(CERTNO, sent)
        if nm: _last_tname = re.sub(r"^(?:原|新|另一|该|须提供|需提供|提供|提交|须提交|应提供)", "", nm.group(1))
        if no and (nm or _last_tname):
            tender_numbers.setdefault(_last_tname, set()).add(norm_no(no.group(1)))
    for (kind, key), sents in groups.items():
        text = "".join(sents)
        label = key if kind == "name" else "证书"
        expiries = []
        for m in re.finditer(r"(?:有效期届满|届满日|有效期限至|有效期截止至|有效截止日期为|有效截止|到期日|失效日期|有效期至|有效期到|有效至|截至|最后有效日|继续有效至|延至)[^。；\n]{0,12}?" + DATE, text):
            d = mkdate(m)
            if d and d not in expiries: expiries.append(d)
            elif not d: out.append(f"CERT 证书日期非法待核: {label}届满日期{m.group(1)}-{m.group(2)}-{m.group(3)}不存在")
        for m in re.finditer(r"有效期(?:限)?(?:为|：|:)?\s*" + DATE +
                             r"\s*(?:至|到|—|–|-|~|～)\s*" + DATE, text):
            d = mkdate(m, base=4)
            if d and d not in expiries: expiries.append(d)
        for m in re.finditer(DATE + r"\s*(?:为最后有效日|届满|起失效)", text):
            d = mkdate(m)
            if d and d not in expiries: expiries.append(d)
        issues = []
        for m in re.finditer(r"(?:颁发|签发|发证|颁证|核发|获证|生效)(?:日期|日|时间)?(?:为|：|:|于)?[^。；\n]{0,8}?" + DATE, text):
            d = mkdate(m)
            if d and d not in issues: issues.append(d)
            elif not d: out.append(f"CERT 证书日期非法待核: {label}发证日期{m.group(1)}-{m.group(2)}-{m.group(3)}不存在")
        for m in re.finditer(DATE + r"[^。；\n]{0,8}(?:颁发|签发|发证|核发|获颁)", text):
            d = mkdate(m)
            if d and d not in issues: issues.append(d)
            elif not d: out.append(f"CERT 证书日期非法待核: {label}发证日期{m.group(1)}-{m.group(2)}-{m.group(3)}不存在")
        months = validity_months(text)
        if months is None and kind == "name":
            months = rule_by_name.get(key)
            if months is None:
                _suf = [v for k2, v in rule_by_name.items()
                        if key.endswith(k2) or k2.endswith(key)]
                months = _suf[0] if len(_suf) == 1 else (
                    generic_rule if len(rule_by_name) <= 1 else None)
        elif months is None:
            months = generic_rule
        _pending = bool(re.search(
            r"续期尚未|尚未获批|未获批|申请中|预计续期|拟续期|续期申请|"
            r"换发申请|尚未换发|未换发", text))
        renewed_ok = any(d >= dl for d in expiries) and not _pending
        if _pending and any(d < dl for d in expiries):
            out.append(f"CERT 证书续期未获批待核: {label}旧证届满"
                       f"{min(d for d in expiries if d < dl)} < 投标截止{dl}，"
                       f"续期尚未获批不得视为有效")
        if not renewed_ok and re.search(r"续期|换发|新证书", text):
            for m2 in re.finditer(r"(?:有效期限至|有效期至|有效至|届满)[^。；\n]{0,12}?" + DATE, text):
                d2 = mkdate(m2)
                if d2 and d2 >= dl and ("原" in text or "续期" in text or "新证书" in text):
                    renewed_ok = True
        # round29: expired + future expiries with no renewal relation
        # stated = conflicting records, 待核 instead of silent renewal
        _straddle = any(d < dl for d in expiries) and renewed_ok and \
            (not re.search(r"续期|换发|新证|新证书|原证|延期获准|续期获准", text)
             or _pending)
        if _straddle:
            out.append(f"CERT 证书多有效期关系待核: {label}届满{sorted(expiries)} "
                       f"跨截止{dl}且未声明续期/换发关系")
        for d in expiries:
            if d < dl and not renewed_ok:
                out.append(f"CERT 证书届满早于截止: {label}届满{d} < 投标截止{dl}")
        if issues and months:
            if months > 600:
                out.append(f"CERT 有效期异常不可核待核: {label}有效期{months}个月")
            else:
                for iss in issues:
                    anniv = add_months(iss, months)
                    exp = anniv - datetime.timedelta(days=1)
                    if anniv == dl and "前一日" not in tender and "前一日" not in bid:
                        exp = dl
                    if exp < dl and not renewed_ok:
                        out.append(f"CERT 证书推导届满早于截止: {label}颁发{iss}+{months}个月届满{exp} < 投标截止{dl}")
        # holder chain
        if bidder:
            for m in re.finditer(r"(?:持有人|获证组织|持证单位|认证客户|登记主体|持证主体|授予)\s*(?:名称)?(?:记载为|登记为|为|：|:)?\s*([^\s，。；、]{4,30})", text):
                holder = re.sub(r"^联合体成员", "", m.group(1))
                if "投标人" in holder or holder.startswith("均为"):
                    continue
                if holder in renamed and bidder in renamed:
                    continue
                if any(holder in x and bidder in x and re.search(r"变更|更名|同一法人|同一主体", x)
                       and not re.search(r"并非|不是|尚未变更|未变更|不属于同一|非同一", x)
                       for x in sentences(bid)):
                    continue
                if holder != bidder and not any(holder in c or c in holder for c in consortium) and holder not in renamed \
                   and holder != bidder:
                    out.append(f"CERT 证书主体不符: {label}持有人{holder} ≠ 投标人{bidder}")
        # number chain
        nos = {norm_no(m.group(1)) for m in re.finditer(CERTNO, text)}
        nos = {n for n in nos if len(n) >= 4 and re.search(r"\d", n)}
        if len(nos) > 1 and not re.search(
                r"(?<!无)(?<!没有)原证编号[^。；]{0,24}(?:新证编号|变更为|换发为)", text):
            out.append(f"CERT 证书编号跨册不一致待核: {label}编号{sorted(nos)}")
        if kind == "name" and key in tender_numbers and nos and \
           not (nos & tender_numbers[key]):
            out.append(f"CERT 证书编号与招标要求不符: {label}投标编号{sorted(nos)} ≠ 要求{sorted(tender_numbers[key])}")
    all_nos = {norm_no(m.group(1)) for m in re.finditer(CERTNO, bid)}
    all_nos = {n for n in all_nos if len(n) >= 4 and re.search(r"\d", n)}
    if len(all_nos) > 1 and not any("编号" in x for x in out) and \
       not re.search(r"(?<!无)(?<!没有)原证编号[^。；]{0,24}(?:新证编号|变更为|换发为)", bid):
        # only when numbers plausibly same cert: shared prefix or 同一证书 mention
        nos = sorted(all_nos)
        if "同一证书" in bid or any(a[:4] == b[:4] for i, a in enumerate(nos) for b in nos[i+1:]):
            out.append(f"CERT 证书编号跨册不一致待核: 编号{nos}")
    return out

VAL = r"([^\s,，。；、：:「」“”]{1,14})"
def _norm_val(v):
    v = re.sub(r"[（(][^）)]*[）)]", "", v)
    v = re.sub(r"^(?:原值|原为|原定|所列|原列|新值为|新要求为|调整后为|调整后|新值|现为|不少于|不低于|至少)", "", v)
    v = re.sub(r"\s+", "", v).translate(str.maketrans("０１２３４５６７８９", "0123456789"))
    v = re.sub(r"^([零一二两三四五六七八九十百千万壹贰叁肆伍陆柒捌玖拾佰仟萬]+)(年|个月|月|天|日|小时|份|人|次|套|课时)",
               lambda m: str(cn_num(m.group(1)) if cn_num(m.group(1)) is not None else m.group(1)) + m.group(2), v)
    m = re.fullmatch(r"(\d+)个月", v)
    if m and int(m.group(1)) % 12 == 0 and int(m.group(1)) > 0:
        v = f"{int(m.group(1))//12}年"
    # period canonical: 每半年1次 / 六个月一次 / 每6个月1次 -> 每6个月1次 ; 每年2次 stays distinct
    v = re.sub(r"^每(半年|年|季度|月)[\u4e00-\u9fa5]{0,4}?(\d+)次$", r"每\1\2次", v)
    pm = re.fullmatch(r"每(半年|年|季度|月|周)(\d+)次", v)
    if pm:
        per = {"半年": "6个月", "年": "12个月", "季度": "3个月", "月": "1个月", "周": "1周"}[pm.group(1)]
        v = f"每{per}{pm.group(2)}次"
    pm = re.fullmatch(r"(\d+)个月一次", v) or re.fullmatch(r"每(\d+)个月(\d+)次", v)
    if pm and len(pm.groups()) == 1: v = f"每{pm.group(1)}个月1次"
    return v
def _val_ok(v):
    return bool(re.search(r"\d", v)) or v.endswith(("职称", "级")) or \
        bool(re.match(r"[零一二两三四五六七八九十百千万壹贰叁肆伍陆柒捌玖拾佰仟萬]+(?:年|个月|月|天|日|小时|份|人|次|套)", v)) or \
        bool(re.match(r"每(?:半年|年|季度|月|周|\d+个月)\d+次", v))

def addendum_alarms(tender, bid):
    out = []
    blocks = re.findall(r"===\s*tender_addendum\s*===(.*?)(?====|\Z)", tender, re.S)
    add = "\n".join(blocks) if blocks else (tender[tender.index("补遗"):] if "补遗" in tender else "")
    main = re.sub(r"===\s*tender_addendum\s*===.*?(?====|\Z)", "",
                  tender, flags=re.S)
    if not add: return out
    corrections = []  # (item, old|None, new) in order; old None = no-old form
    revoked_items = []
    for sent in sentences(add):
        if re.search(r"撤销|不再执行|恢复原", sent) and not re.search(
                r"(?:调整为|改为|更正为|变更为|现为)", sent):
            im = re.search(r"(?:关于|就)?\s*([\u4e00-\u9fa5]{2,10}?)(?:的)?(?:补遗|更正|调整|规定|一条|条款)", sent)
            if im: revoked_items.append(im.group(1))
            continue
        # pair forms
        got = False
        for pat in [r"(?:由|原值|原为|原定|从)\s*[“「]?" + VAL + r"[”」]?\s*(?:现)?(?:改为|更正为|调整为|变更为|调整至|更正至|修订为|应为)\s*[“「]?" + VAL,
                    r"(?:为|是)\s*[“「]?" + VAL + r"[”」]?\s*[，,]\s*现(?:将[^，。；\n]{0,10}?)?(?:调整为|更正为|改为|变更为)\s*[“「]?" + VAL,
                    r"(?:所列|原列|原载|原文)\s*[“「]?" + VAL + r"[”」]?\s*(?:改为|更正为|调整为|变更为|应为)\s*[“「]?" + VAL]:
            for m in re.finditer(pat, sent):
                old, new = _norm_val(m.group(1)), _norm_val(m.group(2))
                look = sent[:m.start()]
                item = _item_of(look, sent)
                if item and old != new and _val_ok(old) and _val_ok(new) and \
                   (item, old, new) not in corrections:
                    corrections.append((item, old, new)); got = True
        # front forms (also run after pair forms: one sentence may
        # carry several corrections of different shapes) / no-old: 事项为X…新值 / 关于X的补遗更正：新值 / X调整为新值 / X更正如下：新值
        for pat in [r"关于\s*([\u4e00-\u9fa5]{2,10}?)(?:的)?(?:补遗更正|补遗|更正|调整)[^。；\n]{0,12}?(?:：|:|为)\s*[“「]?" + VAL,
                    r"(?:更正|调整|变更|涉及)?事项为\s*([\u4e00-\u9fa5]{2,10})[^。；\n]{0,20}?(?:新要求为|新值为|调整为|更正为|改为|为|：|:)\s*[“「]?" + VAL,
                    r"(?:调整对象|涉及事项)为\s*([\u4e00-\u9fa5]{2,10})[^。；\n]{0,20}?(?:调整后|新要求为|为|：|:)\s*[“「]?" + VAL,
                    r"([\u4e00-\u9fa5]{2,10}?)(?:更正如下|调整如下|订正如下)\s*(?:：|:)\s*[“「]?" + VAL,
                    r"([\u4e00-\u9fa5]{2,10}?)(?:更正为|调整为|变更为|改为)\s*[“「]?" + VAL]:
            for m in re.finditer(pat, sent):
                item = re.sub(r"^(?:本次|本册|现|将|该事项|事项|关于|经研究|经调整)+", "", m.group(1))
                item = re.sub(r"^[，,、]", "", item)
                # item may carry the previous correction's tail
                item = re.split(r"[，,、；;]", item)[-1]
                new = _norm_val(m.group(2))
                if len(item) >= 2 and _val_ok(new) and not re.search(r"截止|截标", item) \
                        and (item, None, new) not in corrections \
                        and not any(i2 == item and n2 == new
                                    for i2, o2, n2 in corrections):
                    corrections.append((item, None, new))
    # resolve chains: revocation drops item corrections; final new wins
    by_item = {}
    for item, old, new in corrections:
        if any(item in r or r in item for r in revoked_items): continue
        by_item.setdefault(item, []).append((old, new))
    bid_n = re.sub(r"([零一二两三四五六七八九十百千万壹贰叁肆伍陆柒捌玖拾佰仟萬]+)(年|个月|月|天|日|小时|份|人|次|套|课时)",
                   lambda m: str(cn_num(m.group(1)) if cn_num(m.group(1)) is not None else m.group(1)) + m.group(2), bid)
    main_n = re.sub(r"([零一二两三四五六七八九十百千万壹贰叁肆伍陆柒捌玖拾佰仟萬]+)(年|个月|月|天|日|小时|份|人|次|套|课时)",
                    lambda m: str(cn_num(m.group(1)) if cn_num(m.group(1)) is not None else m.group(1)) + m.group(2), main)
    main_n = re.sub(r"每(半年|年|季度|月)[\u4e00-\u9fa5]{0,4}?(\d+)次",
                    lambda m: _norm_val(f"每{m.group(1)}{m.group(2)}次"), main_n)
    for item, chain in by_item.items():
        final_new = chain[-1][1]
        superseded = [o for o, n in chain if o and o != final_new] + \
                     [n for o, n in chain[:-1] if n != final_new]
        if len(chain) > 1 and any(o is None for o, n in chain):  # round27: 无旧值链仍须查主文旧值
            om = None
            for probe in (item, re.sub(r"(?:人数|配置|周期|要求|数量|频次|时限)$", "", item)):
                om = re.search(re.escape(probe) + r"[^。；\n]{0,25}?(\d+(?:\.\d+)?(?:年|小时|分钟|份|人|名|课时|日|天|套|次|个月|台|件|个|万元|元|%))", main_n)
                if om: break
            if om and _norm_val(om.group(1)) != final_new and _norm_val(om.group(1)) not in superseded:
                superseded.append(_norm_val(om.group(1)))
        if not superseded:  # no-old form: old value from main text same item
            om = None
            for probe in (item, re.sub(r"(?:人数|配置|周期|要求|数量|频次|时限)$", "", item)):
                om = re.search(re.escape(probe) + r"[^。；\n]{0,25}?(\d+(?:\.\d+)?(?:年|小时|分钟|份|人|名|课时|日|天|套|次|个月|台|件|个|万元|元|%)|每(?:半年|年|季度|月|\d+个月)\d+次|[高中低]级职称)", main_n) or \
                     re.search(r"(\d+(?:\.\d+)?(?:人|名|份|套))[^。；\n]{0,10}?" + re.escape(probe), main_n)
                if om: break
            if om and _norm_val(om.group(1)) != final_new:
                superseded = [_norm_val(om.group(1))]
            if not superseded:
                unit = re.search(r"(分钟|小时|课时|个月|年|人|名|台|件|个|份|套|天|日|次|万元|元|%)$", final_new)
                if unit:
                    core0 = re.sub(r"(?:人数|配置|周期|要求|数量|频次|时限)$", "", item)
                    for sent in sentences(main_n):
                        vm = re.search(r"(每\d+个月\d+次)", sent) or re.search(r"(\d+(?:\.\d+)?" + unit.group(1) + r")", sent)
                        bigrams = {core0[i:i+2] for i in range(len(core0)-1)}
                        if vm and _norm_val(vm.group(1)) != final_new and \
                           sum(1 for b in bigrams if b in sent) >= 1:
                            superseded = [_norm_val(vm.group(1))]; break
        if not superseded: continue
        bid_p = re.sub(r"每(半年|年|季度|月)(\d+)次", lambda m: _norm_val(m.group(0)), bid_n)
        bid_p = re.sub(r"(\d+)个月一次", lambda m: _norm_val(m.group(0)), bid_p)
        bid_p = re.sub(r"每(半年|年|季度|月)[\u4e00-\u9fa5]{0,4}?(\d+)次",
                       lambda m: _norm_val(f"每{m.group(1)}{m.group(2)}次"), bid_p)
        bid_p = re.sub(r"(?<!每)(\d+)个月", lambda m: _norm_val(m.group(0)), bid_p)
        core = item
        while re.search(r"(?:人数|配置|周期|要求|数量|频次|时限)$", core):
            core = re.sub(r"(?:人数|配置|周期|要求|数量|频次|时限)$", "", core)
        def val_variants(v):
            vn = _norm_val(v); out = {vn, v}
            if vn.endswith("人"): out.add(vn[:-1] + "名")
            if vn.endswith("名"): out.add(vn[:-1] + "人")
            return out
        def sent_hits(val):
            ms = []
            for sent in sentences(bid_p):
                if not any(v in sent for v in val_variants(val)): continue
                bigrams = {core[i:i+2] for i in range(len(core)-1)}
                overlap = sum(1 for b in bigrams if b in sent)
                if core in sent or overlap >= 2 or (len(core) <= 4 and overlap >= 1):
                    ms.append(sent)
            return ms
        hit_old = None; old_sents = []
        for v in dict.fromkeys(superseded):
            ms = [x for x in sent_hits(v)
                  if not re.search(r"原为|原定|历史|旧值|不再按|取消", x)]
            if ms: hit_old, old_sents = v, ms; break
        if not hit_old:
            # fallback: exact superseded value in bid, new value absent -> 待核
            def _val_present(val):
                return any(re.search(r"(?<![\d.])" + re.escape(x) +
                                     r"(?![\d])", bid_p)
                           for x in val_variants(val))
            for v in dict.fromkeys(superseded):
                if _val_present(v) and not (
                        _val_present(final_new) and sent_hits(final_new)
                        and not any(re.search(
                            r"取消|不采用|不执行|拒绝|未采用|不按", x)
                            for x in sent_hits(final_new))):
                    out.append(f"ADDENDUM 补遗覆盖未响应待核: {item}已改为{final_new},投标见旧值{v}且未见新值")
                    break
            continue
        new_sents = sent_hits(final_new)
        neg_new = any(re.search(r"不采用|不执行|拒绝|未采用|不按|并非|不得采用|不接受", x)
                      for x in new_sents)
        tag = "(新旧并存/否定新值,待核)" if new_sents else ""
        out.append(f"ADDENDUM 补遗覆盖未响应: {item}已改为{final_new},投标仍见旧值{hit_old}{tag}")
    return out

def _item_of(look, sent):
    ims = re.findall(r"(?:更正|调整|变更|涉及)?事项为\s*([\u4e00-\u9fa5]{2,10})", look)
    if ims: return ims[-1]
    m = re.search(r"(?:调整对象|涉及事项)为\s*([\u4e00-\u9fa5]{2,10})", look)
    if m: return m.group(1)
    m = re.search(r"关于\s*([\u4e00-\u9fa5]{2,10}?)(?:的)?(?:补遗|更正|调整)", look)
    if m: return m.group(1)
    m = re.search(r"([\u4e00-\u9fa5]{2,10}?)(?:原值|原为|原定)(?:为)?\s*[“「]?[\w\u4e00-\u9fa5]{0,14}?\s*[，,]?\s*(?:本次|现)?\s*$", look) or \
        re.search(r"(?:现就|就|关于|对)\s*([\u4e00-\u9fa5]{2,10}?)(?:作出|进行|发布|的|，|,|$)", look)
    if m: return m.group(1)
    m = re.search(r"([\u4e00-\u9fa5]{2,10}?)(?:原值|原为|原定|为|是)?\s*$", look.rstrip("，,：: "))
    if m:
        item = re.sub(r"^(?:本次|本册|现|将|该|原招标文件|招标正文|正文|采购文件|相关条款|条款|将)+", "", m.group(1))
        if len(item) >= 2: return item
    return None

def alarms(tender, bid):
    dl = deadline_of(tender)
    return cert_alarms(tender, bid, dl) + addendum_alarms(tender, bid)

def main():
    if len(sys.argv) != 3: print(__doc__); return 2
    tender = open(sys.argv[1]).read(); bid = open(sys.argv[2]).read()
    if len(tender.strip()) < 50 or len(bid.strip()) < 50:
        print("EMPTY_INPUT 未核", file=sys.stderr); return 2
    a = alarms(tender, bid)
    for x in a: print(x)
    print(f"证书补遗车道报警 {len(a)} 条")
    return 2 if a else 0

if __name__ == "__main__": sys.exit(main())
