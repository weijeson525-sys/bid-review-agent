#!/usr/bin/env python3
"""多路判定合并 (v1.13.0, 借鉴 W02 增强器 F145 逐子项多数同步 /
F147 计数捕获 / F148 去重守卫):

- 逐子项多数同步: merge N semantic_lane JSON outputs clause-by-clause;
  majority verdict wins, ties resolve to the stricter verdict
  (矛盾>未响应>未找到证据>部分响应>响应) and flag 人工优先.
- 计数捕获防首行冻结: any input whose summary/findings count disagrees
  with its actual findings list, or a text report whose claimed
  问题总数 != enumerated items, is flagged, never silently trusted.
- 去重守卫: duplicate findings (same clause + normalized evidence)
  collapse to one, duplicates counted and reported.
- 类型错位降级 (round16, 借鉴 W02 F180): same clause whose sources
  cite incompatible evidence types (pure amount/date/percent/score
  vs entity text) with non-unanimous verdicts is flagged 人工优先;
  the merged verdict is never silently replaced by the
  type-mismatched side.
Usage: vote_merge.py A.json B.json [C.json...] [-o merged.json]
Exit 2 when ties/count-mismatch need human review.
"""
import argparse
import json
import re
import sys
from collections import Counter

STRICT = {"矛盾": 4, "未响应": 3, "未找到证据": 2, "部分响应": 1, "响应": 0}

_NUMERIC_EVIDENCE = re.compile(
    r'^\s*(?:[￥¥$]?\s*[\d,]+(?:\.\d+)?\s*'
    r'(?:万元|元|%|％|分|个|项|天|年|月|日)?|'
    r'\d{4}[-/年]\d{1,2}[-/月]\d{1,2}日?)\s*$')


def normalised_evidence_key(evidence):
    """round24 borrow W02 F202/F203 normalised JSON key, dedup-only:
    NFKC + whitespace/punct strip + numeric canonicalisation so
    1,000元 / 1000.00元 / １０００元 dedup as one. F203 gate failed
    for changing the vote winner (误伤1), so this key NEVER changes
    verdicts -- dedup/counting only."""
    import unicodedata
    from decimal import Decimal, InvalidOperation
    s = unicodedata.normalize("NFKC", evidence or "")
    s = re.sub(r"[\s,，、;；:：]", "", s)
    def _num(m):
        try:
            d = Decimal(m.group(0))
        except InvalidOperation:
            return m.group(0)
        return format(d.normalize(), "f")
    return re.sub(r"\d+(?:\.\d+)?", _num, s)


def canon_guard(original_verdict, proposed_verdict, proposed_evidence_key,
                recompute_evidence_key, recompute_ran=False):
    """round25 borrow W02 F204/F205 canon_guard (fleet-archive, mechanism
    only): a normalised-key grouping that would CHANGE the winner is
    allowed only when its key exactly matches a deterministic recompute
    key that actually ran; otherwise keep the original verdict
    (fail-closed). Same-verdict proposals need no guard. Caveat from
    F205: guard ceiling = recompute correctness; imperfect-recompute
    family still unverified upstream, so callers must log the record.
    Returns (verdict, record dict for audit)."""
    rec = {"original": original_verdict, "proposed": proposed_verdict,
           "want_change": proposed_verdict != original_verdict,
           "recompute_ran": bool(recompute_ran), "allowed": False}
    if not rec["want_change"]:
        rec["allowed"] = True; rec["reason"] = "same_verdict"
        return original_verdict, rec
    if recompute_ran and proposed_evidence_key and \
            proposed_evidence_key == recompute_evidence_key:
        rec["allowed"] = True; rec["reason"] = "recompute_key_match"
        return proposed_verdict, rec
    rec["reason"] = "fail_closed_keep_original"
    return original_verdict, rec


