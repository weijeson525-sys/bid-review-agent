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
Degenerate output must never be scored as a review result.
Usage: degenerate_probe.py OUTPUT.txt [--expect-ids G01,G02,...]
       exit 2 when degenerate. With --expect-ids, OUTPUT may be a
       JSON array of findings (or JSON with a findings list) and the
       D census runs in addition to A/B/C on the raw text.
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
    m = re.search(r"(?:问题总数|共发现问题|问题合计)\s*[:：]?\s*(\d+)\s*(?:条|项|个)", body)
    items = len(re.findall(r"(?m)^\s*(?:\d+[.、)]|[-*]\s|问题\s*\d+)", body))
    if m and abs(int(m.group(1)) - items) > 2:
        flags.append(f"B 计数不符: 声称{m.group(1)} 枚举{items} (首行冻结嫌疑)")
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


def batch_census(raw_findings, expected_ids):
    """D census: exact id-set equality for one judged batch.

    Returns dict with accepted (first occurrence per expected id, in
    expected order), missing/extra/dup id lists, dropped non-dict
    count, and equal_length (True only when the batch returned
    exactly the expected ids once each with nothing dropped).
    Extra/dup items are excluded from accepted but always recorded
    in the census -- never silently swallowed.
    """
    expected = list(expected_ids)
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
    dup = sorted({i for i in got_ids if got_ids.count(i) > 1},
                 key=lambda x: str(x))
    equal = (not missing and not extra and not dup and dropped == 0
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
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    expect = None
    for a in sys.argv[1:]:
        if a.startswith("--expect-ids="):
            expect = [x for x in a.split("=", 1)[1].split(",") if x]
    if not args:
        print(__doc__)
        return 2
    text = open(args[0], encoding="utf-8", errors="replace").read()
    flags = probe_text(text)
    if expect is not None:
        try:
            obj = json.loads(text)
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
    print(f"degenerate_probe flags={len(flags)} chars={len(text.strip())}")
    return 2 if flags else 0


if __name__ == "__main__":
    raise SystemExit(main())
