#!/usr/bin/env python3
"""round29 D Astra adversarial fixes (synthetic only)."""
import os, subprocess, sys, tempfile, unittest
from datetime import date
from fractions import Fraction
from pathlib import Path
SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))
import check_counts as counts
import check_proof_chain as proof
import scan_keywords as scan

PAD = ("本文件为合成测试文本，仅用于脚本回归验证，不含任何真实标书内容，"
       "特此说明并重复确认无误，继续填充正文。")


def run(script, files, args=()):
    with tempfile.TemporaryDirectory() as td:
        paths = []
        for i, content in enumerate(files):
            p = Path(td) / f"f{i}.txt"; p.write_text(content); paths.append(str(p))
        r = subprocess.run([sys.executable, str(SCRIPTS / script), *paths, *args],
                           capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr


class TestRound29D(unittest.TestCase):
    def test_amounts_labelled_not_masked(self):
        rc, _ = run("check_amounts.py",
                    [PAD + "\n小写报价 200元；大写报价 壹佰元；备注金额 100元\n"])
        self.assertEqual(rc, 2)

    def test_boq_empty_and_dup_header(self):
        self.assertEqual(run("check_boq.py", ["名称,数量,单价,合价,限价\n"])[0], 2)
        self.assertEqual(run("check_boq.py",
                             ["名称,数量,单价,合价,合价\n项目A,1,100,999,100\n"])[0], 2)

    def test_dates_expiry_line_and_bad_cli(self):
        rc, _ = run("check_dates.py",
                    [PAD + "\n投标截止日期：2027年1月10日\n投标文件有效期：2027年1月9日\n"],
                    ["--deadline", "2027-01-10"])
        self.assertEqual(rc, 2)
        rc, out = run("check_dates.py", [PAD + "\n投标截止日期：2027年1月10日\n"],
                      ["--deadline", "2027-02-30"])
        self.assertEqual(rc, 2); self.assertNotIn("Traceback", out)

    def test_pages_negative_and_gap(self):
        self.assertEqual(run("check_pages.py", [f"[[p.1]]\n{PAD}\n[[p.2]]\n"],
                             ["--min-chars", "-1"])[0], 2)
        self.assertEqual(run("check_pages.py",
                             [f"[[p.1]]\n{PAD}\n[[p.3]]\n{PAD}\n"])[0], 2)

    def test_outline_negation_not_heading(self):
        rc, _ = run("check_outline.py",
                    ["资格证明\n",
                     "本文件不含资格证明章节；以上仅为目录要求说明。\n"
                     "本段后续文字用于满足长度条件，但不是资格证明章节正文。\n"])
        self.assertEqual(rc, 2)

    def test_date_chain_adjacent_voided_decimal_huge(self):
        rc, _ = run("check_date_chain.py",
                    [PAD + "\n质保期1年，起算日为2026-01-01，届满2026-12-31。\n"
                           "质保期1年，起算日为2026-01-01，届满2028-12-31。\n"])
        self.assertEqual(rc, 2)
        rc, _ = run("check_date_chain.py",
                    [PAD + "\n质保期1.5年；自2026-01-01起；届满2030-12-31。\n"])
        self.assertEqual(rc, 2)
        rc, out = run("check_date_chain.py",
                      [PAD + "\n自2026-01-01起至2026-01-02止，有效期1000000000日历天。\n"])
        self.assertEqual(rc, 2); self.assertNotIn("Traceback", out)
        rc, _ = run("check_date_chain.py",
                    [PAD + "\n资质证书有效期：2025-01-01至2025-12-31。\n"],
                    ["--deadline", "2026-12-20"])
        self.assertEqual(rc, 2)

    def test_proof_chain_rings(self):
        r = proof.check_perf(
            "业绩\n甲项目 2023-01-01 合同金额100万元\n"
            "乙项目 2024-01-01 合同金额200万元\n"
            "甲项目附件：中标通知书、合同、竣工验收报告\n")
        self.assertTrue(any(x["status"] == "缺环" for x in r["rings"]))
        r = proof.check_perf("提供1项类似业绩。\n甲项目未提供中标通知书、合同、竣工验收报告。\n")
        self.assertTrue(any(x["status"] == "缺环" for x in r["rings"]))
        r = proof.check_qual(
            "资质证书 主体：甲公司 有效期至2025-12-31；复审预约日期2027-01-01",
            date(2026, 12, 20), "甲公司")
        self.assertFalse(any(x.get("expiry_covers") for x in r))
        r = proof.check_persons(
            "项目经理：张三 注册建造师，证书编号：，有效期至2027-12-31",
            date(2026, 12, 20), False)
        self.assertTrue(r and r[0]["missing"])
        r = proof.check_qual("营业执照 主体：乙甲公司 有效期至2027-12-31",
                             date(2026, 12, 20), "甲公司")
        self.assertFalse(any(x.get("subject_ok") for x in r))

    def test_counts_lane(self):
        self.assertEqual(
            counts.bid_values_for("消防安全管理员", "人",
                                  [("消防安全巡查员", 5, "人")]), [])
        self.assertTrue(counts.extract_requirements(
            [("保安不少于一百二十人", "?")]))
        def lane(fn, lines):
            al = counts.Alarms()
            if fn == "lane_count_sum":
                getattr(counts, fn)(lines, counts.sentences(lines), al)
            else:
                getattr(counts, fn)(counts.sentences(lines), al)
            return al.items
        self.assertTrue(lane("lane_count_sum", ["保安6人，保洁6人，共计30人"]))
        self.assertTrue(lane("lane_count_sum", ["共计10人，其中保安3人；保洁4人"]))
        self.assertTrue(lane("lane_count_sum", ["共计10人，其中保安3人、保洁4名"]))
        self.assertTrue(lane("lane_ratio_claim",
                             ["总人数10人，持证人员10人，占比50%"]))
        self.assertTrue(lane("lane_pct_sum",
                             ["技术80%、商务80%、价格80%，权重合计100%"]))
        self.assertTrue(lane("lane_pct_sum", ["技术60%、商务60%，权重合计100%"]))
        reqs = counts.extract_ratio_reqs(
            [("持证人员与团队之比不低于0.50000000000000000001", 0)])
        self.assertIsInstance(reqs[0][1], Fraction)
        self.assertGreater(reqs[0][1], 50)

    def test_scan_redline_not_downgraded(self):
        hits = scan.scan("企业资质得5分；未达到资格条件的投标文件无效\n")
        self.assertTrue(hits and hits[0]["category"] != "降级背景")
        hits = scan.scan("履约保证金不予退还的情况：供应商未按期履约的，"
                         "采购人没收履约保证金。\n")
        self.assertTrue(hits)
        hits = scan.scan("甲" * 1001 + "投标无效\n")
        self.assertTrue(hits and "投标无效" in hits[0]["text"])

    def test_consistency_batch(self):
        cases = [
            ([PAD + "\n投标总价（优惠后）：200元\n"], ["--limit", "100"]),
            ([PAD + "\n投标总价：\n[[p.2]]200元\n"], ["--limit", "100"]),
            ([PAD + "\n不含税金额：100元\n税额：0元\n含税金额：50元\n"], []),
            ([PAD + "\n|名称|金额（万元）|\n|甲设备|1|\n|乙设备|2|\n|合计|3.5|\n"], []),
            ([PAD + "\n|名称|金额|\n|甲项目|100|\n|乙项目|200|\n|合计|100|\n"], []),
            ([PAD + "\n联合体投标：不适用\n投标人名称：北京甲方有限公司\n"
                    "投标人名称：上海乙方有限公司\n"], []),
            ([PAD + "\n|名称|数量|单价|合价|\n|线缆|1.5|100|100|\n"], []),
        ]
        for files, args in cases:
            self.assertEqual(run("check_consistency.py", files, args)[0], 2, files)

    def test_vote_merge_protocol(self):
        with tempfile.TemporaryDirectory() as td:
            a, b, e, n, z = (Path(td) / x for x in "ABENZ")
            a.write_text('{"findings":[{"id":"C001","verdict":"响应","evidence":"x"}]}')
            b.write_text('{"findings":[{"id":"C001","verdict":"矛盾","evidence":"y"}]}')
            e.write_text('{}'); n.write_text('{"findings":[null]}')
            z.write_text('{"findings":[]}')
            for argv in ([a, a, b], [e, e], [n, z]):
                r = subprocess.run(
                    [sys.executable, str(SCRIPTS / "vote_merge.py"),
                     *[str(x) for x in argv]], capture_output=True, text=True)
                self.assertEqual(r.returncode, 2)
                self.assertNotIn("Traceback", r.stderr)


if __name__ == "__main__":
    unittest.main()
