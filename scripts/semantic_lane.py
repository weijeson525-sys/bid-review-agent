#!/usr/bin/env python3
"""语义响应判定车道 (v1.10.0): clause-by-clause semantic response judging.

Deterministic scripts ceiling ~30% on hidden planted errors: they cannot
judge "did the bid actually respond to this clause, partially, not at
all, or contradict itself". This lane sends (tender clause list + tender
text + bid text) to the pool model (pool_call.py, hub-local long
generation) and gets structured JSON per clause:
  verdict in 响应 / 部分响应 / 未响应 / 矛盾 / 未找到证据
  evidence = verbatim excerpt from the bid (<=80 chars)
  reason   = one-two sentences

Script guardrails around the model (the model is never trusted raw):
  1. Evidence re-check: every excerpt must actually exist in the bid text
     (whitespace/punctuation-normalized substring). Fabricated evidence
     is flagged evidence_valid=false and the verdict is downgraded to
     未找到证据 in the guarded output.
  2. Coverage census: every input clause id must come back exactly once;
     missing/extra ids are reported and exit code 2.
  3. Cross-marking with deterministic script alarms (--script-alarms
     file, one alarm per line): findings sharing a number with an alarm
     are marked cross_script=true (双路命中优先人工看).
  4. Meta/test annotations inside the bid are instructed to be ignored
     as evidence: judge the formal bid only.

Clause list input: --clauses clauses.json ([{"id","text"}...]) or, when
omitted, derived from the tender text (requirement sentences) PLUS a
fixed generic audit checklist that applies to every bid. The generic
list is part of the skill, identical for every sample.

Usage:
  semantic_lane.py TENDER.txt BID.txt [-o out.json]
                   [--clauses clauses.json] [--script-alarms alarms.txt]
                   [--batch 10] [--no-generic | --generic-all]
Generic clauses are pruned by tender-text signals by default (spiral12):
a clause whose subject the tender never raises (no itemised price table,
no discount rate, no track-record requirement, no contract chapter...)
is skipped or downgraded to P2, and bundled sub-checks the tender does
not require are narrowed out of the clause text. Every skip / downgrade /
narrowing is recorded with its reason in summary.generic_pruning -- never
silent. Bid-side presence of the subject overrides a tender-side absence
(a bid that volunteers a discount rate still gets it checked), so pruning
cannot hide an inconsistency the bid itself introduced. --generic-all
restores the old unconditional 19-clause behaviour; --no-generic drops
the generic list entirely. P2 findings are judged and reported but do
not count as alarms for the exit code (P2 = noted, not 刷屏).
Exit 2: any alarm-grade (P0/P1) 未响应/矛盾/未找到证据/部分响应,
        invalid evidence, coverage gap.
Exit 3: pool 429/503 hard stop.
"""
import argparse
import json
import re
import sys
from collections import Counter

from pool_call import chat, PoolRateLimit, PoolError

GENERIC_CLAUSES = [
    ("G01", "投标总价唯一：投标函/报价表/汇总表各处总价一致，无双报价或备选报价"),
    ("G02", "分项报价合计等于投标总价（逐项相加复核）"),
    ("G03", "单价乘数量等于合价逐项正确，无单位口径错误（套/卷/平方米等）"),
    ("G04", "报价大小写一致；含税/不含税口径与税率交代清楚"),
    ("G05", "优惠率/折扣在各处口径一致"),
    ("G06", "投标人名称、项目名称、项目编号在各分册一致"),
    ("G07", "法定代表人、授权代表、项目负责人等人员身份各处一致，授权期限覆盖投标截止"),
    ("G08", "投标日期不晚于截止时间；投标有效期各处一致且满足招标要求"),
    ("G09", "工期/质保期/服务期等期限口径各处一致（正文/进度表/响应表）"),
    ("G10", "附件引用指向真实存在：正文引用的附件编号与实际附件目录/内容对应"),
    ("G11", "承诺无条件化：不存在中标后提供/原则上接受/届时确定式变相未响应"),
    ("G12", "业绩口径真实：业绩表所列项目与证明材料内容一致，时间口径（合同/验收）符合要求"),
    ("G13", "人员投入真实：项目负责人无兼任其他在建项目冲突，职称/经历申报与证书履历一致"),
    ("G14", "资格证明链完整：资质/许可证/信用查询等证明材料齐全、有效、主体一致"),
    ("G15", "签章完整：公章、法人/授权代表签章齐全，无空白签章栏"),
    ("G16", "无编辑残留：无占位符、旧项目名、测试/内部说明文本混入正式标书"),
    ("G17", "工作范围完整：技术方案承诺的服务/工作内容全部进入报价清单与商务范围，无漏项、无重复计价"),
    ("G18", "证明材料时效：信用查询等截图/证明的生成日期在招标要求的时间窗口内"),
    ("G19", "合同商务逐项响应：付款节点比例合计、质保金/保函比例与基数、违约金、知识产权与保密期限逐项有明确回应，非仅原则性套话"),
]

