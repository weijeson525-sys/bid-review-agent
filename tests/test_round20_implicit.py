"""round20 implicit-carrier clauses: annex/contract-special/footnote
duties must be alarm-grade; pure pointers demoted to P2."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import semantic_lane as sl


def test_contract_special_promoted():
    t = ("合同专用条款第14.3条：质量保证金按合同价款的8%预留，"
         "投标报价及商务承诺不得低于该预留比例。")
    assert sl._clause_disposition(t) == ("keep", "隐含载体义务")


def test_annex_footnote_promoted():
    t = ("附件6表下注1：同类业绩单项金额以竣工验收单载明的结算金额"
         "为准，且须为不含税金额达到400万元以上。")
    assert sl._clause_disposition(t) == ("keep", "隐含载体义务")


def test_pointer_demoted():
    t = "付款与结算安排按合同专用条款执行，投标人应在商务响应中逐项回应。"
    assert sl._clause_disposition(t) == ("p2", "交叉引用指针")


def test_derive_grades_carrier_alarm():
    tender = ("第一章 须知\n付款安排按合同专用条款执行。\n"
              "第五章 合同\n合同专用条款第19.2条：质保期为自竣工验收"
              "合格之日起48个月，投标人承诺期限不得短于该期限。\n"
              "附件7末页注：投标文件正本1份、副本7份，副本份数不足"
              "按形式审查不通过处理。")
    clauses = sl.derive_clauses(tender)
    carrier = [c for c in clauses
               if c["disposition_reason"] == "隐含载体义务"]
    assert len(carrier) == 2
    assert all(c["grade"] in ("P0", "P1") for c in carrier)


if __name__ == "__main__":
    test_contract_special_promoted()
    test_annex_footnote_promoted()
    test_pointer_demoted()
    test_derive_grades_carrier_alarm()
    print("round20 implicit tests ok")
