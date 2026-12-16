#!/usr/bin/env python3
"""round31 D adversarial fixes (synthetic only).

Astra quota exhausted (403 astra_daily_limit); review done by pool
claude-latest substitute, findings reproduced locally before fixing.
"""
import json, subprocess, sys, tempfile, unittest
from pathlib import Path
SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
import semantic_lane as sl
import coverage_semantic as covsem
import check_relations as rel
import scan_keywords as scan
import check_mine_arithmetic as mine
import make_judge_prompts as mj
import eval_gate as eg
import extract_star_table as star
import semantic_lane_long as lane

PAD = "本文件为合成测试文本，仅用于脚本回归验证，不含真实标书内容，特此说明并重复确认。"


def run(script, bid, tender=None, args=()):
    with tempfile.TemporaryDirectory() as td:
        b = Path(td) / "bid.txt"; b.write_text(bid)
        cmd = [sys.executable, str(SCRIPTS / script), str(b)]
        if tender is not None:
            t = Path(td) / "tender.txt"; t.write_text(tender)
            cmd += ["--tender", str(t)]
        cmd += list(args)
        r = subprocess.run(cmd, capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr


class Semantic(unittest.TestCase):
    def test_g01_comma_totals_not_downgraded(self):
        c, _ = sl.prune_generic("评标办法见附件",
                                "投标总价：1,000,000元。投标总价：1,200,000元。")
        g = next(x for x in c if x["id"] == "G01")
        self.assertNotEqual(g["grade"], "P2")

    def test_redline_not_swallowed_by_exemption(self):
        disp = sl._clause_disposition(
            "本项可豁免，但未提供检测报告的投标文件无效。")
        self.assertEqual(disp[0], "keep")

    def test_validate_evidence_digit_boundary(self):
        kept = sl.validate_evidence("质保期1", sl.norm("质保期10年"))[0]
        self.assertFalse(kept)

    def test_parse_json_array_dual_ambiguous(self):
        raw = '[{"id":"C1","verdict":"pass"}] [1] [{"id":"C1","verdict":"fail"}]'
        with self.assertRaises(Exception):
            sl.parse_json_array(raw)


class Coverage(unittest.TestCase):
    def test_guard_keep_shapes(self):
        for text in ("投标文件无效的情形如下。",
                     "本项目不接受联合体投标。",
                     "投标有效期为90个日历天。",
                     "投标人须响应采购人修改意见并编入附件，否则取消中标资格。"):
            self.assertTrue(covsem.guard_keep({"text": text}), text)


class Counts(unittest.TestCase):
    def test_ratio_and_above(self):
        rc, _ = run("check_counts.py",
                    "团队共10人，高级工程师1人。\n" + PAD,
                    "高级工程师占比50%及以上。\n" + PAD)
        self.assertNotEqual(rc, 0)

    def test_ratio_colon_not_fp(self):
        rc, out = run("check_counts.py",
                      "施工人员50人，安全员1人。\n" + PAD,
                      "安全员人数与施工人员之比不低于1:50。\n" + PAD)
        self.assertEqual(rc, 0, out)

    def test_upper_bound_not_floor(self):
        rc, out = run("check_counts.py",
                      "团队共10人，外聘人员2人。\n" + PAD,
                      "外聘人员占比不低于10%且不超过30%。\n" + PAD)
        self.assertEqual(rc, 0, out)

    def test_table_bare_total(self):
        bid = ("|序号|岗位|人数|\n|1|经理|2|\n|2|工程师|3|\n|合计||6|\n" + PAD)
        rc, _ = run("check_counts.py", bid)
        self.assertNotEqual(rc, 0)


class ScanMineJudge(unittest.TestCase):
    def test_scan_redlines_kept(self):
        self.assertTrue(scan.scan("未提供检测报告的，予以废标。\n"))
        self.assertTrue(scan.scan("供应商严重违约的，将列入不良行为记录名单。\n"))

    def test_mine_present_boundary_and_date(self):
        self.assertFalse(mine.present({"25"}, "共250人"))
        with self.assertRaises(ValueError):
            mine.d("2028-06-18INVALID")

    def test_judge_dual_object_ambiguous(self):
        with self.assertRaises(ValueError):
            mj.parse_json_loose('{"valid": false}\n{"valid": true}')


class RelationsStarLane(unittest.TestCase):
    def test_tax_conflict_pending(self):
        alarms = rel.alarms("含税最高限价100万元。增值税税率13%。",
                            "税率6%。投标总价不含税90万元。")
        self.assertTrue(any("待核" in a for a in alarms), alarms)

    def test_scope_object_after_quantity(self):
        alarms = rel.alarms("所有区域人员合并后须不少于10组人员。",
                            "一号厅配置4组人员。二号厅配置4组人员。")
        self.assertTrue(alarms)

    def test_star_full_text(self):
        rows = star.extract_star("[[p.1]]★投标人须提供检测报告，"
                                 + "特殊条件说明文字，" * 30 + "尾部条件Z项满足。\n")
        self.assertIn("尾部条件Z项", rows[0]["条款原文"])

    def test_lane_short_checklist_row(self):
        units = lane.split_units("第1项：有\n正文内容足够长的一行文字说明。\n")
        self.assertTrue(any("第1项" in u["text"] for u in units))


class EvalGate(unittest.TestCase):
    def test_subtype_space_rejected(self):
        with self.assertRaises(Exception):
            eg.parse_paired({"mines": [
                {"id": "x", "cluster": "cx", "bare": True,
                 "enhanced": False, "subtype": "废标 "}]})

    def test_hitid_extra_field_rejected(self):
        with self.assertRaises(Exception):
            eg.parse_paired({"all": ["x"], "bare": ["x"], "enhanced": [],
                             "clusters": {"x": "c1"},
                             "subtypes": {"x": "废标"}})


if __name__ == "__main__":
    unittest.main()