# --- Generic-clause pruning by tender signal (spiral12 FP governance) ---
# Measured problem: the 19 generic clauses ran unconditionally, so a small
# tender with no contract chapter / no discount / no BOQ still collected
# 未响应/未找到证据 alarms for subjects nobody asked about (round8: 6 FP).
# Each rule: (tender_signal, bid_guard, action_when_absent, reason,
#             guard_action_when_bid_volunteers_subject).
#   tender_signal: regex searched in the TENDER text.
#   bid_guard:     regex searched in the BID text; a hit keeps the clause
#                  at full grade even if the tender is silent (the bid
#                  introduced the subject, its consistency is checkable).
#   action: "skip" (not judged, recorded) or "downgrade" (judged at P2).
# Clauses not listed here are universal (identity, conditional promises,
# residue...) and always run. Red-line-flavoured clauses (qualification,
# seals, personnel identity) only ever downgrade, never skip: a tender
# excerpt may simply not include the chapter that requires them.
_GENERIC_BASE_GRADE = {"G01": "P0", "G02": "P0", "G08": "P0", "G14": "P0",
                       "G15": "P0", "G19": "P0"}
_GENERIC_PRUNE_RULES = {
    # bare 合同总价 (payment base in a contract chapter) is NOT a bid
    # pricing requirement -- signal needs 投标报价/限价/投标函 wording.
    "G01": (r"投标报价|报价表|最高限价|限价|投标函|投标总价", r"总价|报价",
            "downgrade", "招标无报价/限价信号", "keep"),
    "G02": (r"分项|报价表|报价清单|工程量清单|汇总表",
            r"分项|报价表|报价清单",
            "skip", "招标无分项报价表/清单要求", "keep"),
    "G03": (r"工程量清单|单价|综合单价",
            r"单价.{0,12}(数量|合价)|数量.{0,12}单价",
            "skip", "招标无工程量清单/单价要求", "keep"),
    "G05": (r"优惠率|优惠|折扣|下浮", r"优惠率|折扣|下浮",
            "skip", "招标无优惠率/折扣要求", "keep"),
    "G08": (r"投标截止|截止时间|投标有效期",
            r"投标日期|投标有效期|有效期\s*\d",
            "downgrade", "招标无投标截止/投标有效期信号", "downgrade"),
    "G07": (r"法定代表人|授权代表|授权委托|项目负责人",
            r"法定代表人|授权代表|授权委托|项目负责人",
            "downgrade", "招标无人员/授权信号", "keep"),
    "G09": (r"工期|质保|服务期|缺陷责任|维护期",
            r"工期|质保|服务期|免费维护",
            "downgrade", "招标无期限口径", "keep"),
    "G10": (r"附件", r"附件\s*\d|附件目录|详见附件",
            "skip", "招标未要求附件", "keep"),
    "G12": (r"业绩|同类项目|类似项目|类似工程",
            r"业绩|同类项目|类似项目",
            "skip", "招标无业绩要求", "keep"),
    "G13": (r"项目负责人|人员|职称|注册.{0,4}师|项目经理",
            r"项目负责人|项目经理|职称|专职|兼任",
            "skip", "招标无人员要求", "keep"),
    "G14": (r"资格|资质|许可证|信用|营业执照",
            r"资质|资格|许可证|信用查询|营业执照",
            "downgrade", "招标节选无资格/资质信号", "downgrade"),
    "G15": (r"签章|盖章|签字|公章", r"签章|盖章|公章|签字",
            "downgrade", "招标节选无签章要求", "downgrade"),
    "G17": (r"报价清单|工程量清单|工作范围|服务范围|采购需求|分项报价",
            r"报价清单|分项报价",
            "downgrade", "招标无报价清单/工作范围口径", "downgrade"),
    "G18": (r"信用|截图|查询.{0,6}(日期|时间|窗口)",
            r"信用查询|信用.{0,4}截图",
            "skip", "招标无信用查询/证明时效要求", "downgrade"),
}
# G19 needs a contract chapter, not a stray 合同 mention (a track-record
# 合同签订 date must not switch it on): count distinct contract-business
# subjects in the tender; >=2 keeps it, 1 downgrades, 0 skips -- unless
# the bid itself volunteers contract-business terms (guard).
_G19_TENDER_SUBJECTS = ["付款", "质保金", "保函", "违约金", "保密",
                        "知识产权", "预付款", "履约保证", "争议解决",
                        "索赔", "缺陷责任"]
