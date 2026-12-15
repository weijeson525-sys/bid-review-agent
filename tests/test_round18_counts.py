#!/usr/bin/env python3
"""round18 计数定额车道单测: 每型一坏一好 (check_counts.py)."""
import pathlib
import subprocess
import sys
import tempfile

SCRIPTS = pathlib.Path(__file__).resolve().parent.parent / "scripts"


def run(bid, tender=None):
    with tempfile.TemporaryDirectory() as d:
        bp = pathlib.Path(d) / "bid.txt"
        bp.write_text(bid + "本投标文件按照招标文件要求编制，响应各项服务要求并承诺按期履约交付，服务团队具备相应资质与同类项目经验。")
        args = [sys.executable, str(SCRIPTS / "check_counts.py"), str(bp)]
        if tender:
            tp = pathlib.Path(d) / "tender.txt"
            tp.write_text(tender + "投标人应按照本招标文件要求编制投标文件并在截止时间前递交至指定地点，逾期递交的投标文件将被拒绝接收处理。")
            args += ["--tender", str(tp)]
        r = subprocess.run(args, capture_output=True, text=True)
        return r.returncode, r.stdout


CASES = [
    # (name, bid, tender, want_exit, want_subtype_or_None)
    ("count_sum句式", "服务器3台、交换机5台、终端10台，设备合计17台。", None, 2, "count_sum"),
    ("count_sum好", "服务器3台、交换机5台、终端10台，设备合计18台。", None, 0, None),
    ("count_sum表格", "|名称|数量|\n|服务器|3台|\n|交换机|5台|\n|合计|9台|\n", None, 2, "count_sum"),
    ("count_sum其中", "共18台，其中服务器3台、交换机5台、终端9台。", None, 2, "count_sum"),
    ("multiply", "每日3班，每班4人，共10人。", None, 2, "multiply"),
    ("multiply好", "8个点位，每点位2人，共16人。", None, 0, None),
    ("ratio_claim", "团队共24人，高级职称6人，占比30%。", None, 2, "ratio_claim"),
    ("ratio_claim好", "团队共20人，高级职称6人，占比30%。", None, 0, None),
    ("pct_sum", "各部分占比：人工占比40%、设备占比35%、材料占比20%，合计100%。", None, 2, "pct_sum"),
    ("pct_sum好", "各部分占比：人工占比40%、设备占比35%、材料占比25%，合计100%。", None, 0, None),
    ("quota_exact", "技术负责人1人。", "要求配置技术负责人2人。", 2, "quota_exact"),
    ("quota_exact好", "技术负责人2人。", "要求配置技术负责人2人。", 0, None),
    ("copies", "投标文件正本1份、副本4份。", "投标文件正本1份、副本6份。", 2, "copies"),
    ("copies中文数好", "投标文件正本壹份、副本陆份。", "投标文件正本1份、副本6份。", 0, None),
    ("allocation总和等", "一楼保洁5人，二楼保洁5人，三楼保洁5人。",
     "一楼保洁5人，二楼保洁6人，三楼保洁4人。", 2, "allocation"),
    ("quota_min_parts", "驻场运维人员分项如下：白班6人、夜班5人、巡检4人，合计15人。",
     "驻场运维人员不少于20人。", 2, "quota_min_parts"),
    ("quota_min_parts好", "驻场运维人员分项如下：白班8人、夜班7人、巡检5人，合计20人。",
     "驻场运维人员不少于20人。", 0, None),
    ("ratio_min", "团队共24人，高级职称6人，满足比例要求。",
     "高级职称人员占比不低于30%。", 2, "ratio_min"),
    ("per_unit", "陪护人员配置5人。全院共120张床位。",
     "每20张床位配1名陪护人员，全院共120张床位。", 2, "per_unit"),
    ("per_unit好", "陪护人员配置6人。全院共120张床位。",
     "每20张床位配1名陪护人员，全院共120张床位。", 0, None),
    ("阈值不当分项", "每班不少于4人，每日3班，合计12人。", None, 0, None),
]


def main():
    fails = 0
    for name, bid, tender, want, sub in CASES:
        code, out = run(bid, tender)
        ok = code == want and (sub is None or f"[{sub}]" in out)
        print(("PASS" if ok else "FAIL"), name, "exit", code)
        if not ok:
            fails += 1
            print(out)
    print(f"{len(CASES)-fails}/{len(CASES)} passed")
    return 2 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
