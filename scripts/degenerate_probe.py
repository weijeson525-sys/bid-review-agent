#!/usr/bin/env python3
"""退化探针 (v1.13.0, 借鉴 W02 增强器 F150 退化探针 A+B; round18 批次普查 D):
A 空/拒答/工具索要型退化: output empty, refusal, or asking for tools
  instead of answering (F151 factual lane on a bid-review prompt
  returned exactly this shape in our 2026-12-14 comparison).
B 重复/计数退化: repeated-line ratio high, or claimed 问题总数/条数
  disagrees with enumerated items (首行冻结).
C closing 等长守卫 (round15 借鉴 W02 F175/F176): first-line count
  sequence != last-line count sequence with equal length (>=2 counts,
  both lines carrying 条/项/处) = 首行冻结尾部形态. F176 auto-rewrites
  首行:=末行; bid reports must not silently rewrite finding counts,
  so here it only flags for recheck/human review.
D 批次等长/缺条普查 (round18): a judged batch must return exactly the
  expected clause ids, once each. Empty array, short/over return,
  missing/extra/dup ids and non-dict items are degenerate batch
  output -- distinct from a pool 429/503 hard stop, which is a
  transport/rate signal and must never be split-retried.
E 形态熔断 (round19, 借鉴 W02 复核路 token 熔断+退化重复 abort):
  per-lane token cap + severe repetition abort. Shape anomalies
  (形态异常: token 超限/复读循环) are recorded SEPARATELY from
  content verdicts (内容判定): a shape abort never rewrites a
  verdict to 未响应/矛盾, it only refuses the batch as degenerate
  output for split-retry / explicit unresolved listing.
Degenerate output must never be scored as a review result.
Usage: degenerate_probe.py OUTPUT.txt [--expect-ids G01,G02,...]
       [--token-cap N --completion-tokens N]
       exit 2 when degenerate. With --expect-ids, OUTPUT may be a
       JSON array of findings (or JSON with a findings list) and the
       D census runs in addition to A/B/C/E on the raw text.
"""
import json
import re
import sys


REFUSAL = ["无法回答", "不能提供", "抱歉，我", "请提供可用的", "工具调用接口",
           "重新启用", "as an ai", "i cannot", "i can't"]


def probe_text(text):
    """A/B/C flags for raw model output text (list of strings)."""
    flags = []
    if text and text.count("\ufffd") / len(text) > 0.02:
        flags.append(f"A 乱码率过高({text.count(chr(0xfffd))}/{len(text)}), "
                     "非UTF-8或损坏输出不得当审标结果")
    body = (text or "").strip()
    if len(body) < 50:
        flags.append(f"A 输出过短({len(body)}字), 疑似退化/空答")
    low = body.lower()
    for w in REFUSAL:
        if w in low:
            flags.append(f"A 拒答/索要工具型退化: 含「{w}」")
            break
    lines = [ln.strip() for ln in body.splitlines() if len(ln.strip()) > 10]
    if len(lines) >= 10:
        dup = 1 - len(set(lines)) / len(lines)
        if dup > 0.3:
            flags.append(f"B 重复行占比{dup:.0%}, 疑似复读退化")
    _cn = dict(zip('一二两三四五六七八九', range(1, 10)))
    def _num(x):
        return int(x) if x.isdigit() else (10 + _cn.get(x[1:], 0) if x.startswith('十') else _cn.get(x, 0))
    _claims = [_num(x) for x in re.findall(
        r"(?:问题总数|共发现问题|问题合计)\s*[:：]?\s*(\d+|[一二两三四五六七八九十]+)\s*(?:条|项|个)", body)]
    m = re.search(r"(?:问题总数|共发现问题|问题合计)\s*[:：]?\s*(\d+)\s*(?:条|项|个)", body)
    items = len(re.findall(r"(?m)^\s*(?:\d+[.、)]|[-*]\s|问题\s*\d+)", body))
    for _claim in _claims:
        if abs(_claim - items) > 2:
            flags.append(f"B 计数不符: 声称{_claim} 枚举{items} (首行冻结嫌疑)")
    if len(set(_claims)) > 1:
        flags.append(f"B 总数声明互相矛盾: {_claims}")
    nonempty = [ln.strip() for ln in body.splitlines() if ln.strip()]
    if len(nonempty) >= 2:
        def counts(ln):
            if not re.search(r"[条项处]", ln):
                return []
            return [int(x) for x in re.findall(r"\d+", ln)]
        first_c, last_c = counts(nonempty[0]), counts(nonempty[-1])
        if len(first_c) >= 2 and len(first_c) == len(last_c) \
                and first_c != last_c:
            flags.append(f"C closing等长守卫: 首行计数{first_c} "
                         f"末行计数{last_c} (首行冻结尾部, 须复核)")
    return flags