_G19_BID_GUARD = re.compile(r"付款节点|质保金|违约金|保函|保密|预付款|"
                            r"知识产权|履约保证")


def prune_generic(tender, bid):
    """Return (clauses, pruning_record). clauses carry grade; record
    lists every skipped/downgraded/narrowed clause with its reason."""
    kept, skipped, downgraded, narrowed = [], [], [], []
    for gid, text in GENERIC_CLAUSES:
        grade = _GENERIC_BASE_GRADE.get(gid, "P1")
        note = None
        if gid == "G01" and not re.search(
                _GENERIC_PRUNE_RULES["G01"][0], tender):
            # Uniqueness is only checkable with >=2 stated totals; a
            # lone volunteered total cannot contradict itself, and
            # "cannot verify uniqueness" was a standing FP alarm.
            from decimal import Decimal as _Dec
            totals = {_Dec(v) * (10000 if u == "万元" else 1)
                      for v, u in re.findall(
                          r"总价[：:为是]?\s*(?:人民币)?\s*(\d+(?:\.\d+)?)\s*(万元|元)",
                          bid)}
            if len(totals) < 2:
                downgraded.append({"id": gid, "action": "downgrade",
                    "reason": "招标无报价/限价信号且标书仅一处总价，"
                              "唯一性无从矛盾，降P2"})
                grade = "P2"
        elif gid == "G06":
            # Name consistency needs >=2 stated bidder names (or a
            # project number) to contradict; an excerpt naming nobody
            # only manufactures 未找到证据.
            names = set(re.findall(r"[\u4e00-\u9fff]{4,24}公司", bid))
            if len(names) < 2 and not re.search(
                    r"项目编号|招标编号", tender + bid):
                downgraded.append({"id": gid, "action": "downgrade",
                    "reason": "标书未出现两个可比对的投标人名称且无项目"
                              "编号，一致性无从矛盾，降P2"})
                grade = "P2"
        if gid == "G19":
            hits = [s for s in _G19_TENDER_SUBJECTS if s in tender]
            if len(hits) >= 2:
                pass
            elif _G19_BID_GUARD.search(bid):
                downgraded.append({"id": gid, "action": "downgrade",
                    "reason": "招标合同商务信号弱（%s）但标书自报合同商务条款，降P2判定"
                              % ("、".join(hits) or "无")})
                grade = "P2"
            elif len(hits) == 1:
                downgraded.append({"id": gid, "action": "downgrade",
                    "reason": "招标仅单项合同商务信号（%s），无合同章，降P2"
                              % hits[0]})
                grade = "P2"
            else:
                skipped.append({"id": gid, "action": "skip",
                    "reason": "招标无合同章/合同商务信号且标书未自报合同商务条款"})
                continue
        elif gid in _GENERIC_PRUNE_RULES:
            sig, guard, action, reason, guard_action = \
                _GENERIC_PRUNE_RULES[gid]
            if re.search(sig, tender):
                pass
            elif re.search(guard, bid):
                # Bid introduced the subject. Internal-consistency
                # clauses (guard_action=keep: itemised sums, track
                # record, attachments...) stay at full grade -- a
                # volunteered inconsistency is alarm-worthy even if
                # the tender never asked. Requirement-compliance
                # clauses (guard_action=downgrade: proof-chain
                # completeness, credit-screenshot window...) drop to
                # P2: with no tender requirement there is nothing to
                # be non-compliant with, only something to note.
                if guard_action == "downgrade":
                    downgraded.append({"id": gid, "action": "downgrade",
                        "reason": reason + "；标书自带该事项，降P2判定不跳过"})
                    grade = "P2"
            elif action == "skip":
                skipped.append({"id": gid, "action": "skip",
                    "reason": reason + "，标书亦无该事项，跳过"})
                continue
            else:
                downgraded.append({"id": gid, "action": "downgrade",
                                    "reason": reason + "，标书亦无该事项，降P2"})
                grade = "P2"
        # Narrowing: bundled sub-checks the tender does not impose must
        # not manufacture 部分响应. The narrowed scope is appended to
        # the clause text the model sees and recorded verbatim.
        if gid == "G04" and not re.search(r"税率|含税|增值税", tender):
            note = "招标未提税率/含税口径：税口径缺失不判负，只核大小写一致"
        elif gid == "G06" and not re.search(r"项目编号|招标编号|采购编号",
                                            tender):
            note = "招标未给项目编号：编号缺失不判负，只核投标人/项目名称一致"
        elif gid == "G08" and not re.search(r"投标有效期", tender):
            note = "招标未规定投标有效期：有效期缺失不判负，只核投标日期不晚于截止"
        elif gid == "G18" and not re.search(
                r"(近|前|内)\s*\d+\s*(日|天|个月)|窗口|生成日期", tender):
            note = "招标未规定证明生成时间窗口：截图日期新旧不判负"
        if note:
            narrowed.append({"id": gid, "action": "narrow", "reason": note})
            text = text + "（口径收窄：" + note + "）"
        kept.append({"id": gid, "text": text, "grade": grade})
    record = {"mode": "pruned", "kept": [c["id"] for c in kept],
              "skipped": skipped, "downgraded": downgraded,
              "narrowed": narrowed}
    return kept, record


