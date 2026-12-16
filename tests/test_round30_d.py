#!/usr/bin/env python3
"""round30 D Astra adversarial fixes (synthetic only)."""
import io, json, subprocess, sys, tempfile, unittest, zipfile
from pathlib import Path
SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
import check_relations as rel
import check_inventory as inv
import score_matrix as sm
import extract_star_table as star
import eval_ledger as led
import semantic_lane_long as lane
import extract_doc as ext
import partial_triage as part
import degenerate_probe as deg
import check_coverage as cov
import visual_check as vis

PAD = "本文件为合成测试文本，仅用于脚本回归验证，不含真实标书内容，特此说明。"


def run(script, files, args=()):
    with tempfile.TemporaryDirectory() as td:
        paths = []
        for i, content in enumerate(files):
            p = Path(td) / f"f{i}.txt"; p.write_text(content); paths.append(str(p))
        r = subprocess.run([sys.executable, str(SCRIPTS / script), *paths, *args],
                           capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr


class TestRound30D(unittest.TestCase):
    def test_tax_missing_rate_alarms(self):
        a = rel.alarms("含税最高限价100万元。", "投标总价不含税90万元。")
        self.assertTrue(any("TAX" in x for x in a))

    def test_tax_tender_rate_wins(self):
        a = rel.alarms("含税最高限价100万元。本项目适用增值税税率13%。",
                       "其他税率6%。投标总价不含税90万元。")
        self.assertTrue(any("超限价" in x for x in a))

    def test_cap_beats_budget(self):
        a = rel.alarms("含税预算100万元；含税最高限价90万元。",
                       "投标总价含税95万元。")
        self.assertTrue(any("TAX" in x for x in a))

    def test_cn_compound_months(self):
        self.assertEqual(rel._norm_val("十二个月"), "1年")
        a = rel.alarms("补遗公告：服务期限原值为十二个月，现更正为2年。",
                       "服务期限为1年。")
        self.assertTrue(any("ADDENDUM" in x for x in a))

    def test_inventory_multi_marker_and_l_cite(self):
        label, units = inv.units_of(
            "[[p.1]] 第一章 概况\n[[p.2]] 内容 [[p.3]] 第二章 资格\n")
        self.assertIn(3, units)
        rc, _ = run("check_inventory.py",
                    ["[[L1]] 第一章 项目概况\n[[L2]] " + PAD +
                     "\n[[L3]] 第二章 资格要求\n[[L4]] " + PAD + "\n",
                     "已核查 L1-L2 与 L3-L4。"],
                    ("--report",))
        # report path is second file; run() puts args after files, so
        # this invocation is invalid by construction -- use direct CLI
        with tempfile.TemporaryDirectory() as td:
            s = Path(td) / "s.txt"; r = Path(td) / "r.md"
            s.write_text("[[L1]] 第一章 项目概况\n[[L2]] " + PAD +
                         "\n[[L3]] 第二章 资格要求\n[[L4]] " + PAD + "\n")
            r.write_text("已核查 L1-L2 与 L3-L4。")
            o = subprocess.run([sys.executable,
                                str(SCRIPTS / "check_inventory.py"),
                                str(s), "--report", str(r)],
                               capture_output=True, text=True)
            self.assertEqual(o.returncode, 0, o.stdout + o.stderr)

    def test_score_expand_no_prefix_drop(self):
        self.assertIsNone(sm._col_expand(
            "技术方案", 4,
            ["1.方案设计得2分。", "2.实施措施得2分。", "3.保障措施得1分。"],
            "col"))
        got = sm._col_expand(
            "技术方案", 5,
            ["1.方案设计得2分", "2.实施措施得2分", "3.保障措施得1分"], "col")
        self.assertEqual(len(got), 3)

    def test_gate_bool_anchor_and_zerowidth_cat(self):
        ok, _ = sm.gate([(1, "总分", True)],
                        [{"name": "技术部分", "score": 1}],
                        [{"name": n, "score": s} for n, s in
                         [("A条目", .2), ("B条目", .3), ("C条目", .5)]])
        self.assertFalse(ok)
        ok, _ = sm.gate([(1, "总分", 100)],
                        [{"name": "商务部分\u200b", "score": 50},
                         {"name": "技术部分", "score": 50}],
                        [{"name": n, "score": s} for n, s in
                         [("条目A", 30), ("条目B", 30), ("条目C", 40)]])
        self.assertFalse(ok)

    def test_star_split_and_rule(self):
        rows = star.extract_star(
            "[[p.1]] ★须提供检测报告 ▲检测报告有效期不得少于12个月\n")
        self.assertEqual(len(rows), 2)
        self.assertNotIn("▲", rows[0]["条款原文"])
        rows = star.extract_star("[[p.1]]★应当提供检测报告，作为统一证明。\n")
        self.assertEqual(rows[0]["类型"], "证明材料总则")

    def test_paired_input_validation(self):
        for obj in ([], {"mines": [None]},
                    {"all": ["M1"], "bare": ["M1", "M1"], "enhanced": []},
                    {"all": ["M1"], "bare": [], "enhanced": ["M1"],
                     "clusters": {"M9": "A"}}):
            rc, out = run("paired_eval.py", [json.dumps(obj)])
            self.assertEqual(rc, 2)
            self.assertNotIn("Traceback", out)

    def test_ledger_alias_cross(self):
        rep = led.dual_ledger([
            {"id": "T1", "purpose": "tuning", "sha": "aaa",
             "file_sha": "bbb", "hit": False},
            {"id": "V1", "purpose": "verification", "sha": "bbb",
             "hit": True}])
        self.assertTrue(rep["violations"])
        self.assertFalse(led.validate_batches([{
            "batch_id": "B1", "source": "s", "purpose": "coverage",
            "n_total": True, "n_valid": True, "n_invalid": 0}])["ok"])

    def test_lane_guards(self):
        blocked, _ = lane.addendum_guard(
            "服务时限不少于24小时", "服务时限为24小时",
            "补遗公告：服务时限调整为48小时。")
        self.assertTrue(blocked)
        state, _ = lane.validity_guard(
            "投标时证书必须在有效期内",
            "证书有效期至2027年12月31日；证书有效截止日期为2025年01月01日",
            "", "投标截止日期：2026年01月01日")
        self.assertEqual(state, "UNKNOWN")
        self.assertIsNotNone(lane._risk_hit("该证书并非未被撤销。"))

    def test_extract_vanish_override_and_zip_docx(self):
        W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("word/styles.xml",
                       f'<w:styles {W}><w:style w:type="character" '
                       'w:styleId="HiddenChar"><w:rPr><w:vanish/></w:rPr>'
                       '</w:style></w:styles>')
            z.writestr("word/document.xml",
                       f'<w:document {W}><w:body><w:p><w:r><w:rPr>'
                       '<w:rStyle w:val="HiddenChar"/><w:vanish w:val="0"/>'
                       '</w:rPr><w:t>不得转包，投标人须响应本条款要求。</w:t>'
                       '</w:r></w:p></w:body></w:document>')
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "x.zip"; p.write_bytes(buf.getvalue())
            self.assertIn("不得转包", ext.extract_any(p).text)

    def test_partial_redline_not_swallowed(self):
        r = part.triage_partial(
            {"id": "A1", "verdict": "部分响应", "grade": "P1",
             "evidence": "已提交项目管理说明",
             "reason": "未提供保证金；项目流程未明确",
             "gap_items": [{"text": "项目流程未明确",
                            "content_types": ["process"]}]},
            "项目管理及实施流程要求。")
        self.assertNotEqual(r["route"], "advisory")
        self.assertFalse(part._is_partial({"verdict": "非部分响应"}))
        self.assertNotIn("date", part._axes("日常管理流程未明确"))

    def test_degenerate_cli_and_census(self):
        rc, _ = run("degenerate_probe.py",
                    [json.dumps({"findings": [
                        {"id": "G01", "verdict": "PASS",
                         "evidence": "已经核验相关材料，符合本条款要求",
                         "reason": "未发现实质性问题"}]})],
                    ("--expect-ids", "G01,G02"))
        self.assertEqual(rc, 2)
        self.assertFalse(deg.batch_census([], [])["equal_length"])
        rc, out = run("degenerate_probe.py", [PAD], ("--token-cap=abc",))
        self.assertEqual(rc, 2)
        self.assertNotIn("Traceback", out)

    def test_coverage_summary_strict(self):
        hits = [{"id": "H1", "category": "日期", "keyword": "截止时间",
                 "location": "p.41", "text": "投标截止时间要求"}]
        self.assertEqual(len(cov.uncovered_hits(
            hits, "汇总处置：日期 p.1-p.41 已汇总交代，见汇总表")), 1)
        self.assertEqual(len(cov.uncovered_hits(
            hits, "汇总处置：日期 p.41-p.41 已汇总交代，见表")), 1)

    def test_visual_ppm_crlf_and_broken(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "x.ppm"
            p.write_bytes(b"P6\r\n2 1\r\n255\r\n" + bytes(range(6)))
            w, h, raster = vis.read_ppm(p)
            self.assertEqual((w, h, list(raster[:3])), (2, 1, [0, 1, 2]))
            p.write_bytes(b"P6\n")
            with self.assertRaises(ValueError):
                vis.read_ppm(p)

    def test_dedup_threshold_and_diff_short(self):
        txt = "这是一个用于测试的完全相同的投标技术方案内容，包含足够长的文字。" * 2
        rc, _ = run("dedup_check.py", [txt, txt], ("--threshold", "1.01"))
        self.assertEqual(rc, 2)
        rc, out = run("diff_versions.py",
                      ["AAAAAAAA\n" * 7, "BBBBBBBB\n" * 7])
        self.assertNotIn("新增 0 / 删除 0 / 修改 0", out)


if __name__ == "__main__":
    unittest.main()
