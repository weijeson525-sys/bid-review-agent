#!/usr/bin/env python3
"""减法版证据回查 (round33-C): alarm evidence verbatim backcheck.

Subtraction version of the round30 multi-anchor candidate (tender
anchor + number anchor + relevance + absence certificate, two fresh
rounds failed the gate, harmful 10 then 2).  This component does ONE
thing: every alarm's evidence segments are looked up verbatim
(normalized, digit-boundary safe) in the bid text OR the tender text
(evidence quoted from the tender side is anchored, not fabrication --
round30 v3 lesson).  Disposition:

  keep      >=1 evidence segment anchored in bid/tender; or empty
            evidence (absence/material-missing claims legitimately
            quote nothing -- round33 replay: empty-evidence
            部分响应 demotion was harmful 7/8, rule removed); or
            script alarm (deterministic, own recomputation).
  advisory  evidence present but NO segment anchors anywhere
            （无据： fabricated/rewritten/truncated quote).
            Advisory = flagged for human spot-check, never deleted.
            Verification (round33, round32 formal alarm stream
            replay, 1012 alarms, judge-unsupported as baseless
            proxy): advisory 20, of which judge-unsupported 9 and
            judge-supported 11 -- demoting advisory out of the
            burden automatically would bury real problems
            (truncated table quotes, paraphrased-but-real issues).
            Use as audit flag / shadow only, NOT auto burden cut.

It does NOT judge semantic correctness: a verbatim-but-irrelevant
quote keeps (round30: most false alarms carry verbatim evidence --
semantic misjudgment is not baselessness).  No model calls.

Usage: evidence_backcheck.py ALARMS.json TENDER.txt BID.txt [-o out.json]
ALARMS.json: list of {id?, verdict?, evidence|quote, reason|issue}
             or {"findings": [...]} / {"alarms": [...]}.
Exit 0 always on well-formed input; 2 on bad input.
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from semantic_lane import norm, validate_evidence  # noqa: E402
from _guard import read_input  # noqa: E402

ABSENCE_VERDICTS = ("未响应", "未找到证据")
_VERDICT_PREFIX = re.compile(
    r"^\[(部分响应|未响应|矛盾|未找到证据|响应|脚本报警)\]")


def _verdict_of(alarm):
    v = alarm.get("verdict")
    if isinstance(v, str) and v:
        return v
    m = _VERDICT_PREFIX.match(alarm.get("issue") or "")
    return m.group(1) if m else ""


def backcheck_one(alarm, tender_norm, bid_norm):
    """Return disposition dict for one alarm."""
    ev = alarm.get("evidence")
    if not isinstance(ev, str):
        ev = alarm.get("quote") if isinstance(alarm.get("quote"), str) else ""
    verdict = _verdict_of(alarm)
    base = {"id": alarm.get("id"), "verdict": verdict}
    if verdict == "脚本报警":
        return {**base, "disposition": "keep",
                "why": "script_alarm_not_governed"}
    if not norm(ev):
        return {**base, "disposition": "keep",
                "why": "empty_evidence_not_governed"}
    segs = [x.strip() for x in re.split(r"[；;。]", ev) if norm(x)]
    anchored = sum(
        1 for s in segs
        if validate_evidence(s, bid_norm)[1]
        or validate_evidence(s, tender_norm)[1])
    if anchored:
        return {**base, "disposition": "keep", "why": "evidence_anchored",
                "segments_anchored": anchored,
                "segments_dropped": len(segs) - anchored}
    return {**base, "disposition": "advisory",
            "why": "evidence_not_in_source",
            "segments_anchored": 0,
            "segments_dropped": len(segs)}


def backcheck_all(alarms, tender_text, bid_text):
    tender_norm, bid_norm = norm(tender_text), norm(bid_text)
    rows = [backcheck_one(a, tender_norm, bid_norm) for a in alarms]
    keep = [r for r in rows if r["disposition"] == "keep"]
    advisory = [r for r in rows if r["disposition"] == "advisory"]
    return {"total": len(rows), "keep": len(keep),
            "advisory": len(advisory), "rows": rows}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("alarms")
    ap.add_argument("tender")
    ap.add_argument("bid")
    ap.add_argument("-o", "--out")
    a = ap.parse_args()
    try:
        data = json.loads(Path(a.alarms).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        print("alarms 读取失败: %s" % e, file=sys.stderr)
        return 2
    alarms = data if isinstance(data, list) else (
        data.get("findings") or data.get("alarms")
        if isinstance(data, dict) else None)
    if not isinstance(alarms, list) or not alarms or not all(
            isinstance(x, dict) for x in alarms):
        print("alarms 结构不合法或为空，拒绝回查", file=sys.stderr)
        return 2
    result = backcheck_all(alarms, read_input(a.tender),
                           read_input(a.bid))
    out = json.dumps(result, ensure_ascii=False, indent=1)
    if a.out:
        Path(a.out).write_text(out, encoding="utf-8")
        print("evidence_backcheck total=%d keep=%d advisory=%d -> %s"
              % (result["total"], result["keep"], result["advisory"],
                 a.out))
    else:
        print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
