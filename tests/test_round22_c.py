#!/usr/bin/env python3
"""round22 C: 计数双车道残漏 + 评测口径P0 (paired_eval/eval_gate)。"""
import json, os, subprocess, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import check_counts as cc
import eval_gate as eg
import paired_eval as pe

fails = 0
def check(name, cond):
    global fails
    print(("PASS " if cond else "FAIL ") + name)
    if not cond: fails += 1

def alarms(tender, bid):
    with tempfile.TemporaryDirectory() as td:
        tp, bp = os.path.join(td, "t.txt"), os.path.join(td, "b.txt")
        pad = "本项目服务内容包括日常运营、质量管理和档案整理等工作，服务期三年。" * 3
        open(tp, "w").write(tender + pad); open(bp, "w").write(bid + pad)
        r = subprocess.run([sys.executable, os.path.join(
            os.path.dirname(__file__), "..", "scripts", "check_counts.py"),
            bp, "--tender", tp, "--json"], capture_output=True, text=True)
        return [a["subtype"] for a in json.loads(r.stdout)["alarms"]]

# --- counts residual forms (round22 双车道) ---
check("跨段配置N人的团队", "ratio_min" in alarms(
    "审计团队中高级职称占比不低于25%。",
    "配置42人的审计团队。项目采用统一流程。档案集中保存。\n\n高级职称8人。"))
check("满足不报", "ratio_min" not in alarms(
    "服务团队中高级职称占比不低于40%。",
    "拟安排48人的服务团队。高级职称20人。"))
check("字面分母中X", "ratio_min" in alarms(
    "分母中高级职称占比不得低于40%。",
    "本项目拟派人员总人数为32人，其中高级职称人员为12人。"))
check("同主体两阈值逐处报", alarms(
    "高级职称占比不低于25%。分母中高级职称占比不得低于40%。",
    "拟派人员总人数为42人，其中高级职称人员为9人。"
    "另一组总人数为32人，其中高级职称人员为12人。").count("ratio_min") >= 2)
check("面积同角色两处", alarms(
    "每450平方米至少配备1名保洁人员。每700平方米至少配备1名保洁人员。",
    "档案区建筑面积3150平方米，保洁人员5人。"
    "展陈区建筑面积4200平方米，保洁人员4人。").count("per_unit") >= 1)
check("角色前置标准句", "per_unit" in alarms(
    "专职教师按每2间教室配备1名的标准进行配置。",
    "采购人提供公共教育教室16间。我单位拟安排4名专职教师负责教学。"))
check("基数后缀词", "per_unit" in alarms(
    "每个阅览座位至少配备2名管理员。",
    "项目涉及11个阅览座位管理区域，管理员21人。"))
check("招标句内基数总数", "per_unit" in alarms(
    "项目涉及104个窗口，每15个窗口至少配置1名窗口服务人员。",
    "窗口服务人员6人。"))
check("角色拟配置N名", "per_unit" in alarms(
    "专职讲解员按每3个展厅配1名。",
    "全馆共有9个展厅。专职讲解员拟配置2名。"))

# --- paired_eval P0 ---
st = pe.paired_stats([("A", True, True, "f1"), ("B", True, False, "f1"),
                      ("C", False, True, "f2"), ("D", False, False, "f2")])
check("四格表", (st["a"], st["b"], st["c"], st["d"]) == (1, 1, 1, 1))
check("双有害率", st["harmful_H_N"] == 0.25 and st["harmful_H_B"] == 0.5)
check("b=c连续性校正为0", pe.paired_stats(
    [("A", True, False, "f"), ("B", False, True, "f")])["mcnemar_chi2_cc"] == 0.0)
check("零事件上界149", eg.required_zero_event_n(0.02) == 149
      and eg.required_zero_event_n(0.05) == 59)
check("holm单调", eg.holm_adjust({"x": 0.01, "y": 0.04}, ["x", "y"])["x"] <=
      eg.holm_adjust({"x": 0.01, "y": 0.04}, ["x", "y"])["y"])
try:
    eg.validate_preregistration({"claim_population": {}})
    check("预注册缺要素报错", False)
except ValueError:
    check("预注册缺要素报错", True)

def run_paired(doc):
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        json.dump(doc, f); path = f.name
    return subprocess.run([sys.executable, os.path.join(
        os.path.dirname(__file__), "..", "scripts", "paired_eval.py"), path],
        capture_output=True, text=True)

r = run_paired({"all": ["M1"], "bare": ["M1", "MX"], "enhanced": []})
check("未知ID退出2", r.returncode == 2)
r = run_paired({"mines": [{"id": "M1", "file": "A", "bare": True,
                           "enhanced": True},
                          {"id": "M1", "file": "A", "bare": True,
                           "enhanced": True}]})
check("重复ID退出2", r.returncode == 2)
mines = ([{"id": "A%d" % i, "file": "F1", "group": "g1", "subtype": "s1",
           "bare": False, "enhanced": True} for i in range(14)]
         + [{"id": "B%d" % i, "file": "F2", "group": "g2",
             "bare": True, "enhanced": False} for i in range(4)]
         + [{"id": "C%d" % i, "file": "F2", "bare": True,
             "enhanced": True} for i in range(3)])
r = run_paired({"mines": mines})
check("有害超线退出2+status", r.returncode == 2 and "status=fail" in r.stdout)
check("双有害率+H_B稀释可见", "harmful_H_B=57.1%" in r.stdout)
check("group+subtype+未知型披露", "group g2:" in r.stdout
      and "subtype s1:" in r.stdout and "未知型" in r.stdout)
check("整簇置换p输出", "cluster_permutation_p=" in r.stdout)
r = run_paired({"mines": [{"id": "M1", "bare": True, "enhanced": True}]})
check("缺簇descriptive-only", "descriptive-only" in r.stdout
      and "cluster_permutation_p" not in r.stdout)

print("round22-c fails=%d" % fails)
sys.exit(1 if fails else 0)
