#!/usr/bin/env python3
"""round28 D Astra adversarial fixes (synthetic only)."""
import json, os, sys, unittest
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "scripts"))
import partial_triage as pt
import check_relations as cr
import coverage_semantic as cs
import semantic_lane_long as L
import semantic_lane as base


def hit(t, **k):
    d = {"id": "T1", "text": t, "keyword": "资格", "category": "资格门槛",
         "categories": ["资格门槛"], "context_prev": "", "context_next": ""}
    d.update(k)
    return d


class TestRound28D(unittest.TestCase):
    def test_partial_redline_clause_retain(self):
        f = {"verdict": "部分响应", "grade": "P1",
             "evidence": "投标文件已提交", "reason": "未明确具体安排"}
        self.assertEqual(pt.triage_partial(
            f, "投标保证金金额为10000元，未提交保证金作无效投标处理"
        )["route"], "retain")

    def test_partial_forged_gap_axes(self):
        f = {"verdict": "部分响应", "grade": "P1", "evidence": "已提交",
             "reason": "未说明保证金",
             "gap_items": [{"text": "未说明投标保证金金额",
                            "content_types": ["process"]}]}
        self.assertEqual(pt.triage_partial(f, "投标保证金")["route"],
                         "retain")

    def test_partial_dup_clause_and_bad_gap_shape(self):
        f = {"id": "c1", "verdict": "部分响应", "grade": "P1",
             "evidence": "已提交", "reason": "未明确具体安排"}
        r = pt.triage_all([f], [{"id": "c1", "text": "保证金无效投标"},
                                {"id": "c1", "text": "相关工作"}])
        self.assertEqual(len(r["advisory"]), 0)
        r = pt.triage_all([dict(f, gap_items=["未明确安排"])], [])
        self.assertEqual(r["stats"]["partial_total"], 1)

    def test_partial_merge_different_matters(self):
        items = [
            {"id": "f1", "evidence": "经检查，投标文件已提交，内容完整。",
             "reason": "未明确设备维护的具体安排，后续应补充责任人、工作流程和执行记录。"},
            {"id": "f2", "evidence": "经检查，投标文件已提交，内容完整。",
             "reason": "未明确设备运输的具体安排，后续应补充责任人、工作流程和执行记录。"}]
        self.assertEqual(pt._merge_groups(items), [])

    def test_relations_cert_masking(self):
        a = cr.alarms("本项目投标截止日期：2025年01月01日。",
                      "证书A有效期至2030年01月01日。证书B有效期为1年，"
                      "签发日期为2020年01月01日。")
        self.assertTrue(any("2020-12-31" in x for x in a))

    def test_relations_tax_rate_binding(self):
        a = cr.alarms("本项目含税最高限价110万元。",
                      "其他服务税率6%。本项目投标适用增值税税率13%。"
                      "不含税总报价100万元。")
        self.assertTrue(any("13" in x for x in a))

    def test_relations_addendum_chain_order(self):
        a = cr.alarms("服务期限为2年。=== tender_addendum === "
                      "服务期限原值为2年，更正值为3年。服务期限由3年调整为4年。",
                      "本项目服务期限为4年，投标总报价及其他响应内容均符合要求。")
        self.assertEqual([x for x in a if "ADDENDUM" in x], [])

    def test_coverage_pointer_qualification(self):
        self.assertTrue(cs.guard_keep(hit(
            "本项不作为无效投标条件；投标人须具有有效的医疗器械经营许可证")))
        self.assertTrue(cs.guard_keep(hit(
            "资格要求详见前附表，本项目投标人必须具有有效的安全生产许可证")))
        cs.guard_keep(hit("普通描述文本", context_prev=123))  # no crash

    def test_coverage_dup_and_protocol_flag(self):
        cs.chat = lambda msgs, **k: {"content": json.dumps([
            {"id": "T1", "label": "误报", "type": "上下文误报",
             "reason": "a"},
            {"id": "T1", "label": "误报", "type": "上下文误报",
             "reason": "b"}], ensure_ascii=False), "usage": {}}
        out, _ = cs.adjudicate_batch([hit("投标人必须具有许可证。")])
        self.assertTrue(out["T1"]["_protocol_invalid"])
        self.assertEqual(out["T1"]["label"], "真命中")
        cs.chat = lambda msgs, **k: {"content": json.dumps([
            {"id": "T1", "label": "误报", "type": 123, "reason": "x"}],
            ensure_ascii=False), "usage": {}}
        out, _ = cs.adjudicate_batch([hit("投标人必须具有许可证。")])
        self.assertTrue(out["T1"]["_protocol_invalid"])

    def test_lane_long_validity_calendar(self):
        self.assertEqual(L.validity_guard(
            "投标有效期至2025年01月01日", "投标有效期至2024年12月31日",
            "", "投标截止日期为2025年01月01日")[0], "FAIL")
        self.assertEqual(L.validity_guard(
            "投标有效期不少于90天", "投标有效期为120天", "")[0], "PASS")

    def test_lane_long_counter_canonical(self):
        c = "本项目投标总价不得超过60万元，投标报价包含全部费用税金"
        u = "本项目投标总价为60万元，投标报价包含全部费用税金，满足报价要求"
        self.assertEqual(L.counter_evidence(
            c, [{"text": u, "volume": "", "kind": "line"}], []), [])
        c2 = "本项目施工工期为60天，须满足施工进度计划要求并按期竣工验收"
        u2 = "本项目施工工期为九十日，满足施工进度计划要求并按期竣工验收"
        self.assertTrue(L.counter_evidence(
            c2, [{"text": u2, "volume": "", "kind": "line"}], []))

    def test_lane_long_deep_bare_number_not_strong(self):
        r = L.deep_search("施工工期60天方案", units=[{
            "text": "施工工期60人方案：附加说明ABCDEFGHIJKLMNOPQRSTUVWXYZ",
            "volume": "", "kind": "line"}])
        self.assertFalse(r[0]["strong"])
        self.assertEqual(L.split_units("序号|有")[0]["kind"], "table")
        self.assertEqual(L.cn_to_num("二〇二六"), 2026)

    def test_lane_long_addendum_direction_bound(self):
        blocked, _ = L.addendum_guard(
            "项目服务期限不超过10天，项目经理人数不少于5人。",
            "项目经理人数为6人；项目服务期限为8天。",
            "招标文件。补遗：项目服务期限调整为5天。")
        self.assertTrue(blocked)

    def test_lane_long_deep_fabricated_partial(self):
        findings = [{"id": "C1", "verdict": "未响应", "evidence": "",
                     "grade": "P1"}]
        clauses = [{"id": "C1",
                    "text": "项目负责人须具有高级资格证书并提交证明材料"}]
        bid = ("项目负责人须具有高级资格证书并提交证明材料，"
               "本项目投标人提供了项目实施方案和人员安排说明。")
        out, stats = L.deep_recheck(
            findings, clauses, bid,
            call_pool=lambda p, n_clauses=None: (
                [{"id": "C1", "verdict": "部分响应",
                  "evidence": "项目负责人已取得高级项目管理资格证书。",
                  "reason": "部分满足"}], 0, {}))
        self.assertEqual(out[0]["verdict"], "未响应")
        self.assertEqual(stats["kept_original"], 1)

    def test_lane_long_leap_expiry(self):
        self.assertEqual(L.validity_guard(
            "证书有效期须覆盖投标截止",
            "颁发日期为2024年2月29日，有效期为1年", "",
            "投标截止日期为2025年2月28日")[0], "PASS")

    def test_consolidate_illegal_grade(self):
        _g, demoted = base.consolidate_alarms(
            [{"id": "T1", "grade": "P9", "verdict": "响应",
              "reason": "未提交资格证明", "evidence": "资格证明未提交"}],
            [{"id": "T1", "text": "必须提交资格证明"}])
        self.assertEqual(demoted[0]["demote_bucket"],
                         "grade_verdict_conflict")


if __name__ == "__main__":
    unittest.main()