def generic_all():
    """Unconditional 19 clauses (--generic-all, pre-spiral12 behaviour)."""
    clauses = [{"id": i, "text": t,
                "grade": _GENERIC_BASE_GRADE.get(i, "P1")}
               for i, t in GENERIC_CLAUSES]
    return clauses, {"mode": "all", "kept": [c["id"] for c in clauses],
                     "skipped": [], "downgraded": [], "narrowed": []}


REQ_HINT = re.compile(
    r"须|应|不得|禁止|★|▲|资格|限价|截止|评分|分值|有效期|保证金|"
    r"签章|盖章|签字|响应|提供|具备|不少于|不超过|无效|废标|否决|"
    r"付款|质保|违约|知识产权|保密|合同|分包|联合体|工期|保函|保证金")


_HEADING = re.compile(r"^\d+(?:\.\d+)*\s*[\u4e00-\u9fffA-Za-z]{2,18}$")
_PAGE_NOISE = re.compile(r"\[\[p\.\d+\]\]|^.*招标文件\s*$")
# Conditional/background clauses: judged, but graded P2 so they stop
# drowning the alarm list (measured 2026-12-14 R10: 联合体/开票/进口
# 减免 clauses produced most 未响应 noise on a non-consortium bid).
_P2_HINT = re.compile(r"若为联合体|联合体牵头|开票信息|进口|减免|另行协商|"
                      r"另行签订|协助.*减免|资金协议")
# round12 clean-bid FP 68/99: background/info sentences (项目编号/采购人/
# 预算/招标方式) extracted as clauses and judged 部分响应. Info-only
# clauses grade P2 (noted, not alarm) unless they carry a red line.
_INFO_HINT = re.compile(r"项目编号|项目名称|采购人|招标人|预算金额|项目预算|"
                        r"招标方式|采购方式|资金来源|项目概况|建设地点|"
                        r"代理机构|联系人|联系电话")
_P0_HINT = re.compile(r"★|▲|废标|无效|否决|资格|限价|截止|保证金|签章|"
                      r"盖章|违约金|保函|质保金|付款|保密|税率|工期|"
                      r"\d+(?:\.\d+)?\s*[%％]")