# --- E: shape fuse (round19) -------------------------------------
# Repetition is measured on substantive segments only: JSON keys /
# punctuation-only lines repeat legitimately in a findings array and
# must not trip the abort. A segment counts when, after stripping
# JSON structural characters and clause ids, >=12 chars remain.
_SEG_SPLIT = re.compile(r"[\n。；;]|\},\s*\{")  # r32D 紧凑JSON对象边界
_JSON_STRUCT = re.compile(r'[{}\[\]",:]|"(?:id|verdict|evidence|reason)"'
                          r'|\b(?:G|T|C)\d+\b')


def _substantive_segments(text):
    segs = []
    for part in _SEG_SPLIT.split(text or ""):
        s = _JSON_STRUCT.sub("", part)
        s = re.sub(r"\s+", "", s)
        if len(s) >= 12:
            segs.append(s)
    return segs


def repetition_stats(text):
    """Duplicate-segment ratio over substantive segments.

    Returns dict(segments, unique_segments, repetition_ratio).
    ratio = 1 - unique/total (0 when no substantive segment)."""
    segs = _substantive_segments(text)
    if not segs:
        return {"segments": 0, "unique_segments": 0,
                "repetition_ratio": 0.0}
    uniq = len(set(segs))
    return {"segments": len(segs), "unique_segments": uniq,
            "repetition_ratio": 1 - uniq / len(segs)}


def findings_repetition(findings):
    """Repetition over parsed findings' evidence+reason text.

    Identical short boilerplate reasons across clauses are common
    and legitimate; only long (>=24 chars) identical evidence+reason
    bodies count toward the ratio."""
    bodies = []
    for f in findings or []:
        if not isinstance(f, dict):
            continue
        body = re.sub(r"\s+", "", "%s|%s" % (f.get("evidence") or "",
                                              f.get("reason") or ""))
        if len(body) >= 24:
            bodies.append(body)
    if not bodies:
        return {"segments": 0, "unique_segments": 0,
                "repetition_ratio": 0.0}
    uniq = len(set(bodies))
    return {"segments": len(bodies), "unique_segments": uniq,
            "repetition_ratio": 1 - uniq / len(bodies)}


