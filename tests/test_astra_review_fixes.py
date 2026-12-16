#!/usr/bin/env python3
"""Astra 审查成立项回归（合成数据）：boq 覆盖 / 金额格式 / 算术门
关键输入 / 合同编号标签 / 样式白字 / exact 归一命中。"""
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import check_consistency as cc  # noqa: E402
import check_mine_arithmetic as cm  # noqa: E402
import check_proof_chain as cp  # noqa: E402
import extract_doc as ed  # noqa: E402
import make_judge_prompts as mj  # noqa: E402


class TestMoney(unittest.TestCase):
    def test_malformed_raises_not_silent(self):
        for bad in ("1,,2", "12,34", "1,", ",100"):
            with self.assertRaises(ValueError):
                cc.money(bad, "元")

    def test_valid_grouping(self):
        self.assertEqual(cc.money("1,234,567.89", "元"),
                         cc.Decimal("1234567.89"))
        self.assertEqual(cc.money("100", "万元"), cc.Decimal("1000000"))

    def test_cli_flags_malformed_total_exit2_no_traceback(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "bid.txt")
            Path(p).write_text("投标总价：1,,2元\n" + "本文件为合成测试文本，用于金额格式验证。\n" * 10,
                               encoding="utf-8")
            r = subprocess.run(
                [sys.executable, str(SCRIPTS / "check_consistency.py"), p],
                capture_output=True, text=True)
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
            self.assertIn("金额格式异常", r.stdout)
            self.assertNotIn("Traceback", r.stderr)


class TestMineKeyVars(unittest.TestCase):
    def _missing(self, chk, tender, bid, correct):
        mines = [{"id": "m1", "tender_basis": tender, "bid_quote": bid,
                  "check": chk, "correct": correct}]
        rows = cm.check_sample("s", tender, bid, mines)
        return rows[0]["fails"]

    def test_tax_rate_must_be_in_source(self):
        chk = {"type": "tax", "net": 10000, "tax_rate_pct": 13,
               "claimed_tax": 1000, "claimed_gross": 11000}
        fails = self._missing(chk, "不含税价10000元，含税价11000元",
                              "税额1000元", "税额应为1300元")
        self.assertTrue(any("关键值不在原文" in f for f in fails), fails)

    def test_discount_rate_must_be_in_source(self):
        chk = {"type": "discount", "base": 10000,
               "discount_rate_pct": 7, "claimed_after": 9000}
        fails = self._missing(chk, "基准价10000元", "下浮后9000元",
                              "应为9300元")
        self.assertTrue(any("关键值不在原文" in f for f in fails), fails)

    def test_period_months_must_be_in_source(self):
        chk = {"type": "date_expiry", "start": "2026-01-01",
               "period_months": 7, "claimed_expiry": "2026-02-01"}
        fails = self._missing(chk, "起算日2026-01-01",
                              "届满日2026-02-01", "应为2026-07-31")
        self.assertTrue(any("关键值不在原文" in f for f in fails), fails)


class TestProofChain(unittest.TestCase):
    def test_contract_number_label_is_not_evidence(self):
        ring = dict(cp.PERF_RINGS)["合同"]
        self.assertIsNone(ring.search("项目合同编号：HT-001"))
        self.assertIsNone(ring.search("合同号 HT-001"))
        self.assertIsNotNone(ring.search("附件：施工合同一份"))


class TestExactLines(unittest.TestCase):
    def test_normalized_fragments_not_exact(self):
        doc = ("投标人须提交  材料证明文件并盖章确认。中间无关内容。"
               "另一句  完整内容在此处说明完毕。")
        q = "投标人须提交 材料证明文件并盖章确认。另一句 完整内容在此处说明完毕。"
        _lines, exact = mj.exact_lines(doc, q)
        self.assertFalse(exact)

    def test_verbatim_fragments_exact(self):
        doc = "投标人须提交材料证明文件并盖章确认。中间。另一句完整内容在此处说明完毕。"
        q = "投标人须提交材料证明文件并盖章确认。另一句完整内容在此处说明完毕。"
        _lines, exact = mj.exact_lines(doc, q)
        self.assertTrue(exact)


class TestStyleWhiteText(unittest.TestCase):
    def test_white_via_char_and_para_style_hidden(self):
        styles = ('<?xml version="1.0"?>'
                  '<w:styles xmlns:w="http://schemas.openxmlformats.org/'
                  'wordprocessingml/2006/main">'
                  '<w:style w:styleId="WhiteChar"><w:rPr>'
                  '<w:color w:val="FFFFFF"/></w:rPr></w:style>'
                  '<w:style w:styleId="WhitePara"><w:rPr>'
                  '<w:color w:val="FFFFFF"/></w:rPr></w:style>'
                  '<w:style w:styleId="WhiteBase"><w:rPr>'
                  '<w:color w:val="FFFFFF"/></w:rPr></w:style>'
                  '<w:style w:styleId="ChildWhite">'
                  '<w:basedOn w:val="WhiteBase"/></w:style>'
                  '</w:styles>')
        docx = ('<?xml version="1.0"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/'
                'wordprocessingml/2006/main"><w:body>'
                '<w:p><w:r><w:rPr><w:rStyle w:val="WhiteChar"/></w:rPr>'
                '<w:t>hiddenchar</w:t></w:r>'
                '<w:r><w:t>visible</w:t></w:r></w:p>'
                '<w:p><w:pPr><w:pStyle w:val="WhitePara"/></w:pPr>'
                '<w:r><w:t>hiddenpara</w:t></w:r></w:p>'
                '<w:p><w:r><w:rPr><w:rStyle w:val="ChildWhite"/></w:rPr>'
                '<w:t>hiddenchild</w:t></w:r></w:p>'
                '<w:p><w:r><w:rPr><w:rStyle w:val="WhiteChar"/>'
                '<w:color w:val="000000"/></w:rPr>'
                '<w:t>overridevisible</w:t></w:r></w:p>'
                '</w:body></w:document>')
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "a.docx")
            with zipfile.ZipFile(p, "w") as z:
                z.writestr("word/styles.xml", styles)
                z.writestr("word/document.xml", docx)
            text = ed.extract_docx(Path(p)).text
        self.assertIn("visible", text)
        self.assertIn("overridevisible", text)
        self.assertNotIn("hiddenchar", text)
        self.assertNotIn("hiddenpara", text)
        self.assertNotIn("hiddenchild", text)


class TestBoqNoOverwrite(unittest.TestCase):
    def test_existing_csv_preserved(self):
        # 用 openpyxl 造最小 xlsx；无 openpyxl 时跳过（extract_doc 自解析，
        # 但造文件需要它）
        try:
            import openpyxl
        except ImportError:
            self.skipTest("openpyxl not installed")
        with tempfile.TemporaryDirectory() as td:
            xlsx = os.path.join(td, "boq.xlsx")
            wb = openpyxl.Workbook()
            ws = wb.active
            ws.title = "清单"
            ws.append(["名称", "数量"])
            ws.append(["展柜", 3])
            wb.save(xlsx)
            existing = Path(td) / "boq_清单.csv"
            existing.write_text("人工旧文件勿动\n", encoding="utf-8")
            r = subprocess.run(
                [sys.executable, str(SCRIPTS / "boq_convert.py"), xlsx,
                 "-o", td], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertEqual(existing.read_text(encoding="utf-8"),
                             "人工旧文件勿动\n")
            self.assertTrue((Path(td) / "boq_清单_2.csv").is_file(),
                            r.stdout)


if __name__ == "__main__":
    unittest.main()