def _rejoin_wrapped(tender):
    """PDF extraction wraps sentences across blank lines; rejoin lines
    whose predecessor does not end a sentence and which do not start a
    numbered heading / enumerated item. Without this, one clause shatters
    into 3-4 fragment clauses (R10: 44 clauses, most fragments)."""
    lines = []
    for ln in tender.splitlines():
        s = ln.strip()
        if not s or _PAGE_NOISE.match(s):
            continue
        if lines and not re.search(r"[。；;：:]$", lines[-1]) \
                and not re.match(r"(\d+(?:\.\d+)+\s|（\d+）|\d+[．.、]\s)", s):
            lines[-1] += s
        else:
            lines.append(s)
    return "\n".join(lines)


def _grade(text):
    # Substantive obligations outrank info words: a clause mentioning
    # 项目名称 AND a qualification/limit/deadline duty is P0, not P2
    # background (audit H5). Conditional/background hints stay P2
    # unless they carry a red line.
    if re.search(r"★|▲|废标|无效|否决", text):
        return "P0"
    if _P0_HINT.search(text) and not _P2_HINT.search(text):
        return "P0"
    if _P2_HINT.search(text) or _INFO_HINT.search(text):
        return "P2"
    return "P1"


def derive_clauses(tender):
    parts = re.split(r"(?<=[。；;])|\n", _rejoin_wrapped(tender))
    raw, seen = [], set()
    for p in parts:
        s = re.sub(r"\s+", "", p).strip("。；;")
        if s in seen or not REQ_HINT.search(s):
            continue
        if len(s) < 10 and not re.search(r"[★▲]", s):
            continue  # short ★/▲ duties (★须提供检测报告) are kept
        if _HEADING.match(s):  # heading-only line, no requirement
            continue
        seen.add(s)
        raw.append(s[:800])
    # Near-duplicate dedup (same obligation restated in two articles):
    # char-bigram Jaccard > 0.60 keeps the longer statement only.
    kept = []
    for s in sorted(raw, key=len, reverse=True):
        bs = _bigrams(s)
        s_nums = set(re.findall(r"\d+(?:\.\d+)?", s))
        # Near-duplicates with different numbers are different duties
        # （质保60天 vs 90天): never merge those (audit H6).
        if any(s_nums == set(re.findall(r"\d+(?:\.\d+)?", k))
               and len(bs & _bigrams(k)) / max(1, len(bs | _bigrams(k))) > 0.60
               for k in kept):
            continue
        kept.append(s)
    kept.sort(key=raw.index)
    clauses = [{"id": "T%02d" % (i + 1), "text": s, "grade": _grade(s)}
               for i, s in enumerate(kept)]
    clauses.sort(key=lambda c: (c["grade"], c["id"]))
    return clauses


def norm(s):
    # Preserve '.' between digits and '-' before a digit so 金额10.0元
    # cannot masquerade as 金额100元 evidence (audit H4).
    s = s or ""
    s = re.sub(r"(\d)\.(\d)", lambda m: m.group(1) + "\x00" + m.group(2), s)
    s = re.sub(r"-(\d)", lambda m: "\x01" + m.group(1), s)
    s = re.sub(r"[\s，。；：、,.;:｜|*＊#\-—_（）()\[\]\"'“”‘’¥￥]", "", s)
    return s.replace("\x00", ".").replace("\x01", "-")


