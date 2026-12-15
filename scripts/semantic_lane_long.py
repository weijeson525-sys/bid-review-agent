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
import json, os, re, sys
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

_CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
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
    r"([零一二两三四五六七八九十百千万]+)\s*"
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
            if len(line) < 6:
                continue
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
                                 r"(?![\d])", u["text"]) is not None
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
        score = overlap + 8 * min(len(matched_canon), 2) + 2 * syn_hits
        if u["kind"] in ("table", "attachment") and overlap >= 3:
            score += 2
        strong = bool(
            (matched and overlap >= DEEP_STRONG_OVERLAP)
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
    r"原则上|中标后|届时|另行确定|以.{0,6}为准")


def counter_evidence(clause_text, units, support_texts, topk=2):
    """Units about the same subject that may contradict a flip:
    high term overlap but a different significant number, or
    negation/exception/deviation wording (Astra F03). A supportive
    excerpt must not silently override a conflicting one."""
    q_bg = _content_bigrams(clause_text)
    clause_canons = {c for c in numeric_variants(clause_text).values()
                     if c >= 5}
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
        unit_nums = {float(x) for x in _NUM_RE.findall(u["text"])}
        diff_num = bool(clause_canons and unit_nums
                        and not (unit_nums & clause_canons)
                        and any(n >= 5 for n in unit_nums))
        negation = bool(_NEGATION_RE.search(u["text"]))
        if diff_num or negation:
            out.append({"text": u["text"], "volume": u["volume"],
                        "kind": u["kind"], "overlap": overlap,
                        "diff_num": diff_num, "negation": negation})
    out.sort(key=lambda x: -x["overlap"])
    return out[:topk]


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
             "仅有目录不得判响应。evidence 逐段对应每个子项。"]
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
                 batch_size=DEEP_BATCH, log=lambda *a: None):
    """Re-check every 未响应/未找到证据 finding against deep-search
    evidence. Mutates findings in place; returns (findings, stats).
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
    targets = [f for f in findings
               if f.get("verdict") in ("未响应", "未找到证据")
               and f.get("id") in clause_of]
    excluded = [f.get("id") for f in findings
                if f.get("verdict") in ("未响应", "未找到证据")
                and f.get("id") not in clause_of]
    stats = {"targets": len(targets), "excluded_no_clause": excluded,
             "strong": 0, "no_evidence": 0,
             "rejudged": 0, "rejudge_missing": 0,
             "flipped_to_response": 0,
             "updated_alarm": 0, "kept_original": 0, "calls": 0,
             "prompt_chars": 0, "complete": False, "by_grade": {}}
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
            raw if isinstance(raw, list) else [],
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
                f["deep_search"]["outcome"] = "rejudge_kept_original"
                continue
            kept_ev, n_kept, _dropped = base.validate_evidence(
                new.get("evidence") or "", bid_norm)
            if new["verdict"] == "响应" and not n_kept:
                # A flip to 响应 without verbatim evidence is not a
                # flip (same guard as the main lane).
                stats["kept_original"] += 1
                f["deep_search"]["outcome"] = \
                    "rejudge_response_no_evidence_kept"
                continue
            f["verdict_before_deep"] = f["verdict"]
            f["verdict"] = new["verdict"]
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
            if total + len(h["text"]) > EXCERPT_CAP and ordered:
                continue
            seen.add(hid); ordered.append(h); total += len(h["text"])
    _omitted = sorted({h for hits in rmap.values() for h in hits} - seen)
    rmap = {cid: [h for h in hits if h in seen]
            for cid, hits in rmap.items()}
    if _omitted and len(clauses) > 1:
        _mid = len(clauses) // 2
        _raws, _secs, _rmaps, _shapes = [], 0, {}, []
        for _part in (clauses[:_mid], clauses[_mid:]):
            _raw, _sec, _rm, _pc, _shape = judge_batch_chunked_long(
                tender, bid, _part, chunk_chars=chunk_chars, topk=topk,
                note=note, batch_token_ceiling=batch_token_ceiling)
            _raws.append(_raw); _secs += _sec or 0
            _rmaps.update(_rm); _shapes.append(_shape)
        _merged = []
        for _raw in _raws:
            try:
                _merged.extend(base.parse_json_array(_raw))
            except Exception:
                return _raws[0], _secs, _rmaps, 0, _shapes[0]
        return (json.dumps(_merged, ensure_ascii=False), _secs,
                _rmaps, 0, _shapes[0])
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
        _raws, _secs, _rmaps, _shapes = [], 0, {}, []
        for _part in (clauses[:_mid], clauses[_mid:]):
            _raw, _sec, _rm, _pc, _shape = judge_batch_chunked_long(
                tender, bid, _part, chunk_chars=chunk_chars, topk=topk,
                note=note, batch_token_ceiling=batch_token_ceiling)
            _raws.append(_raw); _secs += _sec or 0
            _rmaps.update(_rm); _shapes.append(_shape)
        _merged = []
        for _raw in _raws:
            try:
                _merged.extend(base.parse_json_array(_raw))
            except Exception:
                return _raws[0], _secs, _rmaps, len(prompt), _shapes[0]
        return (json.dumps(_merged, ensure_ascii=False), _secs,
                _rmaps, len(prompt), _shapes[0])
    if len(prompt) > 19500:
        prompt = prompt[:19500] + "\n[超长条款已截断，须人工复核未入模部分]"
    raw, sec, shape = base._call_pool(
        prompt, n_clauses=len(clauses),
        batch_token_ceiling=batch_token_ceiling)
    return raw, sec, rmap, len(prompt), shape


base.judge_batch_chunked = judge_batch_chunked_long
# Round24: 未响应/未找到证据 must pass deep-search recheck before
# standing (hook consumed by semantic_lane.main after its guard
# loop; --no-deep-recheck opts out explicitly).
base.DEEP_RECHECK_HOOK = lambda findings, clauses, bid: deep_recheck(
    findings, clauses, bid,
    log=lambda m: print(m, file=sys.stderr))

if __name__ == "__main__":
    sys.exit(base.main())
