#!/usr/bin/env python3
"""round31 B: P2 deferred two-stage escalation + full-read merge
(synthetic only, no pool calls)."""
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
import semantic_lane as lane
import full_read_lane as fr


def clause(text, grade="P2", cid="T01"):
    return {"id": cid, "grade": grade, "text": text}


def finding(verdict="未响应", ev_valid=True, reason="未提供检测报告",
            grade="P2", cid="T01"):
    return {"id": cid, "grade": grade, "verdict": verdict,
            "evidence_valid": ev_valid, "reason": reason,
            "evidence": "附件目录：检测报告" if ev_valid else ""}


class TestP2Escalation(unittest.TestCase):
    def test_defect_valid_evidence_concrete_escalates(self):
        ok, why = lane.p2_escalation(
            clause("若为联合体投标，须提供联合体协议"),
            finding())
        self.assertTrue(ok)
        self.assertIn("具体缺项", why)

    def test_keyword_trigger_escalates_without_evidence(self):
        # 未找到证据 + no valid evidence: keyword+numeric trigger
        ok, why = lane.p2_escalation(
            clause("乙方应在验收后30天内提交质保金保函，金额为合同价3%"),
            finding(verdict="未找到证据", ev_valid=False,
                    reason="无法核实"))
        self.assertTrue(ok)
        self.assertIn("关键词触发", why)

    def test_vague_partial_stays_noted(self):
        ok, _ = lane.p2_escalation(
            clause("综合评分法采用百分制，评分构成见评分办法"),
            finding(verdict="部分响应", ev_valid=True,
                    reason="回应不够详细"))
        self.assertFalse(ok)

    def test_response_never_escalates(self):
        ok, _ = lane.p2_escalation(
            clause("乙方须提交保证金100000元"),
            finding(verdict="响应", reason="已提交保证金100000元"))
        self.assertFalse(ok)

    def test_non_p2_never_escalates(self):
        ok, _ = lane.p2_escalation(
            clause("须提交保证金", grade="P0"), finding(grade="P0"))
        self.assertFalse(ok)

    def test_apply_upgrades_and_retains_original(self):
        clauses = [clause("若为联合体投标，须提供联合体协议"),
                   clause("综合评分法采用百分制", cid="T02")]
        findings = [finding(),
                    finding(verdict="部分响应", cid="T02",
                            reason="回应不够详细")]
        esc = lane.apply_p2_escalation(findings, clauses)
        self.assertEqual(esc, ["T01"])
        self.assertEqual(findings[0]["grade"], "P1")
        self.assertEqual(findings[0]["original_grade"], "P2")
        self.assertTrue(findings[0]["p2_escalated"])
        self.assertEqual(findings[1]["grade"], "P2")  # untouched

    def test_escalated_enters_alarm_groups(self):
        clauses = [clause("若为联合体投标，须提供联合体协议")]
        findings = [finding(verdict="矛盾",
                            reason="联合体协议未提供，牵头人未明确")]
        lane.apply_p2_escalation(findings, clauses)
        groups, demoted = lane.consolidate_alarms(findings, clauses)
        self.assertEqual(len(groups), 1)
        self.assertEqual(groups[0]["member_ids"], ["T01"])
        self.assertEqual(demoted, [])

    def test_unescalated_p2_defect_stays_explicit_bucket(self):
        clauses = [clause("综合评分法采用百分制，评分构成见评分办法")]
        findings = [finding(verdict="部分响应", reason="回应不够详细")]
        lane.apply_p2_escalation(findings, clauses)
        groups, demoted = lane.consolidate_alarms(findings, clauses)
        self.assertEqual(groups, [])
        self.assertEqual(len(demoted), 1)
        self.assertEqual(demoted[0]["demote_bucket"],
                         "grade_verdict_conflict")


class TestFullRead(unittest.TestCase):
    BID = "投标总价为850000元。质保期为12个月。项目负责人为张三。"

    def test_windows_whole_when_fits(self):
        w = fr.plan_windows("招标" * 100, self.BID)
        self.assertEqual(len(w), 1)
        self.assertEqual(w[0][2], "whole")

    def test_windows_cap_and_cover_bid(self):
        bid = "标" * 30000
        w = fr.plan_windows("招" * 20000, bid)
        self.assertGreater(len(w), 1)
        for tender_part, bid_part, _note in w:
            self.assertLessEqual(
                len(tender_part) + len(bid_part) + 1500,
                fr.MAX_INPUT_CHARS + 1500)
        covered = set()
        for _t, part, note in w:
            span = note.split("bid[")[1].rstrip("]").split(":")
            covered.update(range(int(span[0]), int(span[1])))
        self.assertEqual(len(covered), 30000)  # no unread span

    def test_guard_fabricated_evidence_bucketed(self):
        kept, invalid = fr.guard_findings(
            [{"title": "总价矛盾", "reason": "总价850000元与汇总不符",
              "evidence": "投标总价为850000元"},
             {"title": "编造", "reason": "质保期不足",
              "evidence": "质保期为99个月"}], self.BID)
        self.assertEqual(len(kept), 1)
        self.assertTrue(kept[0]["evidence_valid"])
        self.assertEqual(len(invalid), 1)
        self.assertEqual(invalid[0]["bucket"], "evidence_invalid")

    def test_guard_empty_evidence_kept_flagged(self):
        kept, invalid = fr.guard_findings(
            [{"title": "缺材料", "reason": "未提供检测报告",
              "evidence": ""}], self.BID)
        self.assertEqual(len(kept), 1)
        self.assertFalse(kept[0]["evidence_valid"])
        self.assertEqual(invalid, [])

    def test_merge_dedup_both_and_fullread_only(self):
        lane_groups = [{
            "group_id": "A-T01", "grade": "P1", "verdict": "矛盾",
            "member_ids": ["T01"],
            "reasons": ["投标总价850000元与分项合计不一致"],
            "evidence": ["投标总价为850000元"]}]
        full = [
            {"id": "FR01", "title": "总价不一致",
             "reason": "投标总价850000元与分项合计不一致",
             "evidence": "投标总价为850000元",
             "evidence_valid": True},
            {"id": "FR02", "title": "质保期不足",
             "reason": "质保期12个月低于招标要求24个月",
             "evidence": "质保期为12个月",
             "evidence_valid": True}]
        groups, stats = fr.merge_full_read(lane_groups, full)
        self.assertEqual(stats["merged_groups"], 2)
        self.assertEqual(stats["both"], 1)
        self.assertEqual(stats["fullread_only"], 1)
        both = [g for g in groups if g["source"] == "both"][0]
        self.assertEqual(sorted(both["member_ids"]), ["FR01", "T01"])

    def test_merge_no_weak_channel_merge(self):
        # same numbers, unrelated reasons: must not merge
        lane_groups = [{
            "group_id": "A-T01", "member_ids": ["T01"],
            "reasons": ["保证金100000元未提交"],
            "evidence": ["保证金金额：0元"]}]
        full = [{"id": "FR01", "title": "工期",
                 "reason": "工期100000天明显不合理",
                 "evidence": "工期为100000天",
                 "evidence_valid": True}]
        groups, stats = fr.merge_full_read(lane_groups, full)
        self.assertEqual(stats["merged_groups"], 2)


if __name__ == "__main__":
    unittest.main()