def shape_probe(text, completion_tokens=None, token_cap=None,
                repeat_threshold=0.5, min_segments=10):
    """E shape fuse: token cap + severe-repetition abort decision.

    Shape only -- this function never looks at, or changes, any
    content verdict. Returns a dict recorded verbatim in batch
    audits / summary.shape_anomalies, separate from verdicts:
      abort: True when the batch must be refused as degenerate
             shape (split-retry / explicit unresolved), namely
             completion_tokens > token_cap, or repetition_ratio
             > repeat_threshold over >= min_segments substantive
             segments (复读循环, not mere similarity).
      flags: human-readable E flags; kind: machine kind or None.
    completion_tokens=None (provider gave no usage) never trips
    the token leg; the caller records estimated tokens separately.
    """
    rep = repetition_stats(text)
    flags, kind = [], None
    if token_cap is not None and completion_tokens is not None \
            and completion_tokens > token_cap:
        kind = "shape_token_cap"
        flags.append("E lane token熔断: completion_tokens=%d "
                     "> token_cap=%d (形态异常, 非内容判定)"
                     % (completion_tokens, token_cap))
    if rep["segments"] >= min_segments \
            and rep["repetition_ratio"] > repeat_threshold:
        kind = kind or "shape_repetition_abort"
        flags.append("E 退化重复abort: 重复率%.0f%% (%d段/%d唯一) "
                     "> 阈值%.0f%% (形态异常, 非内容判定)"
                     % (rep["repetition_ratio"] * 100, rep["segments"],
                        rep["unique_segments"], repeat_threshold * 100))
    burn = truncation_probe(text)
    if burn["trigger"]:
        kind = kind or burn["kind"]
        flags.extend(burn["flags"])
    return {"category": "shape_anomaly", "abort": bool(flags),
            "kind": kind, "flags": flags,
            "completion_tokens": completion_tokens,
            "token_cap": token_cap, **rep}


def truncation_probe(text):
    """F 退化截断探针 (round24 borrow W02 F200, 只探不截):
    trigger = count("Answer")>=5 or len>16000 chars. F200 offline
    gate: false-truncate 0/1437 normal, >20k burn 33/33 caught;
    explicitly NOT repeated-long-line>=6 (270/1437 false). Our pool
    path is non-streaming and max_tokens may be ignored upstream,
    so post-hoc truncation saves 0 tokens -- this only flags the
    output as degenerate-burn for census/retry accounting, never
    silently truncates a delivered answer."""
    text = text or ""
    n = text.count("Answer")
    trig = n >= 5 or len(text) > 16000
    return {"trigger": trig, "answer_count": n, "chars": len(text),
            "kind": "degenerate_burn" if trig else None,
            "flags": (["F 退化大烧探针: Answer×%d chars=%d "
                       "(只报不截, 非流式事后截断省0 token)"
                       % (n, len(text))] if trig else [])}


def batch_census(raw_findings, expected_ids):
    """D census: exact id-set equality for one judged batch.

    Returns dict with accepted (first occurrence per expected id, in
    expected order), missing/extra/dup id lists, dropped non-dict
    count, and equal_length (True only when the batch returned
    exactly the expected ids once each with nothing dropped).
    Extra/dup items are excluded from accepted but always recorded
    in the census -- never silently swallowed.
    """
    expected = list(dict.fromkeys(expected_ids))  # r32D 重复期望ID不重复accepted
    want = set(expected)
    flat, nested = [], 0
    for f in raw_findings or []:
        if isinstance(f, list):  # round15: retry batches nested lists
            nested += 1
            flat.extend(f)
        else:
            flat.append(f)
    by_id, got_ids, dropped = {}, [], 0
    for f in flat:
        if not isinstance(f, dict):
            dropped += 1
            continue
        fid = f.get("id")
        if fid is not None and not isinstance(fid, str):
            fid = str(fid)
            f = dict(f, id=fid)
        got_ids.append(fid)
        if fid in want and fid not in by_id:
            by_id[fid] = f
    missing = [i for i in expected if i not in by_id]
    extra = [i for i in got_ids if i not in want]
    from collections import Counter as _Counter
    dup = sorted({i for i, c in _Counter(got_ids).items() if c > 1},
                 key=lambda x: str(x))
    equal = (bool(expected) and bool(flat) and not missing
             and not extra and not dup and dropped == 0
             and len(flat) == len(expected))
    if not flat:
        kind = "empty_return"
    elif equal:
        kind = "ok"
    elif missing and len(by_id) == 0:
        kind = "wrong_ids"
    elif missing:
        kind = "short_return"
    elif extra or dup or dropped:
        kind = "over_return"
    else:
        kind = "unequal"
    return {"expected_ids": expected, "accepted": [by_id[i]
                                                   for i in expected
                                                   if i in by_id],
            "accepted_ids": [i for i in expected if i in by_id],
            "missing_ids": missing, "extra_ids": extra, "dup_ids": dup,
            "dropped_non_dict": dropped, "nested_lists": nested,
            "raw_count": len(flat), "equal_length": equal, "kind": kind}


