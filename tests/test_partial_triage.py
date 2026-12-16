#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import copy, sys, pathlib
import unittest
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parent.parent/'scripts'))

from partial_triage import (
    _has_supplement_correction_hard_guard,
    classify_gap,
    build_declaration,
    triage_partial,
    triage_all,
)


class PartialTriageTests(unittest.TestCase):

    def make_finding(
        self,
        grade="P1",
        evidence="项目实施方案及相关记录",
        reason="未明确具体协调安排",
        gap_items=None,
        verdict="部分响应",
        finding_id="F1",
    ):
        finding = {
            "id": finding_id,
            "verdict": verdict,
            "grade": grade,
            "evidence": evidence,
            "reason": reason,
        }
        if gap_items is not None:
            finding["gap_items"] = gap_items
        return finding

    def test_p0_retain(self):
        finding = self.make_finding(grade="P0")
        result = triage_partial(finding, "项目协调安排")
        self.assertEqual(result["route"], "retain")

    def test_numeric_gap_retain(self):
        finding = self.make_finding(
            gap_items=[{
                "text": "未明确金额",
                "content_types": ["numeric"],
            }]
        )
        result = triage_partial(finding, "合同金额")
        self.assertEqual(result["route"], "retain")

    def test_no_evidence_retain(self):
        finding = self.make_finding(evidence="")
        result = triage_partial(finding, "协调安排")
        self.assertEqual(result["route"], "retain")
        self.assertTrue(result["hard_guards"])

    def test_refusal_retain(self):
        finding = self.make_finding(
            evidence="项目实施方案",
            reason="拒绝执行相关协调安排",
            gap_items=[{
                "text": "未明确协调安排",
                "content_types": ["vague"],
            }],
        )
        result = triage_partial(finding, "协调安排")
        self.assertEqual(result["route"], "retain")

    def test_vague_clause_advisory(self):
        finding = self.make_finding(
            reason="未明确协调安排",
            gap_items=[{
                "text": "未明确协调安排",
                "content_types": ["vague"],
            }],
        )
        result = triage_partial(finding, "做好相关工作")
        self.assertEqual(result["route"], "advisory")

    def test_specific_clause_single_marker_advisory(self):
        finding = self.make_finding(
            reason="未明确协调安排",
            gap_items=[{
                "text": "未明确协调安排",
                "content_types": ["vague"],
            }],
        )
        result = triage_partial(
            finding,
            "项目工期及具体协调安排",
        )
        self.assertEqual(result["route"], "advisory")

    def test_specific_clause_multiple_markers_retain(self):
        finding = self.make_finding(
            reason="未明确协调安排，未提供相关记录",
            gap_items=[{
                "text": "未明确协调安排",
                "content_types": ["vague"],
            }],
        )
        result = triage_partial(
            finding,
            "项目工期及具体协调安排",
        )
        self.assertEqual(result["route"], "retain")

    def test_material_gap_retain(self):
        finding = self.make_finding(
            gap_items=[{
                "text": "未提供证明材料",
                "content_types": ["material"],
            }]
        )
        result = triage_partial(finding, "证明材料")
        self.assertEqual(result["route"], "retain")

    def test_non_partial_not_applicable(self):
        finding = self.make_finding(verdict="完全响应")
        result = triage_partial(finding, "项目要求")
        self.assertEqual(result["route"], "not_applicable")

    def test_anchor_exact(self):
        finding = self.make_finding(
            gap_items=[{
                "text": "未明确项目协调安排",
                "content_types": ["vague"],
            }]
        )
        declaration = build_declaration(
            finding,
            "项目协调安排应当明确",
        )
        self.assertEqual(
            declaration[0]["anchor_status"],
            "exact",
        )
        self.assertEqual(declaration[0]["anchor"], "项目协调安排")

    def test_anchor_failed(self):
        finding = self.make_finding(
            gap_items=[{
                "text": "未提供独立材料",
                "content_types": ["vague"],
            }]
        )
        declaration = build_declaration(
            finding,
            "完全不同的条款内容",
        )
        self.assertEqual(
            declaration[0]["anchor_status"],
            "failed",
        )
        self.assertIsNone(declaration[0]["anchor"])

    def test_merge_same_evidence_and_reason(self):
        findings = [
            self.make_finding(
                grade="P0",
                finding_id="A",
                reason="未明确项目协调安排",
                evidence="项目实施方案及协调工作记录",
                gap_items=[{
                    "text": "未明确协调安排",
                    "content_types": ["vague"],
                }],
            ),
            self.make_finding(
                grade="P0",
                finding_id="B",
                reason="未明确项目协调安排",
                evidence="项目实施方案及协调工作记录",
                gap_items=[{
                    "text": "未明确协调安排",
                    "content_types": ["vague"],
                }],
            ),
        ]

        result = triage_all(findings, [])
        self.assertEqual(len(result["groups"]), 1)
        self.assertEqual(
            set(result["groups"][0]["member_ids"]),
            {"A", "B"},
        )

    def test_different_reason_not_merged(self):
        findings = [
            self.make_finding(
                finding_id="A",
                reason="未明确项目协调安排",
                evidence="项目实施方案及协调工作记录",
                gap_items=[{
                    "text": "未明确协调安排",
                    "content_types": ["vague"],
                }],
            ),
            self.make_finding(
                finding_id="B",
                reason="未提供完整人员名单",
                evidence="项目实施方案及协调工作记录",
                gap_items=[{
                    "text": "未提供人员名单",
                    "content_types": ["vague"],
                }],
            ),
        ]

        result = triage_all(findings, [])
        self.assertEqual(len(result["groups"]), 0)

    def test_input_not_modified(self):
        findings = [
            self.make_finding(
                reason="未明确项目协调安排",
                gap_items=[{
                    "text": "未明确协调安排",
                    "content_types": ["vague"],
                }],
            )
        ]
        original = copy.deepcopy(findings)

        triage_all(findings, [])

        self.assertEqual(findings, original)

    def test_stats_calculation(self):
        findings = [
            self.make_finding(
                finding_id="A",
                reason="未明确协调安排",
                gap_items=[{
                    "text": "未明确协调安排",
                    "content_types": ["vague"],
                }],
            ),
            self.make_finding(
                finding_id="B",
                grade="P0",
                reason="未明确金额",
                gap_items=[{
                    "text": "未明确金额",
                    "content_types": ["numeric"],
                }],
            ),
            self.make_finding(
                finding_id="C",
                verdict="完全响应",
            ),
        ]

        result = triage_all(findings, [])
        stats = result["stats"]

        self.assertEqual(stats["partial_total"], 2)
        self.assertEqual(stats["partial_retained"], 1)
        self.assertEqual(stats["partial_advisory"], 1)
        self.assertEqual(stats["advisory_rate"], 0.5)
        self.assertEqual(stats["burden_reduction"], 0.5)

    def test_classify_gap_from_reason(self):
        finding = self.make_finding(
            reason="已完成项目说明；未明确协调安排；其他正常事项"
        )
        gaps = classify_gap(finding, "协调安排")
        self.assertEqual(len(gaps), 1)
        self.assertEqual(gaps[0]["text"], "未明确协调安排")
        self.assertEqual(gaps[0]["content_types"], ["process"])

    def test_redline_is_mandatory(self):
        finding = self.make_finding(
            reason="未提供资格证明"
        )
        gaps = classify_gap(finding, "资格证明")
        self.assertEqual(len(gaps), 1)
        self.assertEqual(gaps[0]["mandatory"], "mandatory")

    def test_advisory_not_in_alarm_burden(self):
        findings = [
            self.make_finding(
                finding_id="A",
                reason="未明确协调安排",
                gap_items=[{
                    "text": "未明确协调安排",
                    "content_types": ["vague"],
                }],
            ),
            self.make_finding(
                finding_id="B",
                grade="P0",
                reason="未明确金额",
                gap_items=[{
                    "text": "未明确金额",
                    "content_types": ["numeric"],
                }],
            ),
        ]

        result = triage_all(findings, [])

        self.assertEqual(len(result["advisory"]), 1)
        self.assertEqual(
            sum(1 for x in result["retained"]
                if x["verdict"] == "部分响应"),
            1,
        )

    def test_merge_group_limit(self):
        findings = [
            self.make_finding(
                finding_id=str(i),
                reason="未明确项目协调安排",
                evidence="项目实施方案及协调工作记录",
                gap_items=[{
                    "text": "未明确协调安排",
                    "content_types": ["vague"],
                }],
            )
            for i in range(13)
        ]

        result = triage_all(findings, [])

        self.assertTrue(
            all(len(group["member_ids"]) <= 12
                for group in result["groups"])
        )


