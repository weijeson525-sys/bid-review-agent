import importlib.util, os, pathlib, sys
# 对照代码（v2/shadow 版）不在本仓：路径可配置，缺失时明确跳过，
# 不让干净检出在导入阶段崩。设 BID_ROUND28_C_DIR 指向对照目录可跑全量。
SCRIPTS = pathlib.Path(__file__).resolve().parent.parent / 'scripts'
W = pathlib.Path(os.environ.get(
    'BID_ROUND28_C_DIR', pathlib.Path.home()/'workspace/bid-round28-c'))
if not (W/'code/partial_triage_v2.py').is_file():
    print(f'SKIP test_round28_c: 对照代码不存在 {W}/code'
          '（设 BID_ROUND28_C_DIR 后重跑）')
    sys.exit(0)
sys.path.insert(0, str(W/'code'))
def load(n,p):
    s=importlib.util.spec_from_file_location(n,p); m=importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
v2 = load('v2', str(W/'code/partial_triage_v2.py'))
cur = load('cur', str(SCRIPTS/'partial_triage.py'))
rel = load('rel', str(W/'code/check_relations.py'))

def F(reason, evidence='投标人承诺建立台账并记录处理过程', grade='P1'):
    return {'id':'T1','verdict':'部分响应','grade':grade,'reason':reason,'evidence':evidence}

# v2 new path: material nitpick, no digit, no block words -> advisory (cur retains)
f = F('未明确提供整改前后对比资料，缺少对照材料')
cl = '投标人须建立整改机制并提交对比资料'
assert v2.triage_partial(f, cl)['route'] == 'advisory', v2.triage_partial(f, cl)
assert cur.triage_partial(f, cl)['route'] == 'retain'
# digit in reason -> retain
f2 = F('未明确提前15日书面报备，缺少报备材料')
assert v2.triage_partial(f2, '重大隐患须提前报备')['route'] == 'retain'
# block word 原件/检测报告 -> retain even without digit
f3 = F('未承诺随附第三方检测报告原件，缺少该材料')
assert v2.triage_partial(f3, '竣工须随附检测报告原件')['route'] == 'retain'
# 证书 -> retain
f4 = F('未提供证书有效状态，缺少证明材料')
assert v2.triage_partial(f4, '证书须在截止日有效')['route'] == 'retain'
# P0 never advisory via v2
f5 = F('未明确提供对比资料，缺少对照材料', grade='P0')
assert v2.triage_partial(f5, cl)['route'] == 'retain'
# expanded hard guard: 变更公告 non-negated -> retain; negated -> can advisory
f6 = F('未明确按变更公告调整后的安排，缺少说明材料')
assert v2.triage_partial(f6, '按变更公告执行')['route'] == 'retain'
f7 = F('未明确提供对比资料，缺少对照材料')
assert v2.triage_partial(f7, '本项目无变更公告涉及本条款，提交对比资料')['route'] == 'advisory', v2.triage_partial(f7, '本项目无变更公告涉及本条款，提交对比资料')
# negation of response action must trigger: 未按变更公告 -> retain
f8 = F('未按变更公告落实，缺少说明')
assert v2.triage_partial(f8, '按规定执行')['route'] == 'retain'
# supplement guard still works
f9 = F('未明确补遗调整安排，缺少说明材料')
assert v2.triage_partial(f9, '按补遗执行')['route'] == 'retain'
# refusal -> retain
f10 = F('未明确提供对比资料，缺少对照材料', evidence='该项另行协商')
assert v2.triage_partial(f10, cl)['route'] == 'retain'

# relations shadow candidate sanity (weak forms)
A = rel.alarms
assert any(x.startswith('ADDENDUM') for x in A(
    "=== tender_addendum ===\n关于巡检频次的补遗更正：原值为每周1次，更正值为每周3次。",
    "承诺巡检频次为每周1次。"))
assert any(x.startswith('ALIAS') for x in A(
    "业绩须同一法人。",
    "投标人全称甲山展陈工程有限公司。业绩合同由乙水展陈工程有限公司签署；乙水展陈工程有限公司(以下简称“甲山”)。"))
assert not A("业绩须同一法人。投标截止日期为2028年6月1日。",
             "投标人全称为甲山展陈工程有限公司。业绩合同由甲山展陈工程有限公司签署。证书有效期至2029年1月1日。")
print("test_round28_c OK")

# promotion mode: weak formal, others shadow
import subprocess, tempfile, os
with tempfile.TemporaryDirectory() as td:
    t = os.path.join(td,'t.txt'); b = os.path.join(td,'b.txt')
    open(t,'w').write("业绩须同一法人。最高限价100万元（含税）。投标截止日期为2028年6月1日。\n=== tender_addendum ===\n关于巡检频次的补遗更正：原值为每周1次，更正值为每周3次。")
    open(b,'w').write("投标人全称甲山展陈工程有限公司。业绩合同由乙水展陈工程有限公司签署。承诺巡检频次为每周1次。投标总价为人民币95万元（不含税价），增值税税率13%。证书有效期至2029年1月1日。")
    r = subprocess.run([sys.executable, str(W/'code/check_relations.py'), t, b], capture_output=True, text=True)
    assert r.returncode == 2, r.stdout
    assert 'ADDENDUM' in r.stdout and '[SHADOW] TAX' in r.stdout, r.stdout
    r2 = subprocess.run([sys.executable, str(W/'code/check_relations.py'), '--shadow', t, b], capture_output=True, text=True)
    assert r2.returncode == 0 and '[SHADOW] ADDENDUM' in r2.stdout, r2.stdout
print("test_round28_c promotion OK")