SYSTEM = """你是审标语义判定员。逐条判定投标文件对招标条款的响应情况。
判定口径（严格）：
- 响应：标书有明确、完整、无条件对应的内容。
- 部分响应：只回应了一部分，或回应含糊/缺关键数字/缺证明材料。判部分响应必须在 reason 指明具体缺哪个子项/数字/材料，指不出具体缺项就不得判部分响应。
- 条款若为背景信息（项目编号/采购人/预算/招标方式等招标人事项）或定义性文字，投标人无响应义务，判「响应」并在 reason 注明不适用，不得判部分/未响应。
- 未响应：标书完全没有对应内容，或只有空泛套话没有实质回应。
- 矛盾：标书内部对同一事项给出互相冲突的说法/数字/身份，或与招标要求直接冲突。
- 未找到证据：无法从给定文本判断（如需看原件图片）。
规则：
- 证据摘录 evidence 必须逐字抄自投标文件原文（不超过80字），不许改写、拼接或编造；无证据时 evidence 填空字符串。
- 标书中混入的元说明/测试注释（如「模拟审计测试」类文字）不是正式标书内容，不得作为证据，也不得据此判定；只判正式内容。但这类残留本身可在编辑残留类条款下判矛盾。
- 数字逐项核对：指出数字出处与不一致之处；合计/单价乘数量等复算以确定性脚本结果为准，模型不自行心算定稿。
- 同一事项多处出现时全部对照，任何一处冲突即判矛盾并在 reason 写清各处说法。
- 只输出 JSON 数组，不要其他文字。每条格式：{"id": "条款id", "verdict": "响应", "evidence": "原文摘录", "reason": "一两句理由，含关键数字"}，verdict 只能取 响应/部分响应/未响应/矛盾/未找到证据 之一。"""


def split_chunks(text, size=3000, overlap=300):
    """Long-bid chunking: fixed windows with overlap, ids C001..."""
    if size <= overlap or overlap < 0:
        raise ValueError(
            f"chunk size({size}) 须 > overlap({overlap})>=0，否则切块不前进")
    chunks, i = [], 0
    while i < len(text):
        chunks.append({"id": "C%03d" % (len(chunks) + 1),
                       "start": i, "text": text[i:i + size]})
        if i + size >= len(text):
            break
        i += size - overlap
    return chunks


def _bigrams(s):
    s = norm(s)
    return {s[i:i + 2] for i in range(len(s) - 1)}


def retrieve(clause_text, chunks, topk=3):
    """Rank chunks by char-bigram overlap with the clause (+ number hits).
    Deterministic, no embedding service needed."""
    q = _bigrams(clause_text)
    nums = set(re.findall(r"\d+(?:\.\d+)?%?", clause_text))
    scored = []
    for c in chunks:
        score = len(q & _bigrams(c["text"]))
        score += 5 * sum(1 for n in nums if n in c["text"])
        scored.append((score, c))
    scored.sort(key=lambda x: -x[0])
    return [c for s, c in scored[:topk] if s > 0] or [scored[0][1]]


def judge_batch_chunked(tender, bid, clauses, chunk_chars=3000, topk=3):
    """Judge a batch against retrieved bid excerpts only (long bids).
    Returns (findings, sec, retrieval_map clause_id->[chunk_ids])."""
    chunks = split_chunks(bid, size=chunk_chars)
    picked, rmap = {}, {}
    for c in clauses:
        hits = retrieve(c["text"], chunks, topk=topk)
        rmap[c["id"]] = [h["id"] for h in hits]
        for h in hits:
            picked[h["id"]] = h
    excerpt = "\n\n".join("【标书片段 %s】\n%s" % (h["id"], h["text"])
                           for h in sorted(picked.values(),
                                           key=lambda x: x["start"]))
    clause_txt = "\n".join("%s: %s（相关片段 %s）"
                            % (c["id"], c["text"], ",".join(rmap[c["id"]]))
                            for c in clauses)
    prompt = ("【招标文件】\n" + tender +
              "\n\n【投标文件相关片段（长标书切分检索所得，非全文；"
              "片段外内容视为未提供，证据只能摘自片段）】\n" + excerpt +
              "\n\n【待判定条款】\n" + clause_txt +
              "\n\n逐条判定以上 %d 条，输出 JSON 数组。" % len(clauses))
    res = chat([{"role": "system", "content": SYSTEM},
                {"role": "user", "content": prompt}],
               max_tokens=8000, timeout=900)
    txt = res["content"].strip()
    txt = re.sub(r"^```(?:json)?|```$", "", txt, flags=re.M).strip()
    m = re.search(r"\[.*\]", txt, re.S)
    if not m:
        raise PoolError("语义判定输出无JSON数组: " + txt[:200])
    return json.loads(m.group(0)), res.get("sec"), rmap