if __name__ == "__main__":
    unittest.main()


class AddendumGuardTests(unittest.TestCase):
    def _finding(self, reason, evidence="我方已安排协调人员并形成记录"):
        return {"id": "T1", "verdict": "部分响应", "grade": "P1",
                "evidence": evidence, "reason": reason}

    def test_addendum_vague_gap_retained(self):
        # round26 harmful shape: vague/process gaps but addendum-related
        f = self._finding("未明确针对补遗增加的培训工作量进行专项测算；未明确据此调整实施计划",
                          evidence="投标人承诺培训课时为20课时，并按此配置服务资源")
        r = triage_partial(f, "投标人应充分考虑补遗涉及的培训工作量并完善实施计划")
        self.assertEqual(r["route"], "retain")
        self.assertTrue(any("补遗/更正" in g for g in r["hard_guards"]))

    def test_correction_in_evidence_retained(self):
        f = self._finding("未明确协调安排", evidence="按更正公告要求配置人员")
        self.assertEqual(triage_partial(f, "协调安排")["route"], "retain")

    def test_negated_addendum_still_advisory(self):
        for clause in ("本条款与补遗无关，协调安排", "补遗未变更本条款，协调安排",
                       "无补遗，协调安排", "未发布更正公告，协调安排",
                       "不涉及补遗，协调安排", "非补遗事项，协调安排",
                       "更正公告未调整该数值，协调安排", "没有补遗，协调安排",
                       "未涉及更正，协调安排"):
            f = self._finding("未明确协调安排")
            self.assertEqual(triage_partial(f, clause)["route"], "advisory", clause)

    def test_negated_response_action_triggers(self):
        for s in ("未明确补遗工作量", "未按补遗调整", "未落实更正要求",
                  "未提供补遗对应说明", "未响应补遗要求"):
            self.assertTrue(_has_supplement_correction_hard_guard(s), s)

    def test_mixed_occurrences_trigger(self):
        self.assertTrue(_has_supplement_correction_hard_guard(
            "无补遗，但后续发布了补遗公告"))
        self.assertTrue(_has_supplement_correction_hard_guard(
            "补遗未变更本条款；未说明补遗工作量"))
        self.assertFalse(_has_supplement_correction_hard_guard(
            "无补遗", "未发布更正公告", "本条款与补遗无关"))
