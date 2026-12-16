#!/usr/bin/env python3
"""round23 D: Astra对抗findings回归（合成）。patch待整合版。"""
import json, os, subprocess, sys, tempfile
SCRIPTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts")
sys.path.insert(0, SCRIPTS)
import eval_gate as eg, score_matrix as sm
fails = 0
def check(name, cond):
    global fails
    print(("PASS " if cond else "FAIL ") + name)
    if not cond: fails += 1
def alarms(tender, bid):
    with tempfile.TemporaryDirectory() as td:
        pad = "\n本文件为合成测试文本，用于计数复算验证，无其他数量要求。" * 3
        open(td+"/t.txt","w").write(tender+pad); open(td+"/b.txt","w").write(bid+pad)
        r = subprocess.run([sys.executable,
            os.path.join(SCRIPTS, "check_counts.py"),
            td+"/b.txt","--tender",td+"/t.txt","--json"],
            capture_output=True, text=True)
        return json.loads(r.stdout)["alarms"]
# counts
check("C01两区两报", len(alarms("高级职称占比不少于50%。",
    "甲区：团队10人，高级职称1人。\n乙区：团队10人，高级职称2人。")) == 2)
check("C02证据名两报", len(alarms(
    "证据审核员占比不少于50%。证据管理员占比不少于50%。",
    "团队10人，证据审核员1人，证据管理员2人。")) == 2)
check("C03跨区干净0报", alarms(
    "甲区：高级职称占比不少于50%。\n乙区：高级职称占比不少于10%。",
    "甲区：团队10人，高级职称5人。\n乙区：团队10人，高级职称1人。") == [])
check("C04其中子集0报", alarms("技术人员不少于10人。",
    "技术人员10人，其中博士2人、硕士3人。") == [])
check("C05基数冲突仍报", len(alarms(
    "设备总数100台，每10台设备配1名管理员。","设备总数10台，管理员1名。")) >= 1)
check("C07未持证报", len(alarms("持证人员占比不少于50%。",
    "团队10人，未持证10人。")) >= 1)
check("C07兼职顶专职报", len(alarms("每10台设备配1名专职管理员。",
    "设备总数100台，兼职管理员10名。")) >= 1)
check("C08夜班诱饵报", len(alarms("夜班：每10台设备配1名管理员。",
    "夜班管理员1名。设备总数100台。日班管理员10名。")) >= 1)
check("C10全角小数报", len(alarms("高级职称占比不少于５０．５％。",
    "团队20人，高级职称2人。")) >= 1)
check("C10中文小数报", len(alarms("高级职称占比不少于百分之五十点五。",
    "团队200人，高级职称100人。")) >= 1)
check("C12每台报", len(alarms("每台配1名操作员。",
    "设备100台，操作员1名。")) >= 1)
# score gate
check("S02同名同分重复不过门", not sm.gate(
    [("1","总分100分",100.0)], [],
    [{"name":"施工组织方案","score":40},{"name":"施工组织方案","score":40},
     {"name":"质量保障措施","score":20}])[0])
check("S09 NaN不过门", not sm.gate(
    [("1","总分100分",100.0)], [],
    [{"name":"甲方案","score":float("nan")},{"name":"乙方案","score":30},
     {"name":"丙方案","score":30}])[0])
a,c,i = sm.extract("评分细则\n本项目满分一百二十分；价格另表。\n技术部分：30分\n"
                   "商务部分：30分\n施工组织方案：20分\n项目管理方案：20分\n质量保障措施：20分")
check("S07中文120锚点不过门", not sm.gate(a,c,i)[0] and any(x[2]==120 for x in a))
a,c,i = sm.extract("评分细则\n总分120分\n施工组织方案（80分）\n项目管理方案（20分）\n质量保障措施（20分）")
check("S11 120分制过门", sm.gate(a,c,i)[0])
# eval cost scale invariance + alpha
rows=[{"id":f"i{k}","cluster":f"c{k}","weight":1} for k in range(8)]
outs=[]
for cap in (1, 5e-324):
    costs={f"i{k}":{"bare":{"G":cap,"V":0,"B":cap},
                    "enhanced":{"G":cap if k<4 else 0,"V":0,"B":cap if k<4 else 0}}
           for k in range(8)}
    outs.append(eg.cost_evidence(rows,costs,cap,0.0125))
check("E7成本缩放不变且不过0.70", outs[0]==outs[1] and outs[0]["upper"]>0.70)
print(f"round23-d fails={fails}")
sys.exit(1 if fails else 0)
