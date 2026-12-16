#!/usr/bin/env python3
"""Long-doc lane (round23) + 未响应深检索复核 (round24 A).

Round23 problem: semantic_lane.judge_batch_chunked resends the FULL
tender text in every batch prompt plus retrieved bid excerpts; tender
>24k chars exceeds the pool input ceiling. This lane prompts with
clause texts + retrieved bid chunks only (top-2 chunks of 2000 chars
per clause, excerpt capped at 14000 chars), prompt <20000 chars.

Round24 problem: retrieval miss was read as 未响应. Round23 long-doc
run: 未响应 2610/7158 verdicts, alarm flood on compliant filler
(excerpt cap starves later clauses in a batch; bigram top-2 misses
synonym / numeric-variant / attachment / table-row responses).
Fix: before a 未响应/未找到证据 verdict is allowed to stand, run a
deterministic deep search over the WHOLE bid (all volumes, sentence
and table-row units) with query expansion -- synonyms, numeric
variants (Arabic<->Chinese numerals, %<->百分之, 万元<->元,
full/half width, thousand separators), attachment/catalog and
table-row units included. Only strong-evidence candidates are
re-judged by the pool (clause + deep snippets, neutral wording,
original verdict not disclosed). Merge is conservative:
  - re-judge 响应 flips only with verbatim evidence in the bid;
  - re-judge 部分响应/矛盾 updates the verdict (still an alarm);
  - anything else keeps the original verdict.
矛盾/部分响应 first verdicts are never deep-rechecked/flipped.
No strong candidate -> original alarm stands, annotated as
deep-checked-without-evidence (检索未命中 != 未响应 is now an
audited claim, not an assumption). Pool 429/503 propagates as a
hard stop (partial flips already applied stay applied and are
annotated; the caller reports rate_limit_stop).
"""
import datetime, json, os, re, sys
SKILL_SCRIPTS = os.path.expanduser(
    "~/workspace/custom-skills/bid-review-agent/scripts")
sys.path.insert(0, SKILL_SCRIPTS)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import semantic_lane as base  # noqa: E402

EXCERPT_CAP = 14000
CHUNK_CHARS = 2000
TOPK = 2

# ------------------------------------------------------------------
# Deep search (round24 A): deterministic, local, no model call.
# ------------------------------------------------------------------

# Synonym groups: a clause using one member and a bid unit using a
# different member earns a small bonus (never enough alone to be
# "strong"). Deliberately conservative: 副本/复印件, 正本/原件 are
# NOT merged -- they are distinct formal requirements.
SYNONYM_GROUPS = [
    ("须", "应", "必须", "应当"),  # negation NOT synonymous (Astra F07)
    ("提交", "提供", "递交", "呈报", "附上", "随附"),
    ("承诺", "保证", "声明", "确认", "确保"),
    ("人员", "作业人员", "工作人员", "员工", "职工"),
    ("证明材料", "证明文件", "佐证材料", "证明资料"),
    ("附件", "附表", "附录", "目录清单", "材料清单"),
    ("有效期", "有效期限", "有效时间"),
    ("工期", "施工期", "履约期", "实施周期"),
    ("质保", "保修", "缺陷责任", "质量保证"),
    ("验收", "竣工验收", "交付验收", "验收合格"),
    ("签章", "盖章", "签字盖章", "电子签章", "加盖"),
    ("密封", "封装", "密封提交"),
    ("报价", "投标价", "投标总价", "总价", "合同价款"),
    ("培训", "辅导", "培训考核"),
    ("巡检", "检查", "巡查", "检测"),
    ("违约金", "违约赔偿", "赔偿金"),
    ("合格率", "达标率", "通过率"),
    ("覆盖率", "覆盖比例"),
    ("替补", "替代人员", "备选人员"),
    ("保密", "保密管理", "信息保密"),
]

# Bigrams that appear in nearly every clause/unit: excluded from
# overlap so generic boilerplate cannot manufacture a strong hit.
_STOP_BIGRAMS = {
    "投标", "标人", "招标", "文件", "本项", "项目", "须提", "提交",
    "提供", "承诺", "确认", "不得", "应当", "必须", "相关", "对应",
    "要求", "满足", "符合", "按照", "根据", "进行", "完成", "确保",
    "以及", "或者", "其中", "包括", "内容", "情况", "方式", "标准",
}

_CN_DIGITS = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
              "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNITS = {"十": 10, "百": 100, "千": 1000, "万": 10000}


def cn_to_num(s):
    """Parse a simple Chinese integer (<=万级, no decimals). None if
    not parseable. 两百五十 -> 250, 六十 -> 60, 十五 -> 15."""
    if not s or any(ch not in _CN_DIGITS and ch not in _CN_UNITS
                    for ch in s):
        return None
    if len(s) >= 3 and all(ch in _CN_DIGITS for ch in s):
        # digit-sequence form (二零二六年): read digit by digit,
        # not as a place-value numeral (Astra F08)
        return int("".join(str(_CN_DIGITS[ch]) for ch in s))
    total, section, last = 0, 0, None
    for ch in s:
        if ch in _CN_DIGITS:
            last = _CN_DIGITS[ch]
        else:
            unit = _CN_UNITS[ch]
            if unit == 10000:
                section = (section + (last or 0)) * unit
                total += section
                section, last = 0, None
            else:
                section += (last if last is not None else 1) * unit
                last = None
    return total + section + (last or 0)


def num_to_cn(n):
    """Arabic int -> Chinese numeral for query variants (60->六十).
    Only 0..99999 integers; else None."""
    if not isinstance(n, int) or n < 0 or n > 99999:
        return None
    if n == 0:
        return "零"
    digits = "零一二三四五六七八九"
    units = ["", "十", "百", "千", "万"]
    s, out, started = str(n), [], False
    for i, ch in enumerate(s):
        d, pos = int(ch), len(s) - 1 - i
        if d == 0:
            if started and not out[-1].endswith("零") and pos > 0:
                out.append("零")
            continue
        started = True
        if not (d == 1 and pos == 1 and i == 0):
            out.append(digits[d])
        out.append(units[pos])
    return "".join(out).rstrip("零") or "零"


_NUM_RE = re.compile(r"\d+(?:\.\d+)?")
_NUM_UNIT_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(%|％|万元|元|天|日|年|月|人|名|份|组|台|套|"
    r"平方米|㎡|米|公里|小时|分钟|次|个|项|册|页)?")