def evidence_type(evidence):
    """F180 analogue: pure numeric/date evidence vs entity text."""
    ev = (evidence or "").strip()
    if not ev:
        return "empty"
    if _NUMERIC_EVIDENCE.match(ev):
        return "numeric"
    return "text"


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("inputs", nargs="+")
    ap.add_argument("-o", "--out")
    args = ap.parse_args()
    flags = []
    per_clause = {}
    seen_sources = set()
    for path in args.inputs:
        # round29: same source (same path or byte-identical copy) votes once
        import hashlib, os
        try:
            digest = hashlib.sha256(open(path, "rb").read()).hexdigest()
        except OSError as e:
            flags.append(f"输入不可读 {path}: {e} 已剔除不投票"); continue
        src_key = (os.path.realpath(path), digest)
        if src_key in seen_sources or digest in {d for _, d in seen_sources}:
            flags.append(f"重复来源 {path}: 同一输入重复传入，已剔除不重复投票")
            continue
        seen_sources.add(src_key)
        try:
            d = load(path)
        except Exception as e:
            flags.append(f"非法JSON {path}: {e} 已剔除不投票"); continue
        if not isinstance(d, dict) or not isinstance(d.get("findings"), list):
            flags.append(f"结构异常 {path}: findings 缺失或非列表，已剔除不投票")
            continue
        findings = d["findings"]
        summ = d.get("summary")
        claimed = summ.get("findings") if isinstance(summ, dict) else None
        if claimed is not None and claimed != len(findings):
            flags.append(f"计数不符 {path}: summary声称{claimed} "
                         f"实际{len(findings)} (首行冻结嫌疑) 已隔离不投票")
            continue  # round31 D: count-mismatched source quarantined
        seen = set()
        source_rows = {}
        for fd in findings:
            if not isinstance(fd, dict):
                flags.append(f"非法判定条目 {path}: 非对象条目 {fd!r} 已剔除不投票")
                continue
            if not fd.get("id") or fd.get("verdict") not in STRICT:
                flags.append(f"非法判定条目 {path}: id={fd.get('id')!r} "
                             f"verdict={fd.get('verdict')!r} 已剔除不投票")
                continue
            key = (fd.get("id"), normalised_evidence_key(fd.get("evidence")))
            if key in seen:
                # round31 D: same evidence, stricter verdict must win
                prev = source_rows.get(fd.get("id"))
                if prev is not None and \
                        STRICT[fd["verdict"]] > STRICT[prev["verdict"]]:
                    flags.append(f"同证据判定冲突 {path} {fd.get('id')}: "
                                 f"取严={fd['verdict']}")
                    source_rows[fd.get("id")] = fd
                else:
                    flags.append(f"重复条目 {path} {fd.get('id')} 已去重")
                continue
            seen.add(key)
            # One vote per source per clause (audit H11): multiple
            # findings from the same input collapse to its strictest
            # verdict instead of manufacturing a majority.
            prev = source_rows.get(fd.get("id"))
            if prev is not None:
                flags.append(f"同源多票 {path} {fd.get('id')}: 合并为一票（取严）")
                if STRICT[fd["verdict"]] <= STRICT[prev["verdict"]]:
                    continue
            source_rows[fd.get("id")] = fd
        for cid, fd in source_rows.items():
            per_clause.setdefault(cid, []).append(fd)
    if not per_clause:
        flags.append("无判定条目: 全部输入为空/异常，合并结果不得当作通过")
    merged = []
    for cid in sorted(per_clause, key=lambda x: str(x)):
        rows = per_clause[cid]
        votes = Counter(r.get("verdict") for r in rows)
        etypes = {evidence_type(r.get("evidence")) for r in rows}
        if len(votes) > 1 and "numeric" in etypes and "text" in etypes:
            flags.append(f"类型错位嫌疑 {cid}: 证据类型{sorted(etypes)} "
                         f"判定{dict(votes)} 人工优先"
                         f"（F180降级，不自动采信更正方）")
        top = max(votes.values())
        winners = [v for v, c in votes.items() if c == top]
        tie = len(winners) > 1
        # Absolute majority required (audit H12): a 2/5 plurality is
        # not a win -- resolve strictest and flag for human review.
        if top * 2 > len(rows) and not tie:
            verdict = winners[0]
        else:
            verdict = max(votes, key=lambda v: STRICT.get(v, -1))
            flags.append(f"无绝对多数 {cid}: {dict(votes)} "
                         f"（{len(rows)}源）取严={verdict} 人工优先")
        merged.append({"id": cid, "verdict": verdict, "votes": dict(votes),
                       "tie": tie,
                       "evidence": [r.get("evidence") for r in rows],
                       "reasons": [r.get("reason") for r in rows]})
    out = {"clauses": len(merged), "inputs": len(args.inputs),
           "flags": flags, "findings": merged}
    text = json.dumps(out, ensure_ascii=False, indent=1)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(text)
    for fl in flags:
        print("FLAG", fl)
    print(f"vote_merge clauses={len(merged)} inputs={len(args.inputs)} "
          f"flags={len(flags)}")
    return 2 if flags else 0


if __name__ == "__main__":
    raise SystemExit(main())
