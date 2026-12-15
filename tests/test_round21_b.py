#!/usr/bin/env python3
"""round21 B: lane alarm consolidation + check_counts residual forms."""
import os, subprocess, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import semantic_lane as sl

fails = 0
def check(name, cond):
    global fails
    print(("PASS " if cond else "FAIL ") + name)
    if not cond: fails += 1

# --- consolidation: NA/compliant self-contradiction demotes, defect keeps
findings = [
 {"id":"T1","grade":"P1","verdict":"未找到证据","evidence":"",
  "reason":"该条款属于评审规则，不属于投标人义务，不适用响应性审查，判定为响应。"},
 {"id":"T2","grade":"P1","verdict":"未找到证据","evidence":"",
  "reason":"投标文件未提供保证金材料，缺少实质性响应内容，不适用之说不成立。"},
 {"id":"T3","grade":"P0","verdict":"矛盾","evidence":"质保金按6%预留。",
  "reason":"招标要求质保金8%，标书承诺6%，低于要求。"},
 {"id":"G19","grade":"P0","verdict":"矛盾","evidence":"质保金按6%预留。",
  "reason":"质保金比例矛盾：招标要求8%，投标人承诺6%，低于要求2个百分点。"},
 {"id":"T4","grade":"P1","verdict":"未找到证据","evidence":"",
  "reason":"现有文本无法判断签章实际状态，须核查原件页面图像。"},
 {"id":"T5","grade":"P1","verdict":"部分响应","evidence":"培训3次。",
  "reason":"培训承诺3次，低于招标要求6次，缺少3次。"},
]
_ct={"T1":"评审委员会组成规则","T2":"投标保证金提交要求","T3":"质量保证金预留比例","G19":"合同商务逐项响应","T4":"签章完整公章法人章","T5":"现场培训次数要求"}
clauses=[{"id":f["id"],"text":_ct[f["id"]]} for f in findings]
groups, demoted = sl.consolidate_alarms(findings, clauses)
check("NA demoted", any(d["id"]=="T1" for d in demoted))
check("defect NA-mention kept", any("T2" in g["member_ids"] for g in groups))
check("same evidence+root merged", any(set(g["member_ids"])=={"T3","G19"} for g in groups))
check("visual manual demoted", any(d["id"]=="T4" and d["demote_bucket"]=="manual_visual_check" for d in demoted))
check("nothing dropped", sum(g["member_count"] for g in groups)+len(demoted)==len(findings))
check("group retains evidence", any(g["evidence"] for g in groups if "T3" in g["member_ids"]))

# --- check_counts residual forms (each: bad flags, good silent)
CC = os.path.join(os.path.dirname(__file__), "..", "scripts", "check_counts.py")
def run_counts(tender, bid):
    with tempfile.TemporaryDirectory() as d:
        open(os.path.join(d,"t.txt"),"w").write(tender+"本项目为文博场馆综合服务项目，投标人应按招标文件要求编制投标文件并提交相关证明材料。")
        open(os.path.join(d,"b.txt"),"w").write(bid+"我公司已按照招标文件要求编制投标文件，相关证明材料齐全有效，承诺内容真实准确完整。")
        r = subprocess.run([sys.executable, CC, os.path.join(d,"b.txt"),
                            "--tender", os.path.join(d,"t.txt")],
                           capture_output=True, text=True)
        return r.stdout
cases = [
 ("百分之阿拉伯", "技术人员中高级工程师占比不低于百分之40。", "我公司拟投入技术人员36人。其中高级工程师14人。", True),
 ("百分之阿拉伯好", "技术人员中高级工程师占比不低于百分之40。", "我公司拟投入技术人员30人。其中高级工程师14人。", False),
 ("长主语中尾", "施工管理人员中注册建造师至少占施工管理人员的30%。", "施工管理人员总人数为24人，其中注册建造师5人。", True),
 ("至少P%分母应具有", "至少30%的现场管理人员应具有专职安全员。", "我公司拟配置现场管理人员24人，其中专职安全员6人。", True),
 ("由N人组成分母", "专职安全员占现场管理人员总人数的比例不低于40%。", "我公司拟组建由45人组成的现场管理人员队伍，其中专职安全员17人。", True),
 ("跨句多总数分母配对", "硕士以上学历占研发团队的25%以上。专职安全员人数与现场管理人员总人数之比不得低于25%。",
  "本项目研发团队共30人，承担平台开发。其中硕士以上学历人员6人。\n我公司拟安排现场管理人员36人，负责协调。其中专职安全员8人。", True),
 ("每个面积", "每个400平方米至少配备1名保洁人员。", "服务区域总面积为3200平方米，我公司安排7名保洁人员。", True),
 ("每个面积好", "每个400平方米至少配备1名保洁人员。", "服务区域总面积为3200平方米，我公司安排8名保洁人员。", False),
 ("每名学员", "每名学员配1名专职教师。", "本项目涉及10名学员，我单位拟安排专职教师8名。", True),
 ("管理员不吃总人数", "每20个阅览座位至少配置1名管理员。", "阅览座位共99个，我公司拟安排3名管理员。现场管理人员队伍由45人组成。", True),
]
for name, t, b, want in cases:
    out = run_counts(t, b)
    hit = ("ratio_min" in out) or ("per_unit" in out)
    check(f"counts {name}", hit == want)

# G04 narrowing: 业绩不含税 must not demand pricing tax split
_cl,_rec=sl.prune_generic("附件6表下注：业绩以不含税结算金额为准，须达到500万元。投标报价为含税总价。","投标总价100万元，含税。")
check("G04 业绩不含税收窄", "口径收窄" in [c for c in _cl if c["id"]=="G04"][0]["text"])
_cl2,_=sl.prune_generic("投标报价应分别列明不含税金额、税额及适用税率。","投标总价100万元，含税。")
check("G04 报价税拆分不收窄", "口径收窄" not in [c for c in _cl2 if c["id"]=="G04"][0]["text"])
print(f"round21-b fails={fails}")
sys.exit(1 if fails else 0)