_CN_NUM_UNIT_RE = re.compile(
    r"([零〇一二两三四五六七八九十百千万]+)\s*"
    r"(%|％|万元|元|天|日|年|月|人|名|份|组|台|套|次|个|项|册|页)")


def numeric_variants(text):
    """All surface forms of the numbers in `text` worth searching
    for in the bid. Returns {variant_string: canonical_float}.
    Covers: trailing-zero / thousand-separator / full-width forms,
    Arabic<->Chinese numerals (integers), %<->百分之X,
    万元<->元 conversion, Chinese-numeral clause numbers."""
    text = text or ""
    text = text.translate(str.maketrans(
        "０１２３４５６７８９．％", "0123456789.%"))
    text = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", text)
    out = {}

    def add(variant, canon):
        if variant:
            out.setdefault(str(variant), canon)

    for m in _NUM_UNIT_RE.finditer(text):
        raw, unit = m.group(1), m.group(2) or ""
        try:
            val = float(raw)
        except ValueError:
            continue
        canon = val * 10000 if unit == "万元" else val
        forms = {raw}
        if "." in raw:
            forms.add(raw.rstrip("0").rstrip("."))
        if val == int(val):
            forms.add(str(int(val)))
            forms.add(f"{int(val):,}")
            cn = num_to_cn(int(val))
            if cn:
                forms.add(cn)
            if len(str(int(val))) >= 3:
                # round28 D: digit-reading form 二〇二六年 for years
                forms.add("".join("零一二三四五六七八九"[int(d)]
                                  for d in str(int(val))).replace(
                                      "零", "〇"))
        # full-width digits
        forms.add(raw.translate(str.maketrans(
            "0123456789.", "０１２３４５６７８９．")))
        for f in forms:
            add(f, canon)
            if unit:
                add(f + unit, canon)
        if unit in ("%", "％"):
            add(raw + "%", canon)
            add(raw + "％", canon)
            if val == int(val):
                cn = num_to_cn(int(val))
                if cn:
                    add("百分之" + cn, canon)
            add("百分之" + raw, canon)
        if unit == "万元":
            add(raw + "万", canon)
            yuan = round(val * 10000, 2)  # 721.19万 float guard
            yuan_s = str(int(yuan)) if yuan == int(yuan) else str(yuan)
            add(yuan_s, canon)
            add(yuan_s + "元", canon)
        if unit == "年":  # round27: 两年<->24个月
            add(str(int(val * 12)) + "个月", val * 12)
        if unit == "月" and val >= 12 and val % 12 == 0:
            add(str(int(val // 12)) + "年", val)
        if unit == "元" and val >= 10000:
            wan = val / 10000
            add((str(int(wan)) if wan == int(wan) else str(wan)) + "万元",
                canon)
    for m in _CN_NUM_UNIT_RE.finditer(text):
        val = cn_to_num(m.group(1))
        if val is None:
            continue
        unit = m.group(2)
        canon = val * 10000 if unit == "万元" else float(val)
        add(m.group(1), canon)
        add(str(val), canon)
        add(str(val) + unit, canon)
        if unit == "年":
            add(str(val * 12) + "个月", val * 12)
        if unit == "月" and val >= 12 and val % 12 == 0:
            add(str(val // 12) + "年", float(val))
        if unit in ("%", "％"):
            add("百分之" + m.group(1), canon)
    # 百分之X in clause -> X% variant
    for m in re.finditer(r"百分之([零一二两三四五六七八九十百]+|\d+"
                         r"(?:\.\d+)?)", text):
        tok = m.group(1)
        val = float(tok) if tok[0].isdigit() else cn_to_num(tok)
        if val is None:
            continue
        add("百分之" + tok, float(val))
        add(str(int(val)) + "%" if float(val) == int(val)
            else str(val) + "%", float(val))
    return out


def _content_bigrams(s):
    return base._bigrams(s) - _STOP_BIGRAMS


def split_units(bid):
    """Bid -> searchable units: sentences and table rows, each with
    volume attribution. Table rows (pipe/tab/multi-space separated
    or 清单第N项 style) stay whole; attachment/catalog lines are
    flagged so a 材料清单 listing can answer a clause."""
    units = []
    for vol, body, _start in base.split_volumes(bid):
        for line in body.splitlines():
            line = line.strip()
            # round28 D: short table rows (序号|有) are evidence too;
            # length filter must not run before table detection.
            if len(line) < 6 and "|" not in line and "\t" not in line \
                    and not re.search(r"第\d+项[:：]", line):
                continue  # round31 D: short checklist rows are evidence
            is_table = ("|" in line or "\t" in line
                        or bool(re.search(r"清单第\d+项|第\d+项[:：]",
                                          line))
                        or len(re.findall(r"\d+(?:\.\d+)?", line)) >= 3
                        and len(line) < 160)
            is_attach = bool(re.search(
                r"附件|附表|附录|目录|清单|材料一览|证明材料", line))
            if is_table or len(line) <= 220:
                units.append({"text": line, "volume": vol,
                              "kind": "table" if is_table else
                              ("attachment" if is_attach else "line")})
            else:
                for sent in re.split(r"(?<=[。；])", line):
                    sent = sent.strip()
                    if len(sent) >= 6:
                        units.append({
                            "text": sent, "volume": vol,
                            "kind": "attachment" if is_attach else
                            "sentence"})
    return units


# Strong-evidence thresholds (pre-registered round24 A; changing
# them after seeing results = diagnostic only, needs fresh sample).
DEEP_STRONG_OVERLAP = 6        # content-bigram overlap with a unit
DEEP_STRONG_RATIO = 0.30       # overlap / min(clause, unit) bigrams
DEEP_SNIPPET_CHARS = 600       # per-clause deep snippet budget
DEEP_BATCH = 20


def deep_search(clause_text, bid=None, units=None, topk=3):
    """Rank bid units as candidate responses to one clause.
    Returns [{text, volume, kind, score, overlap, ratio,
    matched_nums, strong}] best first (only overlap>0 units)."""
    if units is None:
        units = split_units(bid or "")
    q_bg = _content_bigrams(clause_text)
    variants = numeric_variants(clause_text)
    # canonical numbers that are distinctive enough to count: small
    # integers (1,2,3...) match everything and prove nothing.
    sig_variants = {v: c for v, c in variants.items()
                    if c >= 5 or "%" in v or "百分之" in v
                    or "万" in v}
    clause_syn = [g for g in SYNONYM_GROUPS
                  if any(w in clause_text for w in g)]
    scored = []
    for u in units:
        u_bg = _content_bigrams(u["text"])
        overlap = len(q_bg & u_bg)
        if overlap == 0:
            continue
        ratio = overlap / max(1, min(len(q_bg), len(u_bg)))
        def _hit(v):
            # Numeric boundary (Astra F06): "60万元" must not match
            # inside "160万元"; digit variants need non-digit
            # neighbours on both sides.
            if v[0].isdigit():
                return re.search(r"(?<![\d.])" + re.escape(v) +
                                 r"(?![\d.])", u["text"]) is not None
            return v in u["text"]
        matched = sorted({v for v in sig_variants if _hit(v)},
                         key=len, reverse=True)
        # a bare number without its unit/context is weak: require
        # the matched variant to be >=2 chars or carry a unit/%
        matched = [v for v in matched
                   if len(v) >= 2 or not v.isdigit()]
        # score by independent canonical values, not surface forms:
        # 60 and 60万元 are one fact, not two (Astra F06)
        matched_canon = {sig_variants[v] for v in matched}
        syn_hits = 0
        for g in clause_syn:
            in_clause = {w for w in g if w in clause_text}
            if any(w in u["text"] for w in g if w not in in_clause):
                syn_hits += 1
        _unit_canon = {sig_variants[v] for v in matched
                       if not re.fullmatch(r"[\d,.]+", v)}
        score = (overlap + 8 * min(len(_unit_canon), 2)
                 + 2 * min(len(matched_canon - _unit_canon), 2)
                 + 2 * syn_hits)
        if u["kind"] in ("table", "attachment") and overlap >= 3:
            score += 2
        # round28 D: a bare number (60) matching a different unit
        # (60人 vs clause 60天) must not manufacture strong evidence;
        # strong-by-number needs a unit/%/CN-bearing variant.
        matched_unit = [v for v in matched
                        if not re.fullmatch(r"[\d,.]+", v)]
        strong = bool(
            (matched_unit and overlap >= DEEP_STRONG_OVERLAP)
            or (overlap >= 10 and ratio >= DEEP_STRONG_RATIO)
            or (not sig_variants and overlap >= 8
                and ratio >= 0.40))
        scored.append({"text": u["text"], "volume": u["volume"],
                       "kind": u["kind"], "score": score,
                       "overlap": overlap, "ratio": round(ratio, 3),
                       "matched_nums": matched[:4],
                       "syn_hits": syn_hits, "strong": strong})
    # Strong candidates first (Astra F09): a weak high-score unit
    # must not crowd a strong one out of topk.
    scored.sort(key=lambda x: (-x["strong"], -x["score"],
                               -x["overlap"]))
    # de-duplicate identical units (full text, not a prefix: a
    # differing tail may carry the negation, Astra F11; same text
    # in another volume is kept: cross-volume is evidence)
    out, seen = [], set()
    for s in scored:
        key = (s["volume"], base.norm(s["text"]))
        if key in seen:
            continue
        seen.add(key)
        out.append(s)
        if len(out) >= topk:
            break
    return out


_NEGATION_RE = re.compile(
    r"不含|不包括|除外|例外|偏离|未提供|未提交|不承担|不予|"
    r"不符合|无法满足|未能|不能满足|不满足|未达到|无法提供|"
    r"原则上|中标后|届时|另行确定|以.{0,6}为准")


_UNIT_FAMILY = {"天": "天", "日": "天", "人": "人", "名": "人",
                "万元": "元", "元": "元", "%": "%", "％": "%",
                "年": "月", "个月": "月", "月": "月", "小时": "小时",
                "分钟": "小时", "份": "份", "组": "组", "台": "台",
                "套": "套", "次": "次", "个": "个", "项": "项"}


def _num_unit_pairs(text):
    out = set()
    for v, u in re.findall(
            r"(?<![\d.])(\d+(?:\.\d+)?)\s*"
            r"(万元|元|天|日|人|名|年|个月|月|小时|分钟|份|组|台|套|次|个|项|%|％)",
            text or ""):
        val = float(v)
        if u == "万元": val *= 10000
        elif u == "年": val *= 12
        elif u == "分钟": val /= 60
        out.add((val, _UNIT_FAMILY.get(u, u)))
    return out


def counter_evidence(clause_text, units, support_texts, topk=2):
    """Units about the same subject that may contradict a flip:
    high term overlap but a different significant number, or
    negation/exception/deviation wording (Astra F03). A supportive
    excerpt must not silently override a conflicting one."""
    q_bg = _content_bigrams(clause_text)
    clause_canons = {c for c in numeric_variants(clause_text).values()
                     if c >= 5}
    clause_units = _num_unit_pairs(clause_text)
    out = []
    for u in units:
        if u["text"] in support_texts:
            continue
        overlap = len(q_bg & _content_bigrams(u["text"]))
        # deviation-table wording + a different number is counter
        # evidence even at low bigram overlap (round24 integration:
        # 合同偏离表：实际履约工期90日 vs clause 工期60日, overlap 2)
        if overlap < 8 and not (
                overlap >= 2 and re.search(r"偏离|为准|例外|除外", u["text"])):
            continue
        # round28 D: compare canonical values on both sides. Bare
        # _NUM_RE made 60万元 (canon 600000) look like a conflict and
        # missed 九十日 entirely. numeric_variants covers 万元/CN/% .
        unit_nums = {c for c in numeric_variants(u["text"]).values()
                     if c >= 5}
        # round30 D: 60天 vs 60人 is a conflict, not a match --
        # same value different unit family, or same family diff value
        unit_pairs = _num_unit_pairs(u["text"])
        unit_conflict = any(
            (v == cv and fam != cfam) or (fam == cfam and v != cv)
            for v, fam in unit_pairs for cv, cfam in clause_units
            if v >= 5 and cv >= 5)
        diff_num = unit_conflict or bool(
            clause_canons and unit_nums
            and not (unit_nums & clause_canons))
        negation = bool(_NEGATION_RE.search(u["text"]))
        if diff_num or negation:
            out.append({"text": u["text"], "volume": u["volume"],
                        "kind": u["kind"], "overlap": overlap,
                        "diff_num": diff_num, "negation": negation})
    out.sort(key=lambda x: -x["overlap"])
    return out[:topk]


# ------------------------------------------------------------------
# Round25 A flip guards: certificate validity (tri-state) and
# addendum override (typed compare). Astra design review: keyword
# presence is not proof; only PASS allows a flip to 响应, UNKNOWN /
# FAIL keep the original alarm (never rewrite to 未响应).
# ------------------------------------------------------------------
_DATE_RE = re.compile(
    r"(?<!\d)(20\d{2})\s*[年./-]\s*(\d{1,2})\s*[月./-]\s*"
    r"(\d{1,2})\s*日?(?!\d)")
_VALIDITY_CLAUSE = re.compile(
    r"投标有效期|"
    r"(证书|资质|许可证|执照|有效期|有效期限).{0,30}"
    r"(有效|截止|届满|覆盖|天|日)|"
    r"(有效|截止|届满).{0,30}(证书|资质|许可证|执照|有效期)")
_RISK_CUE = re.compile(
    r"撤销|吊销|注销|暂停使用|作废|失效|不再有效|样例|示例|模板|"
    r"拟.{0,8}(续期|延期|办理)|申请中|办理中|待审批|届满前办理")


def _parse_dates(text):
    out = []
    for m in _DATE_RE.finditer(text or ""):
        try:
            out.append(datetime.date(int(m.group(1)), int(m.group(2)),
                                     int(m.group(3))))
        except ValueError:
            continue
    return out


def _required_deadline(clause_text, tender):
    found = []
    for src in (clause_text, tender or ""):
        for pat in (r"投标截止(?:日|日期|时间)?[^。；]{0,20}?"
                    r"(20\d{2}\s*[年./-]\s*\d{1,2}\s*[月./-]\s*"
                    r"\d{1,2}\s*日?)",
                    r"(20\d{2}\s*[年./-]\s*\d{1,2}\s*[月./-]\s*"
                    r"\d{1,2}\s*日?)[^。；]{0,12}投标截止"):
            m = re.search(pat, src or "")
            if m:
                found += _parse_dates(m.group(1))
        if found:
            break
    # explicit coverage-until in clause: latest required date wins
    for m in re.finditer(r"(?:覆盖至|保持有效至|须有效至)"
                         r"\s*(20\d{2}[^，。；]{0,14})",
                         clause_text or ""):
        found += _parse_dates(m.group(1))
    return max(found) if found else None


def _risk_hit(ev):
    if re.search(r"(?:并非|不是|不能认定|不得认定)未(?:被)?"
                 r"(?:撤销|吊销|注销|作废|失效)", ev or ""):
        return _RISK_CUE.search(ev)  # double negation = risk stands
    scrubbed = re.sub(
        r"未被(?:撤销|吊销|注销|作废)|未(?:撤销|吊销|注销|作废|失效)|"
        r"无(?:撤销|失效)|不存在失效情形|未被暂停", "", ev or "")
    return _RISK_CUE.search(scrubbed)


def validity_guard(clause_text, evidence, reason, tender=""):
    """Tri-state (state, why); PASS/FAIL/UNKNOWN/NA. Evidence only:
    reason is model explanation, never proof (Astra code P0-2)."""
    if not _VALIDITY_CLAUSE.search(clause_text or ""):
        return "NA", ""
    ev = evidence or ""
    risk = _risk_hit(ev)
    if risk:
        return "FAIL", "有效性风险词:%s" % risk.group(0)
    # round28 D (P0): calendar dates must not parse as durations.
    # 有效期至2025年01月01日 vs evidence 至2024年12月31日 used to
    # PASS as 天数31>=1, clearing an expired-validity redline.
    # A duration needs a comparator/为/保持 context and must not be
    # the 日 of a 年月日 date (negative lookbehind for 月).
    m = re.search(r"有效期[^。；]{0,16}?(?:不得少于|不得低于|不少于|不低于|至少|>=|≥|为)"
                  r"\s*(?<!月)(\d{1,6})\s*(天|日)(?!内)", clause_text)
    if m and not re.search(r"证书|许可证|执照|资质", clause_text):
        need = int(m.group(1))
        got = [int(x) for x in re.findall(
            r"有效期[^。；]{0,20}?(?:不少于|不低于|至少|为)?\s*"
            r"(?<!月)(\d{1,6})\s*(?:天|日)(?!内)", ev)
            if not re.search(r"\d{4}\s*年\s*\d{1,2}\s*月\s*"
                             + x + r"\s*日", ev)]
        got += [int(x) for x in re.findall(
            r"(\d{1,6})\s*(?:天|日)内保持投标有效", ev)]
        if not got:
            return "UNKNOWN", "有效期天数无证据"
        if len(set(got)) > 1 and min(got) < need <= max(got):
            return "UNKNOWN", "有效期天数证据冲突%s" % got
        return ("PASS", "有效期天数%d>=%d" % (min(got), need)) \
            if min(got) >= need else \
            ("FAIL", "有效期天数%d<%d" % (min(got), need))
    deadline = _required_deadline(clause_text, tender)
    # start/effective date must not be after deadline
    start = None
    m = re.search(r"(?:自|从|颁发日期为|颁发日|生效日期为|生效日)"
                  r"\s*(20\d{2}[^，。；]{0,14})", ev)
    if m:
        ds = _parse_dates(m.group(1))
        if ds:
            start = ds[0]
    if start is not None and deadline is not None and start > deadline:
        return "FAIL", "生效/颁发%s晚于截止%s" % (start, deadline)
    expiry = None
    _expiries = set()
    for pat in (r"有效期(?:限)?至\s*(20\d{2}[^，。；]{0,14})",
                r"有效至\s*(20\d{2}[^，。；]{0,14})",
                r"届满(?:日|日期)?(?:为|：|:)?\s*(20\d{2}[^，。；]{0,14})",
                r"有效截止(?:日|日期)?(?:为|：|:)?\s*"
                r"(20\d{2}[^，。；]{0,14})"):
        for m in re.finditer(pat, ev):
            _expiries.update(_parse_dates(m.group(1)))
    if len(_expiries) > 1 and deadline is not None and \
            min(_expiries) < deadline <= max(_expiries):
        return "UNKNOWN", "多个届满日冲突%s" % sorted(_expiries)
    if _expiries:
        expiry = min(_expiries)
    if expiry is not None:
        if deadline is None:
            return "UNKNOWN", "有届满日%s但要求基准日不明" % expiry
        return ("PASS", "届满%s>=截止%s" % (expiry, deadline)) \
            if expiry >= deadline else \
            ("FAIL", "届满%s<截止%s" % (expiry, deadline))
    dur = re.search(r"有效期(?:限)?(?:为)?\s*"
                    r"([零一二两三四五六七八九十\d]{1,6})\s*(年|个月|月)",
                    ev)
    if start is not None and dur:
        tok = dur.group(1)
        n = int(tok) if tok.isdigit() else cn_to_num(tok)
        if not n or n > (50 if dur.group(2) == "年" else 600):
            return "UNKNOWN", "期限不可解释:%s%s" % (tok, dur.group(2))
        try:
            if dur.group(2) == "年":
                try:
                    anniv = start.replace(year=start.year + n)
                except ValueError:
                    # round28 D: Feb29 + n years: anniversary is Mar1
                    # in non-leap years, so expiry (anniv-1) = Feb28,
                    # not Feb27.
                    anniv = start.replace(year=start.year + n,
                                          month=3, day=1)
            else:
                y = start.year + (start.month - 1 + n) // 12
                mo = (start.month - 1 + n) % 12 + 1
                day = min(start.day, [31, 29 if y % 4 == 0 and
                          (y % 100 or y % 400 == 0) else 28, 31, 30,
                          31, 30, 31, 31, 30, 31, 30, 31][mo - 1])
                anniv = start.replace(year=y, month=mo, day=day)
        except (ValueError, OverflowError):
            return "UNKNOWN", "期限推导越界"
        expiry = anniv - datetime.timedelta(days=1)
        if deadline is None:
            return "UNKNOWN", "可推导届满%s但基准日不明" % expiry
        return ("PASS", "起算推导届满%s>=截止%s"
                % (expiry, deadline)) if expiry >= deadline else \
            ("FAIL", "起算推导届满%s<截止%s" % (expiry, deadline))
    if re.search(r"长期有效|永久有效|无有效期限制", ev):
        return "PASS", "长期有效且无风险词"
    return "UNKNOWN", "仅颁发日/无期限推导证据"


_ADDENDUM_CHANGE = re.compile(
    r"(?:改为|调整为|变更为|更正为|修改为|调至|提高至|降低至|"
    r"延长至|缩短至|增至|减至)\s*(\d+(?:\.\d+)?|[零一二两三四五六七八九十百千万]+)\s*"
    r"(小时|分钟|天|日|年|个月|月|人|名|课时|次|份|组|台|套|%|％|万元|元)")
_LE_DIRECTION = re.compile(r"时限|工期|天内|小时内|不超过|不高于|"
                           r"至多|上限|限价")
_GE_DIRECTION = re.compile(r"不少于|不低于|至少|不得少于|不低于")
_UNIT_NORM = {"分钟": ("小时", 1 / 60), "小时": ("小时", 1),
              "元": ("万元", 1 / 10000), "万元": ("万元", 1),
              "名": ("人", 1), "人": ("人", 1),
              "日": ("天", 1), "天": ("天", 1),
              "年": ("月", 12), "个月": ("月", 1), "月": ("月", 1)}  # round27 年月归一


def addendum_guard(clause_text, evidence, tender=""):
    """(blocked, why): addendum changed same obligation's numeric
    requirement and evidence violates it (typed compare, unit
    normalization, explicit direction wins, last addendum wins,
    negated changes ignored). Satisfying changed value never
    blocks; incompatible unit / low overlap never blocks."""
    if not tender:
        return False, "无招标全文,补遗反证未检索(≠无反证)"
    sents = []
    for vol, body, _s in base.split_volumes(tender):
        is_add = bool(re.search(r"补遗|澄清|答疑|更正", vol or ""))
        for sent in re.split(r"(?<=[。；\n])", body):
            if is_add or re.search(r"补遗|澄清公告|答疑", sent):
                sents.append(sent.strip())
    if not sents:
        return False, "未检索到补遗句(≠无补遗)"

    def norm_num(v, u):
        u = u.replace("％", "%")
        base_u, factor = _UNIT_NORM.get(u, (u, 1))
        return v * factor, base_u
    def _numval(v):
        return float(v) if v[0].isdigit() else float(cn_to_num(v) or 0)
    # round27: 证据数字绑定义务分句, 无关同单位数字不解围
    _segs = [x for x in re.split(r"[；;。\n]", evidence or "") if x.strip()]
    _cb = _content_bigrams(clause_text)
    _bound = [x for x in _segs if len(_cb & _content_bigrams(x)) >= 2]
    _ev_src = "；".join(_bound) if _bound else (evidence or "")
    ev_nums = [norm_num(_numval(v), u) for v, u in re.findall(
        r"(?<![\d.])(\d{1,12}(?:\.\d+)?|[零一二两三四五六七八九十百千万]+)\s*"
        r"(小时|分钟|天|日|年|个月|月|人|名|课时|"
        r"次|份|组|台|套|%|％|万元|元)", _ev_src)]
    ev_nums = [(v, u) for v, u in ev_nums if v]
    if not ev_nums:
        return False, ""
    clause_bg = _content_bigrams(clause_text)
    ev_bg = _content_bigrams(evidence or "")
    changes = []  # (sent, value, unit) in document order
    for sent in sents:
        for m in _ADDENDUM_CHANGE.finditer(sent):
            if re.search(r"不再|取消|撤回|不予|拟议|原拟",
                         sent[max(0, m.start() - 24):m.start()]):
                continue
            overlap = len(clause_bg & _content_bigrams(sent))
            ev_overlap = len(ev_bg & _content_bigrams(sent))
            if overlap < 3 and ev_overlap < 3:
                continue
            val, unit = norm_num(float(m.group(1)) if m.group(1)[0].isdigit() else float(cn_to_num(m.group(1)) or 0), m.group(2))
            changes.append((sent, val, unit))
    # last addendum wins per unit among mutually-overlapping sents
    kept = []
    for sent, val, unit in changes:
        kept = [(s2, v2, u2) for s2, v2, u2 in kept
                if not (u2 == unit and len(
                    _content_bigrams(s2) & _content_bigrams(sent)) >= 3)]
        kept.append((sent, val, unit))
    conflicts = []
    for sent, new_val, unit in kept:
        same_unit = [v for v, u in ev_nums if u == unit]
        if not same_unit:
            continue
        # round28 D: direction from the obligation segment bound to
        # this change (sent + clause segment sharing its terms), not
        # the whole clause -- another duty's 不少于 must not flip a
        # 不超过 obligation to ge.
        _segs_c = [x for x in re.split(r"[；;。\n，、]", clause_text)
                   if x.strip()]
        _sb = _content_bigrams(sent)
        _scored = [(len(_sb & _content_bigrams(x)), x) for x in _segs_c]
        _best = max((n for n, _ in _scored), default=0)
        _bound_c = [x for n, x in _scored if n == _best and n >= 2]
        ctx = sent + "；".join(_bound_c)
        _ge = bool(_GE_DIRECTION.search(ctx))
        _le_exp = bool(re.search(r"不超过|不高于|至多|上限|限价|天内|小时内", ctx))
        if _ge and not _le_exp:
            direction = "ge"  # explicit 不少于 beats domain 时限 (s07b-1)
        elif _le_exp and not _ge:
            direction = "le"
        elif _ge and _le_exp:
            direction = "unknown"
        elif re.search(r"质保|保修", ctx):
            direction = "ge"
        elif unit in ("小时", "天", "年", "个月", "月", "万元", "%"):
            direction = "le"
        else:
            direction = "ge"
        # evidence may carry other same-unit facts; block only when
        # NO evidence value satisfies (all violate) -- a satisfying
        # value for this obligation must not be overridden by an
        # unrelated same-unit number (Astra code P1-10)
        if direction == "le" and all(v > new_val for v in same_unit):
            conflicts.append("补遗改<=%g%s,证据值%s违规" % (
                new_val, unit, same_unit))
        elif direction == "ge" and all(v < new_val for v in same_unit):
            conflicts.append("补遗改>=%g%s,证据值%s违规" % (
                new_val, unit, same_unit))
    if conflicts:
        return True, "；".join(conflicts[:2])
    return False, ""


def _deep_prompt(batch):
    """batch: [(clause, candidates, counter)]. Neutral wording: the
    model is not told the first verdict. Withdrawal gate (Astra
    F01/F02/F03/F05): 响应 requires every obligation item covered
    with matching subject/object/direction/unit/start-event/scope;
    numeric equivalence alone never suffices; a conflicting or
    exception excerpt blocks 响应; a catalog listing alone does
    not prove attachment content/validity."""
    parts = ["[深检索复核] 以下每条招标条款附有从投标文件全文"
             "（含附件/表格行/各分册）深检索到的候选响应片段，"
             "个别附有反证候选片段（同事项不同数值/例外/偏离表述）。"
             "逐条逐义务项核对：主体、对象、比较方向（不低于/不高于）、"
             "数值、单位、起算事件、适用范围全部对应且每个并列子项"
             "都有证据，才判「响应」；只回应部分判「部分响应」并"
             "指明缺哪个子项；数值/说法与条款冲突、或反证片段与"
             "响应片段冲突且无明确优先级依据，判「矛盾」并点名"
             "各处说法；片段与条款无关或仍无实质响应判「未响应」。"
             "同义表述与数值变体（中文/阿拉伯数字、万元/元、"
             "百分之/%）本身不判负，但数值相同不等于响应——对象、"
             "方向、起算点任一不同即不得判响应。目录/材料清单只能"
             "证明声称提供该材料，条款要求材料内容/有效性/签章时"
             "仅有目录不得判响应。证书/有效期条款：只有颁发日期、"
             "没有有效期至/届满推导/覆盖截止日证据，不得判响应。"
             "补遗已改值的事项按补遗现行值判，承诺旧值判矛盾。"
             "evidence 逐段对应每个子项。"]
    for clause, cands, counter in batch:
        parts.append("\n%s: %s" % (clause["id"], clause["text"]))
        # per-candidate cap so one long unit cannot eat the whole
        # budget and hide later candidates (Astra F11)
        per = max(200, DEEP_SNIPPET_CHARS // max(1, len(cands)))
        for c in cands:
            parts.append("  [片段%s%s] %s" % (
                (" " + c["volume"]) if c["volume"] else "",
                " 表格行" if c["kind"] == "table" else
                (" 附件/目录" if c["kind"] == "attachment" else ""),
                c["text"][:per]))
        for c in counter:
            parts.append("  [反证候选%s] %s" % (
                (" " + c["volume"]) if c["volume"] else "",
                c["text"][:per]))
    clauses = [c for c, _, _ in batch]
    return "\n".join(parts) + base._batch_tail(clauses)


def deep_recheck(findings, clauses, bid, call_pool=None,
                 batch_size=DEEP_BATCH, log=lambda *a: None,
                 tender="", partial=True):
    """Re-check every 未响应/未找到证据 finding against deep-search
    evidence, plus (round25 A) 部分响应 findings with a concrete
    structured gap and new strong evidence. Flips to 响应 require
    verbatim evidence AND validity/addendum guards PASS.
    Mutates findings in place; returns (findings, stats).
    call_pool(prompt, n_clauses=...) defaults to base._call_pool;
    PoolRateLimit propagates (hard stop, no retry)."""
    if call_pool is None:
        call_pool = base._call_pool
    if not isinstance(batch_size, int) or batch_size <= 0:
        raise ValueError("deep batch_size 须为正整数")
    ids = [c["id"] for c in clauses]
    if len(set(ids)) != len(ids):
        raise ValueError("clause id 重号,深检索拒绝错配证据")
    clause_of = {c["id"]: c for c in clauses}
    units = split_units(bid)
    bid_norm = base.norm(bid)
    # round25 A: attach structured gap to every 部分响应 first
    for f in findings:
        if f.get("verdict") == "部分响应" and f.get("id") in clause_of:
            f["gap_items"] = base.classify_gap(
                f, clause_of[f["id"]]["text"])
    targets = [f for f in findings
               if f.get("verdict") in ("未响应", "未找到证据")
               and f.get("id") in clause_of]
    partial_targets = []
    if partial:
        for f in findings:
            if f.get("verdict") != "部分响应" \
                    or f.get("id") not in clause_of:
                continue
            gaps = f.get("gap_items") or []
            if any(g.get("specificity") == "specific" for g in gaps):
                partial_targets.append(f)
    excluded = [f.get("id") for f in findings
                if f.get("verdict") in ("未响应", "未找到证据")
                and f.get("id") not in clause_of]
    stats = {"targets": len(targets), "excluded_no_clause": excluded,
             "partial_targets": len(partial_targets),
             "partial_strong_new": 0, "partial_flipped": 0,
             "partial_updated": 0, "partial_kept": 0,
             "guard_blocked": 0, "guard_blocked_ids": [],
             "strong": 0, "no_evidence": 0,
             "rejudged": 0, "rejudge_missing": 0,
             "flipped_to_response": 0,
             "updated_alarm": 0, "kept_original": 0, "calls": 0,
             "prompt_chars": 0, "complete": False, "by_grade": {}}
    targets = targets + partial_targets
    pending = []
    for f in targets:
        clause = clause_of[f["id"]]
        cands = deep_search(clause["text"], units=units)
        strong = [c for c in cands if c["strong"]]
        f["deep_search"] = {
            "checked": True, "status": "searched",
            "strong_candidates": len(strong),
            "candidates": [{"volume": c["volume"], "kind": c["kind"],
                            "score": c["score"],
                            "matched_nums": c["matched_nums"],
                            "text": c["text"][:140]}
                           for c in cands]}
        grade = f.get("grade") or clause.get("grade", "P1")
        g = stats["by_grade"].setdefault(
            grade, {"targets": 0, "strong": 0, "flipped": 0})
        g["targets"] += 1
        if f.get("verdict") == "部分响应" and strong:
            # partial recheck only on NEW evidence the first judge
            # did not already anchor; re-judging the same excerpt
            # just re-rolls the dice
            ev_norm = base.norm(f.get("evidence") or "")
            def _has_new(c):
                cn = base.norm(c["text"])
                rest = cn.replace(ev_norm, "") if ev_norm else cn
                return len(rest) >= 8
            strong = [c for c in strong if _has_new(c)]
            f["deep_search"]["strong_new_candidates"] = len(strong)
            if strong:
                stats["partial_strong_new"] += 1
        if strong:
            stats["strong"] += 1
            g["strong"] += 1
            counter = counter_evidence(
                clause["text"], units,
                {c["text"] for c in strong})
            f["deep_search"]["counter_candidates"] = len(counter)
            f["deep_search"]["status"] = "pending_rejudge"
            pending.append((f, clause, strong, counter))
        else:
            stats["no_evidence"] += 1
            if f["verdict"] == "部分响应":
                stats["partial_kept"] += 1
            f["deep_search"]["outcome"] = "no_strong_evidence_kept"
    # dynamic batching: split until prompt <19000 chars (explicit
    # check, not assert; Astra F20). PoolRateLimit propagates with
    # status fields distinguishing done vs pending (F19).
    batches, queue = [], [pending[i:i + batch_size]
                          for i in range(0, len(pending), batch_size)]
    while queue:
        batch = queue.pop(0)
        prompt = _deep_prompt([(c, cands, counter)
                               for _f, c, cands, counter in batch])
        if len(prompt) >= 19000 and len(batch) > 1:
            mid = len(batch) // 2
            queue = [batch[:mid], batch[mid:]] + queue
            continue
        if len(prompt) >= 19000:
            raise ValueError("单条深检索prompt超限 %d字" % len(prompt))
        batches.append((batch, prompt))
    for bi, (batch, prompt) in enumerate(batches):
        raw, _sec, _shape = call_pool(prompt, n_clauses=len(batch))
        stats["calls"] += 1
        stats["prompt_chars"] += len(prompt)
        accepted, audit = base.audit_batch(
            raw if isinstance(raw, list)
            else base.parse_json_array(raw or ""),
            [c for _f, c, _, _ in batch])
        by_id = {f["id"]: f for f in accepted}
        stats["rejudge_missing"] += len(audit.get("missing_ids", []))
        for f, clause, _cands, _counter in batch:
            f["deep_search"]["status"] = "rejudged"
            new = by_id.get(f["id"])
            if new is not None:
                stats["rejudged"] += 1
            grade = f.get("grade") or clause.get("grade", "P1")
            if not new or new.get("verdict") not in (
                    "响应", "部分响应", "矛盾"):
                stats["kept_original"] += 1
                if f["verdict"] == "部分响应":
                    stats["partial_kept"] += 1
                f["deep_search"]["outcome"] = "rejudge_kept_original"
                continue
            kept_ev, n_kept, _dropped = base.validate_evidence(
                new.get("evidence") or "", bid_norm)
            if not n_kept:
                # round28 D: ANY verdict change （响应/部分响应/矛盾）
                # needs verbatim evidence; fabricated evidence must
                # not downgrade 未响应 to 部分响应.
                stats["kept_original"] += 1
                if f["verdict"] == "部分响应":
                    stats["partial_kept"] += 1
                f["deep_search"]["outcome"] = \
                    "rejudge_no_evidence_kept"
                continue
            if new["verdict"] == "响应":
                # round25 A guards: validity tri-state + addendum
                # typed compare; only PASS / not-blocked may flip
                vstate, vwhy = validity_guard(
                    clause["text"], kept_ev, new.get("reason") or "",
                    tender)
                blocked, awhy = addendum_guard(
                    clause["text"], kept_ev, tender)
                f["deep_search"]["validity_guard"] = [vstate, vwhy]
                f["deep_search"]["addendum_guard"] = [blocked, awhy]
                if vstate in ("FAIL", "UNKNOWN") or blocked:
                    stats["kept_original"] += 1
                    if f["verdict"] == "部分响应":
                        stats["partial_kept"] += 1
                    stats["guard_blocked"] += 1
                    stats["guard_blocked_ids"].append(f["id"])
                    f["deep_search"]["outcome"] = \
                        "guard_blocked_kept_original"
                    f["deep_search"]["guard_why"] = \
                        vwhy if vstate in ("FAIL", "UNKNOWN") else awhy
                    continue
            was_partial = f["verdict"] == "部分响应"
            f["verdict_before_deep"] = f["verdict"]
            f["verdict"] = new["verdict"]
            if was_partial and new["verdict"] == "响应":
                stats["partial_flipped"] += 1
            elif was_partial:
                stats["partial_updated"] += 1
            f["evidence"] = kept_ev or new.get("evidence") or ""
            f["evidence_valid"] = n_kept > 0
            f["evidence_segments"] = n_kept
            f["reason"] = new.get("reason") or f.get("reason") or ""
            f["deep_search"]["outcome"] = "flipped_to_" + new["verdict"]
            if new["verdict"] == "响应":
                stats["flipped_to_response"] += 1
                stats["by_grade"][grade]["flipped"] += 1
            else:
                stats["updated_alarm"] += 1
        log("[deep-recheck] batch %d/%d done, flipped=%d" % (
            bi + 1, len(batches), stats["flipped_to_response"]))
    stats["complete"] = True
    return findings, stats


def _merge_raws(_raws):
    """Merge sub-batch outputs; _call_pool returns parsed list, raw str also ok.
    Never silently drop sub-batches (round26 A bug)."""
    _merged = []
    for _raw in _raws:
        if isinstance(_raw, list):
            _merged.extend(_raw)
        else:
            _merged.extend(base.parse_json_array(_raw))
    return _merged


def judge_batch_chunked_long(tender, bid, clauses, chunk_chars=CHUNK_CHARS,
                             topk=TOPK, note="", batch_token_ceiling=8000):
    # round24 D hardening on round24 A base: dup ids rejected pre-pool,
    # params honoured/validated, empty bid explicit, omitted chunks
    # split the batch instead of silently dropping, tender context
    # retrieved, budget check replaces assert.
    _ids = [c["id"] for c in clauses]
    if len(set(_ids)) != len(_ids):
        raise ValueError("条款id重复，拒绝判定: %s" % _ids)
    if not isinstance(chunk_chars, int) or isinstance(chunk_chars, bool) \
            or chunk_chars < 200:
        raise ValueError("chunk_chars须为>=200整数: %r" % (chunk_chars,))
    if not isinstance(topk, int) or isinstance(topk, bool) or topk < 1:
        raise ValueError("topk须为正整数: %r" % (topk,))
    chunks = base.split_chunks(bid, size=chunk_chars) if bid.strip() else []
    picked, rmap = {}, {}
    for c in clauses:
        hits = base.retrieve(c["text"], chunks, topk=topk)
        rmap[c["id"]] = [h["id"] for h in hits]
        for h in hits:
            picked.setdefault(h["id"], h)
    # Fair excerpt allocation (Astra F12): round-robin over clauses
    # (every clause's 1st hit before any clause's 2nd) so early
    # clauses cannot starve later ones of the excerpt cap; rmap
    # then records only chunks actually sent.
    ordered, seen, total = [], set(), 0
    for rank in range(topk):
        for c in clauses:
            if rank >= len(rmap[c["id"]]):
                continue
            hid = rmap[c["id"]][rank]
            if hid in seen:
                continue
            h = picked[hid]
            if total + len(h["text"]) > EXCERPT_CAP:
                if ordered:
                    continue
                h = dict(h, text=h["text"][:EXCERPT_CAP])  # cap applies to first too
            seen.add(hid); ordered.append(h); total += len(h["text"])
    _omitted = sorted({h for hits in rmap.values() for h in hits} - seen)
    rmap = {cid: [h for h in hits if h in seen]
            for cid, hits in rmap.items()}
    if _omitted and len(clauses) > 1:
        _mid = len(clauses) // 2
        _raws, _secs, _rmaps, _shapes, _pcs = [], 0, {}, [], [0]
        for _part in (clauses[:_mid], clauses[_mid:]):
            _raw, _sec, _rm, _pc, _shape = judge_batch_chunked_long(
                tender, bid, _part, chunk_chars=chunk_chars, topk=topk,
                note=note, batch_token_ceiling=batch_token_ceiling)
            _raws.append(_raw); _secs += _sec or 0; _pcs[0] += _pc or 0
            _rmaps.update(_rm); _shapes.append(_shape)
        _merged = _merge_raws(_raws)
        return (json.dumps(_merged, ensure_ascii=False), _secs,
                _rmaps, _pcs[0] if _pcs else 0, {'incomplete': any(isinstance(x, dict) and x.get('incomplete')
                                for x in _shapes),
              'sub_shapes': _shapes})
    excerpt = "\n\n".join(
        "[%s%s]\n%s" % (h["id"],
                        (" " + h["volume"]) if h.get("volume") else "",
                        h["text"])
        for h in sorted(ordered, key=lambda x: x["start"]))
    if not excerpt:
        excerpt = "（投标文件为空或未检索到相关片段：检索不足不得直接判未响应）"
    _tctx, _seen_t = [], set()
    _tchunks = base.split_chunks(tender, size=1000) if tender.strip() else []
    for c in clauses:
        for _h in base.retrieve(c["text"], _tchunks, topk=1):
            if _h["id"] not in _seen_t and _h["text"].strip() not in c["text"]:
                _seen_t.add(_h["id"]); _tctx.append(_h["text"][:600])
    clause_txt = "\n".join(
        "%s: %s（相关片段 %s）" % (c["id"], c["text"],
         ",".join(rmap[c["id"]]) or "无") for c in clauses)
    _note = note
    if _omitted:
        _note = (_note + " 以下片段因容量未入本批、须另批复核: "
                 + ",".join(_omitted)).strip()
    prompt = ("[待判定条款（招标原文摘录）]\n" + clause_txt +
              ("\n\n[招标上下文（定义/单位/适用范围）]\n"
               + "\n".join(_tctx[:8]) if _tctx else "") +
              "\n\n[投标文件相关片段]\n" + excerpt +
              base._batch_tail(clauses, _note))
    if len(prompt) > 19500 and len(clauses) > 1:
        _mid = len(clauses) // 2
        _raws, _secs, _rmaps, _shapes, _pcs = [], 0, {}, [], [0]
        for _part in (clauses[:_mid], clauses[_mid:]):
            _raw, _sec, _rm, _pc, _shape = judge_batch_chunked_long(
                tender, bid, _part, chunk_chars=chunk_chars, topk=topk,
                note=note, batch_token_ceiling=batch_token_ceiling)
            _raws.append(_raw); _secs += _sec or 0; _pcs[0] += _pc or 0
            _rmaps.update(_rm); _shapes.append(_shape)
        _merged = _merge_raws(_raws)
        return (json.dumps(_merged, ensure_ascii=False), _secs,
                _rmaps, _pcs[0], {'incomplete': any(isinstance(x, dict) and x.get('incomplete')
                                for x in _shapes),
              'sub_shapes': _shapes})
    _truncated = len(prompt) > 19500
    if _truncated:
        # round27: 保头保尾(协议尾部在末尾), 中段截断并明示
        prompt = (prompt[:12000] + "\n[超长内容中段已截断，须人工复核未入模部分]\n"
                  + prompt[-7000:])
    raw, sec, shape = base._call_pool(
        prompt, n_clauses=len(clauses),
        batch_token_ceiling=batch_token_ceiling)
    # round28 D: single-clause omitted chunks / mid truncation must
    # be explicit incomplete in audit/summary, never a clean verdict.
    if _omitted or _truncated:
        shape = dict(shape) if isinstance(shape, dict) else {}
        shape["incomplete"] = True
        shape["incomplete_reason"] = (
            "omitted_chunks:%s" % ",".join(_omitted) if _omitted
            else "prompt_truncated")
    return raw, sec, rmap, len(prompt), shape


base.judge_batch_chunked = judge_batch_chunked_long
# Round24: 未响应/未找到证据 must pass deep-search recheck before
# standing (hook consumed by semantic_lane.main after its guard
# loop; --no-deep-recheck opts out explicitly).
base.DEEP_RECHECK_HOOK = lambda findings, clauses, bid, tender="": \
    deep_recheck(findings, clauses, bid, tender=tender,
                 log=lambda m: print(m, file=sys.stderr))

if __name__ == "__main__":
    sys.exit(base.main())