def judge_batch(tender, bid, clauses):
    clause_txt = "\n".join("%s: %s" % (c["id"], c["text"]) for c in clauses)
    prompt = ("【招标文件】\n" + tender + "\n\n【投标文件】\n" + bid +
              "\n\n【待判定条款】\n" + clause_txt +
              "\n\n逐条判定以上 %d 条，输出 JSON 数组。" % len(clauses))
    res = chat([{"role": "system", "content": SYSTEM},
                {"role": "user", "content": prompt}],
               max_tokens=8000, timeout=900)
    txt = res["content"].strip()
    txt = re.sub(r"^```(?:json)?|```$", "", txt, flags=re.M).strip()
    m = re.search(r"\[.*\]", txt, re.S)
    if not m:
        raise PoolError("语义判定输出无JSON数组: " + txt[:200])
    return json.loads(m.group(0)), res.get("sec")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("tender")
    ap.add_argument("bid")
    ap.add_argument("-o", "--out")
    ap.add_argument("--clauses")
    ap.add_argument("--script-alarms")
    ap.add_argument("--batch", type=int, default=10)
    ap.add_argument("--chunk-chars", type=int, default=0,
                    help=">0 强制长标书切分检索判定（每块字数）；"
                         "0=自动（标书>30000字启用3000字块）")
    ap.add_argument("--no-generic", action="store_true",
                    help="不加通用条款清单")
    ap.add_argument("--generic-all", action="store_true",
                    help="通用条款19条全量无条件判定（关闭按招标信号裁剪）")
    a = ap.parse_args()

    tender = open(a.tender, encoding="utf-8", errors="replace").read()
    bid = open(a.bid, encoding="utf-8", errors="replace").read()
    if len("".join(bid.split())) < 50 or len("".join(tender.split())) < 20:
        print("输入近空，拒绝判定（抽取失败/扫描件先OCR）", file=sys.stderr)
        return 2
    if a.clauses:
        clauses = json.loads(open(a.clauses, encoding="utf-8").read())
    else:
        clauses = derive_clauses(tender)
    if a.no_generic:
        pruning = {"mode": "none", "kept": [], "skipped":
                   [{"id": i, "action": "skip", "reason": "--no-generic"}
                    for i, _ in GENERIC_CLAUSES],
                   "downgraded": [], "narrowed": []}
    elif a.generic_all:
        generic, pruning = generic_all()
        clauses = clauses + generic
    else:
        generic, pruning = prune_generic(tender, bid)
        clauses = clauses + generic
    _ids = [c.get("id") for c in clauses]
    if not clauses:
        print("条款清单为空，拒绝报审完（招标抽取失败或确无要求须人工确认）",
              file=sys.stderr)
        return 2
    if any(not i for i in _ids) or len(set(_ids)) != len(_ids):
        print("条款 id 为空或重号，覆盖清点会被冒充，拒绝判定: %s" % _ids,
              file=sys.stderr)
        return 2
    if a.batch <= 0 or a.chunk_chars < 0:
        print("--batch 须>0、--chunk-chars 须>=0", file=sys.stderr)
        return 2
    for rec in pruning["skipped"] + pruning["downgraded"] + \
            pruning["narrowed"]:
        print("[generic-prune] %s %s: %s"
              % (rec["id"], rec["action"], rec["reason"]), file=sys.stderr)

    alarms = []
    if a.script_alarms:
        alarms = [ln.strip() for ln in
                  open(a.script_alarms, encoding="utf-8", errors="replace")
                  if ln.strip()]

    chunk_chars = a.chunk_chars or (3000 if len(bid) > 30000 else 0)
    findings, secs, rmap_all = [], [], {}
    try:
        for i in range(0, len(clauses), a.batch):
            batch = clauses[i:i + a.batch]
            if chunk_chars:
                got, sec, rmap = judge_batch_chunked(
                    tender, bid, batch, chunk_chars=chunk_chars)
                rmap_all.update(rmap)
            else:
                got, sec = judge_batch(tender, bid, batch)
            secs.append(sec)
            findings.extend(got)
            print("[semantic] batch %d clauses=%d sec=%s chunk=%s"
                  % (i // a.batch + 1, len(batch), sec, chunk_chars or "-"),
                  file=sys.stderr)
    except PoolRateLimit as e:
        print("RATE_LIMIT_STOP: %s" % e, file=sys.stderr)
        return 3
    except PoolError as e:
        print("POOL_ERROR: %s" % e, file=sys.stderr)
        return 2

    bid_norm = norm(bid)
    want = [c["id"] for c in clauses]
    got_ids = [f.get("id") for f in findings]
    missing = [i for i in want if i not in got_ids]
    extra = [i for i in got_ids if i not in want]
    dup = [i for i in set(got_ids) if got_ids.count(i) > 1]
    valid_verdicts = {"响应", "部分响应", "未响应", "矛盾", "未找到证据"}
    def sig_nums(txt):
        # small integers and years match everything; only significant
        # numbers count as cross-lane corroboration
        return {n for n in re.findall(r"\d+(?:\.\d+)?", txt)
                if float(n) >= 10 and not re.fullmatch(r"20\d{2}", n)}
    alarm_nums = set()
    for al in alarms:
        alarm_nums.update(sig_nums(al))
    grade_of = {c["id"]: c.get("grade", "P1") for c in clauses}
    bad = 0          # alarm-grade (P0/P1) non-响应 findings
    noted = 0        # P2 non-响应 findings: judged & reported, no alarm
    for f in findings:
        f["grade"] = grade_of.get(f.get("id"), "P1")
        ev = f.get("evidence") or ""
        # Evidence may splice two excerpts with ；— validate per segment,
        # else legitimate spliced evidence gets downgraded (measured
        # 2026-12-14: guarded consistency 57-71% vs raw 76-90%).
        # Every non-empty segment must exist verbatim, however short:
        # a <4-char fabricated tail must not ride along (audit).
        segs = [norm(x) for x in re.split(r"[；;。]", ev) if norm(x)]
        f["evidence_valid"] = bool(segs) and all(x in bid_norm for x in segs)
        f["evidence_segments"] = len(segs)
        if f.get("verdict") not in valid_verdicts:
            f["guard_note"] = "非法verdict: %s" % f.get("verdict")
            f["verdict"] = "未找到证据"
        if ev and not f["evidence_valid"]:
            f["guard_note"] = "证据摘录在标书原文中不存在（疑似编造/改写），降级"
            f["verdict_raw"] = f["verdict"]
            f["verdict"] = "未找到证据"
        elif f["verdict"] == "响应" and not f["evidence_valid"] \
                and f["grade"] != "P2":
            # Empty-evidence 响应 on an alarm-grade clause is not a pass
            # (audit H1); P2 background clauses may legitimately have
            # no bid evidence （不适用）.
            f["guard_note"] = "响应但无有效证据摘录，降级未找到证据"
            f["verdict_raw"] = f["verdict"]
            f["verdict"] = "未找到证据"
        nums = sig_nums(ev + " " + (f.get("reason") or ""))
        f["cross_script"] = bool(nums & alarm_nums) if alarms else False
        if f["verdict"] != "响应":
            if f["grade"] == "P2":
                noted += 1
            else:
                bad += 1
    summary = {"clauses": len(clauses),
               "grades": dict(Counter(c.get("grade", "-") for c in clauses)), "findings": len(findings),
               "missing_ids": missing, "extra_ids": extra, "dup_ids": dup,
               "verdicts": dict(Counter(f["verdict"] for f in findings)),
               "evidence_invalid": sum(1 for f in findings
                                       if f.get("evidence")
                                       and not f["evidence_valid"]),
               "cross_script": sum(1 for f in findings if f["cross_script"]),
               "alarms": bad, "noted_p2": noted,
               "generic_pruning": pruning,
               "pool_secs": secs, "chunk_chars": chunk_chars,
               "bid_chars": len(bid)}
    out = {"summary": summary, "clauses": clauses, "findings": findings,
           "retrieval": rmap_all}
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            json.dump(out, fh, ensure_ascii=False, indent=1)
    for f in findings:
        print("%s(%s) [%s]%s %s" % (f.get("id"), f["grade"], f["verdict"],
                                " [双路命中]" if f["cross_script"] else "",
                                (f.get("reason") or "")[:120]))
    print(json.dumps(summary, ensure_ascii=False))
    return 2 if (bad or missing or extra or dup
                 or summary["evidence_invalid"]) else 0


if __name__ == "__main__":
    sys.exit(main())