def batch_flags(census):
    """Human-readable D flags from a batch_census dict."""
    if census["equal_length"]:
        return []
    return ["D 批次不等长/缺条: 期望%d条 实收%d条 采纳%d 缺%s 多%s 重%s "
            "非dict丢弃%d (kind=%s)"
            % (len(census["expected_ids"]), census["raw_count"],
               len(census["accepted_ids"]),
               ",".join(census["missing_ids"]) or "-",
               ",".join(str(x) for x in census["extra_ids"]) or "-",
               ",".join(str(x) for x in census["dup_ids"]) or "-",
               census["dropped_non_dict"], census["kind"])]


def main() -> int:
    args, expect = [], None
    token_cap = completion_tokens = None
    _argv = sys.argv[1:]
    _i = 0
    while _i < len(_argv):
        a = _argv[_i]
        _name, _eq, _val = a.partition("=")
        if _name in ("--expect-ids", "--token-cap", "--completion-tokens"):
            if not _eq:
                _i += 1
                if _i >= len(_argv):
                    print(f"degenerate_probe 参数缺值: {_name}", file=sys.stderr)
                    return 2
                _val = _argv[_i]
            try:
                if _name == "--expect-ids":
                    expect = [x for x in _val.split(",") if x]
                    if not expect:
                        raise ValueError("expect-ids 为空")
                elif _name == "--token-cap":
                    token_cap = int(_val)
                else:
                    completion_tokens = int(_val)
            except ValueError as exc:
                print(f"degenerate_probe 参数非法 {_name}={_val}: {exc}",
                      file=sys.stderr)
                return 2
        elif a.startswith("--"):
            print(f"degenerate_probe 未知参数: {a}", file=sys.stderr)
            return 2
        else:
            args.append(a)
        _i += 1
    if not args:
        print(__doc__)
        return 2
    text = open(args[0], encoding="utf-8", errors="replace").read()
    flags = probe_text(text)
    shape = shape_probe(text, completion_tokens=completion_tokens,
                        token_cap=token_cap)
    flags += shape["flags"]
    if expect is not None:
        try:
            def _no_dup(pairs):
                _o = {}
                for _k, _v in pairs:
                    if _k in _o:
                        raise ValueError(f"JSON重复键 {_k}")
                    _o[_k] = _v
                return _o
            obj = json.loads(text, object_pairs_hook=_no_dup)
            findings = obj.get("findings") if isinstance(obj, dict) else obj
            if not isinstance(findings, list):
                raise ValueError("not a findings list")
        except (ValueError, AttributeError):
            flags.append("D 批次输出非JSON数组, 无法普查缺条 "
                         "(parse_error, 与503立停区别: 可拆批重试)")
        else:
            # A short-output flag is meaningless for a valid small
            # JSON batch; the D census is the authority there.
            flags = [f for f in flags if not f.startswith("A 输出过短")]
            flags += batch_flags(batch_census(findings, expect))
    for fl in flags:
        print("DEGENERATE", fl)
    # Shape record printed separately from any content verdict.
    print("shape_anomaly " + json.dumps(
        {k: shape[k] for k in ("abort", "kind", "segments",
                               "unique_segments", "repetition_ratio",
                               "completion_tokens", "token_cap")},
        ensure_ascii=False))
    print(f"degenerate_probe flags={len(flags)} chars={len(text.strip())}")
    return 2 if flags else 0


if __name__ == "__main__":
    raise SystemExit(main())
