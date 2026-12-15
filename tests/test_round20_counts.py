#!/usr/bin/env python3
"""round20 ratio_min/per_unit 句式扩展合成单测: 每型一坏一好 + 误报守卫.
合成样本只验句式覆盖, 不作新鲜查出率证据 (新鲜复验见 round20 报告)."""
import pathlib
import subprocess
import sys
import tempfile

SCRIPTS = pathlib.Path(__file__).resolve().parent.parent / "scripts"


def run(bid, tender):
    with tempfile.TemporaryDirectory() as d:
        bp, tp = pathlib.Path(d) / "bid.txt", pathlib.Path(d) / "tender.txt"
        bp.write_text(bid + "本投标文件按照招标文件要求编制，响应各项服务要求并承诺按期履约交付，服务团队具备相应资质与同类项目经验。")
        tp.write_text(tender + "投标人应按照本招标文件要求编制投标文件并在截止时间前递交至指定地点，逾期递交的投标文件将被拒绝接收处理。")
        r = subprocess.run([sys.executable, str(SCRIPTS / "check_counts.py"),
                            str(bp), "--tender", str(tp)],
                           capture_output=True, text=True)
        return r.returncode, r.stdout


# (name, bid, tender, want_exit, want_subtype_or_None)
CASES = [
    # ratio_min: round19 主漏形态 (长主语 vs 短主语)
    ("ratio长主语坏", "拟派人员共30人，其中具有高级职称者8人，高级职称占比满足招标要求。",
     "拟派人员中具有高级职称者占比不得低于30%，占比按高级职称人数除以拟派总人数计算。", 2, "ratio_min"),
    ("ratio长主语好", "拟派人员共30人，其中具有高级职称者9人。",
     "拟派人员中具有高级职称者占比不得低于30%。", 0, None),
    ("ratio至少占坏", "团队共40人，本科以上学历人员10人。",
     "本科以上学历人员至少占团队总人数的30%。", 2, "ratio_min"),
    ("ratio至少占好", "团队共40人，本科以上学历人员12人。",
     "本科以上学历人员至少占团队总人数的30%。", 0, None),
    ("ratio比例不小于坏", "项目组共25人，注册建造师5人。",
     "注册建造师比例不小于25%。", 2, "ratio_min"),
    ("ratio比例不小于好", "项目组共24人，注册建造师6人。",
     "注册建造师比例不小于25%。", 0, None),
    ("ratio占分母比例坏", "服务团队共50人，中级以上职称人员12人。",
     "中级以上职称人员占服务团队总人数的比例不得低于30%。", 2, "ratio_min"),
    ("ratio百分之坏", "拟派人员共20人，高级工程师4人。",
     "高级工程师占比不低于百分之三十。", 2, "ratio_min"),
    ("ratio至少P%具有坏", "团队总人数30人，具有中级职称者7人。",
     "至少30%的拟派人员应具有中级职称。", 2, "ratio_min"),
    ("ratio占P%以上坏", "全体人员共36人，持证上岗人员8人。",
     "持证上岗人员占全体人员的25%以上。", 2, "ratio_min"),
    ("ratio之比坏", "团队共40人，高级职称8人。",
     "高级职称人数与团队总人数之比不得低于0.3。", 2, "ratio_min"),
    ("ratio跨句唯一坏", "拟派团队总人数为30人。团队中高级职称人员8名，经验丰富。",
     "高级职称人员占比不低于30%。", 2, "ratio_min"),
    ("ratio声称占比坏", "高级职称人员占比为26%，满足要求。团队共30人。",
     "高级职称人员占比不低于30%。", 2, "ratio_min"),
    ("ratio复述要求不误报", "我方承诺高级职称人员占比不低于30%。团队共30人，高级职称10人。",
     "高级职称人员占比不低于30%。", 0, None),
    ("ratio无分子不误报", "团队共30人，成员经验丰富，占比满足要求。",
     "高级职称人员占比不低于30%。", 0, None),
    # per_unit
    ("per每3厅坏", "本馆共有12个展厅。拟配置专职讲解员3名。",
     "每3个展厅配1名专职讲解员。", 2, "per_unit"),
    ("per每3厅好", "本馆共有12个展厅。拟配置专职讲解员4名。",
     "每3个展厅配1名专职讲解员。", 0, None),
    ("per每台配坏", "机房共有服务器20台。操作员配置15人。",
     "每台服务器配1名操作员。", 2, "per_unit"),
    ("per每台配好", "机房共有服务器20台。操作员配置20人。",
     "每台服务器配1名操作员。", 0, None),
    ("per每展厅配2坏", "全馆展厅共8个。讲解员共12名。",
     "每展厅配备2名讲解员。", 2, "per_unit"),
    ("per每窗口坏", "服务大厅设有10个窗口。窗口服务人员共15名。",
     "每个窗口至少配备2名窗口服务人员。", 2, "per_unit"),
    ("per每20床坏", "全院共120张床位。陪护人员配置5人。",
     "每20张床位配1名陪护人员，全院共120张床位。", 2, "per_unit"),
    ("per面积坏", "服务面积3000平方米。保洁人员共4名。",
     "每500平方米配1名保洁人员。", 2, "per_unit"),
    ("per面积好", "服务面积3000平方米。保洁人员共6名。",
     "每500平方米配1名保洁人员。", 0, None),
    ("per角色前置坏", "全馆共有9个展厅。专职讲解员拟配置2名。",
     "专职讲解员按每3个展厅配1名。", 2, "per_unit"),
    ("per学员坏", "培训学员共200名。专职教师共8名。",
     "每20名学员配1名专职教师。", 2, "per_unit"),
    ("per向上取整坏", "共有床位130张。陪护人员配置6人。",
     "每20张床位配1名陪护人员。", 2, "per_unit"),
    ("per表格角色坏", "共有12个展厅。\n|岗位|人数|\n|专职讲解员|3人|\n",
     "每3个展厅配1名专职讲解员。", 2, "per_unit"),
    ("per无基数总数不误报", "拟配置专职讲解员3名，服务周到。",
     "每3个展厅配1名专职讲解员。", 0, None),
    ("per无角色数不误报", "本馆共有12个展厅，展陈精美。",
     "每3个展厅配1名专职讲解员。", 0, None),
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
