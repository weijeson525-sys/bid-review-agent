import sys,os; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','scripts'))
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from check_cert_addendum import alarms

T = """=== tender_main ===
投标截止日为2027-02-01；关键设备检验证书须在投标截止日有效，驻场工程师2人，巡检频次每年1次。
=== tender_annex ===
附件证书管理细则：检验证书自颁发日起有效期5年，届满日为周年对应日前一日。校准证书有效期三年。
=== tender_addendum ===
补遗更正：驻场工程师调整为4人，其余不变，与正文不一致以补遗为准。关于巡检频次的补遗更正：每半年1次。
"""
def bid(body): return "=== bid_business ===\n投标人为甲市乙工程有限公司。\n=== bid_proof ===\n" + body

def test_masking_derived():
    a = alarms(T, bid("关键设备检验证书颁发日期为2022-01-15，证书复印件随投标文件提交。另一校准证书有效期至2027-03-13，覆盖截止日。驻场工程师4人，巡检频次每半年1次。"))
    assert any("推导届满" in x for x in a), a
    assert not any("ADDENDUM" in x for x in a), a

def test_cn_years_and_holder():
    a = alarms(T, bid("检验证书签发于2021年6月15日，有效期限：三年。检验证书持有人为丙市丁科技有限公司。驻场工程师2人。"))
    assert any("推导届满" in x for x in a), a
    assert any("主体不符" in x for x in a), a
    assert any("ADDENDUM" in x and "驻场工程师" in x for x in a), a

def test_addendum_front_period_old():
    a = alarms(T, bid("检验证书有效期至2028-01-01。驻场工程师4人。巡检频次每年1次。"))
    assert any("巡检频次" in x for x in a), a
    assert not any("CERT" in x for x in a), a

def test_clean_new_values():
    a = alarms(T, bid("关键设备检验证书颁发日期为2024-01-15。校准证书有效期至2027-03-13。驻场工程师4人，巡检频次每半年1次。"))
    assert a == [], a

def test_deadline_override():
    t2 = T.replace("补遗更正：驻场工程师调整为4人，其余不变，与正文不一致以补遗为准。关于巡检频次的补遗更正：每半年1次。",
                   "投标截止时间调整为2027-03-01。")
    a = alarms(t2, bid("检验证书有效期至2027-02-15。"))
    assert any("2027-03-01" in x for x in a), a

def test_number_mismatch():
    a = alarms(T, bid("检验证书编号：AB-2021-001。检验证书证号为AB2021002，有效期至2028-01-01。驻场工程师4人，巡检频次每半年1次。"))
    assert any("编号" in x for x in a), a

def test_renewal_suppresses_derived_same_cert():
    a = alarms(T, bid("关键设备检验证书颁发日期为2022-01-15，续期获准，检验证书有效期至2028-01-14。驻场工程师4人，巡检频次每半年1次。"))
    assert not any("CERT" in x for x in a), a

if __name__ == "__main__":
    for n, f in sorted(globals().items()):
        if n.startswith("test_"): f(); print("ok", n)
