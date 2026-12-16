import sys, os, subprocess, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
from check_cert_addendum import alarms, cn_num
PAD = "采购文件正文内容填充。" * 6
PADB = "响应文件正文内容填充。" * 6
T = f"投标截止日期为2025年1月1日。资格要求：必须提供安全生产许可证。{PAD}"

def test_no_deadline_alarms():
    a = alarms(f"资格要求：安全生产许可证有效期至2024年1月1日。{PAD}",
               f"投标人全称：甲甲甲甲有限公司；安全生产许可证有效期至2024年1月1日。{PADB}")
    assert a, a

def test_invalid_date_alarms():
    a = alarms(T, f"投标人全称：甲甲甲甲有限公司；安全生产许可证有效期至2024年2月30日。{PADB}")
    assert any("非法" in x for x in a), a

def test_bidder_name_label_and_unrelated_rename():
    a = alarms(T, f"投标人名称：甲甲甲甲有限公司。安全生产许可证持有人为乙乙乙乙有限公司。{PADB}")
    assert any("主体不符" in x for x in a), a
    a = alarms(T, f"投标人全称：甲甲甲甲有限公司。安全生产许可证持有人为乙乙乙乙有限公司。"
                  f"名称变更证明：丙丙丙丙有限公司更名为丁丁丁丁有限公司。{PADB}")
    assert any("主体不符" in x for x in a), a

def test_qixianzhi_and_split_number():
    a = alarms(T, f"投标人全称：甲甲甲甲有限公司；安全生产许可证有效期限至2024年1月1日。{PADB}")
    assert a, a
    a = alarms(f"投标截止日期为2025年1月1日。资格要求：须提供安全生产许可证。证书编号：AQ1234。{PAD}",
               f"投标人全称：甲甲甲甲有限公司。安全生产许可证证书编号：BQ5678。{PADB}")
    assert any("编号" in x for x in a), a

def test_cn_num_bai_and_daxie_addendum():
    assert cn_num("一百二十") == 120 and cn_num("壹佰贰拾") == 120
    a = alarms(f"投标截止日期为2025年1月1日。人员配置要求为陆人。{PAD}\n=== tender_addendum ===\n人员配置由陆人改为柒人。",
               f"投标人全称：甲甲甲甲有限公司。人员配置要求为陆人。{PADB}")
    assert a, a

def test_two_corrections_one_sentence_and_chain():
    a = alarms(f"投标截止日期为2025年1月1日。人员配置为3人，培训周期为1个月。{PAD}\n"
               "=== tender_addendum ===\n人员配置由3人改为5人，培训周期由1个月改为2个月。",
               f"投标人全称：甲甲甲甲有限公司。人员配置为5人，培训周期为1个月。{PADB}")
    assert any("培训周期" in x for x in a), a
    a = alarms(f"投标截止日期为2025年1月1日。人员配置为3人。{PAD}\n"
               "=== tender_addendum ===\n关于人员配置补遗：5人。关于人员配置补遗：7人。",
               f"投标人全称：甲甲甲甲有限公司。人员配置为3人。{PADB}")
    assert a, a

def _cons(bid, *args):
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
        f.write(bid); path = f.name
    r = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "..", "scripts", "check_consistency.py"), path, *args],
                       capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr

def test_consistency_round27():
    cases = [
        ("投标总价：,元\n" + PADB, ()),
        ("优惠后投标总价：101元\n" + PADB, ("--limit", "100")),
        ("本项目不接受联合体投标。\n投标人名称：北京甲方科技有限公司\n投标人名称：上海乙方科技有限公司\n" + PADB, ()),
        ("投标总价：10万元\n分项报价：设备10万元、施工2万元、调试3万元、培训5万元\n" + PADB, ()),
        ("\n".join([f"设备{c}：1台" for c in "甲乙丙丁戊己庚辛壬"] + ["设备合计8台", PADB]), ()),
        ("历史库存：1台\n本次采购清单\n设备甲：2台\n设备乙：3台\n设备丙：4台\n设备合计10台\n" + PADB, ()),
        ("1.安全管理员：张三，李四\n2.质量管理员：王五，赵六\n3.资料管理员：孙七，周八\n4.施工管理员：吴九，郑十\n项目团队总人数：4人\n" + PADB, ()),
        ("投标总价：3元\n分项报价（单位：元）\n|1|设备|1|\n|2|安装|1|\n" + PADB, ()),
        ("东分区3台、西分区4台，共计10台\n" + PADB, ()),
        ("投标总价：\n101元\n" + PADB, ("--limit", "100")),
        ("投标有效期：90天\n投标有效期：1001天\n" + PADB, ("--validity", "90")),
        ("项目负责人张三注册证书编号：AB1234\n项目负责人张三注册证书编号：AC1234\n" + PADB, ()),
    ]
    for bid, args in cases:
        rc, out = _cons(bid, *args)
        assert "RISK" in out, (bid[:40], out)

def test_consistency_b_round27():
    for bid in ["设备费100元，安装费100元。合计金额1000元。\n" + PADB,
                "设备费100元。安装费100元。调试费100元。其他服务费300元。三项合计500元。\n" + PADB,
                "|名称|数量|金额|\n|---|---|---|\n|设备费|1|100|\n|安装费|1|200|\n|合计|1|500|\n" + PADB]:
        rc, out = _cons(bid)
        assert "RISK" in out, out
    rc, out = _cons("|设备|24|3850|90000|1|\n" + PADB)
    assert "数量3,850" not in out, out

def test_lane_long_round27():
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))
    import semantic_lane_long as L
    assert "24个月" in L.numeric_variants("服务期限为两年")
    t = "=== 招标正文 ===\n项目响应时间不超过2小时。\n=== 补遗 ===\n项目响应时间调整为1小时。\n"
    assert L.addendum_guard("项目响应时间不超过2小时", "项目响应时间为5小时；培训时长为1小时", t)[0]
    t2 = "=== 招标正文 ===\n项目工期不超过三十天。\n=== 补遗 ===\n项目工期调整为二十天。\n"
    assert L.addendum_guard("项目工期不超过三十天", "项目工期为三十天", t2)[0]
    t3 = "=== 招标正文 ===\n证书有效期不少于24个月。\n=== 补遗 ===\n证书有效期调整为2年。\n"
    assert L.addendum_guard("证书有效期不少于24个月", "证书有效期为18个月", t3)[0]

def test_proof_inventory_round27():
    import check_proof_chain as P, check_inventory as I, datetime
    r = P.check_perf("业绩\n2024年项目A工程\n评审要求：应提供中标通知书、合同、竣工验收报告。\n" + PADB)
    assert any(x["status"] == "缺环" for x in r["rings"]), r
    r = P.check_persons("项目负责人：张三\n张三须具备执业资格证书，身份证编号：A123456\n" + PADB, None, False)
    assert r and r[0]["missing"], r
    r = P.check_persons("项目负责人：张三\n张三持有注册建造师执业资格证书。\n张三证书编号：ZJ12345。\n张三参加培训日期：2027-01-01。\n" + PADB,
                        datetime.date(2026, 12, 20), False)
    assert r and r[0]["missing"], r
    assert P.claimed_projects("业绩\n2024年项目A工程；2023年项目B工程\n" + PADB)[0] == 2
    label, units = I.units_of("[[p.1]]\n第一页正文\n\n[[¶1]]\n第一段正文\n\n[[p.2]]\n第二页正文\n")
    assert "第一页正文" in str(units) and "第一段正文" in str(units), units
