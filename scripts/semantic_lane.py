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
                   [--batch 10] [--no-generic]
Exit 2: any 未响应/矛盾/未找到证据/部分响应, invalid evidence, coverage gap.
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
    if _P2_HINT.search(text) and not re.search(r"★|▲|废标|无效", text):
        return "P2"
    if _P0_HINT.search(text):
        return "P0"
    return "P1"


def derive_clauses(tender):
    parts = re.split(r"(?<=[。；;])|\n", _rejoin_wrapped(tender))
    raw, seen = [], set()
    for p in parts:
        s = re.sub(r"\s+", "", p).strip("。；;")
        if len(s) < 10 or s in seen or not REQ_HINT.search(s):
            continue
        if _HEADING.match(s):  # heading-only line, no requirement
            continue
        seen.add(s)
        raw.append(s[:240])
    # Near-duplicate dedup (same obligation restated in two articles):
    # char-bigram Jaccard > 0.60 keeps the longer statement only.
    kept = []
    for s in sorted(raw, key=len, reverse=True):
        bs = _bigrams(s)
        if any(len(bs & _bigrams(k)) / max(1, len(bs | _bigrams(k))) > 0.60
               for k in kept):
            continue
        kept.append(s)
    kept.sort(key=raw.index)
    clauses = [{"id": "T%02d" % (i + 1), "text": s, "grade": _grade(s)}
               for i, s in enumerate(kept)]
    clauses.sort(key=lambda c: (c["grade"], c["id"]))
    return clauses


def norm(s):
    return re.sub(r"[\s，。；：、,.;:｜|*＊#\-—_（）()\[\]\"'“”‘’¥￥]", "", s or "")


SYSTEM = """你是审标语义判定员。逐条判定投标文件对招标条款的响应情况。
判定口径（严格）：
- 响应：标书有明确、完整、无条件对应的内容。
- 部分响应：只回应了一部分，或回应含糊/缺关键数字/缺证明材料。
- 未响应：标书完全没有对应内容，或只有空泛套话没有实质回应。
- 矛盾：标书内部对同一事项给出互相冲突的说法/数字/身份，或与招标要求直接冲突。
- 未找到证据：无法从给定文本判断（如需看原件图片）。
规则：
- 证据摘录 evidence 必须逐字抄自投标文件原文（不超过80字），不许改写、拼接或编造；无证据时 evidence 填空字符串。
- 标书中混入的元说明/测试注释（如「模拟审计测试」类文字）不是正式标书内容，不得作为证据，也不得据此判定；只判正式内容。但这类残留本身可在编辑残留类条款下判矛盾。
- 数字逐项核对：合计、单价乘数量、比例、日期、期限，自己算一遍再判。
- 同一事项多处出现时全部对照，任何一处冲突即判矛盾并在 reason 写清各处说法。
- 只输出 JSON 数组，不要其他文字。每条格式：{"id": "条款id", "verdict": "响应", "evidence": "原文摘录", "reason": "一两句理由，含关键数字"}，verdict 只能取 响应/部分响应/未响应/矛盾/未找到证据 之一。"""


def split_chunks(text, size=3000, overlap=300):
    """Long-bid chunking: fixed windows with overlap, ids C001..."""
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
    ap.add_argument("--no-generic", action="store_true")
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
    if not a.no_generic:
        clauses = clauses + [{"id": i, "text": t} for i, t in GENERIC_CLAUSES]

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
    bad = 0
    for f in findings:
        ev = f.get("evidence") or ""
        # Evidence may splice two excerpts with ；— validate per segment,
        # else legitimate spliced evidence gets downgraded (measured
        # 2026-12-14: guarded consistency 57-71% vs raw 76-90%).
        segs = [norm(x) for x in re.split(r"[；;。]", ev) if len(norm(x)) >= 4]
        f["evidence_valid"] = bool(segs) and all(x in bid_norm for x in segs)
        f["evidence_segments"] = len(segs)
        if f.get("verdict") not in valid_verdicts:
            f["guard_note"] = "非法verdict: %s" % f.get("verdict")
            f["verdict"] = "未找到证据"
        if ev and not f["evidence_valid"]:
            f["guard_note"] = "证据摘录在标书原文中不存在（疑似编造/改写），降级"
            f["verdict_raw"] = f["verdict"]
            f["verdict"] = "未找到证据"
        nums = sig_nums(ev + " " + (f.get("reason") or ""))
        f["cross_script"] = bool(nums & alarm_nums) if alarms else False
        if f["verdict"] != "响应":
            bad += 1
    summary = {"clauses": len(clauses),
               "grades": dict(Counter(c.get("grade", "-") for c in clauses)), "findings": len(findings),
               "missing_ids": missing, "extra_ids": extra, "dup_ids": dup,
               "verdicts": dict(Counter(f["verdict"] for f in findings)),
               "evidence_invalid": sum(1 for f in findings
                                       if f.get("evidence")
                                       and not f["evidence_valid"]),
               "cross_script": sum(1 for f in findings if f["cross_script"]),
               "pool_secs": secs, "chunk_chars": chunk_chars,
               "bid_chars": len(bid)}
    out = {"summary": summary, "clauses": clauses, "findings": findings,
           "retrieval": rmap_all}
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            json.dump(out, fh, ensure_ascii=False, indent=1)
    for f in findings:
        print("%s [%s]%s %s" % (f.get("id"), f["verdict"],
                                " [双路命中]" if f["cross_script"] else "",
                                (f.get("reason") or "")[:120]))
    print(json.dumps(summary, ensure_ascii=False))
    return 2 if (bad or missing or extra or dup) else 0


if __name__ == "__main__":
    sys.exit(main())
